# Alpha Code v1, Plan 1: the runtime (milestones 1-2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `python -m Alpha_Code run "<objective>" --repo PATH` drives any plugged-in model (Ollama locally, Claude Haiku 5.5 for validation) through a Claude-Code-shaped coding loop in a git worktree, keeps the job in a typed record instead of the transcript, and resumes a stopped job in a new process with nothing lost.

**Architecture:** A new top-level package `Alpha_Code/`. A cortex layer turns one neutral message format into Anthropic Messages or OpenAI chat-completions calls. Tools are plain dataclasses in a registry. A permission engine decides allow/ask/deny on every call. A SQLite job record holds objective, constraints, plan, decisions, investigations, failures, procedures and the step log. The agent loop rebuilds the cortex's context from that record every step, so the transcript is never the memory.

**Tech Stack:** Python 3.11, `sqlite3`, `httpx` (already pinned), `anthropic` SDK (new; pin the version that installs, 2.x at time of writing), `pytest`, git worktrees.

**Spec:** `docs/superpowers/specs/2026-11-05-alpha-code-v1-design.md`

**Scope of this plan:** milestones 1 and 2 (spec §11). Later plans: 2) Alpha's memory in the loop + Proof contestants A/B/C with holds/decided/finishes (milestones 3-4); 3) prediction judging, surprises, recovery (5); 4) forge + plugins + MCP/Aretlyx (6); 5) gated learning, rollback, grows/swaps, the $25 Haiku validation (7-8). In this plan the cortex already returns a prediction with every tool call and it is stored, but nothing judges it yet; constraints are quoted to the cortex every step but not machine-checked yet.

## Global Constraints

- Work on a new branch `Alpha_Code` cut from `phase15e-goals-decisions` (spec header: "a distro of Alpha; `main` stays the original mind").
- Every tunable is a module-level `Core.config.setting("ALPHA_CODE_...", default, "one-line doc")`; after adding any, run `.venv/Scripts/python -m Core.config sync` (a test checks `.env` holds every setting). Add `"Alpha_Code"` to `PACKAGES` in `Core/config.py` so its settings are discovered.
- The API key lives only in `.env.local` as `ALPHA_CODE_ANTHROPIC_API_KEY`; never print it, never log it, never put it in an exception message.
- Every fixed instruction sent to a cortex lives in `System_MSG/alpha_code.yaml` (fields `description`, `used_by`, `placeholders` sorted, `text`); `Core/tests/test_system_msg.py` enforces it.
- LF line endings for every source file written (`newline="\n"`).
- Tests never touch live `state/`: every test that creates a job passes a `tmp_path` jobs root or sets `ALPHA_STATE_DIR` via `monkeypatch`. Tests run with `ALPHA_ENV_FILE=none` (root `conftest.py`), so they see code defaults.
- No network in tests: Anthropic is tested with a fake client object, the OpenAI-compatible cortex with `httpx.MockTransport`, `web_fetch` with a transport too.
- Nothing in Alpha Code ever runs `git push`; every job runs in its own worktree on branch `alpha-code/<job_id>`.
- Haiku 5.5 rules (from the API docs): no `temperature`/`top_p`/`top_k`, no `budget_tokens`, no assistant prefill (messages always end with a user turn), and never replay `thinking` blocks (the loop rebuilds history every step, and edited history with thinking blocks returns 400).
- Tests live in `Alpha_Code/tests/` (package `__init__.py`), run with `.venv/Scripts/python -m pytest Alpha_Code -q`.

## Review Focus

1. **Shell chaining past the allow-list** (`git status && rm -rf x`, `ls; curl ...`, `cat a | sh`, `echo x > file`): every segment must pass; any redirect `>` or a segment on the human list means ask. Test in Task 6.
2. **A local model emitting broken tool-call arguments** (non-JSON string, args as a dict, missing id): becomes a `ToolCall` with `error` set, the loop returns an error tool result, the job does not crash. Test in Task 1 and Task 7.
3. **Paths escaping the worktree** (`../x`, absolute `C:\...`, a symlink out): resolved before deciding; never written without a human yes. Test in Task 6.
4. **Editing a CRLF file or a file with a non-unique `old_string`**: line endings preserved byte for byte; ambiguous edits refused with a count. Test in Task 4.
5. **Resume after a crash mid-step** (step logged, budget partly spent, a pending `ask_user` question): `resume` picks up the window, spend and minutes from the record, and an `--answer` reaches the cortex. Test in Task 7 and Task 9.

---

### Task 1: Package, cortex types and the OpenAI-compatible cortex (Ollama)

**Files:**
- Create: `Alpha_Code/__init__.py`, `Alpha_Code/cortex/__init__.py`, `Alpha_Code/cortex/base.py`, `Alpha_Code/cortex/openai_compat.py`, `Alpha_Code/tests/__init__.py`, `Alpha_Code/tests/test_cortex_openai.py`
- Modify: `Core/config.py` (`PACKAGES` gains `"Alpha_Code"`)

**Interfaces:**
- Produces (`Alpha_Code/cortex/base.py`):
  - `@dataclass(frozen=True) ToolSpec(name: str, description: str, schema: dict)`
  - `@dataclass ToolCall(id: str, name: str, args: dict, prediction: str = "", error: str = "")`
  - `@dataclass Usage(input_tokens: int = 0, output_tokens: int = 0, cache_read_tokens: int = 0, cache_write_tokens: int = 0, cost_usd: float = 0.0)` with `__add__`
  - `@dataclass Reply(text: str, tool_calls: list[ToolCall], usage: Usage, stop: str)`; `stop` is one of `"end" | "tools" | "length" | "refused"`
  - `class CortexError(RuntimeError)`
  - `class Cortex(Protocol)`: attribute `name: str` (e.g. `"local:qwen2.5-coder:7b"`), method `step(system: str, messages: list[dict], tools: list[ToolSpec]) -> Reply`
  - `PREDICTION = "prediction"`; `split_prediction(args: dict) -> tuple[dict, str]` (pops the key, returns `(args, prediction)`)
  - Neutral messages (the only format above the cortex layer):
    - `{"role": "user", "content": str}`
    - `{"role": "assistant", "content": str, "tool_calls": [{"id": str, "name": str, "args": dict, "prediction": str}]}`
    - `{"role": "tool", "id": str, "content": str, "is_error": bool}`
