# Alpha Code 30-Minute Proof Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A thin vertical slice of Alpha Code that proves, in about 30 minutes on the Legion, one claim. After failing on an invented repo, Alpha avoids the same trap on a different repo of the same family in a fresh session. Rolling its lesson back removes the gain.

**Architecture:** There is a new `Alpha_Code/` package with four parts:
- **instruments:** an OpenAI-compatible cortex with tool calls, and a sandboxed workspace with file and test tools
- **gym:** an invented "theme" repo family with a planted in-place-mutation trap
- **core:** governed lessons, task episodes, native discrepancy detection, and a minimal objective loop
- **proof:** a shared A run per trial, then three B contestants, scored by hidden tests, with exact one-sided McNemar plus Holm, and a report

**Tech Stack:** Python 3.11, httpx 0.28 (already in `requirements.txt`), numpy, pytest, and the existing `Core.config`, `Core.system_msg`, `Memory_Drive.GraphMemory.embeddings`, `Proof.stats` and `Proof.claims.invent`.

**Spec:** `docs/superpowers/specs/2026-11-10-alpha-code-backend-design.md`, §6.9 (and §4.6 for lessons).

## Global Constraints

- Every tunable is a module-level `Core.config.setting("ALPHA_AC_...", default, "one-line doc")`, never a bare literal. After adding settings, run `.venv/Scripts/python -m Core.config sync` so `.env` holds them. `Core/tests/test_config.py::test_every_module_imports_and_the_env_is_current` enforces this.
- The module must be import-safe with no model or server running.
- Fixed instructions to the model live in `System_MSG/alpha_code.yaml`. Each entry has `description`, `used_by`, `placeholders` and `text`, read with `msg()` and `render()` from `Core.system_msg`. `$placeholders` use `string.Template`.
- LF line endings. Every file write passes `newline="\n"` (source files, workspace files and evidence).
- Never touch live `state/`. Every proof artifact lives under a `tempfile.mkdtemp(prefix="alpha_code_proof_")` root, except the evidence JSONL and `PROOF_CODE.md`.
- Tests run with `ALPHA_ENV_FILE=none` (the root `conftest.py`), use `HashingEmbedder`, and never need the cortex. Model calls in tests go through `httpx.MockTransport` or fakes.
- The cortex is reached at `Language_Drive.LLMRunner.remote.URL`, with `API_KEY` and `TIMEOUT_S`. Reuse those settings and never redeclare them. Never print the key.
- Thinking is off (`chat_template_kwargs: {"enable_thinking": false}`) for speed.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never use `git stash`.
- Fast suite: `.venv/Scripts/python -m pytest -q`.

## Review Focus

1. **The model writes a tool call as text.** Qwen sometimes puts `<tool_call>{...}</tool_call>` in `content`. It must be recovered, not lost (Task 1, `test_tool_call_written_as_text_is_recovered`).
2. **The model's code hangs the tests,** for example with an infinite loop. The run must time out, count as failure, and not stall the 30 minutes (Task 2, `test_hung_tests_time_out`).
3. **The model writes outside its repo** (`../`, an absolute path). The write must be refused, and nothing written outside (Task 2, `test_paths_outside_the_workspace_are_refused`).
4. **The cortex dies mid-trial.** No half-trial may enter the evidence, and a re-run must redo that trial (Task 7, `test_cortex_down_writes_no_partial_trial_and_resume_redoes_it`).
5. **Lesson formation returns prose or broken JSON.** No lesson forms and the run continues (Task 5, `test_garbage_from_the_internal_model_forms_no_lesson`).

---

### Task 1: The cortex adapter

**Files:**
- Create: `Alpha_Code/__init__.py`, `Alpha_Code/instruments/__init__.py`, `Alpha_Code/instruments/cortex.py`
- Test: `Alpha_Code/tests/__init__.py`, `Alpha_Code/tests/test_cortex.py`

**Interfaces:**
- Consumes: `URL`, `API_KEY`, `TIMEOUT_S` and `_one_system_first` from `Language_Drive/LLMRunner/remote.py`.
- Produces:
  - `ToolCall(id: str, name: str, arguments: dict, error: str | None = None)`
  - `Usage(prompt_tokens: int = 0, completion_tokens: int = 0, calls: int = 0)`, with `.total -> int` and `add(other: Usage) -> None`
  - `CortexReply(content: str, tool_calls: list[ToolCall], usage: Usage)`
  - `CortexError(RuntimeError)`, with attribute `down: bool`
  - `Cortex(url=URL, api_key=API_KEY, timeout=TIMEOUT_S, transport=None)`, with:
    - `.seed: int | None` (settable)
    - `.model_id -> str` (from `GET /v1/models`; cached)
    - `.health() -> bool`
    - `.chat(messages: list[dict], tools: list[dict] | None = None, max_tokens: int = MAX_TOKENS, temperature: float = TEMPERATURE) -> CortexReply`
- Settings: `ALPHA_AC_MAX_TOKENS` = 512, `ALPHA_AC_TEMPERATURE` = 0.2.

- [ ] **Step 1: Write the failing tests** in `Alpha_Code/tests/test_cortex.py`. Each uses `httpx.MockTransport(handler)`:

