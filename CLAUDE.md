# Working on Herzian Code (by Zashiron)

The product was renamed from Alpha Code to **Herzian Code**; the package is `herzian/` (was `Alpha_Code/`). The LLM is the cognitive authority; AlphaMind supports it. Herzian's settings are `HERZIAN_*` (they were `ALPHA_AC_*`/`ALPHA_CODE_*`; old names are still read for one release); shared mind settings stay `ALPHA_*`. Live state stays in `state/alpha_code/`. Plan: `docs/superpowers/specs/2026-12-01-herzian-code-redesign-design.md`.

Notes for Claude sessions on any machine (loaded automatically from the repo root).

## How the user wants to work
- **Keep output terse.** No running commentary between steps. Implement, batch tool calls, then report a few bullets: what changed and anything that failed. (The user once stopped a long task with "dont talk to much ... just implement".)

## Conventions
- **Every tunable lives in `.env`.** Thresholds, rates, intervals, sizes, token budgets, temperatures, model settings, host/port: declare each one as a module-level constant with `Core.config.setting("HERZIAN_...", default, "one-line doc")` (`ALPHA_...` for shared mind settings), never a bare literal. State file names stay in code.
  - After adding one, run `python -m Core.config sync`, which appends it to `.env` (a test checks `.env` holds every setting; `.env.example` was retired).
  - Tests run with `ALPHA_ENV_FILE=none` (root `conftest.py`), so they always see the code defaults.
- **`.env` and `state/` are committed.** The user says they are not confidential. Only SQLite `-wal`/`-shm` files, temp files and `state/.alpha.lock` stay ignored. Checkpoint the SQLite WALs before committing state.
- **Per-machine values go in `.env.local`** (it overrides the shared `.env`): the cortex backend (`ALPHA_LLM_BACKEND=remote`, `ALPHA_LLM_URL`), the API key `ALPHA_LLM_API_KEY`, and `ALPHA_LLM_GPU_LAYERS` (`-1` only where llama-cpp-python is a CUDA build, else `0`). `.env.local` is gitignored (since the 2026-12-02 repo split; the key was stripped from history): never commit it, never print the key in chat.
- **One machine, the Legion** (RTX 4060, 8 GB): it serves the cortex with `python -m tools.cortex_server` (llama-server, Qwen3.5-9B) and runs the mind with `ALPHA_LLM_BACKEND=remote` pointed at that server, so the GPU never holds a second model. The Dell is no longer used. See the README's "The machine" section.
- **Line endings are LF.** On Windows, Python's text-mode writes produce CRLF. Pass `newline="\n"` when rewriting source files, and check `git diff --stat` for whole-file rewrites before committing.
- **Never touch live `state/` from tests or tools.** `Proof` sandboxes every trial through `ALPHA_STATE_DIR`.

## Useful commands
- Run Herzian Code's backend: `.venv/Scripts/python -m herzian` (the desktop app in `desktop/` talks to it).
- Fast tests: `.venv/Scripts/python -m pytest -q`
- Proof (cortex up): `.venv/Scripts/python -m herzian.proof` (the legacy `Proof/` package was retired in P1).
- Tool-use eval of the configured model: `.venv/Scripts/python -m herzian.instruments.profiles eval`.

Design docs: `docs/superpowers/specs/` and `docs/superpowers/plans/`; the current plan is the Herzian redesign spec (2026-12-01).

Retired in P1: `Core/Alpha.py`, `Core/mind.py`, `Main.py`, `Proof/`, and the Emotion, Executive, Language, Motivation and Self drives. `Memory_Drive` stays. Jobs use operational signals (`herzian/organs/signals.py`: Health, Risk, Regulation) and `organs/evaluation.py` (Reward).