- Produces (`Alpha_Code/cortex/openai_compat.py`): `OpenAICompatCortex(url: str = LOCAL_URL, model: str = LOCAL_MODEL, api_key: str = LOCAL_API_KEY, timeout: float = LOCAL_TIMEOUT_S, max_tokens: int = MAX_OUTPUT_TOKENS, transport=None)`
- Settings: `ALPHA_CODE_LOCAL_URL="http://127.0.0.1:11434/v1"`, `ALPHA_CODE_LOCAL_MODEL="qwen2.5-coder:7b"`, `ALPHA_CODE_LOCAL_API_KEY=""`, `ALPHA_CODE_LOCAL_TIMEOUT_S=600.0`, `ALPHA_CODE_MAX_OUTPUT_TOKENS=8000` (declared in `base.py`, shared by both cortexes).

- [ ] **Step 1: Create branch and package skeleton**

Run: `git switch -c Alpha_Code`; create the empty `__init__.py` files; add `"Alpha_Code"` to `PACKAGES` in `Core/config.py`.

- [ ] **Step 2: Write the failing tests** in `Alpha_Code/tests/test_cortex_openai.py`, each using `httpx.MockTransport` that captures the request JSON and returns a canned body:

```python
def test_request_shape_and_tool_call_parsing():
    # reply: one tool call, arguments a JSON string with "prediction" inside
    r = cortex.step("SYS", [{"role": "user", "content": "go"}], [ToolSpec("read", "Read a file", {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]})])
    body = captured[0]
    assert body["model"] == "m" and body["messages"][0] == {"role": "system", "content": "SYS"}
    assert body["tools"][0] == {"type": "function", "function": {"name": "read", "description": "Read a file", "parameters": {...same schema...}}}
    assert body["tool_choice"] == "auto" and "temperature" not in body
    assert r.stop == "tools" and r.tool_calls[0].name == "read"
    assert r.tool_calls[0].args == {"path": "a.py"} and r.tool_calls[0].prediction == "shows the file"
    assert r.usage.input_tokens == 120 and r.usage.output_tokens == 30 and r.usage.cost_usd == 0.0

def test_arguments_as_dict_and_missing_id_are_accepted():      # id becomes "call_0"
def test_unparsable_arguments_become_a_call_with_error():       # error startswith "arguments were not valid JSON"
def test_history_is_converted():
    # assistant with tool_calls -> {"role":"assistant","content":..., "tool_calls":[{"id","type":"function","function":{"name","arguments": json with prediction re-inserted}}]}
    # tool with is_error -> {"role":"tool","tool_call_id":id,"content":"ERROR: boom"}
def test_think_tags_are_stripped_from_text():                   # "<think>x</think>done" -> "done"
def test_http_error_raises_cortex_error():                      # 500 -> CortexError, message names the url, never the api key
def test_finish_reason_length_maps_to_length():
```

- [ ] **Step 3: Run to verify they fail**

Run: `.venv/Scripts/python -m pytest Alpha_Code/tests/test_cortex_openai.py -q`
Expected: FAIL (ImportError)

- [ ] **Step 4: Implement `base.py` and `OpenAICompatCortex.step`**

POST `{url}/chat/completions` with `{"model", "messages", "tools", "tool_choice": "auto", "max_tokens"}`; system first via `Language_Drive.LLMRunner.remote._one_system_first`; text through `Language_Drive.LLMRunner.llm._strip_think`; one retry on `httpx.TransportError`; `finish_reason` `stop`→`end`, `tool_calls`→`tools`, `length`→`length`; `name = f"local:{model}"`; cost always 0.

- [ ] **Step 5: Run to verify they pass**, then `.venv/Scripts/python -m Core.config sync`

- [ ] **Step 6: Commit**

```bash
git add Alpha_Code Core/config.py .env
git commit -m "feat(code): cortex types and the OpenAI-compatible cortex"
```

### Task 2: The Anthropic cortex and `make_cortex`

**Files:**
- Create: `Alpha_Code/cortex/anthropic_cortex.py`, `Alpha_Code/tests/test_cortex_anthropic.py`
- Modify: `Alpha_Code/cortex/__init__.py` (exports + `make_cortex`), `requirements.txt` (add `anthropic==<installed version>`)

**Interfaces:**
- Consumes: Task 1 types.
- Produces: `AnthropicCortex(model: str = MODEL, api_key: str = ANTHROPIC_API_KEY, max_tokens: int = MAX_OUTPUT_TOKENS, client=None)`; `price(usage: Usage) -> float` (module function, $ from the four price settings); `make_cortex(kind: str | None = None, model: str | None = None) -> Cortex` in `cortex/__init__.py` (`kind` defaults to `ALPHA_CODE_CORTEX`; `"local"` → `OpenAICompatCortex`, `"anthropic"` → `AnthropicCortex`; anything else → `ValueError`).
- Settings: `ALPHA_CODE_CORTEX="local"`, `ALPHA_CODE_MODEL="claude-haiku-5-5"`, `ALPHA_CODE_ANTHROPIC_API_KEY=""`, `ALPHA_CODE_PRICE_INPUT=0.10`, `ALPHA_CODE_PRICE_OUTPUT=0.50`, `ALPHA_CODE_PRICE_CACHE_READ=0.01`, `ALPHA_CODE_PRICE_CACHE_WRITE=0.125` (all $ per million tokens).

