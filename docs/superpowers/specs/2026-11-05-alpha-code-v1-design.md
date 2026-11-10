# Alpha Code v1: a mind that codes (design)

**Date:** 2026-11-05
**Status:** draft for approval
**Branch:** `Alpha_Code` (a distro of Alpha; `main` stays the original mind)
**Builds on:** Phases 1-16 (GraphMemory, predictive coding, WorldModel, people, consolidation, 15-E goals, the Proof harness).

## 1. Why

Claude Code, Codex and Cursor are harnesses: a model plugs in and gets hands. The model is the whole intelligence, so on a long job it drifts from requirements stated early, forgets decisions it made, repeats investigations, makes changes that conflict with earlier work, needs a human to redirect it when something unexpected happens, and finishes pieces while losing the larger objective. Close the session and it is gone; tomorrow it is the same as today.

Alpha Code is the other way round. The plugged-in model is Alpha's **cortex**; Alpha is the rest of the brain (memory, goals, prediction, learning, a sense of what it has already done) and now also has hands. It keeps its own purpose, remembers instead of needing an infinite context, builds the tools it lacks, and gets better with every job. Nate's three decisions: **Alpha has cognitive authority** (no model, agent or tool replaces its decisions), **it learns continuously** (evaluated, reversible), **independence means growing capability** (it may always use outside intelligence).

v1's purpose is narrow: **Alpha Code can code**, and the Proof harness shows it beats the same model in a Claude-Code-style loop, with and without a self-managed memory, on a long multi-session job.

## 2. Goals, non-goals, anti-goals

**Goals (v1)**
1. A coding agent loop with Claude Code's proven shape and tool kinds, driven by Alpha.
2. Any model as cortex behind one interface: a local model through Ollama for development and free local proof runs, Claude Haiku 5.5 through the Anthropic API for paid validation, any OpenAI-compatible server (llama-server, Qwen 9B) as well.
3. A persistent objective with its constraints, held across sessions, that every step is checked against.
4. Typed working knowledge of a job (decisions, investigations, failures, procedures) that lasts beyond the context window.
5. Recovery on its own when a step fails or a prediction is wrong.
6. Tool creation: Alpha writes, tests, registers and reuses its own tools.
7. Plugins: tools and MCP servers can be added without touching the core.
8. Proof: new claims in `Proof/` that a bare loop and a self-memory loop cannot pass.

**Non-goals (v1)**: the Tauri desktop app; Aretlyx deployment and multi-tenant hosting; voice, vision, robots; training or fine-tuning the cortex's weights; replacing Alpha's chat mind (`Main.py` keeps working).

**Anti-goals** (failure even if it works)
- A strong model with a memory database attached, where Alpha itself never gets better.
- Alpha's organs turned into independent agents that bypass the cortex's decisions.
- Learning that can widen its own permissions.
- Competing on tool count. Execution only needs to match established agents; the cognition is the product.
- A cortex lock-in: swapping Claude for Qwen must keep Alpha's objectives, memories, tools and identity (performance may drop; Alpha must not become a different system).

## 3. Shape

```
User objective ─▶ Alpha (mind: memory, goals, people, prediction, learning, identity)
                    │  context for each step            ▲ experience of each step
                    ▼                                   │
                 Cortex (plugged-in model: Claude / GPT / Qwen)
                    │  proposed action (tool call)      ▲ observation
                    ▼                                   │
                 Alpha Code runtime (loop, tools, permissions, subagents, tool forge, plugins)
                    │                                   ▲
                    ▼                                   │
                 Environment (repo in a git worktree, shell, tests, web, MCP servers)
```

Code layout (new top-level package, Python, same conventions as the rest of the repo):

```
Alpha_Code/
  cortex/       model gateway: AnthropicCortex, OpenAICompatCortex (wraps RemoteLLM), one ToolCall interface
  loop/         the agent loop, steps, budgets, stop conditions
  tools/        built-in tools (file read/write/edit, glob, grep, shell, tests, web fetch, todo, subagent)
  forge/        tool creation lifecycle and the tool registry
  plugins/      plugin loader (Python entry points) and MCP client
  permissions/  the permission engine and modes
  job/          the job record: objective, constraints, decisions, investigations, failures, procedures
  experience/   step records and the bridge into Alpha's memory and learning
  __main__.py   `python -m Alpha_Code run "<objective>" --repo PATH`, `resume`, `status`
```

Why Python: the mind is Python (PyTorch, the embedder, SQLite, 730 tests) and the loop sits right next to it; the loop's time is spent waiting on the model, so language speed does not matter. Rust/TypeScript arrive later with the Tauri app and, if needed, a Rust sandbox runner. Tools Alpha writes run as subprocesses and may be in any language. The core talks to outside surfaces (Tauri, Aretlyx) over MCP / JSON-RPC, so no surface cares what the core is written in.

