# Phase 8c: Curriculum growth (design)

**Date:** 2026-09-30
**Status:** approved design, ready for an implementation plan.
**Branch (proposed):** `phase8c-curriculum`
**Builds on:** 8a (`Grounder`), 8b (`InquiryQueue`, `Inquirer`, `Brain.idle_once`), 7.5 (forks, runner, scenarios).

## 1. Why

Alpha grows from conversation, reading and curiosity, but slowly and without direction. 8c lets it **plan its own syllabus**, read it at full speed on a **fork** (a copy of the live mind), **quiz itself** on what it read, and hand back evidence (quiz scores, retention, a regression check) so the grown fork can be promoted to live with confidence.

## 2. Decisions (settled in brainstorming)

1. **Alpha plans it all:** no starter curriculum. The cortex proposes each stage from what Alpha already knows and what it has covered.
2. **Fork, then promote:** growth runs on a fork. Live Alpha is untouched until the user promotes (the existing, confirmed, backed-up promote).
3. **Approach:** a `grow` job (`ProvingGround/growth.py`) reusing 8b's queue and inquirer for reading and the Proving Ground runner for the regression gate.

## 3. Units

### 3.1 `Executive_Drive/Curriculum/planner.py`
`Stage(name, goal, topics)`. `SyllabusPlanner(llm).plan(known: dict, history: list[dict]) -> Stage | None`: one `llm.json` call. `known` carries the concept count, category names and a sample of concept names; `history` the previous stages (name, topics, score). The prompt frames Alpha as a young synthetic mind choosing what to learn next, building on what it knows and filling gaps, never repeating covered topics. Output `{"stage", "goal", "topics": [...]}`; topics are short encyclopedia-style titles, deduplicated (case-insensitive) against every earlier topic and capped at `ALPHA_CURRICULUM_TOPICS` (8). `None` on bad output or no new topics.

### 3.2 `Executive_Drive/Curriculum/quiz.py`
`QuizItem(question, answer, fact)`. `QuizMaker(llm).make(topic, facts) -> list[QuizItem]`: one `llm.json` call asks for up to `ALPHA_CURRICULUM_QUIZ_PER_TOPIC` (2) questions with a short answer taken word-for-word from one of the facts. An item is kept only if its answer (case-insensitive, 2 to 60 characters) appears in one of the given facts; `fact` records which. `grade(item, recalled) -> bool`: the answer appears in any recalled text (organ-level: did memory surface it).

### 3.3 `Executive_Drive/Curriculum/record.py`
`CurriculumRecord(path)`: SQLite in the fork's state (`curriculum.sqlite`). Tables `stages(id, name, goal, topics_json, facts, quiz_score, retention, status, started, finished)` and `quiz(id, stage_id, question, answer, fact)`. Methods: `start_stage(stage) -> id`, `add_quiz(stage_id, items)`, `finish_stage(id, facts, quiz_score, retention, status)`, `history() -> list[dict]` (for the planner), `covered_topics() -> list[str]`, `quiz_items(stage_id)`, `retention_sample(before_stage_id, n) -> list[QuizItem]`, `stages() -> list[dict]` (for the console).

### 3.4 `ProvingGround/growth.py`
`grow(fork_name, stages=1, *, gate=True, adapter_factory=make_adapter, runner=run, progress=None, forks_dir=FORKS_DIR) -> dict`:
1. `ALPHA_STATE_DIR` points at the fork; a full-mind `BrainAdapter` is built on it (as `forks.train` does). `ALPHA_LOOKUP_FIXTURE` is left as the caller set it (unset: real Wikipedia through the egress policy; tests set a fixture).
2. **Baseline gate** (if `gate`): the core scenarios (`ALPHA_CURRICULUM_GATE_SCENARIOS`: `fact_survives_sleep,surname_captured,no_scaffolding`) run once, config `full`, from the fork's state (`fork=fork_name`), into the results store, before any reading.
3. Per stage, until `stages` are done or `ALPHA_CURRICULUM_MAX_FAILED` (2) consecutive stages fail:
   - plan (`known` from `snapshot_brain`, `history` from the record); no stage → stop (`"no_plan"`).
   - queue each topic: `inquiry_queue.add(topic, f"What is {topic}?", "curriculum")`.
   - read: `brain.idle_once(now=...)` repeatedly until no lookup ran, at most `ALPHA_CURRICULUM_MAX_LOOKUPS` (40) per stage; collect each result's facts by subject. Follow-ups from curriculum lookups are allowed to `ALPHA_CURRICULUM_FOLLOW_DEPTH` (1).
   - quiz: `QuizMaker.make` per topic that yielded facts; stored.
   - `sleep`, `restart`, `new_session`; ask each new item and a retention sample (`ALPHA_CURRICULUM_RETENTION_SAMPLE`, 5, from earlier stages) as turns; grade by recall.
   - `quiz_score` = share of new items passed (0 when none were made); `retention` = share of the sample passed (None when empty). Status `passed` when `quiz_score >= ALPHA_CURRICULUM_PASS` (0.6), else `failed`.
   - progress events `{"event": "grow", "fork", "stage", "status", ...}`.
