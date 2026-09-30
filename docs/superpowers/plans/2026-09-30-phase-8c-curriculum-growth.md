# Phase 8c Curriculum Growth Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `grow` job that lets Alpha plan its own syllabus on a fork, read it via 8b, quiz itself, and report a promote verdict.

**Architecture:** `Executive_Drive/Curriculum/` (planner, quiz, record) holds the cognition; `ProvingGround/growth.py` drives a fork's Brain through plan → read → quiz → sleep/restart → grade, with a before/after gate on core scenarios. CLI `grow` and a console Grow control.

**Tech Stack:** Python 3.11, SQLite, 8a/8b organs, the Proving Ground runner.

Spec: `docs/superpowers/specs/2026-09-30-phase-8c-curriculum-growth-design.md`

## Global Constraints

- Settings `ALPHA_CURRICULUM_*` via `Core.config.setting`; `python -m Core.config sync` after adding.
- Growth writes only to the fork; tests never touch live `state/` or the network (fixture searcher).
- Fail-soft: a bad plan/quiz ends a stage, never crashes the job.
- Run tests with `.venv/Scripts/python -m pytest -q -p no:cacheprovider <paths>`; never import from the bare `tests` package.

---

### Task 1: Planner, quiz, record (`Executive_Drive/Curriculum/`)

**Files:** Create `Executive_Drive/Curriculum/{__init__,planner,quiz,record}.py`, `Executive_Drive/Curriculum/tests/{__init__,test_curriculum}.py`.

**Interfaces (produced):** `Stage(name, goal, topics)`; `SyllabusPlanner(llm).plan(known: dict, history: list[dict]) -> Stage | None`; `QuizItem(question, answer, fact="")`; `QuizMaker(llm).make(topic, facts) -> list[QuizItem]`; `grade(item, recalled) -> bool`; `CurriculumRecord(path)` with `start_stage(stage) -> int`, `add_quiz(stage_id, items)`, `quiz_items(stage_id)`, `finish_stage(stage_id, facts, quiz_score, retention, status)`, `history() -> list[{"stage","topics","score"}]`, `covered_topics()`, `retention_sample(before_stage_id, n)`, `stages()`, `close()`.

- [ ] **Step 1: Failing tests** (`test_curriculum.py`)

```python
from Executive_Drive.Curriculum import (CurriculumRecord, QuizItem, QuizMaker, Stage,
                                        SyllabusPlanner, grade)


class LLM:
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def json(self, prompt, system=None, **kw):
        self.prompts.append((prompt, system))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_planner_drops_covered_and_duplicate_topics_and_caps():
    from Executive_Drive.Curriculum.planner import TOPICS
    llm = LLM({"stage": "Sky", "goal": "Know the sky.",
               "topics": ["Moon", "moon", "Sun", "Tides"] + [f"T{i}" for i in range(20)]})
    st = SyllabusPlanner(llm).plan({"concepts": 3}, [{"stage": "s1", "topics": ["Tides"], "score": 1.0}])
    assert st.name == "Sky" and st.topics[:2] == ["Moon", "Sun"]
    assert "Tides" not in st.topics and len(st.topics) == TOPICS
    assert "learn next" in llm.prompts[0][1]


def test_planner_bad_output_is_none():
    for reply in ({}, [], {"topics": "Moon"}, {"topics": []}, RuntimeError("down")):
        assert SyllabusPlanner(LLM(reply)).plan({}, []) is None


def test_quiz_keeps_only_answers_found_in_the_facts():
    facts = ["The Moon is tidally locked to Earth.", "Tides come from the Moon's pull."]
    llm = LLM({"items": [{"question": "What is the Moon to Earth?", "answer": "tidally locked"},
                         {"question": "Invented?", "answer": "made of cheese"},
                         {"question": "x", "answer": "a"},
                         "junk"]})
    items = QuizMaker(llm).make("Moon", facts)
    assert items == [QuizItem("What is the Moon to Earth?", "tidally locked", facts[0])]
    assert QuizMaker(llm).make("Moon", []) == []


def test_grade_by_recall():
    item = QuizItem("q", "Tidally Locked")
    assert grade(item, ["(read in Wikipedia: X) The Moon is tidally locked."])
    assert not grade(item, ["nothing"]) and not grade(item, [])


def test_record_lifecycle_history_and_retention(tmp_path):
    r = CurriculumRecord(str(tmp_path / "c.sqlite"))
    s1 = r.start_stage(Stage("One", "g", ["Moon", "Sun"]))
    r.add_quiz(s1, [QuizItem("q1", "a1", "f1"), QuizItem("q2", "a2", "f2")])
    r.finish_stage(s1, facts=4, quiz_score=1.0, retention=None, status="passed")
    s2 = r.start_stage(Stage("Two", "g", ["Tides"]))
    r.add_quiz(s2, [QuizItem("q3", "a3", "f3")])
    assert r.history() == [{"stage": "One", "topics": ["Moon", "Sun"], "score": 1.0}]
    assert r.covered_topics() == ["Moon", "Sun", "Tides"]
    assert {i.question for i in r.retention_sample(s2, 5)} == {"q1", "q2"}
    assert [i.question for i in r.quiz_items(s2)] == ["q3"]
    assert [s["name"] for s in r.stages()] == ["One", "Two"]
    r.close()
```

