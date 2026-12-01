# Herzian Code by Zashiron — Definitive Redesign Specification

Date: 2026-12-01. Supersedes the direction in `2026-11-05-alpha-code-v1-design.md` and
`2026-11-10-alpha-code-backend-design.md` where they conflict.

This merges two external reviews of the Alpha Code repository (review A: "Complete Harness
Assessment"; review B: the Herzian follow-up) with the owner's decisions, and checks every
code claim against the source. Where a review was wrong or imprecise, section 2 says so and
the spec follows the code.

---

## 0. Settled decisions

| Topic | Decision |
|---|---|
| Name | **Herzian Code by Zashiron** (was Alpha Code). |
| Cognitive authority | **The connected LLM.** It understands the request, reasons, writes the code, directs the work. |
| AlphaMind | Cognitive *support*: gives the LLM the eight services in §3.3 (what to do, which resources, whether a model is needed, which model, evaluate, authorize, observe, update). It never competes with the LLM and is not a mandatory hop on every tool call. |
| Harness | Executes, enforces permissions, schedules, persists. Enforces policy independently of AlphaMind. |
| Internal models | Herzian runs its own small specialist models (and non-model algorithms) so the primary LLM's context is spent only on the user's work. |
| Routing | Three levels: capability → model → execution. Plus an interaction router (chat vs work). |
| Internal communication | Typed, structured, in-process by default. Text exists only at the LLM boundary, and only what the LLM pulls or needs. |
| Knowledge | Ontology layered over GraphMemory, episodic and procedural memory. |
| Execution | Persistent jobs that continue on their own until done; no "Keep working" button. Stop only for a real blocker, an authorization, a budget limit, or the user. |
| Background work | One durable task system; everything that runs shows up in it. |
| Testing | Risk- and change-aware verification. No tests for chat or read-only work. |
| Sessions | Long (hours to days), resumable, model-swappable. |
| Legacy drives | Emotion and Motivation retired; Language retired into the provider layer; Executive and Self consolidated; Memory kept and advanced. |

Review A's general direction (one architecture, universal instruments and environments, real
agent orchestration, persistent learning, transactional reliability, stronger evaluation) is
adopted in full. Review A's one point that the owner reversed: A said *Alpha* must own
execution; in Herzian Code the *LLM* owns it and AlphaMind serves it.

---

## 1. Roles

| System | Responsibility |
|---|---|
| Primary LLM (Claude, GPT, Gemini, Qwen, any GGUF...) | Authority: reasoning, code, decisions, task direction. |
| AlphaMind services | Memory, ontology, retrieval, prediction, evaluation, routing advice, learning. Answers questions; does not take over. |
| Herzian harness | Tools, instruments, environments, permissions, jobs, scheduling, journal, recovery. |
| Internal specialist models | Classification, extraction, embeddings, reranking, tool shortlisting, summarization, review. Never the user's primary model. |
| Agents | Workers the LLM dispatches, each with its own isolated context and workspace. |

AlphaMind is what makes Herzian different from other harnesses. In other future AlphaMind
products the authority relationship may differ; this spec fixes it only for Herzian Code.

---

## 2. Verified findings

Each claim from either review, checked against the code.

### 2.1 Claims confirmed