4. **After gate:** the same scenarios from the grown fork; verdict `ready` when no gate check's pass rate fell and at least one stage passed, else `regressed` (listing the checks that fell) or `no_growth`.
5. Returns `{"fork", "stages": [...], "gate": {"before": run_id, "after": run_id, "fell": [...]}, "verdict"}`.

To support this, `Brain._inquire` adds the inquiry's `subject` and `origin` to its result dict, and `Inquirer` respects a per-origin depth cap: `curriculum` follow-ups stop at `ALPHA_CURRICULUM_FOLLOW_DEPTH` instead of `ALPHA_LOOKUP_MAX_DEPTH`.

### 3.5 Entry points
- CLI: `python -m ProvingGround grow <fork> [--stages N] [--no-gate]`, printing each stage and the verdict.
- Console: `POST /api/console/forks/<name>/grow` `{"stages": N, "gate": bool}` runs as a console job (the existing single-job slot and turn lock); `GET /api/console/forks/<name>/curriculum` returns the record's stages. The Training tab gets a Grow control per fork and a stage table (stage, topics, facts, quiz, retention, status) plus the verdict. Promotion stays the existing confirmed button.

## 4. Settings

`ALPHA_CURRICULUM_TOPICS` (8), `ALPHA_CURRICULUM_QUIZ_PER_TOPIC` (2), `ALPHA_CURRICULUM_RETENTION_SAMPLE` (5), `ALPHA_CURRICULUM_FOLLOW_DEPTH` (1), `ALPHA_CURRICULUM_PASS` (0.6), `ALPHA_CURRICULUM_MAX_FAILED` (2), `ALPHA_CURRICULUM_MAX_LOOKUPS` (40), `ALPHA_CURRICULUM_GATE_SCENARIOS` (fact_survives_sleep,surname_captured,no_scaffolding), `ALPHA_CURRICULUM_MAX_TOKENS` (400).

## 5. Safety

- Growth only ever writes to the fork. Promotion is the existing path: refused while a live mind holds the lock, typed confirmation, backup first.
- Web reads go through 8b's egress policy (Wikipedia only, rate limit, size cap). The rate limit applies, so a long stage is paced by it (`ALPHA_LOOKUP_MAX_PER_HOUR`).
- Quiz answers must be verbatim in stored facts, so the cortex cannot grade itself with invented answers.

## 6. Testing

Model-free and network-free (fake cortex, `FixtureSearcher`):
- planner: valid plan; duplicate and already-covered topics dropped; cap; bad output → None.
- quiz: answers not found in facts dropped; grading by recall; caps.
- record: stage lifecycle, history, covered topics, retention sample only from earlier stages.
- growth (fake adapter + fake runner): stages run in order; early stop after 2 failures; no-plan stop; verdict ready / regressed / no_growth from gate rates; progress events; the fork, never live state, is written.
- end to end: `grow` on a fork of a sandboxed mind with a fake cortex and fixture pages, gate off, one stage: facts learned, quiz made and passed, record written, live `state/` untouched.
- console: grow job starts (409 when busy), curriculum listing.

## 7. Out of scope

Auto-promotion, library-file curricula (8a already reads the library), curriculum across both laptops, measuring growth on the cognitive battery (Phase 9a).