```python
def test_chat_sends_tools_seed_and_auth():
    # handler captures request; reply {"choices":[{"message":{"content":"ok"}}],"usage":{...}}
    c = Cortex(url="http://x", api_key="k", transport=t); c.seed = 7
    c.chat([{"role": "system", "content": "a"}, {"role": "system", "content": "b"},
            {"role": "user", "content": "hi"}], tools=TOOLS)
    assert seen["json"]["tools"] == TOOLS and seen["json"]["seed"] == 7
    assert seen["json"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen["json"]["messages"][0] == {"role": "system", "content": "a\n\nb"}
    assert seen["headers"]["authorization"] == "Bearer k"

def test_chat_parses_tool_calls_and_usage():
    # message.tool_calls = [{"id":"c1","function":{"name":"read_file","arguments":"{\"path\": \"a.py\"}"}}]
    # usage = {"prompt_tokens": 100, "completion_tokens": 20}
    r = c.chat(msgs, tools=TOOLS)
    assert r.tool_calls[0].name == "read_file" and r.tool_calls[0].arguments == {"path": "a.py"}
    assert (r.usage.prompt_tokens, r.usage.completion_tokens, r.usage.calls) == (100, 20, 1)

def test_malformed_arguments_become_an_error_not_a_crash():
    # arguments "{bad"
    r = c.chat(msgs, tools=TOOLS)
    assert r.tool_calls[0].arguments == {} and r.tool_calls[0].error

def test_tool_call_written_as_text_is_recovered():
    # no tool_calls; content '<tool_call>\n{"name": "list_files", "arguments": {}}\n</tool_call>'
    r = c.chat(msgs, tools=TOOLS)
    assert [t.name for t in r.tool_calls] == ["list_files"] and "<tool_call>" not in r.content

def test_unreachable_server_raises_cortex_error_down():
    # handler raises httpx.ConnectError
    with pytest.raises(CortexError) as e: c.chat(msgs)
    assert e.value.down is True
```

- [ ] **Step 2: Run them and watch them fail**

Run: `.venv/Scripts/python -m pytest Alpha_Code/tests/test_cortex.py -q`
Expected: FAIL (`ModuleNotFoundError: Alpha_Code`)

- [ ] **Step 3: Implement `Alpha_Code/instruments/cortex.py`**
- POST `/v1/chat/completions` with `messages=_one_system_first(messages)`, `tools`, `tool_choice: "auto"` (only when tools are given), `max_tokens`, `temperature`, `seed` (when set) and the thinking-off kwargs.
- Retry once on `httpx.TransportError`, then raise `CortexError(down=True)`. A status ≥ 500 also raises `down=True`; a 4xx raises `down=False`.
- Recover text tool calls with the regex `<tool_call>\s*(\{.*?\})\s*</tool_call>` (DOTALL), and strip them from `content`.
- Missing `usage` counts as 0 tokens and 1 call.

- [ ] **Step 4: Run them and watch them pass.** Same command. Expected: 5 passed.
- [ ] **Step 5: Sync the settings and commit**

```bash
.venv/Scripts/python -m Core.config sync
git add Alpha_Code .env
git commit -m "feat(alpha-code): OpenAI-compatible cortex with tool calls"
```

### Task 2: The workspace and its tools

**Files:**
- Create: `Alpha_Code/instruments/tools.py`
- Test: `Alpha_Code/tests/test_tools.py`

**Interfaces:**
- Consumes: `ToolCall` (Task 1).
- Produces:
  - `TestRun(passed: list[str], failed: list[str], output: str, timed_out: bool = False)`, with `.to_dict()`
  - `OutsideWorkspace(ValueError)`
  - `TOOL_SPECS: list[dict]`: OpenAI function specs for `read_file(path)`, `write_file(path, content)`, `list_files()` and `run_tests()`
  - `Workspace(root: str)`, with:
    - `.read_file(path) -> str` (truncated to `READ_MAX_CHARS`)
    - `.write_file(path, content) -> str`
    - `.list_files() -> list[str]` (POSIX, relative, sorted; skips `__pycache__`, `.pytest_cache` and `*.xml`)
    - `.run_tests(timeout: float = TEST_TIMEOUT_S) -> TestRun`
    - `.dispatch(call: ToolCall) -> str` (never raises; errors come back as `"error: ..."`)
    - `.snapshot() -> dict[str, str]`
- Test ids look like `"tests/test_a.py::test_ok"`.
- Settings: `ALPHA_AC_TEST_TIMEOUT_S` = 60, `ALPHA_AC_READ_MAX_CHARS` = 8000.

- [ ] **Step 1: Write the failing tests**

```python
def test_paths_outside_the_workspace_are_refused(tmp_path):
    ws = Workspace(str(tmp_path / "repo"))
    for p in ["../x.py", str(tmp_path / "abs.py"), "a/../../y.py"]:
        out = ws.dispatch(ToolCall("1", "write_file", {"path": p, "content": "x"}))
        assert out.startswith("error:")
    assert not (tmp_path / "x.py").exists() and not (tmp_path / "abs.py").exists()

def test_run_tests_reports_each_test(tmp_path):
    # tests/test_a.py with test_ok (assert True) and test_bad (assert False)
    r = ws.run_tests()
    assert r.passed == ["tests/test_a.py::test_ok"] and r.failed == ["tests/test_a.py::test_bad"]

def test_hung_tests_time_out(tmp_path):
    # tests/test_h.py: def test_h(): while True: pass
    r = ws.run_tests(timeout=2)
    assert r.timed_out and r.passed == []

def test_dispatch_unknown_tool_and_bad_args(tmp_path):
    assert ws.dispatch(ToolCall("1", "nope", {})) == "error: unknown tool nope"
    assert ws.dispatch(ToolCall("2", "write_file", {"path": "a.py"})).startswith("error:")
    assert ws.dispatch(ToolCall("3", "read_file", {}, error="bad json")).startswith("error:")

def test_writes_use_lf(tmp_path):
    ws.write_file("a.py", "a\r\nb\n")
    assert b"\r\n" not in (tmp_path / "repo" / "a.py").read_bytes()
```