## 4. The loop

Claude Code's loop shape (gather context, act with a tool, verify, repeat), rebuilt from its public design (Agent SDK docs and observed behaviour), not from its source. Each step:

1. **Orient.** Build the cortex's context from the job record (objective, constraints, plan, open todos, recent decisions), Alpha's recall for this step (memories of similar work, known procedures, past failures on this repo), and the last observations. Context is assembled fresh each step from memory; the transcript is not the memory.
2. **Propose.** The cortex returns one or more tool calls plus, for each, a short **prediction** of what it expects ("tests pass", "file contains X", "command exits 0").
3. **Check.** Permission engine (§7); constraint check (does the action touch something a stated constraint forbids?); repeat check (has this exact investigation been done in this job? if so, Alpha hands back the earlier result instead).
4. **Act.** Run the tool in the job's worktree.
5. **Observe and judge.** Compare outcome with prediction. A match is quiet; a mismatch is a **surprise**: recorded, fed to Alpha's prediction learning, and counted.
6. **Replan.** On a surprise, the cortex must explain it and update the plan before the next action. After `ALPHA_CODE_SURPRISE_LIMIT` surprises on one subgoal, Alpha changes strategy (a fresh approach, a subagent to investigate, or a new tool) instead of retrying the same thing.
7. **Record.** The step goes into the job record and Alpha's memory as experience (§8).

Stop when the objective's done-criteria pass (tests named in the objective, or the cortex's claim confirmed by a check), when a budget runs out (`ALPHA_CODE_MAX_STEPS`, `ALPHA_CODE_MAX_USD`, `ALPHA_CODE_MAX_MINUTES`), or when it needs a human (a permission or a question it cannot settle). A stopped job can be resumed in a new process with nothing lost.