- [ ] **Step 1: Install the SDK**

Run: `.venv/Scripts/python -m pip install anthropic`, then pin the installed version in `requirements.txt`.

- [ ] **Step 2: Write the failing tests** with a fake client: `FakeClient().messages.create(**kw)` records `kw` and returns a `SimpleNamespace` response (`content=[SimpleNamespace(type="text", text=...), SimpleNamespace(type="tool_use", id="tu1", name="edit", input={...,"prediction": "file changed"})]`, `stop_reason`, `usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=5000, cache_creation_input_tokens=0)`).

```python
def test_request_shape():
    kw = fake.calls[0]
    assert kw["model"] == "claude-haiku-5-5"
    assert kw["system"] == [{"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}]
    assert kw["tools"][0] == {"name": "read", "description": "Read a file", "input_schema": {...}}
    for banned in ("temperature", "top_p", "top_k", "thinking"):
        assert banned not in kw
    assert kw["messages"][-1]["role"] == "user"

def test_history_tool_results_merge_into_one_user_turn():
    # [user, assistant(2 tool calls), tool, tool, user "nudge"] ->
    # [user, assistant(content blocks: text + 2 tool_use with prediction re-inserted in input),
    #  user(content: tool_result tu1, tool_result tu2 with is_error, text "nudge")]
def test_reply_parsing_and_stop_mapping():   # tool_use->"tools", end_turn->"end", max_tokens->"length", refusal->"refused"
def test_cost_from_usage():                   # 1000*0.10 + 200*0.50 + 5000*0.01 per 1e6 == 0.00025
def test_api_error_becomes_cortex_error_without_key():  # client raises anthropic.APIConnectionError; str(err) has no api key
def test_make_cortex_picks_backend():         # make_cortex("local").name.startswith("local:"); make_cortex("anthropic", client injected via monkeypatch) ; make_cortex("x") raises ValueError
```

- [ ] **Step 3: Run to verify they fail**

- [ ] **Step 4: Implement `AnthropicCortex.step`** with `anthropic.Anthropic(api_key=...)` unless `client` is given; `client.messages.create(model=, max_tokens=, system=, tools=, messages=)`; text = joined `text` blocks; `thinking` blocks in the reply are ignored and never stored; `name = f"anthropic:{model}"`; wrap `anthropic.APIError` in `CortexError(f"{type(e).__name__}: {status}")`.

- [ ] **Step 5: Run to verify they pass**, `Core.config sync`

- [ ] **Step 6: Commit** (`feat(code): Anthropic cortex (Haiku 5.5 default) and make_cortex`)

### Task 3: The job record and the worktree

**Files:**
- Create: `Alpha_Code/job/__init__.py`, `Alpha_Code/job/record.py`, `Alpha_Code/job/worktree.py`, `Alpha_Code/tests/test_job_record.py`, `Alpha_Code/tests/test_worktree.py`

**Interfaces:**
- Consumes: `Usage` (Task 1), `Core.paths.state_dir`.
- Produces (`record.py`):
  - `KINDS = ("constraint", "plan", "decision", "investigation", "failure", "procedure")`, `STATUSES = ("reliable", "outdated", "contradicted")`
  - `@dataclass Entry(id: int, kind: str, text: str, data: dict, status: str, step: int | None, created: float)`
  - `jobs_dir() -> str` (= `os.path.join(state_dir(), "jobs")`, created; read at call time)
  - `class JobRecord`:
    - `JobRecord.create(objective: str, repo: str, done: Sequence[str] = (), constraints: Sequence[str] = (), mode: str = "default", extra_allow: Sequence[str] = (), root: str | None = None) -> JobRecord` (id `YYYYMMDD-HHMMSS-<4 hex>`; each constraint added as a `constraint` entry)
    - `JobRecord.open(job_id: str, root: str | None = None) -> JobRecord` (missing → `FileNotFoundError`); `JobRecord.list_jobs(root: str | None = None) -> list[str]` (oldest first)
    - `.id`, `.dir`, `.get(key, default=None)`, `.set(key, value)` (JSON values in a `meta` table). Meta keys used by later tasks: `objective`, `repo`, `done` (list), `mode`, `extra_allow` (list), `worktree`, `branch`, `status` (`running|done|stopped|needs_human|failed`), `reason`, `question`, `cortex`, `steps` (int), `spend_usd` (float), `minutes` (float), `world` (int), `repeats` (int), `created`
    - `.add(kind, text, data=None, step=None) -> int` (unknown kind → `ValueError`); `.entries(kind=None, status="reliable", limit=None) -> list[Entry]` (oldest first; `limit` keeps the newest N); `.mark(entry_id, status)`
    - `.set_plan(items: list[dict]) -> None` (each item `{"text", "status"}` with status `pending|in_progress|done`; reliable plan entries become `outdated`, new ones added)
    - `.investigation(key: str, world: int) -> Entry | None` (reliable `investigation` whose `data["key"] == key and data["world"] == world`)
    - `.log_step(n: int, assistant: dict, results: list[dict], usage: Usage, nudge: str = "") -> None`; `.steps(last: int | None = None) -> list[dict]` (each `{"n", "assistant", "results", "usage": Usage, "nudge"}`, oldest first)
    - `.add_spend(usage: Usage) -> float` (adds `cost_usd` to `spend_usd`, returns the new total)
    - `.close()`
  - SQLite at `<dir>/job.sqlite`, default rollback journal (no WAL files to commit).
- Produces (`worktree.py`): `class WorktreeError(RuntimeError)`; `create(repo: str, job_id: str, root: str | None = None) -> tuple[str, str]` (path, branch `alpha-code/<job_id>`; default root `<parent of repo>/.alpha-code-worktrees/<repo name>-<job_id>`, override setting `ALPHA_CODE_WORKTREE_ROOT=""`); `remove(repo: str, path: str, branch: str | None = None) -> None` (removes the worktree, deletes the branch only if `branch` given).