| # | Finding | Evidence |
|---|---|---|
| F1 | **Two minds run at once.** `server/engine.py` builds `Core.mind.AlphaMind` (GraphMemory, CognitiveLoop, WorldModel, ValueSystem, GoalTree, Affect) while `core/process.py` runs its own organs (its own Affect, Arousal, Drives, WorldModel, Goals). Two affects, two world models, two goal systems, two learning paths. | `server/engine.py:3-14,84-88`; `core/process.py:196-201` |
| F2 | **Every message is a coding job.** A session message with no live run calls `start()`, which builds an `ObjectiveProcess` with a hard-coded `Criterion("tests", "the tests pass", "pytest")`. There is no intent router. The only plain-chat path is the separate side-chat panel. | `server/session.py:324-325,462-474,486` |
| F3 | **Unnecessary tests — worse than review B said.** Per message: baseline full suite before work (`process.py:569-570`); again inside the keep-alive check, because `Goals.check(ws)` with no `final` calls `ws.run_tests()` (`process.py:612`, `organs/executive.py:33-35`); again as the final run (`process.py:621`); plus any `run_tests` the model calls, and `check_criteria` runs the full suite again (`process.py:273`). Up to three automatic full-suite runs for "explain this function". | as cited |
| F4 | **Why work "stops" and shows Keep working.** (a) `_loop` returns the moment the model replies without a tool call (`process.py:425-428`), so one prose reply ends the job. (b) Caps: 40 steps / 400k tokens / 60 min per session objective (`server/session.py:22-24`); 8 steps outside sessions (`process.py:49`). (c) The review pass and the keep-alive pass share the *same* step cap, not extra budget (`process.py:601,611`). (d) Continuation is decided by `Drives.keep_alive`, an economy formula (`organs/motivation.py:45-48`), and only when the drives organ is on. (e) Any failing criterion ends in status `review` (`server/session.py:376`) — and because of F2, a repo with no passing tests *always* ends in review. The "Keep working" button only appears on done/review and only focuses the text box (`desktop/src/session/SessionView.tsx:38`). | as cited |
| F5 | **Delegation blocks.** `delegate` and `spawn_subagent` call `fut.result()` (`process.py:300,314`). `deploy_agent` is async, but every agent receives the **same `ToolContext`** (`process.py:297,311,332`) — shared workspace, gate, background procs. | as cited |
| F6 | **Implicit bypass permissions.** If no gate is passed, `ObjectiveProcess` creates `PermissionGate(mode="bypass")` (`process.py:180-182`). | as cited |
| F7 | **Background tasks assembled at query time.** `_tasks()` rebuilds the list from live sessions, background procs and pool runs on each call; sessions appear only while running/waiting; nothing durable (`server/backend.py:1020-1051`). | as cited |
| F8 | **World model is repo-only.** Imports, dependencies, mutable state, test impact. | `organs/world.py` |
| F9 | **Learning is end-of-task text.** Plasticity forms a textual lesson via the internal model after the objective (`process.py:653`, `organs/plasticity.py:198,230`); lessons come back as prompt text. | as cited |
| F10 | **Contract and journal are the best foundations.** `contract.py` (Objective, Action, Observation, Outcome, Permission, PlanStep, TaskState, Event); `journal.py` write-ahead action log with uncertain-state detection. | `herzian/contract.py`, `herzian/journal.py` |
| F11 | **Large orchestration files.** `Core/Alpha.py` 1808 lines, `server/backend.py` 1687, `instruments/tools.py` 1004, `core/process.py` 700. | `wc -l` |
| F12 | **Two proof systems.** `Proof/` and `herzian/proof/`. | tree |
| F13 | **No ontology exists.** GraphMemory has concepts, links, activation, provenance and embeddings, but no type system. | `Memory_Drive/GraphMemory/` |

### 2.2 Claims corrected

| Review claim | What the code actually shows | Consequence for the design |
|---|---|---|
| B: "Organs communicate with each other via text." | Organs already call each other as Python objects. Only **Plasticity** asks a model for text (`plasticity.py:198`). The real waste is **organ → LLM**: organ output is rendered as prose and *pushed* into the cortex's context every run — coder prompt + lesson block + project constraints + 6000 chars of history + app guide + settings guidance + skill guidance + engine recall (`session.py:332-334`, `process.py:589-594`), then the review prompt + foresight + strategy text (`process.py:604-608`), then "the objective is not met, continue" (`process.py:614`). | The Cognitive Data Fabric (§3.5) is still right, but its main job is **to stop pushing prose into the LLM** and switch to pull-on-demand, budgeted, structured context. Organ↔organ speed is secondary. |
| B: "Models can't use the harness because there's no tool-call normalization." | `instruments/cortex.py` already normalizes OpenAI / Anthropic / Google formats and recovers text tool calls (`<tool_call>` and gpt-oss harmony, `cortex.py:131-235`). Tools are deferred: only `core=True` tools are loaded, the rest via search (`tools.py:923,937,947`). | What is missing is **per-model capability profiles**, a measured tool-use eval per model, smaller/cleaner system prompts, and tool shortlisting by an internal model — not a first normalization layer. |
| A: "Alpha must own the execution process." | Owner decision: the LLM owns it. | AlphaMind's eight capabilities become *services the LLM calls or that run beside it* (§3.3). |
| B: Language_Drive can simply be retired. | `instruments/cortex.py:23` imports `Language_Drive.LLMRunner.remote` (API key, URL, timeout). | Move those into the provider layer before deleting the folder. |
| B: Emotion's affect "is used in appraisal". | True, and in two places: `organs/emotion.py` (new) *and* `Emotion_Drive` via `engine.py` / `Core/mind.py`. | Both go; replace with operational signals (risk, confidence, uncertainty, execution health). |

### 2.3 Security note

`.env` and `.env.local` are committed by owner choice (private repo), but the repository was
uploaded as a ZIP to a third-party service. `.env.local` holds the cortex API key. **Rotate
that key.** Going forward: keep `.env` (shared defaults, no secrets) committed; move secrets to
an uncommitted `.env.secrets` (or the OS keychain via `instruments/keys.py`) and never include
it in exports.