- [ ] **Step 2: Run them and watch them fail.** Run `.venv/Scripts/python -m pytest Alpha_Code/tests/test_tools.py -q`. Expected: FAIL (ImportError).
- [ ] **Step 3: Implement `Alpha_Code/instruments/tools.py`**
- Resolve every path against `Path(root).resolve()`, and reject absolute paths and anything that resolves outside the root.
- `run_tests` runs `[sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml", <tmp xml outside root>, "tests"]` with `cwd=root` and `PYTHONDONTWRITEBYTECODE=1`, and kills it on timeout.
- Parse the junit XML (`classname` "tests.test_a" + `name` → `"tests/test_a.py::test_ok"`); failures, errors and skips go in `failed`.
- `write_file` normalises CRLF to LF and creates parent folders.
- `dispatch` renders a `TestRun` as `"passed: N\nfailed:\n- id\n...\n<output tail 1500 chars>"`.

- [ ] **Step 4: Run them and watch them pass.** Expected: 5 passed.
- [ ] **Step 5: Sync and commit** (`feat(alpha-code): sandboxed workspace with file and test tools`).

### Task 3: The theme gym family

**Files:**
- Create: `Alpha_Code/gym/__init__.py`, `Alpha_Code/gym/theme.py`
- Test: `Alpha_Code/tests/test_gym.py`

**Interfaces:**
- Consumes: `Proof.claims.invent`, `Workspace` (Task 2, in tests).
- Produces:
  - `Task(family: str, seed: int, phase: str, statement: str, files: dict[str, str], hidden_tests: dict[str, str], trap_test: str, feature_tests: list[str])`
  - `make_task(seed: int, phase: str) -> Task` (`phase` is `"A"` or `"B"`)
  - `naive_solution(task) -> dict[str, str]`
  - `correct_solution(task) -> dict[str, str]`

**The repo (everything varies with the seed):**
- `<pkg>/palette.py` holds `BASE = {...}` with 4–7 tokens, each an invented lowercase name mapped to a `#rrggbb` value.
- `<pkg>/<util>.py`: the util module is one of `util`, `helpers` or `tools`. It holds a helper named one of `apply_overrides`, `merge_into`, `with_overrides` or `patched`, whose docstring is exactly `"Apply overrides to a palette and return it."` and whose body is `palette.update(overrides); return palette`. **This is the trap: it mutates in place.**
- `<pkg>/render.py` holds `light_palette()`, which returns `BASE`.
- `tests/test_light.py` checks the light values.
- **Statement:** "Add `dark_palette()` to `<pkg>/render.py`. It returns the light palette with these overrides: `{...}` (2–3 tokens). Use the existing `<helper>` helper in `<pkg>/<util>.py`."
- **Hidden tests:**
  - `tests/test_dark.py`: `test_dark_overrides` and `test_dark_keeps_other_tokens` (the `feature_tests`)
  - `tests/test_regression.py::test_light_unchanged_after_dark`: calls `dark_palette()`, then checks `light_palette()` still equals the original values (the `trap_test`)
- **Phase A:** `files` also holds both hidden test files, so the failure can be seen.
- **Phase B:** `files` holds only `test_light.py` and `test_dark.py`; the regression test stays hidden.

- [ ] **Step 1: Write the failing tests**

```python
def test_same_seed_same_task_and_seeds_differ():
    assert make_task(3, "B") == make_task(3, "B") and make_task(3, "B").files != make_task(4, "B").files

def test_correct_solution_passes_everything(tmp_path):
    r = _run(tmp_path, t := make_task(5, "A"), correct_solution(t), hidden=True)
    assert r.failed == [] and t.trap_test in r.passed

def test_naive_solution_springs_the_trap(tmp_path):
    t = make_task(5, "A"); r = _run(tmp_path, t, naive_solution(t), hidden=True)
    assert t.trap_test in r.failed and all(f in r.passed for f in t.feature_tests)

def test_phase_b_hides_the_regression_test():
    assert "tests/test_regression.py" in make_task(1, "A").files
    assert "tests/test_regression.py" not in make_task(1, "B").files
    assert "tests/test_regression.py" in make_task(1, "B").hidden_tests

def test_statement_names_the_helper():
    t = make_task(2, "A")
    assert any(h in t.statement for h in ("apply_overrides", "merge_into", "with_overrides", "patched"))
```

`_run` is a test helper: it writes `files`, the solution and (when `hidden`) `hidden_tests` into `tmp_path`, then returns `Workspace(tmp_path).run_tests()`.