- [ ] **Step 1: Write the failing tests**

```python
def test_create_open_roundtrip(tmp_path):
    r = JobRecord.create("add a flag", repo="R", done=["pytest -q"], constraints=["don't touch api.py"], root=str(tmp_path))
    r.close(); r2 = JobRecord.open(r.id, root=str(tmp_path))
    assert r2.get("objective") == "add a flag" and r2.get("done") == ["pytest -q"] and r2.get("status") == "running"
    assert [e.text for e in r2.entries("constraint")] == ["don't touch api.py"]
def test_unknown_kind_raises(tmp_path):
def test_set_plan_outdates_old_items(tmp_path):        # second set_plan -> entries("plan") only new; entries("plan", status="outdated") the old ones
def test_investigation_lookup_respects_world(tmp_path): # key hit at world 0, miss at world 1
def test_steps_and_spend_survive_reopen(tmp_path):     # log_step x3, add_spend(0.01) x2 -> reopen: steps(last=2) are n=2,3; spend_usd == 0.02
def test_entries_limit_keeps_newest(tmp_path):
def test_jobs_dir_follows_state_dir(monkeypatch, tmp_path):  # ALPHA_STATE_DIR=tmp -> jobs_dir() under tmp

# test_worktree.py (git init a repo in tmp_path with one commit)
def test_create_makes_branch_and_checkout(tmp_path):   # path exists, contains the committed file, `git branch` lists alpha-code/<id>
def test_create_refuses_non_repo(tmp_path):            # WorktreeError
def test_create_refuses_repo_without_commits(tmp_path):
def test_remove_cleans_up(tmp_path):
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `record.py` and `worktree.py`** (`git -C repo worktree add -b <branch> <path> HEAD` via `subprocess.run(..., capture_output=True, text=True)`; `git rev-parse --verify HEAD` first)
- [ ] **Step 4: Run to verify they pass**, `Core.config sync`
- [ ] **Step 5: Commit** (`feat(code): the job record and per-job worktrees`)

### Task 4: Tool contract, registry and file tools

**Files:**
- Create: `Alpha_Code/tools/__init__.py`, `Alpha_Code/tools/base.py`, `Alpha_Code/tools/files.py`, `Alpha_Code/tests/test_tools_files.py`

**Interfaces:**
- Consumes: `ToolSpec`, `PREDICTION` (Task 1); `JobRecord` (Task 3).
- Produces (`base.py`):
  - `@dataclass ToolResult(content: str, is_error: bool = False, changed: bool = False, stop: str = "")` (`changed`: the world may differ now; `stop`: ask the loop to stop with this status, e.g. `"needs_human"`)
  - `@dataclass ToolContext(root: str, record: JobRecord, ask: Callable[[str], bool] | None = None, cortex: object | None = None, registry: "ToolRegistry | None" = None)`
  - `@dataclass(frozen=True) Tool(name: str, description: str, schema: dict, kind: str, run: Callable[[ToolContext, dict], ToolResult], path_args: tuple[str, ...] = (), cacheable: bool = False)`; `kind` ∈ `"read" | "write" | "shell" | "network" | "meta"`
  - `inside(root: str, path: str) -> str | None` (real absolute path if it resolves inside `root`, else `None`; follows symlinks)
  - `truncate(text: str, limit: int = TOOL_OUTPUT_CHARS) -> str` (keeps head and tail, marks the cut)
  - `class ToolRegistry(tools: Iterable[Tool] = ())`: `.add(tool)`, `.get(name) -> Tool | None`, `.names() -> list[str]`, `.subset(names) -> ToolRegistry`, `.specs() -> list[ToolSpec]` (each schema copied with an added required string property `prediction`, description `"What you expect this call to show or change, in a few words."`)
- Produces (`files.py`): `READ`, `WRITE`, `EDIT`, `GLOB`, `GREP` (`Tool` instances; names `read`, `write`, `edit`, `glob`, `grep`; READ/GLOB/GREP `kind="read", cacheable=True`; WRITE/EDIT `kind="write"`, `changed=True` on success; `path_args=("path",)`). Arguments: `read(path, offset=1, limit=READ_LIMIT)`, `write(path, content)`, `edit(path, old_string, new_string, replace_all=False)`, `glob(pattern, path=".")`, `grep(pattern, path=".", glob=None, ignore_case=False)`. Relative paths resolve against `ctx.root`.
- Settings: `ALPHA_CODE_TOOL_OUTPUT_CHARS=20000`, `ALPHA_CODE_READ_LIMIT=2000`, `ALPHA_CODE_SEARCH_LIMIT=200` (max glob/grep results).

- [ ] **Step 1: Write the failing tests**

```python
def test_specs_add_required_prediction():
    spec = ToolRegistry([READ]).specs()[0]
    assert "prediction" in spec.schema["properties"] and "prediction" in spec.schema["required"]
    assert "prediction" not in READ.schema["properties"]          # original untouched
def test_read_numbers_lines_and_pages(ctx):                       # "     2\tb" ; offset=2, limit=1 -> only line 2
def test_read_missing_file_is_error(ctx):
def test_write_creates_dirs_and_keeps_bytes(ctx):                 # content with "\n" written as-is (no CRLF on Windows)
def test_edit_preserves_crlf(ctx):                                # file b"a\r\nb\r\n", edit b->c -> b"a\r\nc\r\n"
def test_edit_refuses_ambiguous_and_missing(ctx):                 # "appears 2 times" / "not found"; replace_all=True replaces both
def test_glob_and_grep_skip_git_and_binary(ctx):                  # .git/ contents never listed; grep output "src/a.py:3:match"
def test_inside_rejects_escape(tmp_path):                         # inside(root, "../x") is None; inside(root, "a/b") under root
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `base.py` and `files.py`** (open with `newline=""` for read-modify-write so endings are untouched; grep with `re` over text files, skipping `.git`, `__pycache__`, `.venv`, and files that fail UTF-8 decode)
- [ ] **Step 4: Run to verify they pass**, `Core.config sync`
- [ ] **Step 5: Commit** (`feat(code): tool contract, registry, file tools`)