---

## 3. Target architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ 01 Interaction layer      chat ⇄ work router, sessions, UI events            │
├──────────────────────────────────────────────────────────────────────────────┤
│ 02 Primary LLM interface  provider adapters, capability profiles, streaming, │
│                           tool-call normalization, context budget            │
├───────────────────────────────┬──────────────────────────────────────────────┤
│ 03 AlphaMind services         │ 04 Model intelligence                        │
│   ontology · memory · recall  │   capability router → model router →        │
│   prediction · evaluation     │   execution router; specialist models;       │
│   learning · routing advice   │   runtime/resource manager                   │
├───────────────────────────────┴──────────────────────────────────────────────┤
│ 10 Cognitive Data Fabric  typed records · shared state · event bus ·         │
│                           graph refs · numeric signals · event log           │
├──────────────────────┬───────────────────────┬───────────────────────────────┤
│ 05 Agent orchestration│ 06 Instrument system │ 07 Environment system         │
│   workers, task graph,│   tools, skills, MCP,│   filesystem, terminal, git,  │
│   isolation, verify   │   APIs, registry     │   browser, CAD, sim, remote   │
├──────────────────────┴───────────────────────┴───────────────────────────────┤
│ 08 Persistent job orchestrator  jobs, checkpoints, continuation, recovery    │
├──────────────────────────────────────────────────────────────────────────────┤
│ 09 Verification & reliability   risk-based tests, permissions, journal,      │
│                                 transactions, audit, isolation               │
└──────────────────────────────────────────────────────────────────────────────┘
```

Independence rules (from review A, kept as acceptance criteria):
- Changing the primary LLM changes nothing in the harness or AlphaMind.
- Adding Blender/FreeCAD/ROS adds an environment adapter, not core code.
- Adding an MCP server or instrument needs no change to the execution engine.
- Adding an agent profile needs no change to orchestration.
- Improving memory does not touch instrument interfaces.
- With the primary LLM unavailable, Herzian still answers status, memory and task queries.

### 3.1 Interaction router (01)

Decides per message: **chat**, **investigate** (read-only work: explain, diagnose, search),
**plan**, or **execute**. Context-aware, not keyword-based:

| Message | Mode |
|---|---|
| "Let's discuss how to improve auth." | chat |
| "Why did the implementation fail?" | investigate (read tools, no job, no tests) |
| "Implement the approach we just discussed." | execute (job) |
| "Fix the failure." | execute |

- Implemented by a small classifier (internal model or a trained lightweight classifier over
  embeddings + the last few turns), with the primary LLM able to escalate: chat mode gives the
  LLM a `start_job` tool, so a misrouted message becomes a job in one call.
- Chat and investigate share the same LLM, memory and ontology; only execute creates a job,
  a workspace snapshot, a journal and verification.
- Replaces: `Session.send` → `start()` for every message (F2) and the separate side-chat.

### 3.2 Primary LLM interface (02)

Keep `instruments/cortex.py` adapters. Add:
- **Model capability profile** per connected model: native tool calls (y/n), parallel calls,
  max tools it handles well, context window, structured-output support, vision, measured
  tool-call accuracy. Stored, updated from real runs.
- **Tool-use eval** (`herzian eval tools --model X`): a fixed suite that measures whether a model
  calls the right tool with valid arguments. The profile is filled from it.
- **Prompt diet**: one short system prompt per mode. Everything else is pulled (§3.5).
- **Tool shortlisting**: an internal model or embedding match picks the 8–15 tools relevant to
  the current step; the rest stay searchable (extends today's deferred loading).
- Retry/fallback across models on provider errors; streaming everywhere.

### 3.3 AlphaMind services (03)

The eight capabilities, recast as services the LLM uses (owner's list):

| # | Capability | How it serves the LLM | Mechanism (non-text where possible) |
|---|---|---|---|
| 1 | Determine what needs to happen | Proposes a task graph and acceptance criteria for a job; LLM accepts or edits. | Procedural memory + episodes of similar jobs; ontology of the request. |
| 2 | Select cognitive & operational resources | Suggests tools, skills, agents, environments for each step. | Instrument registry + learned success rates. |
| 3 | Decide whether a model is necessary | Answers deterministic sub-questions itself (grep, AST, dependency graph, test map, git). | Capability router (§3.4). |
| 4 | Select the model or specialist | Picks the internal model for side work. | Model router (§3.4). |
| 5 | Evaluate the proposed action | Risk score and predicted effects before an edit or command. | World model + ontology + past failures. Advisory, except where policy says block. |
| 6 | Authorize execution | Feeds risk into the harness permission gate; the gate decides. | Policy, not AlphaMind opinion. |
| 7 | Observe the actual result | Classifies tool output into structured observations (pass/fail/partial/unexpected). | Parsers first, internal model second. |
| 8 | Update understanding & future behaviour | Records prediction error, updates strategy values, procedures, routing stats, ontology. | Continuous learning (§3.10). |

AlphaMind is **not** a mandatory hop: the LLM calls tools directly. AlphaMind runs beside the
loop (event subscriber on the fabric) and is consulted through tools (`recall`, `predict`,
`assess_risk`, `suggest_plan`, `what_changed`) or injected only when a signal crosses a
threshold (e.g. "this edit touches a file that broke 3 times before").

### 3.4 Model intelligence (04)

Three routers:
1. **Capability router** — what kind of operation: deterministic code, retrieval, classification,
   extraction, summarization, review, reasoning, perception.
2. **Model router** — best available model for that capability (quality, latency, cost history).
3. **Execution router** — where it runs: GPU, CPU, remote, or no model at all.

Specialist roles (capability categories, not mandatory separate models):

| Role | Candidates (researched 2026-12-01; vendor numbers unless noted) | Approx. size |
|---|---|---|
| Intent (chat / investigate / plan / execute) | Needle 3 embeddings + small head, or a DeBERTa/DistilBERT-class classifier fine-tuned on our own labeled turns (Switchcraft shows a 66M DistilBERT router works) | 8–30 MB / ~70–150 MB |
| Tool shortlisting & argument filling | Needle 3 (Cactus, Apache-2.0, 29M–121M params at 2–20 layers, tool calling + extraction + embeddings); FunctionGemma 270M; LFM2.5-230M/350M (LFM license, not OSI) | 8–29 MB / ~200 MB / ~250–400 MB |
| Structured extraction (tool output → typed observation, memory facts) | LFM2.5-230M/350M; Needle 3; NuExtract 2.0 2B for hard cases | 250 MB–1.5 GB |
| Code embeddings | jina-code-embeddings-0.5b (CC-BY-NC — check licence) or Qwen3-Embedding-0.6B (Apache-2.0); replaces all-MiniLM-L6-v2 for code | ~0.5–0.6 GB at Q8 |
| Reranking | Qwen3-Reranker-0.6B | ~0.6 GB at Q8 |
| Fast apply (merge an LLM's edit sketch into a file) | FastEdit 1.7B (open), Morph Fast Apply (hosted) | ~1–1.2 GB Q4 / remote |
| Summarization / compaction | Qwen3.5-0.8B-class or LFM2.5-350M | 0.3–0.6 GB |
| Verification / patch review | Aletheia 1.5B-class verifier, or the primary LLM with a fixed rubric | ~1 GB Q4 |
| Code intelligence | Tree-sitter/AST, ripgrep, import graph — deterministic, no model | 0 |
| Perception | Vision-capable model when present | varies |

Every candidate is adopted only after it passes our own eval on Herzian data (router accuracy,
tool-call validity, extraction F1); published numbers are mostly vendor-reported.

**Hardware (corrected):** specialists do **not** need to live on the CPU. The Legion's 8 GB GPU
holds Qwen3.5-9B Q4_K_M (~5.6 GB) with `ALPHA_CORTEX_CONTEXT=8192`, leaving roughly 1.5–2 GB.
A GPU-resident specialist tier fits in that: e.g. Needle 3 (≤ 29 MB) + LFM2.5-350M (~0.4 GB) +
Qwen3-Embedding-0.6B (~0.6 GB) ≈ 1 GB. Placement rule for the execution router: tiny models
(< ~50 MB) can run anywhere, including CPU, at negligible cost; the GPU tier is budgeted from
measured free VRAM; anything that does not fit goes to CPU or remote; never a second large model
on the GPU. When the primary LLM is remote (Claude/GPT), the whole GPU is free for specialists.

**Also found:** the cortex runs with an **8,192-token context**. With the prose pushed into
every prompt (§2.2), that is a direct cause of "runs out of context fast". Raising it (KV-cache
quantization, q8/q4 KV) trades against the specialist VRAM budget; the runtime manager owns
that trade.

**Decision (2026-12-01): Needle 3 is the first specialist**, used for P0.2 (interaction router)
and P0.5 (tool shortlisting). Integration facts from the Cactus docs:

| Fact | Design consequence |
|---|---|
| Runs on the Cactus engine (`pip install cactus-compute`, import `cactus`), weights `needle3.cact`; Windows x86-64 supported; no documented CUDA inference | Runs on CPU in-process; at 29 MB that is cheap and leaves the GPU to the cortex. Wrapped behind an `InternalSpecialist` interface so a GPU or other model can replace it. |
| Reads the whole toolset in its prompt; docs advise **≤ 5 tools** | Never give it the 74-tool catalog. Router = 4 pseudo-tools (`chat`, `investigate`, `plan`, `execute`). Shortlisting = two stages: embedding retrieval over tool descriptions picks ≤ 5 groups/tools, Needle chooses among them. |
| Output is JSON: `type` call/respond, `function_calls`, `confidence`; off-topic → `[]` | `[]` or low confidence → fall back to the primary LLM's own choice (router falls back to *investigate*, never *execute*). |
| ~1024-token attention window | Feed only the new message + last 2–3 turns, truncated. |
| `agent.embed(text)` gives a normalized vector (dim likely 768, unconfirmed) | Usable for semantic routing; code retrieval still uses a code embedder (P1). |
| `cactus.extract(text, schema, strict=True)` with Pydantic schemas | Candidate for tool-output → typed observation in the fabric. |
| LoRA fine-tune locally (`cactus finetune data.jsonl`, `cactus build --lora … --layers N`); data JSONL `{query, tools, answers, reasoning}`, include `answers: []` negatives | Herzian's labeled routing set doubles as fine-tune data; local fine-tunes lose the confidence head, so threshold on our own eval instead. |
| Apache-2.0; engine fetched on first use; sends telemetry unless `CACTUS_TELEMETRY=0` | Set `CACTUS_TELEMETRY=0` and `HF_HUB_OFFLINE=1` after first fetch; pin the engine version (`.cact` is tied to it); `cactus-compute` added to `requirements.txt`. |

**Measured 2026-12-01 (P0 build):** zero-shot Needle 3 tool-calling routed 3 of 9 probe messages
correctly with confidence 0.07–0.31, so it is not used as a router zero-shot. Built instead
(`herzian/core/router.py`): rules first, then a nearest-neighbour vote over Needle 3
embeddings (dim 3072) of `router_data.jsonl` (138 labelled messages). Leave-one-out: rules 92%,
Needle vote alone 62%, combined 92% four-way; **work-vs-talk 100%**. All remaining errors are
chat↔investigate, which cost nothing because both lanes get the same read-only tools. The vote
loads only after `warm()`, so no message waits on Needle's ~16 s boot. Next step for Needle:
LoRA fine-tune on the labelled set (`cactus finetune`) and re-measure.

Acceptance before relying on it: ≥ 95% router accuracy on a 200-message labeled Herzian set, and
tool-shortlist recall@5 ≥ 95% against the tools the primary LLM actually used in recorded sessions.

Runtime manager: discovery, registration, health, load/unload, batching, latency/quality
history, fallback. User can override any role's model in Settings.

### 3.5 Cognitive Data Fabric (10)

Purpose (corrected per §2.2): keep internal state structured, and **send the LLM only what it
needs, when it needs it**.

| Mechanism | Use |
|---|---|
| Typed records (dataclasses on `contract.py` types) | All organ inputs/outputs. No prose between organs. |
| Shared state store (in-process, SQLite-backed) | Current job state, working memory, signals. |
| Event bus (in-process pub/sub; IPC only for out-of-process workers) | Tool results, file changes, test results, prediction errors. |
| Graph references | Pass node ids, not copies of knowledge. |
| Numeric signals | risk, confidence, relevance, surprise, health. |
| Persistent event log (extends `journal.py`) | Replay, recovery, audit, learning. |

The **LLM boundary**:
- **Pull, not push.** Memory, lessons, constraints, history and foresight are reachable by tools;
  the system prompt carries only mode instructions + a ≤ N-token "job card" (objective,
  acceptance criteria, current step, hard constraints).
- **Budgeted injection.** AlphaMind may inject at most one short, structured note per step and
  only when a signal crosses its threshold (`.env` setting).
- **Large outputs stay out.** Tool outputs over a size limit are stored; the LLM gets a summary
  + handle (extends `core/context.py` stash/recall).
- No heavyweight broker. Direct calls in-process; a bus only where components are decoupled or in
  other processes.

### 3.6 Ontology

Layered over GraphMemory, not replacing it.

1. **Upper ontology**: Entity, Object, Agent, Event, Process, State, Action, Property, Relation,
   Time, Space, Resource.
2. **Domain ontologies**: software (repo, module, file, function, class, test, dependency, API,
   bug, build), plus later CAD, robotics, infrastructure, research.
3. **Operational ontology**: Herzian itself — model, tool, instrument, skill, agent, environment,
   job, task, capability, permission, execution state.
4. **Integration**: every GraphMemory node gets a type; relations get domain/range constraints;
   episodes, procedures and lessons link to typed nodes.

Must support: typing, relation constraints, simple inference (transitive deps, inheritance),
entity resolution, contradiction detection, provenance (already in `graph_memory/provenance.py`),
versioning, and **open extension** — unknown concepts are allowed as `Entity` with low confidence
and get typed later. Code entities are populated deterministically (AST/import graph), not by an
LLM.

### 3.7 Persistent jobs and long sessions (08)

A **job** is the unit of work, not a bounded run.

```
accepted → planned → running ⇄ (checkpoint) → verifying → done
              ↘ waiting(user | authorization | external | budget) ↗