- [ ] **Step 2: Run → FAIL. Step 3: Implement** — see the code in the committed files (planner prompt frames Alpha as a young synthetic mind choosing what to learn next; `json.dumps` the known/history; topics deduped case-insensitively against history and each other, whitespace-collapsed, ≤80 chars, capped at `ALPHA_CURRICULUM_TOPICS`; quiz answers 2–60 chars and verbatim in a fact, ≤ `ALPHA_CURRICULUM_QUIZ_PER_TOPIC`; record tables `stages`, `quiz` with `topics_json`; `retention_sample` = `ORDER BY RANDOM() LIMIT n` over earlier stages).
- [ ] **Step 4: Run → PASS. Commit** `feat(curriculum): syllabus planner, self-quizzes and a growth record`

### Task 2: Inquiry hooks for curriculum

**Files:** Modify `Executive_Drive/Inquiry/inquirer.py`, `Core/Alpha.py`; Test `Executive_Drive/Inquiry/tests/test_curriculum_origin.py`.

**Interfaces:** `CURRICULUM_DEPTH` (`ALPHA_CURRICULUM_FOLLOW_DEPTH`, 1) in `inquirer.py`; curriculum follow-ups keep origin `curriculum` and stop at that depth; `Brain._inquire` results carry `subject` and `origin`.

- [ ] Tests: a `curriculum` inquiry at depth 0 queues follow-ups as `curriculum` at depth 1; one at depth 1 queues none; `Brain._inquire` result has `subject`/`origin` (fake queue/inquirer as in `tests/test_lookup_wiring.py`).
- [ ] Implement: in `resolve`, `cap = CURRICULUM_DEPTH if inq.origin == "curriculum" else MAX_DEPTH`; in `_follow_ups`, `origin = "curriculum" if inq.origin == "curriculum" else "follow_up"`; in `Brain._inquire` after resolving: `r = dict(r, subject=inq.subject, origin=inq.origin)`.
- [ ] Commit `feat(curriculum): curriculum lookups keep their origin and depth cap`

### Task 3: `ProvingGround/growth.py` + CLI

**Files:** Create `ProvingGround/growth.py`; Modify `ProvingGround/__main__.py`; Test `ProvingGround/tests/test_growth.py`.

**Interfaces:** `grow(fork_name, stages=1, *, gate=True, adapter_factory=make_adapter, runner=run, store=None, progress=None, forks_dir=FORKS_DIR, planner=None, quizmaker=None) -> dict` (`fork`, `stages`, `gate`, `verdict` in `ready|regressed|no_growth`, optional `stopped` in `no_plan|failing`); helpers `_read(brain, topics) -> dict[str, list[str]]` (lower-cased subject → facts), `_ask(adapter, items) -> float`, `_fell(before_rates, after_rates) -> list[str]`.

- [ ] Tests with a fake adapter (brain with `inquiry_queue.add`, `idle_once` returning lookups with subject/facts), fake planner/quizmaker, fake runner + store: stages in order and recorded in the fork; early stop after `ALPHA_CURRICULUM_MAX_FAILED` failures; `no_plan` stop; verdicts ready / regressed (fell listed) / no_growth; `ALPHA_STATE_DIR` restored; unknown fork → `ForkError`.
- [ ] Implement per spec §3.4 (break the read loop on `rate_limited`; quiz status `passed` only when items exist and score ≥ `ALPHA_CURRICULUM_PASS`); CLI `grow <fork> [--stages N] [--no-gate]` printing stage rows and the verdict.
- [ ] Commit `feat(curriculum): grow a fork: plan, read, quiz, gate`

### Task 4: Console

**Files:** Modify `Interface/WebUI/console.py`, `templates/console.html`, `static/console.js`; Test `Interface/WebUI/tests/test_growth_routes.py`.

- [ ] `POST /api/console/forks/<name>/grow` `{"stages": 1-20, "gate": bool}` → `_start_job("grow", ...)` (404 unknown fork, 400 bad stages); `GET /api/console/forks/<name>/curriculum` → `{"stages": [...]}` from the fork's `curriculum.sqlite` (empty list when none).
- [ ] Training tab: per-fork `stages` number input + Grow button; a "Growth" card listing a fork's stages (stage, topics, facts, quiz, retention, status) via a Stages button.
- [ ] Commit `feat(curriculum): grow forks from the Mind Console`

### Task 5: End to end, full suite, docs, merge

- [ ] `ProvingGround/tests/test_growth_end_to_end.py`: fork a fresh sandboxed mind (`forks.fork(name, source=<tmp state>, forks_dir=<tmp>)`), fake cortex (plans `["Tidal locking"]`, grounds passage sentences, quizzes "tidally locked"), fixture page, `grow(name, 1, gate=False)` → one passed stage with facts, record written in the fork, live `state/` untouched.
- [ ] `Core.config sync`; full suite (only the two pre-existing failures); README 8c row; merge `--no-ff` into `main`; push.