### Task 5: Shell, tests, web, todo, note, ask_user

**Files:**
- Create: `Alpha_Code/tools/shell.py`, `Alpha_Code/tools/web.py`, `Alpha_Code/tools/meta.py`, `Alpha_Code/tests/test_tools_shell_meta.py`
- Modify: `Alpha_Code/tools/__init__.py` (adds `default_registry() -> ToolRegistry` with every built-in except `spawn_subagent`, which Task 8 adds)

**Interfaces:**
- Consumes: Task 4 contract; `JobRecord.set_plan`, `.add`, `.get`.
- Produces (`shell.py`):
  - `shell_program() -> tuple[str, list[str]]`: `("bash", [<Git Bash path>, "-c"])` when `C:\Program Files\Git\bin\bash.exe` exists or `shutil.which("bash")` is not under `System32` (WSL); otherwise `("powershell", ["powershell", "-NoProfile", "-Command"])`
  - `run_shell(command: str, cwd: str, timeout: float = SHELL_TIMEOUT_S) -> tuple[int | None, str]` (exit code, combined stdout+stderr; `None` on timeout, process killed)
  - `SHELL` tool: `shell(command, timeout_s=SHELL_TIMEOUT_S)`, `kind="shell"`, content `"[<program>] exit <code>\n<output>"`, `is_error` when exit ≠ 0 or timeout, `changed=True` always
  - `RUN_TESTS` tool: `run_tests(command=None)`, `kind="shell"`; with no command runs every `record.get("done")` command; content lists each command with PASS/FAIL and output; `is_error` if any failed
  - `check_done(record: JobRecord, root: str) -> tuple[bool, str]` (all done commands exit 0; an empty list is `(True, "no done-criteria")`)
- Produces (`web.py`): `WEB_FETCH` tool `web_fetch(url)`, `kind="network"`, `cacheable=True`; only `http`/`https` (else error); GET with redirects; HTML tags and scripts stripped; `transport` injectable through module-level `_TRANSPORT = None` for tests.
- Produces (`meta.py`), all `kind="meta"`:
  - `TODO`: `todo(items: [{"text", "status"}])` → `record.set_plan(items)`; content echoes the plan
  - `NOTE`: `note(kind, text, why="")` with `kind` ∈ `decision | procedure | constraint` → `record.add(kind, text, {"why": why})`
  - `ASK_USER`: `ask_user(question)` → `record.set("question", question)`; `ToolResult("waiting for the person to answer", stop="needs_human")`
- Settings: `ALPHA_CODE_SHELL_TIMEOUT_S=120.0`, `ALPHA_CODE_WEB_TIMEOUT_S=30.0`.

- [ ] **Step 1: Write the failing tests**