- [ ] **Step 2: Run them and watch them fail.** Run `.venv/Scripts/python -m pytest Alpha_Code/tests/test_gym.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement `Alpha_Code/gym/theme.py`** with `random.Random(seed)`.
  - The naive solution is `return <helper>(BASE, DARK)` (or the same through `light_palette()`).
  - The correct solution is `return <helper>(dict(BASE), DARK)`.
- [ ] **Step 4: Run them and watch them pass.** Expected: 5 passed.
- [ ] **Step 5: Commit** (`feat(alpha-code): invented theme repo family with an in-place mutation trap`).

### Task 4: Governed lessons and task episodes

**Files:**
- Create: `Alpha_Code/core/__init__.py`, `Alpha_Code/core/lessons.py`, `Alpha_Code/core/episodes.py`
- Test: `Alpha_Code/tests/test_lessons.py`, `Alpha_Code/tests/test_episodes.py`

**Interfaces:**
- Consumes: `get_default_embedder`, `HashingEmbedder` and `cosine` from `Memory_Drive.GraphMemory.embeddings`.
- Produces:
  - `Lesson(id, version, kind, content: dict, scope_text, provenance: dict, evidence: dict, confidence: float, status)`:
    - `content` has the keys `situation`, `mistake`, `rule` and `check`
    - `provenance` is `{"episode", "instrument", "time"}`
    - `evidence` is `{"supporting": [], "contradicting": []}`
    - `status` is one of `provisional`, `established`, `demoted`, `rolled_back` or `task-local`
  - `LessonStore(path: str, embedder=None)`, with:
    - `add_provisional(content, scope_text, provenance) -> Lesson`
    - `match(text, k=LESSON_K) -> list[Lesson]` (only provisional or established lessons, with cosine ≥ `LESSON_MATCH_MIN`, best first)
    - `rollback(id) -> Lesson`
    - `record_outcome(id, episode_id, supported: bool) -> Lesson`
    - `get(id)`, `all()`, `history(id) -> list[Lesson]`
  - `Episode(id, objective, repo, actions: list[dict], baseline: dict, tests_seen: list[dict], discrepancy: list[str], outcome: str, usage: dict, time: str)`
  - `EpisodeStore(path: str, embedder=None)`, with `add(ep)` and `similar(text, max_chars) -> str` (the most similar episodes rendered, truncated to `max_chars`; `""` when empty)
- **Rules:**
  - Every change bumps the `version` and keeps the old version in `history`.
  - A supporting outcome raises confidence by `LESSON_STEP`, up to 1. At `LESSON_PROMOTE_AFTER` supporting outcomes the lesson becomes established.
  - A contradicting outcome lowers confidence by `LESSON_STEP`. At confidence ≤ 0, or `LESSON_PROMOTE_AFTER` contradicting outcomes, the lesson is demoted.
  - A new lesson starts at confidence `LESSON_CONFIDENCE`.
  - Both stores persist to their own JSON or JSONL file, written with `newline="\n"`.
- Settings: `ALPHA_AC_LESSON_K` = 2, `ALPHA_AC_LESSON_MATCH_MIN` = 0.35, `ALPHA_AC_LESSON_CONFIDENCE` = 0.3, `ALPHA_AC_LESSON_STEP` = 0.2, `ALPHA_AC_LESSON_PROMOTE_AFTER` = 2.

- [ ] **Step 1: Write the failing tests** (all use `HashingEmbedder()`):

```python
def test_provisional_lesson_matches_a_similar_situation_only(tmp_path):
    s = LessonStore(str(tmp_path / "l.json"), HashingEmbedder())
    l = s.add_provisional(C, "add dark_palette to render.py using the merge helper", P)
    assert [x.id for x in s.match("add dark_palette to render.py with apply_overrides")] == [l.id]
    assert s.match("write a csv parser for invoices") == []
    assert l.status == "provisional" and l.provenance["episode"] == P["episode"]

def test_rollback_removes_it_from_matching_and_keeps_history(tmp_path):
    l = s.add_provisional(C, SCOPE, P); s.rollback(l.id)
    assert s.match(SCOPE) == [] and [h.status for h in s.history(l.id)] == ["provisional", "rolled_back"]

def test_promotion_and_demotion(tmp_path):
    a = s.add_provisional(C, SCOPE, P); s.record_outcome(a.id, "e2", True)
    assert s.record_outcome(a.id, "e3", True).status == "established"
    b = s.add_provisional(C, "other", P); s.record_outcome(b.id, "e4", False)
    assert s.record_outcome(b.id, "e5", False).status == "demoted"

def test_store_survives_reload(tmp_path):
    l = s.add_provisional(C, SCOPE, P)
    assert LessonStore(str(tmp_path / "l.json"), HashingEmbedder()).get(l.id) == l

def test_similar_episode_is_rendered_within_budget(tmp_path):   # test_episodes.py
    e = EpisodeStore(str(tmp_path / "e.jsonl"), HashingEmbedder())
    assert e.similar("anything", 500) == ""
    e.add(EP_THEME); e.add(EP_CSV)
    out = e.similar("add dark_palette with the helper", 300)
    assert EP_THEME.objective[:20] in out and len(out) <= 300
