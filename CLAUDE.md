# Working on Alpha

Notes for Claude sessions on any machine (loaded automatically from the repo root).

## How the user wants to work
- **Keep output terse.** No running commentary between steps. Implement, batch tool calls, then report a few bullets: what changed and anything that failed. (The user once stopped a long task with "dont talk to much ... just implement".)

## Conventions
- **Every tunable lives in `.env`.** Thresholds, rates, intervals, sizes, token budgets, temperatures, model settings, host/port: declare each one as a module-level constant with `Core.config.setting("ALPHA_...", default, "one-line doc")`, never a bare literal. State file names stay in code.
  - After adding one, run `python -m Core.config example`, which regenerates `.env.example` (a test enforces it), and `python -m Core.config sync`, which appends it to `.env`.
  - Tests run with `ALPHA_ENV_FILE=none` (root `conftest.py`), so they always see the code defaults.
- **`.env` and `state/` are committed.** The user says they are not confidential. Only SQLite `-wal`/`-shm` files, temp files and `state/.alpha.lock` stay ignored. Checkpoint the SQLite WALs before committing state.
- **`ALPHA_LLM_GPU_LAYERS` is per machine.** Use `-1` or a layer count only where llama-cpp-python is a CUDA build (`llama_cpp.llama_supports_gpu_offload()` is True); use `0` otherwise.
- **Line endings are LF.** On Windows, Python's text-mode writes produce CRLF. Pass `newline="\n"` when rewriting source files, and check `git diff --stat` for whole-file rewrites before committing.
- **Never touch live `state/` from tests or tools.** The Proving Ground sandboxes every run through `ALPHA_STATE_DIR`.

## Useful commands
- Run everything: `.venv/Scripts/python Main.py` (chat at `/`, Mind Console at `/console`). The console's Library tab lists every command.
- Fast tests: `.venv/Scripts/python -m pytest -q`
- Baseline scorecard: `.venv/Scripts/python -m ProvingGround run --tier smoke --notes baseline`

Design docs: `docs/superpowers/specs/` and `docs/superpowers/plans/` (latest is Phase 7.5).