```python
def test_shell_reports_program_and_exit(ctx):        # "echo hi" -> content startswith "[bash] exit 0" or "[powershell] exit 0", "hi" in content
def test_shell_nonzero_is_error(ctx):                # "exit 3" -> is_error, "exit 3"
def test_shell_timeout_kills(ctx):                   # python -c "import time; time.sleep(5)" timeout_s=0.5 -> is_error, "timed out"
def test_shell_program_skips_wsl(monkeypatch):       # which -> C:\Windows\System32\bash.exe and no Git Bash -> powershell
def test_run_tests_uses_done_criteria(ctx):          # done=["python -c \"exit(0)\"", "python -c \"exit(1)\""] -> one PASS one FAIL, is_error
def test_check_done(ctx):
def test_web_fetch_strips_html_and_refuses_file_urls(ctx, monkeypatch):
def test_todo_and_note_write_the_record(ctx):
def test_ask_user_stops_needs_human(ctx):            # stop == "needs_human"; record.get("question") == "which db?"
def test_default_registry_names():                   # {"read","write","edit","glob","grep","shell","run_tests","web_fetch","todo","note","ask_user"}
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement** (`subprocess.run(argv + [command], cwd=, capture_output=True, timeout=)`, decode UTF-8 with `errors="replace"`, `truncate` the output)
- [ ] **Step 4: Run to verify they pass**, `Core.config sync`
- [ ] **Step 5: Commit** (`feat(code): shell, tests, web fetch and the meta tools`)

### Task 6: The permission engine

**Files:**
- Create: `Alpha_Code/permissions/__init__.py`, `Alpha_Code/permissions/engine.py`, `Alpha_Code/tests/test_permissions.py`

**Interfaces:**
- Consumes: `Tool`, `inside` (Task 4).
- Produces:
  - `MODES = ("plan", "default", "accept-edits")`
  - `@dataclass(frozen=True) Decision(verdict: str, reason: str)`; verdict ∈ `"allow" | "ask" | "deny"`
  - `class Permissions(mode: str, root: str, extra_allow: Sequence[str] = (), done: Sequence[str] = (), allow: Sequence[str] = SHELL_ALLOW, human: Sequence[str] = SHELL_HUMAN)`; `.decide(tool: Tool, args: dict) -> Decision`
  - `segments(command: str) -> list[str]` (split on `&&`, `||`, `;`, `|`, newlines, outside quotes)
- Rules, in order:
  1. Unknown mode → `ValueError` at construction.
  2. `meta` → allow. `network` → allow (GET only exists).
  3. `read`: every `path_args` value inside `root` → allow; else ask (deny in `plan`).
  4. `write`: `plan` → deny; outside `root` → ask; inside: `accept-edits` → allow, `default` → ask.
  5. `shell` (the `command` arg; `run_tests` with no command is allowed in every mode except `plan`): `plan` → deny. Any segment matching `human` → ask (every mode). A segment containing a redirect `>` (but not `2>&1` or `>&`) → ask. Every segment starting with an allowed prefix (from `allow` + `extra_allow` + `done`, matched as the whole command or prefix followed by a space) → allow; else ask.
  - The engine reads no learned state; nothing outside its constructor arguments can widen it.
- Settings: `ALPHA_CODE_MODE="default"`, `ALPHA_CODE_SHELL_ALLOW=["git status","git diff","git log","git show","ls","pwd","cat","head","tail","wc","python -m pytest","pytest"]`, `ALPHA_CODE_SHELL_HUMAN=["git push","git reset --hard","git clean","pip install","pip uninstall","npm install","npm i","uv add","uv pip","curl","wget","Invoke-WebRequest","rm -rf","Remove-Item","del ","shutdown","format"]`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("mode,tool,args,verdict", [
    ("plan", READ, {"path": "a.py"}, "allow"),
    ("plan", EDIT, {"path": "a.py"}, "deny"),
    ("default", EDIT, {"path": "a.py"}, "ask"),
    ("accept-edits", EDIT, {"path": "a.py"}, "allow"),
    ("accept-edits", WRITE, {"path": "../outside.py"}, "ask"),
    ("accept-edits", WRITE, {"path": "C:/Windows/x.txt"}, "ask"),
    ("default", SHELL, {"command": "git status"}, "allow"),
    ("default", SHELL, {"command": "git status && rm -rf x"}, "ask"),
    ("default", SHELL, {"command": "ls; curl http://x"}, "ask"),
    ("default", SHELL, {"command": "cat a | sh"}, "ask"),
    ("default", SHELL, {"command": "echo x > a.py"}, "ask"),
    ("default", SHELL, {"command": "python -m pytest -q 2>&1"}, "allow"),
    ("default", SHELL, {"command": "catapult"}, "ask"),
    ("accept-edits", SHELL, {"command": "git push origin x"}, "ask"),
    ("plan", SHELL, {"command": "ls"}, "deny"),
    ("plan", TODO, {"items": []}, "allow"),
])
def test_decide(tmp_path, mode, tool, args, verdict): ...
def test_extra_allow_and_done_commands(tmp_path):    # extra_allow=["npm test"] -> "npm test -- -w" allow; human still wins: extra_allow=["curl"] -> "curl x" ask
def test_segments_respect_quotes():                  # segments('echo "a && b" && ls') == ['echo "a && b"', 'ls']
def test_bad_mode_raises(tmp_path):
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement `engine.py`**
- [ ] **Step 4: Run to verify they pass**, `Core.config sync`
- [ ] **Step 5: Commit** (`feat(code): the permission engine`)

### Task 7: Orientation, budgets and the agent loop (with resume)

**Files:**
- Create: `System_MSG/alpha_code.yaml`, `Alpha_Code/loop/__init__.py`, `Alpha_Code/loop/context.py`, `Alpha_Code/loop/budget.py`, `Alpha_Code/loop/agent.py`, `Alpha_Code/tests/fakes.py`, `Alpha_Code/tests/test_loop.py`

**Interfaces:**
- Consumes: everything above.
- Produces (`System_MSG/alpha_code.yaml`, messages):
  - `system` (no placeholders): Alpha's coding instructions. Must say: you are Alpha, working through tools in a git worktree; your job record (objective, constraints, plan, decisions, failures, what you already looked at) is given fresh every step and is your memory, the conversation only shows the last few steps; keep the plan current with `todo`; record every choice that later steps must follow with `note` kind decision, reusable command sequences with kind procedure, requirements the person states with kind constraint; never break a constraint; fill `prediction` honestly on every call; when the done-criteria pass, stop calling tools and give a short report; ask the person only when you cannot settle something yourself.
  - `orientation` (placeholders `constraints, decisions, done, failures, investigations, objective, plan, procedures`): the job block, one labelled section per placeholder.
  - `continue` (none): a one-line nudge to go on with the plan.
  - `done_failing` (placeholder `report`): the done-criteria are not passing yet, with the report.
  - (`subagent` is added in Task 8 and `answer` in Task 9, each with the code that renders it, so the System_MSG test stays green.)
- Produces (`context.py`): `orient(record: JobRecord, recent: int = RECENT_STEPS) -> tuple[str, list[dict]]`. Returns `(msg("alpha_code/system"), messages)`; `messages[0]` is the rendered orientation (sections empty-safe: `"(none)"`); then the last `recent` steps flattened (assistant message, its tool messages, then `{"role":"user","content": nudge}` if the step had one); if the list ends on an assistant message, append `{"role":"user","content": msg("alpha_code/continue")}`. Every list ends with a user or tool turn. Limits: decisions/failures/investigations/procedures newest `CONTEXT_*` each; investigations are shown as `"step N: <tool> <args>"` lines.
- Produces (`budget.py`): `@dataclass Budget(max_steps: int = MAX_STEPS, max_usd: float = MAX_USD, max_minutes: float = MAX_MINUTES)`; `.exceeded(steps: int, spend: float, minutes: float) -> str | None` (`"steps" | "usd" | "minutes"`).
- Produces (`agent.py`):
  - `@dataclass Event(kind: str, text: str, data: dict = field(default_factory=dict))`; kinds `"step" | "text" | "tool" | "denied" | "repeat" | "done" | "stop"`
  - `class Agent(record: JobRecord, cortex: Cortex, tools: ToolRegistry, permissions: Permissions, ask: Callable[[str], bool] | None = None, on_event: Callable[[Event], None] | None = None, budget: Budget | None = None)`; `.run() -> str` (final status, also written to `record` meta `status`/`reason`); `.final_text: str`
- Loop per step (`n = record.get("steps") + 1`):
  1. `budget.exceeded(...)` → status `stopped`, reason the budget name.
  2. `system, messages = orient(record)`; `reply = cortex.step(system, messages, tools.specs())`; `record.add_spend(reply.usage)`. `CortexError` → status `failed`, reason the error text.
  3. No tool calls: run `check_done`. Pass → status `done`. Fail → log the step with `nudge=render("alpha_code/done_failing", report=...)`; after `IDLE_LIMIT` consecutive tool-less steps → status `stopped`, reason `"idle"`.
  4. Each call, in order: `call.error` → error result; unknown name → error result `"no tool named X"`; `permissions.decide` → `deny` → error result `"denied: <reason>"` (Event `denied`); `ask` → `self.ask(question)` if given, `False` otherwise → on `False` error result `"the person did not allow this: <reason>"`; cacheable tool whose `record.investigation(key, world)` hits → that entry's stored result prefixed `"(already looked at in step N; nothing has changed since)"`, `repeats += 1` (Event `repeat`); else run it (`ToolContext(root=record.get("worktree"), ...)`). Afterwards: `changed` → `world += 1`; cacheable → `record.add("investigation", f"{name} {args}", {"key", "world", "result"}, step=n)`; `is_error` → `record.add("failure", f"{name}: {content[:300]}", {"args": args}, step=n)`. `key = name + json.dumps(args, sort_keys=True)`. Exceptions inside a tool become error results, never crash the loop.
  5. `record.log_step(n, assistant, results, reply.usage, nudge)`; `steps = n`; active minutes added from a monotonic clock; a result with `stop` ends the run with that status after logging.
  - Resume is just `Agent(JobRecord.open(id), ...).run()`: everything it needs is in the record.
- Settings: `ALPHA_CODE_MAX_STEPS=200`, `ALPHA_CODE_MAX_USD=5.0`, `ALPHA_CODE_MAX_MINUTES=60.0`, `ALPHA_CODE_RECENT_STEPS=6`, `ALPHA_CODE_IDLE_LIMIT=3`, `ALPHA_CODE_CONTEXT_DECISIONS=20`, `ALPHA_CODE_CONTEXT_FAILURES=8`, `ALPHA_CODE_CONTEXT_INVESTIGATIONS=30`, `ALPHA_CODE_CONTEXT_PROCEDURES=10`.

- [ ] **Step 1: Write the fake cortex** in `Alpha_Code/tests/fakes.py`: `ScriptedCortex(replies: list[Reply])` returns them in order, records every `(system, messages, tools)`, `name="fake"`; when exhausted returns `Reply("done", [], Usage(), "end")`. Fixture `job(tmp_path)` makes a git repo with `hello.py` (`GREETING = "hi"`), a worktree via `worktree.create`, and a record with `worktree` set and `done=['python -c "import hello; assert hello.GREETING == \'Hello\'"']`.

- [ ] **Step 2: Write the failing tests** in `test_loop.py`

```python
def test_edit_then_done(job):                 # script: edit hello.py hi->Hello, then text-only -> status "done"; worktree file changed; user checkout untouched
def test_done_failing_nudges_then_idle_stops(job):  # 3 text-only replies, criteria failing -> "stopped", reason "idle"; 2nd call's messages contain the done_failing text
def test_denied_call_reaches_cortex_as_error(job):  # mode default, ask=None, edit -> tool message is_error, "did not allow"
def test_broken_arguments_do_not_crash(job):  # ToolCall(error="arguments were not valid JSON") -> error tool message, loop continues
def test_repeat_investigation_served_from_record(job):  # read a.py twice -> second result startswith "(already looked at"; record.get("repeats") == 1; after an edit the same read runs again
def test_orientation_is_rebuilt_from_record(job):  # note(decision "use snake_case") at step 1; with RECENT_STEPS=1, step 4's first message still contains "use snake_case" and the constraint text
def test_messages_always_end_with_user_or_tool(job):  # across every recorded call
def test_budget_stops_on_usd(job):            # replies with Usage(cost_usd=0.6), Budget(max_usd=1.0) -> "stopped", reason "usd", after step 2
def test_cortex_error_fails_job(job):
def test_ask_user_stops_and_resume_continues(job):  # step1 ask_user -> "needs_human", question stored; new Agent on JobRecord.open(...) with a fresh ScriptedCortex -> continues at step 2, spend carried over
def test_system_prompt_is_identical_every_step(job):  # cache-friendly: all recorded `system` strings equal
```

- [ ] **Step 3: Run to verify they fail**
- [ ] **Step 4: Write `System_MSG/alpha_code.yaml`** (messages `system`, `orientation`, `continue`, `done_failing`; `used_by` set to the files that call them)
- [ ] **Step 5: Implement `context.py`, `budget.py`, `agent.py`**
- [ ] **Step 6: Run** `.venv/Scripts/python -m pytest Alpha_Code Core/tests/test_system_msg.py -q`; Expected: PASS. Then `Core.config sync`.
- [ ] **Step 7: Commit** (`feat(code): the agent loop, rebuilt from the job record every step`)

### Task 8: Subagents

**Files:**
- Create: `Alpha_Code/tools/subagent.py`, `Alpha_Code/tests/test_subagent.py`
- Modify: `System_MSG/alpha_code.yaml` (adds `subagent`), `Alpha_Code/tools/__init__.py` (`default_registry()` includes `SPAWN_SUBAGENT`)

**Interfaces:**
- Consumes: `Agent`, `JobRecord`, `Permissions`, `ToolContext.cortex`/`.registry`.
- Produces: `SPAWN_SUBAGENT` tool `spawn_subagent(objective, max_steps=SUBAGENT_STEPS)`, `kind="meta"`. It creates a child `JobRecord` under `<parent dir>/subagents` (worktree = parent's, `mode="plan"`, no done-criteria), runs `Agent` with `ctx.cortex`, a registry subset `read, glob, grep, web_fetch, note` and `Budget(max_steps=max_steps)`; every `investigation`, `failure` and `note` entry the child records is also written to the **parent's** record with `data["by"] = "<child id>"` and `data["verified"] = False` (shared state, not messages; spec §4 Specialists), and the parent's orientation shows them labelled with the specialist; adds the child's spend to the parent (`record.add_spend`), and returns the child's `final_text` (error if the child failed). The child's system prompt is `render("alpha_code/subagent", objective=...)`: `Agent` gains an optional `system: str | None = None` argument that replaces `msg("alpha_code/system")` in `orient`'s output.
- Settings: `ALPHA_CODE_SUBAGENT_STEPS=30`.

- [ ] **Step 1: Write the failing tests**: the child's findings appear in the parent record tagged `by` and `verified=False`, and in the parent's next orientation; the child cannot edit (an `edit` call in its script comes back `denied`); its final text is the tool result; parent spend includes the child's; the parent's job record gains no plan or decisions from the child except notes it chose to make in its own record.
- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run** `pytest Alpha_Code Core/tests/test_system_msg.py -q`; PASS; `Core.config sync`
- [ ] **Step 5: Commit** (`feat(code): bounded read-only subagents`)

### Task 9: The CLI (`run`, `resume`, `status`, `smoke`)

**Files:**
- Create: `Alpha_Code/__main__.py`, `Alpha_Code/cli.py`, `Alpha_Code/tests/test_cli.py`
- Modify: `System_MSG/alpha_code.yaml` (adds `answer`)

**Interfaces:**
- Consumes: everything above.
- Produces (`cli.py`): `main(argv: list[str] | None = None) -> int`; `__main__.py` calls `sys.exit(main())`. Subcommands:
  - `run OBJECTIVE --repo PATH [--done CMD]... [--constraint TEXT]... [--allow PREFIX]... [--mode plan|default|accept-edits] [--cortex local|anthropic] [--model NAME] [--max-steps N] [--max-usd X] [--no-input]`: creates the record, the worktree (`record.set("worktree"/"branch")`), prints `job <id> in <worktree> (branch <branch>)`, runs, prints events as one line each (`step 3  edit hello.py  (expects: greeting changed)`), ends with `status <status>  steps <n>  cost $<x.xxxx>`. Exit code 0 on `done`, 1 otherwise.
  - `resume JOB_ID [--answer TEXT] [--cortex ...] [--model ...] [--no-input]`: `--answer` is logged as a step-less nudge so the next orientation carries `render("alpha_code/answer", answer=...)`; implement as `record.set("pending_nudge", text)` that `orient` appends as the final user message and the agent clears after the step. (Extend `orient` and its tests for `pending_nudge`.)
  - `status [JOB_ID]`: no id → one line per job (`id  status  steps  $cost  objective[:60]`); with id → meta, plan, decisions, constraints, last failure.
  - `smoke [--cortex ...] [--model ...]`: under a temp `ALPHA_STATE_DIR`, builds a scratch git repo with `hello.py` (`GREETING = "hi"`), runs the objective `Change GREETING in hello.py to "Hello, Alpha".` with done `python -c "import hello; assert hello.GREETING == 'Hello, Alpha'"`, mode `accept-edits`, `--max-steps 15`, no input; prints `PASS` or `FAIL`, steps and cost; removes the worktree.
  - Asking: interactive `input(f"Allow? {reason} [y/N] ")`; `--no-input` passes `ask=None`.
- Never prints or logs any API key.

- [ ] **Step 1: Write the failing tests** (`main([...])` with `monkeypatch` replacing `make_cortex` by a factory returning `ScriptedCortex`, `ALPHA_STATE_DIR` at `tmp_path`):

```python
def test_run_creates_worktree_and_finishes(...):   # exit 0, stdout has "status done", the user's repo checkout is unchanged, branch alpha-code/<id> exists
def test_status_lists_jobs(...):
def test_resume_with_answer_reaches_cortex(...):   # first run ends needs_human; resume --answer "sqlite" -> the next cortex call's last user message contains "sqlite"
def test_smoke_reports_pass(...):                  # scripted edit -> "PASS"
def test_output_never_contains_api_key(...):       # ALPHA_CODE_ANTHROPIC_API_KEY=sk-test-123 in env -> not in captured stdout/stderr for run + status
```

- [ ] **Step 2: Run to verify they fail**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest -q` (whole suite); Expected: PASS. `Core.config sync`.
- [ ] **Step 5: Commit** (`feat(code): python -m Alpha_Code run/resume/status/smoke`)