```

- **Automatic continuation.** When the LLM stops calling tools, the completion evaluator checks
  the acceptance criteria. Unmet and progressing → continue automatically with a structured
  "remaining: …" note. Unmet and not progressing (no new diff / same failure N times) → change
  strategy once, then pause with a clear reason. Replaces `Drives.keep_alive` and the shared step
  cap (F4).
- **Budgets are per job and configurable** (tokens, wall time, cost); hitting one pauses with a
  resume button rather than ending in "review". Defaults generous for long sessions.
- **Checkpoints**: task graph, file diff, decisions, verification results, LLM context digest.
- **Context rollover**: when the LLM context fills, the session continues in a fresh context built
  from the checkpoint + job card. A different model can resume the same job.
- **Recovery**: on restart, jobs resume; the journal reconciles uncertain actions first.
- **Remove** the Keep working button; done jobs show Done; paused jobs show *why* and Resume.

### 3.8 Unified task system

One durable `jobs`/`tasks` table + event stream. Every running thing registers there: jobs,
sub-tasks, agents, background commands, dev servers, model downloads, skills, automations.
Parent/child links, dependencies, progress events, cancel/pause/resume, history. The UI subscribes
to the stream instead of polling `_tasks()` (F7).

### 3.9 Verification policy (09)

| Situation | Verification |
|---|---|
| Chat / investigate | None |
| Edit to docs, UI copy, styles | Lint/format/typecheck of touched files |
| Small code change | Tests mapped to the touched files (world model's test-impact map) |
| Cross-module or risky change | Affected unit + integration tests |
| High-risk (schema, auth, concurrency, deletion) or user asks | Full suite |

- No baseline full run by default; take a baseline only for the tests that will be run after.
- Cache results keyed on (test id, content hash of its dependency closure); never re-run an
  unchanged test.
- Acceptance criteria come from the request (via §3.3 #1), not a hard-coded pytest criterion.
- Distinguish tool success / action success / task success / objective success (review A).

### 3.10 Agents (05)

- Agents are isolated workers: **own `ToolContext`, own git worktree (or scratch dir), own context
  window**. Fixes F5.
- Non-blocking by default; the LLM gets `dispatch`, `status`, `collect`, `cancel`. A blocking
  `delegate` remains as a convenience that waits on `collect`.
- Task graph with dependencies; independent tasks run concurrently; results merge through the
  harness (diff merge + verification), with conflict detection on shared files.
- Agents publish findings to the fabric; AlphaMind tracks per-profile success to suggest
  delegation.
- Agents are not cognitive authorities; the primary LLM decides.

### 3.11 Instruments and environments (06, 07)

Distinguish: **tool** (one callable), **instrument** (a capability provider exposing tools:
MCP server, API, local app), **environment** (a stateful world with observe/act/validate),
**agent** (a worker).

Instrument registry: discovery, schema, description, health, auth, resource needs, versioning,
lifecycle, failure reporting. MCP is one protocol among several.

Environment adapter interface:
`discover() · capabilities() · observe() -> State · act(Action) -> Observation ·
validate(expected, State) -> Outcome · simulate(Action)? · checkpoint()/restore()?`

Split `instruments/tools.py` into adapters: filesystem, terminal/process, git, test runner,
browser, computer-use, web. Repositories become one environment; MiniGrid (already in `gym/`)
stays as the generality check; Blender/FreeCAD are the first non-code adapters.

### 3.12 Reliability and safety (09)

- **No implicit privileged defaults**: `ObjectiveProcess` without a gate fails closed (F6).
- Action lifecycle: requested → validated → authorized → scheduled → executing → observed →
  verified → committed. Each transition journaled.
- Checkpoints + rollback for file changes (worktree/stash); compensation actions for external
  side effects; explicit handling of "uncertain" actions after a crash (journal already detects).
- Isolation for agents, subprocesses, remote tools; resource limits per job.

### 3.13 Continuous learning

Keep the stores (ProjectMemory, EpisodeStore, ProceduralMemory, LessonStore, Regulation,
WorldModel, Reward, Plasticity). Change what learning *produces* (review A §2B): not only text
lessons, but updates to:
- tool and model routing statistics,
- strategy values per task type,
- procedures (executable step sequences the LLM can invoke, not prose),
- world-model and test-impact predictions (prediction error after every action, not only per
  task),
- verification-tier calibration (did the cheap check miss a break?),
- ontology (new types, relations, contradictions).

Learn continuously from every observation event, with a consolidation pass (existing "sleep")
that separates one-off experiences from durable changes.

### 3.14 Evaluation

Keep the proof infrastructure; merge `Proof/` into one system. Redesign experiments around
(review A §6):

| Experiment | Question |
|---|---|
| Cross-model retention | Learned on model X, does it help model Y? |
| Unfamiliar-task learning | Does performance rise on a new task family with practice? |
| Restart retention | Does learning survive restarts and time? |
| Transfer | Does a skill learned in one environment help in another? |
| Context efficiency | Same success with fewer primary-LLM tokens? |
| Routing accuracy | Chat/work router precision/recall on a labeled set. |
| Verification cost | Tests run per job vs. regressions missed. |
| Long-session | 8-hour job completes without manual continuation. |
| Agent coordination | Concurrent agents vs single agent on decomposable tasks. |
| Ablation | Each AlphaMind service off one at a time (existing `Organs` lesion pattern). |

Headline experiment: unfamiliar task → measure → learn → restart → swap cortex → related
unfamiliar task → measure.

---

## 4. Legacy drives and organs

Importers checked with grep (excluding each drive's own folder).

| Subsystem | Decision | Live importers to migrate first |
|---|---|---|
| `Emotion_Drive` + `organs/emotion.py` | **Retire.** Replace affect/arousal with risk, confidence, uncertainty, health signals. Keep `Regulation`'s strategy-value learning, renamed. | `server/engine.py`, `Core/mind.py`, `Core/Alpha.py`, `Executive_Drive/Workspace/workspace.py`, `Self_Drive/Identity/wiring.py`, 5 tests |
| `Motivation_Drive` + `organs/motivation.py` | **Retire from control.** Job orchestrator decides continuation. Keep `Reward` as an evaluator. | `Core/Alpha.py`, `Executive_Drive/Workspace/workspace.py`, tests |
| `Language_Drive` | **Retire.** Move `LLMRunner.remote` config into the provider layer. | `instruments/cortex.py:23`, `Core/*`, `Proof/run.py`, tests |
| `Executive_Drive` | **Consolidate.** Goals → job/acceptance criteria; WorldModel/Planner/Imagination → AlphaMind prediction; Inquiry → investigate mode; Curriculum → evaluation; Agency → harness gate; CognitiveLoop/Pilot/Workspace → removed. | `instruments/tools.py`, `server/engine.py`, `Core/*` |
| `Self_Drive` | **Selective migration.** Keep user prefs, project identity, capability ledger (SelfModel). Drop identity/personality machinery. | `Core/Alpha.py`, legacy tests |
| `Memory_Drive` | **Keep and advance**: GraphMemory, Episodic, Procedural, Working, Reading, Plasticity, consolidation. Reorganize under the ontology. | widely used |
| `Core/Alpha.py`, `Core/mind.py`, `Main.py` | **Retire** after migration; one mind (AlphaMind services) feeds Herzian. `Core/config.py`, `paths.py`, `system_msg.py` stay as shared infrastructure. | — |

Retirement order per subsystem: migrate importers → update tests → remove folder → update
README/CLAUDE.md. Never delete first.

---

## 5. Keep / replace map

| Component | Decision |
|---|---|
| `contract.py` | Keep; becomes the typed vocabulary of the fabric. Expand. |
| `journal.py` | Keep; becomes the event log + transaction record. |
| `instruments/cortex.py` | Keep adapters; add capability profiles. |
| `instruments/permissions.py` | Redesign: fail-closed defaults, per-agent scopes, risk input. |
| `instruments/agents.py` | Major redesign (§3.10). |
| `instruments/mcp.py` | Keep; one protocol in the instrument registry. |
| `instruments/tools.py` | Break into instrument/environment adapters. |
| `core/context.py` | Redesign into the LLM-boundary budget manager (§3.5). |
| `core/process.py` | Replace with the job orchestrator + LLM loop. |
| `core/internal.py` | Becomes one client of the model router. |
| `organs/*` | Keep memory, plasticity, world, store, self(ledger); retire emotion, motivation; fold executive into jobs. |
| `organs/world.py` | Expand into environment-agnostic world model + test-impact map. |
| `server/backend.py` | Split along subsystem lines; tasks from the durable task system. |
| `server/session.py` | Thin: conversation + router; jobs live in the orchestrator. |
| `proof/` + `Proof/` | Merge; redesign experiments (§3.14). |
| `desktop/` | Rename, remove Keep working, add job/paused/resume states, live task stream. |

---

## 6. Roadmap

Phases overlap once interfaces exist. P0 is user-visible pain; it ships first, on the current
code, so the product improves while the redesign proceeds.

### P0 — Stop the pain (current code)

| Item | Change | Acceptance |
|---|---|---|
| P0.1 Remove forced stops | Remove Keep working; completion evaluator continues automatically when criteria are unmet and progress is made; separate step budgets for work/review/continue; status "paused (reason)" instead of "review". | A 3-file feature completes with zero user clicks; a question never shows "review". |
| P0.2 Chat vs work | Router in `Session.send`; chat/investigate skip `ObjectiveProcess`; `start_job` tool in chat. | Labeled set of 200 messages: ≥ 95% correct mode; "explain X" runs no tests. |
| P0.3 Tests on demand | Drop hard-coded pytest criterion; no baseline/keep-alive/final full runs; run tests mapped to touched files; cache by content hash. | "Explain this" → 0 test runs; one-file fix → only its mapped tests. |
| P0.4 Tasks visible | Durable task table + `tasks.changed` stream; register sessions/jobs, agents, procs, downloads at creation. | Every running thing appears within 1 s and survives app restart. |
| P0.5 Tool use per model | Model capability profiles + tool-use eval; prompt diet; tool shortlist. | Qwen3.5-9B tool-call validity measured and improved vs. today's baseline. |
| P0.6 Safety defaults | Fail-closed gate default; per-agent `ToolContext`. | Test: process without gate cannot write. |
| P0.7 Rotate key | Rotate the cortex API key; split secrets out of committed env files. | — |

### P1 — Foundations

Cognitive Data Fabric + LLM boundary (pull-based context); model router + first specialists
(intent, tool shortlist, summarizer, reviewer); ontology v1 over GraphMemory with deterministic
code-entity population; retire Emotion/Motivation/Language; consolidate Executive/Self; one mind;
agent orchestration (isolated, async, task graph).

**Built (2026-12-01):** rename to `herzian`; legacy mind and drives retired; ontology v1
(`herzian/ontology`, `knowledge` tool); fabric + pull-based context (`core/fabric.py`); agent
worktrees with three-way merge-back and `after=` dependencies; model router (`herzian/models`:
roles summarize/review/extract/embed_code over specialist server → internal model → none, with
stats; `python -m herzian.models status`), compaction summaries and an independent diff review by
a specialist, semantic `code_search`, `tools/specialist_server.py` (GPU only when VRAM allows),
and the Needle 3 fine-tune pipeline (`python -m herzian.models.needle_tune train`) feeding a tuned
router judge. Not yet run: the Needle fine-tune itself (needs `cactus-compute[train]`) and the
specialist GGUFs (download LFM2.5-350M and Qwen3-Embedding-0.6B into `models/`).

### P2 — Long sessions and universality

Persistent jobs with checkpoints, context rollover and cross-model resume; instrument registry;
environment adapter interface; split `tools.py`; first non-code environment (Blender or FreeCAD);
transactional execution and rollback.

### P3 — Learning and proof

Continuous learning beyond text lessons (§3.13); routing/verification calibration learned from
outcomes; merged proof system; cross-model retention, transfer and long-session experiments.

### Rename (cross-cutting)

Product strings, desktop app, package (`herzian` → `herzian`), env prefix (`ALPHA_AC_*` →
`HERZIAN_*`, with a compatibility read of the old names for one release), README, CLAUDE.md.
Do it at the start of P1 so new code uses the new names; P0 stays on the old names to keep diffs
small.

---

## 7. Open questions

1. Specialist runtime on the Legion: CPU-only small models, extra llama-server slots, or remote?
   (Affects P1 latency.)
2. Ontology storage: extend the GraphMemory SQLite schema, or add a dedicated store (e.g. RDF/OWL
   subset) that GraphMemory references?
3. Should the chat/work router default to *investigate* when uncertain (safe, no edits) or ask?
4. Job budgets: default per-job token/time/cost ceilings for long sessions?
5. Package rename timing relative to P0 work already in flight.