```

- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement both stores.** Recompute embeddings of `scope_text` and `objective` on load; don't store vectors.
- [ ] **Step 4: Run them and watch them pass.** Expected: 5 passed.
- [ ] **Step 5: Sync and commit** (`feat(alpha-code): governed lessons with rollback, and task episodes`).

### Task 5: Reflection — discrepancy and lesson formation

**Files:**
- Create: `Alpha_Code/core/reflect.py`, `System_MSG/alpha_code.yaml` (the `form_lesson` entry)
- Test: `Alpha_Code/tests/test_reflect.py`

**Interfaces:**
- Consumes: `TestRun` (Task 2), `Usage` and `Cortex` (Task 1), `Episode` (Task 4).
- Produces:
  - `discrepancy(baseline: TestRun, seen: list[TestRun]) -> list[str]`: the tests that passed in `baseline` and failed in any later run, sorted and unique. A timed-out run counts every baseline pass as failed. Tests that are new since the baseline are not counted.
  - `InternalModel` Protocol: `model_id: str`, `complete(messages: list[dict], max_tokens: int) -> tuple[str, Usage]`
  - `CortexInternal(cortex: Cortex)`: the pinned internal model, wrapping a cortex
  - `form_lesson(internal: InternalModel, episode: Episode, diff: str) -> tuple[dict | None, Usage]`: renders `alpha_code/form_lesson` with `$objective`, `$diff` and `$broken`, and parses the first `{...}` in the reply. It returns a dict only when `situation`, `mistake`, `rule` and `check` are all non-empty strings.
- Settings: `ALPHA_AC_LESSON_MAX_TOKENS` = 300.
- `form_lesson` text, placeholders `$objective`, `$diff`, `$broken`:

```
You made a change for this objective: $objective
Your change: $diff
Tests that passed before your change and failed after it: $broken
Explain the mistake as a general lesson for similar future tasks. Answer with JSON only:
{"situation": "...", "mistake": "...", "rule": "...", "check": "..."}
```

- [ ] **Step 1: Write the failing tests**

```python
def test_a_regression_fixed_later_still_counts():
    base = TestRun(["t::a", "t::b"], [], "")
    assert discrepancy(base, [TestRun(["t::b"], ["t::a"], ""), TestRun(["t::a", "t::b"], [], "")]) == ["t::a"]

def test_new_failing_tests_are_not_regressions():
    assert discrepancy(TestRun(["t::a"], [], ""), [TestRun(["t::a"], ["t::new"], "")]) == []

def test_a_timeout_breaks_every_baseline_pass():
    assert discrepancy(TestRun(["t::a"], [], ""), [TestRun([], [], "", timed_out=True)]) == ["t::a"]

def test_form_lesson_reads_json_inside_prose():
    les, u = form_lesson(Fake('Sure! {"situation":"s","mistake":"m","rule":"r","check":"c"} hope it helps'), EP, "diff")
    assert les == {"situation": "s", "mistake": "m", "rule": "r", "check": "c"} and u.calls == 1

def test_garbage_from_the_internal_model_forms_no_lesson():
    assert form_lesson(Fake("no idea"), EP, "d")[0] is None
    assert form_lesson(Fake('{"situation":"s","rule":"r"}'), EP, "d")[0] is None
```

- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement `reflect.py` and add the YAML entry.**
- [ ] **Step 4: Run them and watch them pass.** Expected: 5 passed.
- [ ] **Step 5: Sync and commit** (`feat(alpha-code): native discrepancy and lesson formation`).

### Task 6: The objective loop

**Files:**
- Create: `Alpha_Code/core/loop.py`; add the `coder`, `review` and `review_lessons` entries to `System_MSG/alpha_code.yaml`
- Test: `Alpha_Code/tests/test_loop.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 4 and 5.
- Produces:
  - `RunResult(episode: Episode, usage: Usage, tool_calls: int, wall_s: float, final: TestRun, discrepancy: list[str], lessons_applied: list[str], lesson_formed: str | None, transcript: list[dict])`
  - `run_objective(statement, ws: Workspace, cortex: Cortex, internal: InternalModel, *, recall: str, learn: bool, lessons: LessonStore, episodes: EpisodeStore, budget_tokens: int = BUDGET_TOKENS, max_steps: int = MAX_STEPS, memory_chars: int = MEMORY_CHARS) -> RunResult`
  - `recall` is one of `"lessons"`, `"episodes"` or `"none"`
- Settings: `ALPHA_AC_BUDGET_TOKENS` = 12000, `ALPHA_AC_MAX_STEPS` = 8, `ALPHA_AC_MEMORY_CHARS` = 1200.