**Specialists (Alpha's subagents; Nate and Gemini, 2026-11-10).** Claude Code's subagents are disposable: a fresh context, a string back, nothing kept. Alpha's are specialised workers of one mind, like cortical areas sharing one hippocampus:
- *One shared state, not messages.* A specialist (investigator, test runner, reviewer, coder) reads the job record and Alpha's recall for its objective, and writes what it finds there as typed entries (investigation, failure, decision proposal) tagged `by=<specialist id>`, not as a chat reply. The parent and every later specialist read those entries; the specialist's final text is only a summary.
- *Provenance before trust.* What a specialist writes enters the job's working layer as unverified. It becomes reliable when a tool result confirms it (a test run, a file read, an exit code) or the parent accepts it, and only reliable entries are replayed into Alpha's lasting memory at consolidation. This is the source-monitoring rule Phase 16 needed for dreams: an agent's guess must never come back later as a fact.
- *A track record per specialty.* Each specialty keeps its own outcome statistics (the §8 predictor, keyed by specialty); Alpha uses them to decide when to delegate, to which specialty, and on which cortex (a small fast model for scanning, a stronger one for design), since any specialist can run on any plugged-in model.
- *Errors are prediction errors.* A specialist's failure is a surprise for its specialty, handled as in steps 5-6; Alpha may then narrow its instructions or tools and try again. It may never widen a specialist's tools or permissions beyond the parent job's (§7).
- *The resting ground.* A finished specialist is parked with what it learned (procedures and failures it confirmed, its track record); "waking" one for a similar subgoal starts a fresh loop seeded from that, so experience carries over without keeping a process alive.
- Bounded as before: one objective, a tool subset, a step budget, an expected output; it never acts on the job's files unless the parent gives it write tools in the parent's own worktree.

## 5. The job record (what Claude Code keeps in its context window, Alpha keeps here)

Per job, `state/jobs/<id>/` (SQLite + JSON). A real job uses Alpha's live state (the point is that Alpha itself learns); Proof trials and tests run in a sandboxed `ALPHA_STATE_DIR` as today:

| Kind | What | Used for |
|---|---|---|
| objective | the goal in the user's words, done-criteria | every step's orientation; the final check |
| constraint | requirements stated once ("don't change the public API", "LF line endings") | checked before each action; quoted to the cortex each step |
| plan | ordered subgoals with status | orientation, progress |
| decision | what was chosen and why, with the step it came from | "forgets earlier decisions" |
| investigation | a question asked and its answer (a file read, a grep, a test run) keyed by what was asked | "repeats investigations" |
| failure | what failed, the error, what was tried | recovery; not repeating a dead end |
| procedure | a sequence that worked ("run tests with `.venv/Scripts/python -m pytest -q`") | reuse across jobs |

Each entry carries status: reliable, outdated (superseded, kept with the conditions it held under, as Alpha's stale marking does today) or contradicted. Constraints and the objective are never trimmed from context; everything else is recalled by relevance.

## 6. Tools, the forge and plugins

**Built-in tools (v1):** read, write, edit (exact replace), glob, grep, shell (with timeout), run tests, web fetch, todo, spawn subagent, ask the user. Same contracts as Claude Code's equivalents where they exist, so cortex models trained on that style use them well.

**The forge (tool creation).** When the cortex says no tool fits (or Alpha notices the same multi-step sequence three times), it may propose a tool: name, purpose, inputs/outputs, the code, and tests. Lifecycle: write → run its tests in a scratch dir under `sandbox` permissions → Alpha judges (tests pass, it did what the proposal said on a real call) → register with a version in `state/tools/` → use. Each later use is scored; a tool that keeps failing is retired; an improved version replaces the old one only if it passes the old one's tests. A new tool's permissions are the narrowest that its proposal needs and never wider than the job's.

**Plugins.** A plugin is a Python package exposing tools through an entry point, or an MCP server (stdio or HTTP) listed in `.env` / a plugin manifest. Plugin tools go through the same permission engine. Aretlyx's MCP server is the first real plugin.

## 7. Permissions (explicit, never learned)

Modes like Claude Code's: `plan` (read-only), `default` (asks before writes outside the worktree and before shell commands not on an allow-list), `accept-edits` (edits in the worktree without asking). Every job runs in its own git worktree on its own branch; nothing touches the user's checkout or `main`. Never without a human yes: pushing, deleting outside the worktree, network writes, spending past the budget, installing packages. Checked at execution time, every call. Learning may make Alpha prefer an action; it can never make an action allowed.

## 8. How Alpha learns from a job (remembering ≠ changing)

Two separate operations:

- **Remember** (every step, cheap): the step's experience is written to GraphMemory with `source="lived"` and the job as origin; procedures, failures and decisions also go to the job record. This already exists in Alpha; Alpha Code only writes to it.
- **Change** (gated): what alters future behaviour.
  1. *Prediction:* surprises train a small outcome predictor (action kind × context features → success), the coding counterpart of the WorldModel's forward model, with the existing held-out split. Its predictions feed step 3 of the loop ("this kind of edit has failed here before").
  2. *Procedures and tools:* promoted only after they work again on a later step or job.
  3. *Strategy:* which approach (direct edit, investigate first, subagent, new tool) pays off for which kind of subgoal, learned like the reasoning policy already is (a learned arm over a prior), including which specialty and which cortex to delegate to.
  4. *Consolidation:* after a session ends, sleep replays its steps and its specialists' traces (Phase 15-D's replay), promotes what was confirmed into procedures and lasting facts, and leaves the unconfirmed as remembered episodes only.

A change is promoted only if it does not make the held-out set worse, and every promoted change records where it came from and can be rolled back (`python -m Alpha_Code learned --rollback <id>`). An outcome that succeeded once by accident, or rested on a model's unverified claim, is remembered but does not change anything until it repeats.

## 8b. Alpha in the loop

Alpha Code builds one `Brain(background=False)` per process and uses its organs directly (memory recall and writing, people, goals, the predictor, identity); it does not chat through `think_and_reply`. The cortex's system prompt for a coding step is a coding prompt in Alpha's name (`System_MSG/alpha_code.yaml`, every fixed instruction there as with the other prompts); Alpha's persona shapes only its reports to the user. Who gave the objective is the people organ's current person, so a job belongs to that person. While a job runs, Alpha's chat (`Main.py`) still works in another process; both share state through SQLite as today.

Shell on Windows: Git Bash when present, else PowerShell; the tool reports which.

## 9. The cortex interface

`Cortex.step(system, messages, tools) -> {text, tool_calls[], usage}` with a tool-call schema shared by both backends. `AnthropicCortex` uses the official `anthropic` Python SDK, Messages API with tool use (key `ALPHA_CODE_ANTHROPIC_API_KEY` in `.env.local`; model `ALPHA_CODE_MODEL`, default `claude-haiku-5-5`, at $0.10 / $0.50 per million input / output tokens; a stable system prompt and tool list first so prompt caching cuts repeated input). `OpenAICompatCortex` speaks the OpenAI chat-completions API with function calling: Ollama at `http://127.0.0.1:11434/v1` by default (`ALPHA_CODE_LOCAL_URL`, `ALPHA_CODE_LOCAL_MODEL`), or the existing llama-server. Every call logs tokens and cost; a job stops at `ALPHA_CODE_MAX_USD`. Nothing above the cortex layer knows which provider is plugged in.

**Two tiers of running.**
- *Development and local proof (free):* Ollama on the Legion (RTX 4060, 8 GB). The builder picks the model with a short tool-calling smoke test (it must emit valid tool calls and edit a file correctly); candidates that fit 8 GB at Q4 include a 7-8B coder or general model such as Qwen2.5-Coder 7B or Qwen3 8B. Every claim runs here first, at any trial count.
- *Validation (paid):* Claude Haiku 5.5, only once everything is built and Alpha Code is being deployed to production on Aretlyx (Nate, 2026-11-05: no API key or Haiku before then). A hard spend cap for the whole validation, `ALPHA_PROOF_MAX_USD` = 25: the runner sums real cost from each response's usage and refuses to start a trial that its per-trial estimate would push past the cap, and writes what it got through.

## 10. Proof

New claims in `Proof/` (same rules: randomised, invented names where possible, exact judging, paired McNemar). Contestants:

| | contestant |
|---|---|
| A | `loop`: the same cortex in the same agent loop and tools, transcript only (a Claude-Code-like baseline) |
| B | `notes`: A plus a notes file the model reads and writes itself (an OpenClaw-style self-managed memory) |
| C | `alpha_code`: the full system |
| D | `alpha_code` after a prior similar job (the learning test) |

Claims (each a generated repo task in a scratch git repo, run across 3 sessions with a restart between, constraints stated only in session 1):
- **holds**: a constraint stated once is still respected in session 3 (judged by a check script: e.g. no edit to a named file, an API signature unchanged).
- **decided**: a decision taken in session 1 (a name, a format) is followed in session 3 without being restated.
- **recovers**: a planted failure (a flaky dependency, a wrong path) is worked around without a human message.
- **finishes**: the done-criteria tests pass at the end.
- **grows** (D vs C): the second similar job uses fewer steps, fewer surprises and lower cost.
- **swaps**: the same job resumed with Qwen as cortex keeps its objective, constraints and decisions (judged on the job record, not code quality).

Also measured, not judged: human interventions, repeated investigations, steps, cost.

**Budget.** At Haiku prices a 100-step job with ~15K input and ~800 output tokens per step costs about $0.20 before caching. Validation: 6 trials per claim (6:0 is the fewest wins that can reach p < 0.05), contestants A, B, C on holds/decided/recovers/finishes plus D on grows and the Qwen resume on swaps, each job capped at `ALPHA_CODE_MAX_USD` = 0.15 in validation: about 6 x (4 x 3 + 2) x 0.15 = $12.60 at the caps, leaving room under $25 for a rerun. Local Ollama runs carry no cost and can run more trials.

## 11. Milestones

1. Cortex interface + loop + built-in tools + permissions + worktree; one job runs end to end with the local Ollama cortex (`python -m Alpha_Code run`). Haiku runs only at production deployment.
2. Job record and resume across processes; the loop reads its context from it.
3. Experience into Alpha's memory; recall feeds orientation.
4. Proof contestants A/B/C and claims holds/decided/finishes.
5. Prediction, surprise handling and recovery; claim recovers.
6. The forge and plugins (MCP client; Aretlyx as first plugin).
7. Gated learning and rollback; claims grows and swaps.
8. First real job: a bounded task on this repo, chosen by Nate, done across sessions with the requirements stated once.

## 12. Calls made by Claude (check these)

- Package name `Alpha_Code/` inside this repo on branch `Alpha_Code`, not a separate repo.
- Cortex: Ollama locally for development; Claude Haiku 5.5 for paid validation (Nate's call: under $25, Haiku); Sonnet or Opus switched in later for pre-production testing once deployed, to see how Alpha and Alpha Code act with a frontier model plugged in.
- Jobs always run in a git worktree on a new branch; nothing is ever pushed by Alpha Code in v1.
- Tool creation triggers on the cortex saying no tool fits, or the same sequence seen three times.
- The OpenClaw-style baseline is a notes file the model manages, as its documented memory works; not OpenClaw itself.
- Budgets default to 200 steps, $5 and 60 minutes per job (all in `.env`).
- In v1 Alpha may *propose* a job it noticed the need for (shown the next time the person talks to it); it never starts one unasked. Starting on its own comes after the permission engine has a track record.
- Every tunable is a `Core.config.setting("ALPHA_CODE_...")` in `.env`; the API key lives in `.env.local` and is never printed.

## 13. Left to the builder

The exact tool-call schema; the outcome predictor's features; how relevance-recall ranks job-record entries; plugin manifest format; scratch-repo task generators for the claims; the CLI's output format.