### Task 10: Live runs (milestone 1 done-check)

Needs Nate on the Legion to install Ollama (a download). No API key and no Haiku run here: Haiku is tested only at production deployment on Aretlyx; `AnthropicCortex` is built and unit-tested with a fake client only.

- [ ] **Step 1: Nate installs Ollama and pulls candidates** (`ollama pull qwen2.5-coder:7b`, `ollama pull qwen3:8b`). Stop the llama-server cortex first if both don't fit in 8 GB.
- [ ] **Step 2: Smoke each candidate**: `.venv/Scripts/python -m Alpha_Code smoke --cortex local --model <name>` three times each. Pick the one with most PASS (tie: fewer steps). Set `ALPHA_CODE_LOCAL_MODEL` in `.env` to it.
- [ ] **Step 3: One real local job end to end** on a scratch copy of a small repo (e.g. a fresh clone of this repo): objective "Add a `--version` flag to `python -m Alpha_Code` that prints the package version", done `python -m Alpha_Code --version`. Then interrupt it once (Ctrl+C after a few steps) and `resume` it; it must finish with the same plan and decisions.
- [ ] **Step 4: Write results** into `docs/superpowers/plans/2026-11-05-alpha-code-v1-runtime.md` under a `## Results` heading (model picked, smoke PASS rates, local job steps); commit (`docs(code): live results for the runtime`).