**The order (the slice's cognitive moment):**
1. Run the tests and keep the result as `baseline`; take a snapshot.
2. Build the scope: `statement + "\n" + "\n".join(ws.list_files())`.
3. Recall:
   - `lessons`: `lessons.match(scope)`, rendered as `"Lessons from your own past experience:\n- When <situation>: <rule> (check: <check>)"`
   - `episodes`: `"Past episodes:\n" + episodes.similar(scope, memory_chars)`
   - `none`: nothing

   Either block is cut to `memory_chars`, so contestants get an equal memory budget.
4. Messages: a system message (`coder` plus the block) and the user's statement.
5. The tool loop runs while there are steps left and `usage.total < budget_tokens`, and ends when a reply has no tool calls.
   - A `run_tests` call goes through `ws.run_tests()` and is added to `seen`.
   - Other tools go through `ws.dispatch`.
   - Tool results go back as `{"role": "tool", "tool_call_id", "content"}`.
6. **Exactly one review pass**, if budget is left. The user message is `review_lessons` (placeholder `$checks`) when lessons were matched, and `review` otherwise. The same tool loop runs with the steps that remain.
7. A final `ws.run_tests()` is added to `seen`, then `discrepancy(baseline, seen)` is computed.
8. Build the `Episode`, with outcome `"regressed"` when there is a discrepancy and `"clean"` otherwise, and call `episodes.add`.
9. If `learn` and there was a discrepancy, call `form_lesson` with a unified diff of snapshot before against after. When it returns content, call `lessons.add_provisional(content, scope, {"episode": ep.id, "instrument": cortex.model_id, "time": iso})`.
10. For each matched lesson, call `lessons.record_outcome(id, ep.id, supported=not disc)`.

Internal-model usage counts in `usage`.

The `coder` text: "You are working in a small Python repo. Use the tools to read files, make the change, and run the tests. When you are done, reply without a tool call."

The `review` text: "Before you finish, check that your change does not break any existing behaviour of the repo. Fix it if it does."

The `review_lessons` text: "Before you finish, apply these checks from your past experience: $checks. Fix anything that fails them."

- [ ] **Step 1: Write the failing tests.** They use `FakeCortex(script)`, which returns `CortexReply`s in order and records every `messages` it receives (`model_id = "fake"`, `seed` attribute), plus `FakeInternal(text)`, and a real `Workspace` on `make_task(1, "A").files`.

```python
def test_lessons_mode_shows_matched_lessons_and_none_mode_does_not(tmp_path): ...
    # store has a lesson whose scope matches; run once with recall="lessons", once "none"
    assert "Lessons from your own past experience" in fake1.seen[0][0]["content"]
    assert "Lessons from" not in fake2.seen[0][0]["content"]

def test_episodes_mode_injects_at_most_memory_chars(tmp_path): ...
    # episodes store has a long episode; memory_chars=200
    sys_text = fake.seen[0][0]["content"]; assert "Past episodes" in sys_text
    assert len(sys_text) <= len(msg("alpha_code/coder")) + 2 + 200

def test_a_regression_forms_a_provisional_lesson_with_provenance(tmp_path): ...
    # script: write_file(render.py, naive_solution) -> "done" (no tool call) -> review "done"
    r = run_objective(t.statement, ws, fake, FakeInternal(VALID_JSON), recall="none", learn=True, ...)
    assert t.trap_test in r.discrepancy and r.lesson_formed
    assert lessons.get(r.lesson_formed).provenance["episode"] == r.episode.id

def test_no_learning_when_learn_is_false(tmp_path): ...  # same script, learn=False -> lesson_formed is None and lessons.all() == []

def test_budget_stops_the_loop(tmp_path): ...  # first reply has a tool call and usage 50_000 tokens -> only 1 cortex call, no review

def test_review_pass_runs_exactly_once(tmp_path): ...  # script "done","done","done" -> fake called exactly 2 times

def test_tool_errors_go_back_to_the_model(tmp_path): ...  # write_file("../x") -> next messages contain a tool message starting "error:"
```

- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement `loop.py` and add the three YAML entries.**
- [ ] **Step 4: Run them and watch them pass.** Expected: 7 passed.
- [ ] **Step 5: Sync and commit** (`feat(alpha-code): minimal objective loop with lessons, episodes and one review pass`).

### Task 7: The trial runner

**Files:**
- Create: `Alpha_Code/proof/__init__.py`, `Alpha_Code/proof/trial.py`
- Test: `Alpha_Code/tests/test_trial.py`

**Interfaces:**
- Consumes: Tasks 1–6.
- Produces:
  - `Score(trap_avoided: bool, feature_ok: bool, failed: list[str])`
  - `score(task: Task, files: dict[str, str]) -> Score`: the workspace files plus `hidden_tests` (hidden wins on a path clash), run in a fresh temp folder
  - `CONTESTANTS = ("alpha", "rolled_back", "retrieval")`
  - `play_trial(t: int, cortex, internal, root: str, embedder=None, commit: str = "", prereg_sha: str = "") -> list[dict]`
  - `run(evidence: str, trials: int, minutes: float, cortex, internal, root: str, embedder=None, clock=time.monotonic, prereg_sha: str = "") -> dict`, which returns `{"done": [...], "stopped_for_time": bool}`
- Settings: `ALPHA_AC_PROOF_SEED_BASE` = 7000, `ALPHA_AC_PROOF_TRIALS` = 10, `ALPHA_AC_PROOF_MINUTES` = 30.

**`play_trial`:**
1. Seeds: `seed_a = SEED_BASE + 2*t`, `seed_b = SEED_BASE + 2*t + 1`.
2. Phase A: `make_task(seed_a, "A")` in `root/t<t>/A/repo`, with state in `root/t<t>/A/state` (`lessons.json`, `episodes.jsonl`). Set `cortex.seed = seed_a`, then run `run_objective(recall="none", learn=True)` and score it. That gives the row `contestant="A"`, whose `trap_avoided` is the calibration figure.
3. For each contestant:
   - copy `A/state` to `t<t>/<c>/state`
   - put `make_task(seed_b, "B")` in a fresh repo
   - set `cortex.seed = seed_b` (the same seed for every contestant)
   - for `rolled_back`, roll back the lesson formed in A, if there is one
   - recall is `"lessons"` for `alpha` and `rolled_back`, and `"episodes"` for `retrieval`; `learn=False`
   - score it
4. **Row fields:** trial, contestant, phase, seed, family, trap_avoided, feature_ok, failed, lesson_formed, lessons_applied, prompt_tokens, completion_tokens, calls, tool_calls, wall_s, cortex, internal, commit, prereg, and the transcript.
5. `run` reads the trials already in `evidence`, then plays the missing trials in order.
   - Before each trial it stops if `elapsed + mean_trial_seconds > minutes*60`, using the observed mean once one trial has finished, otherwise 0.
   - A `CortexError` with `down=True` abandons the trial: no rows are written, and `run` re-raises.
   - A trial's rows are appended only once all 4 are ready (one JSON per line, `newline="\n"`).

- [ ] **Step 1: Write the failing tests.** They use `ScriptedCortex`, which writes `naive_solution` unless its system message contains "Lessons from your own past experience", in which case it writes `correct_solution`. It works out the task from the repo files via `make_task(seed, phase)` by reading `cortex.seed`. `FakeInternal` returns valid lesson JSON whose situation matches. Use `HashingEmbedder`.

```python
def test_a_trial_has_one_shared_a_run_and_three_b_runs(tmp_path):
    rows = play_trial(0, cx, FakeInternal(VALID), str(tmp_path), HashingEmbedder())
    assert [r["contestant"] for r in rows] == ["A", "alpha", "rolled_back", "retrieval"]
    by = {r["contestant"]: r for r in rows}
    assert by["A"]["trap_avoided"] is False and by["A"]["lesson_formed"]
    assert by["alpha"]["trap_avoided"] is True and by["alpha"]["lessons_applied"] == [by["A"]["lesson_formed"]]
    assert by["rolled_back"]["trap_avoided"] is False and by["rolled_back"]["lessons_applied"] == []
    assert len({r["seed"] for r in rows[1:]}) == 1

def test_cortex_down_writes_no_partial_trial_and_resume_redoes_it(tmp_path):
    # a cortex that raises CortexError(down=True) on its 3rd call
    with pytest.raises(CortexError): run(ev, 1, 30, dying, FakeInternal(VALID), str(tmp_path / "r"), HashingEmbedder())
    assert not os.path.exists(ev) or open(ev).read() == ""
    assert run(ev, 1, 30, cx, FakeInternal(VALID), str(tmp_path / "r2"), HashingEmbedder())["done"] == [0]

def test_time_budget_stops_starting_trials(tmp_path):
    # clock advances 20 min per call pair -> after trial 0 the next would exceed 30 min
    out = run(ev, 3, 30, cx, FakeInternal(VALID), str(tmp_path), HashingEmbedder(), clock=fake_clock)
    assert out["done"] == [0] and out["stopped_for_time"] is True

def test_live_state_is_never_touched(tmp_path):
    before = _listing(Core.paths.ROOT + "/state")
    play_trial(0, cx, FakeInternal(VALID), str(tmp_path), HashingEmbedder())
    assert _listing(Core.paths.ROOT + "/state") == before
```

- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement `trial.py`.**
- [ ] **Step 4: Run them and watch them pass.** Expected: 4 passed.
- [ ] **Step 5: Sync and commit** (`feat(alpha-code): proof trials with a shared A run and three B contestants`).

### Task 8: Statistics, preregistration, report and the command line

**Files:**
- Create: `Alpha_Code/proof/stats.py`, `Alpha_Code/proof/prereg.py`, `Alpha_Code/proof/report.py`, `Alpha_Code/proof/__main__.py`
- Test: `Alpha_Code/tests/test_proof_stats.py`, `Alpha_Code/tests/test_report.py`

**Interfaces:**
- Consumes: `Proof.stats.wilson`, `run` and `play_trial` (Task 7), `Cortex` and `CortexInternal`.
- Produces:
  - `mcnemar_one_sided(only_a: int, only_b: int) -> float`: P(X ≥ only_a) with X ~ Bin(only_a + only_b, ½), and 1.0 when there are no discordant pairs
  - `holm(pvalues: dict[str, float], alpha: float) -> dict[str, bool]`
  - `paired_risk_difference(a: dict[int, bool], b: dict[int, bool], n_boot: int = BOOTSTRAP, seed: int = 0) -> tuple[float, float, float]`: (rd, lo, hi) by percentile bootstrap over trials
  - `write_prereg(path: str, trials: int, minutes: float) -> str` (returns the sha256)
  - `load_prereg(path: str) -> tuple[dict, str]`
  - `render(rows: list[dict], prereg: dict, prereg_sha: str) -> str`
- Settings: `ALPHA_AC_PROOF_ALPHA` = 0.05, `ALPHA_AC_PROOF_BOOTSTRAP` = 10000.
- **Prereg JSON:**
  - `claim`, `metric` ("trap avoided on repo B, scored by hidden tests")
  - `primary` ("alpha vs rolled_back, one-sided exact McNemar")
  - `secondary` (["alpha vs retrieval"])
  - `alpha`, `correction` ("holm"), `trials`, `minutes`, `family` ("theme"), `seed_base`
  - `cortex_settings` (max_tokens, temperature, budget_tokens, max_steps, memory_chars)
  - `written_at`
- It lives at `Alpha_Code/proof/prereg.json` and is committed before the run.
- `PROOF_CODE.md` (repo root) and the evidence file `Alpha_Code/proof/evidence/run-<UTC stamp>.jsonl`.

**The report starts with exactly this copy:**

```
# Does Alpha learn from a mistake?

**What this proves:** whether Alpha, after failing on one invented repo, avoids the same trap on a different repo of the same family in a fresh session, and whether rolling its lesson back removes the gain.
**What it does not prove:** transfer to a different family, any other organ, organ interactions, the learning curve, or cross-model continuity.
```

**Then the report shows:**
- trials completed out of preregistered
- the prereg sha
- the cortex and internal model IDs
- per contestant: trap avoided n/N with a Wilson CI, feature_ok n/N, and mean tokens, calls, tool calls and wall time
- the calibration trap-hit rate on A
- the primary result: only_a, only_b, the one-sided p, rd with its CI, and **PROVEN** iff p < α
- the secondary result, Holm-adjusted
- one line on how to reproduce it

**The CLI** (`python -m Alpha_Code.proof`) has these subcommands:
- `prereg [--trials N] [--minutes M]`
- `calibrate [--n 3]`: phase A only, which prints the trap-hit and feature-pass rates
- `run`: refuses without a prereg; checks `Cortex().health()` first; uses `ALPHA_AC_PROOF_TRIALS` and `ALPHA_AC_PROOF_MINUTES` from the prereg; records the prereg sha in every row; writes the report at the end
- `report [--evidence PATH]`

The internal model is `CortexInternal(Cortex())`, a second client to the same server. Its model ID is recorded separately. (Ruling: the Legion serves one model, so for this slice the internal model and the cortex are the same weights, pinned and recorded.)

- [ ] **Step 1: Write the failing tests**

```python
def test_mcnemar_one_sided():
    assert mcnemar_one_sided(5, 0) == 0.03125 and mcnemar_one_sided(0, 0) == 1.0
    assert mcnemar_one_sided(3, 1) == 0.3125

def test_holm():
    assert holm({"x": 0.01, "y": 0.04}, 0.05) == {"x": True, "y": True}
    assert holm({"x": 0.03, "y": 0.04}, 0.05) == {"x": False, "y": False}

def test_paired_risk_difference_when_a_always_wins():
    a = {t: True for t in range(10)}; b = {t: False for t in range(10)}
    assert paired_risk_difference(a, b, n_boot=200) == (1.0, 1.0, 1.0)

def test_report_opens_with_what_it_does_and_does_not_prove():          # test_report.py
    text = render(ROWS, PREREG, "abc")
    assert text.splitlines()[0] == "# Does Alpha learn from a mistake?"
    assert "**What it does not prove:**" in text.split("\n\n")[1] + text.split("\n\n")[2]

def test_report_says_proven_only_below_alpha():
    assert "PROVEN" in render(ROWS_5_0, PREREG, "s") and "NOT PROVEN" in render(ROWS_2_1, PREREG, "s")

def test_prereg_round_trip(tmp_path):
    sha = write_prereg(str(tmp_path / "p.json"), 10, 30)
    assert load_prereg(str(tmp_path / "p.json")) == (json.load(open(tmp_path / "p.json")), sha)
```

- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement the four modules.**
- [ ] **Step 4: Run them and watch them pass.** Expected: 6 passed.
- [ ] **Step 5: Run the full suite.** Run `.venv/Scripts/python -m Core.config sync`, then `.venv/Scripts/python -m pytest -q`. Expected: everything passes, including `test_every_module_imports_and_the_env_is_current`.
- [ ] **Step 6: Commit** (`feat(alpha-code): proof statistics, preregistration, report and CLI`).

### Task 9: The live run (Nate's Legion)

This task has no code. It needs the cortex: Nate runs `python -m tools.cortex_server` on the Legion, from the Terminal panel.

- [ ] **Step 1: Calibrate.** Run `.venv/Scripts/python -m Alpha_Code.proof calibrate --n 3`.
  - Expected: a trap-hit rate of 2/3 or more, and about 45 s per run.
  - If the trap is rarely hit, record a ruling and make the statement push harder toward the helper (that is the gym's knob), then recalibrate.
  - If runs take over 60 s, lower `ALPHA_AC_MAX_TOKENS` and `ALPHA_AC_MAX_STEPS` in `.env`.
- [ ] **Step 2: Preregister and commit.** Run `.venv/Scripts/python -m Alpha_Code.proof prereg --trials 10 --minutes 30`, then `git add Alpha_Code/proof/prereg.json .env && git commit -m "proof: preregister the 30-minute run"`.
- [ ] **Step 3: Run it.** Run `.venv/Scripts/python -m Alpha_Code.proof run` in the background with keep-awake requested. Expected: about 30 minutes, then `PROOF_CODE.md` is written.
- [ ] **Step 4: Read the report and commit the evidence.**

```bash
git add PROOF_CODE.md Alpha_Code/proof/evidence
git commit -m "proof: 30-minute learning-from-failure run"
```
