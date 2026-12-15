# Herzian Intelligence Runtime — engineering specification

Date: 2026-12-15. Status: implemented (first pass). This spec follows the harness-optimization review: Herzian already
had most of the capabilities. What it lacked was **orchestration**, meaning a vision model the primary model could
not reach, memory it rarely read, a plugin it never activated, and agents nobody checked. Each section below says
what changed, where it lives, which setting tunes it (all in `.env`) and how it is checked.

The LLM stays the cognitive authority. The runtime makes sure the LLM gets the right inputs, can reach every
capability, cannot run past its context window, and does not get credit for work it did not do.

---

## 1. Memory: one runtime, read by default

**Problem.** Memory was spread over the graph memory, project memory, episodes, procedures and lessons. Each was
read by its own small hook, with a 1200-character budget, so the model saw very little of it.

**Design.** `herzian/core/memory_runtime.py`, `MemoryRuntime(mind, engine, project, person)`:

- **Readers.** `_graph` (the engine's `hybrid` recall), `_project`, `_episodes`, `_procedures` and `_lessons`
  each return `Hit(text, source, score, provenance)`.
- **`recall`** fuses the hits, weights each source (`HERZIAN_MEMORY_W_*`), removes duplicates and keeps the top
  `HERZIAN_MEMORY_RECALL_HITS`.
- **`render`** labels each hit with its source and provenance (lived, told, read or inferred).
- **Entry points.**
  - `guide` gives the job a headline at the start.
  - `answer` serves the `recall` tool.
  - `reconstruct` rebuilds what the task knew before a rollover.
  - `task_note` writes compaction notes back, so a rollover becomes memory.
  - `learn` stores a new memory.
- **Hybrid recall** (`herzian/server/engine.py`) scores
  `W_SEM·semantic + W_ACT·activation + W_REC·retention` over a cached unit-vector matrix.
- **Wiring.** Jobs (`process.py`), conversations (`session._converse`) and the web chat (`devserver.alpha_reply`)
  all use the same runtime. `HERZIAN_MEMORY_CHARS` is now 4000.

## 2. Context intelligence: the window is guaranteed

**Problem.** A long attachment went into `msgs[1]`, which compaction never touched, so the request overflowed the
model's window.

**Design.**

- **Levels L0–L4** (`core/context.py`):
  - L0: the system prompt and contract.
  - L1: the working set.
  - L2: compacted history.
  - L3: stashed originals.
  - L4: memory.
- **`ensure_fit`** guarantees that the messages plus the reply floor fit the window. It tries these steps in order:
  1. Cut the largest messages first, saving the originals so `recall_output` can read them back.
  2. Compact with ever smaller tails (4, 2, 1).
  3. Cut the system prompt's tail.
  4. As a last resort, cut every message to 400 characters.
- `fit` always ends with `ensure_fit`. Every chat call in jobs, agents and conversations is sized with
  `reply_budget`.
- **Artifacts** (`core/artifacts.py`): an attachment too big for its inline share (`inline_budget(window)`, which is
  `HERZIAN_ATTACH_WINDOW_SHARE` of the window) is stored whole. The message carries only an outline and a summary.
  The model reads it with `read_attachment(id, part)` and `search_attachment(id, query)` (idf-weighted overlap).
- **Summaries never fail.** `specialists.summarize` waits for the summarizer through the scheduler. If no model can
  serve, the deterministic `ExtractiveSummarizer` writes the summary.

## 3. Vision: perception is delegated, and failures are explicit

**Problem.** The vision specialist failed 9 of 9 calls (a 4096 window split over 2 slots), the error body was never
captured, and the runner answered with a 500 ("image input is not supported … mmproj").

**Design.**

- **Vision server.** It runs with `HERZIAN_VISION_CONTEXT=8192` and `--parallel 1`. Images are downscaled to
  `HERZIAN_DESCRIBE_MAX_PX`, and retried at `HERZIAN_DESCRIBE_RETRY_PX` when the error says the image was too big.
- **`specialists.see()`** returns an `Outcome`: completed, failed (with the reason) or cancelled.
- **No fabricated vision.** When an image cannot be seen, the message says so ("could not be seen … Do not guess").
- **Blind models.** `Cortex.blind` is remembered per `provider:model`. A llama-server without an mmproj, or one
  whose vision check failed, is marked blind, and its images are described by the vision specialist instead.
- **Multimodal compatibility** (`models/multimodal.py`):
  - Pairs a model with its projector by embedding width, then by name tokens.
  - Recognises the projector error (`needs_projector`).
  - Chooses the remote projector by preferred precision (`HERZIAN_MMPROJ_PREFER`).
  - Downloads it (`HERZIAN_MMPROJ_AUTOFETCH`), restarts the model, and smoke-tests it with a real PNG.
  - RPC: `models.vision`.
- **Tools.** `describe_image(path, question)` and `compare_images(a, b)` (pixel difference, bounding box, diff image)
  let any model check its own UI work against a reference.

## 4. Specialist dependency scheduler and resource scheduler

`models/specialist_deps.py`:

- **Jobs and states.** Each specialist call is a `SpecialistJob` that moves through
  `queued → loading | waiting_for_resources → running → completed | failed | cancelled`.
- **Mandatory calls** wait up to `HERZIAN_SPECIALIST_WAIT_S` for a backend that is still loading (for example a CPU
  model), and are retried `HERZIAN_SPECIALIST_RETRIES` times.
- **Optional calls** never wait.
- **Resource scheduler.** `ResourceScheduler` caps the calls each role may run at once (`HERZIAN_SPECIALIST_SLOTS`,
  default `vision=1,reason=1,...`). A one-slot GPU specialist therefore serves one request at a time, and the next
  call waits in `waiting_for_resources` instead of timing out.
- **Monitor.** RPC `specialists.jobs`, and the `runtime.specialists` field of every session's mission.

## 5. Progress intelligence

**Problem.** The model looped.

**Design.** `core/progress.py`, `ProgressEngine`:

- **Identical repeats.** An identical read with nothing changed since is not run again. The model gets the earlier
  result back with a note.
- **Semantic repeats.** A query that returns information the model already has is pointed out as such.
- **Failure repeats.** These are counted.
- **No progress.** After `HERZIAN_PROGRESS_WINDOW` actions that learned nothing and changed nothing, the job gets the
  **strategy-change protocol**: state what was tried, why it failed and what the alternatives are, then pick a
  different one. After `HERZIAN_PROGRESS_STOP_AFTER` such checks, the job stops and says why.
- **Where it runs.** In jobs (`process._act` and `_loop`) and inside every agent.

## 6. Agentic execution

- **Phases** (`process._phase_of`): understand → plan → act → verify → complete. Each phase change is emitted as an
  event.
- **Autonomy.** A job that stops to ask a question before changing anything is told once
  (`HERZIAN_AUTONOMY_NUDGES`) to look, assume, state the assumption and carry on (`alpha_code/autonomy`). A question
  after real work still waits for the person.
- **Needle 3 as a tool-calling specialist** (`models/needle_tools.py`). When a reply states its next step ("Let me
  read app.py") but makes no call, Needle 3 turns the sentence into that tool call, picked from the loaded tools.
  The call goes through the same schema checks and the same permission gate (`HERZIAN_NEEDLE_TOOL_ASSIST`).
- **Stateful router** (`core/router.py` `rules(text, prev, state)`). After work, "still broken", "try again" or
  "same error" means more work, not small talk.

## 7. Tool fabric: every model reaches every tool

- **`call_tool(name, arguments)`.** Any known tool can be called by name, including MCP, forged, environment and
  computer tools that are not in the model's short list. Near-miss names get suggestions.
- **Shortlist.** It always keeps `tool_search` and `call_tool`, whatever the model's tool budget. Discovery uses the
  same search as `tool_search`.
- **Semantic discovery.** `ToolBox.search` adds embedding similarity (`HERZIAN_TOOL_SEARCH_SEMANTIC_*`) to stems,
  synonyms and word rarity. Tool vectors are cached across jobs.
- **Capability negotiation** (`cortex.OpenAICortex._chat`). A server that refuses native tools (no `--jinja`, a
  template without tools, a provider without function calling) moves the model to emulated tool calls: tools are
  described in the prompt and calls are read back from `<tool_call>` text. The request is then sent again, and the
  template book remembers the outcome. The `Adapter` still demotes models whose native calls keep coming back
  malformed.
- **MCP.**
  - In jobs, every enabled MCP server's tools are in the toolbox.
  - In conversations, its read-only tools are.
  - Everywhere, `call_tool` reaches all of them.
- **Tool Board** (RPC `tools.board`). Each tool reports its state: installed, connected, authorized, available,
  exposed (in a running job's list) and executing (calls in flight, from `tools.RUNNING`).

## 8. Workspace and permissions

- **Multiple roots.** `Workspace(root, roots)` resolves relative paths in the project, `<folder name>:path` and
  absolute paths inside any allowed folder. With `HERZIAN_OPEN_PATHS`, any absolute path resolves and the gate
  decides. `..` out of a root is always refused.
- **Outside the allowed folders** (`HERZIAN_OUTSIDE_FOLDERS`, default `ask-read`):
  - Reading asks the person, and "always" grants that folder.
  - Editing and running are refused.
  - `ask` makes everything ask; `deny` restores the old behaviour.
- **Prompting.** The system prompt lists the other roots.

## 9. Skills: the Superpowers engine

`core/skills.py`, `SkillEngine`:

- **Discovery.** Matches each skill's description against the task using stems, aliases and word rarity, plus
  meaning when an embedder is available. Meta-skills ("use before any task") get a boost.
- **Activation.** The best `HERZIAN_SKILL_ACTIVE_MAX` skills go into the job's instructions in full, within
  `HERZIAN_SKILL_ACTIVE_CHARS`, with Claude Code tool names mapped to Herzian's. A skill loaded through `use_skill`
  becomes active too.
- **Enforcement.** Requirements are read from the skill text: test first, run the tests, verify before claiming,
  find the root cause, write a plan. They are checked against the job's action record. A job that finishes with one
  unmet is sent back once (`alpha_code/skill_unmet`).
- **Record.** `mission.runtime.skills` lists which skills were active, used and enforced.

## 10. Agents: contracts and verified completion

`instruments/agents.py`:

- **Contract.** Every agent gets a `Contract`:
  - Deliverable: a change or a report, inferred from its tools and its objective.
  - Done-when criteria: parsed from "Done when:" in the objective.
  - Budget.
  - Report lines: `RESULT / CHANGED / EVIDENCE / LEFT`.
- **Completion is checked**, not assumed:
  - An agent whose contract is a change but which changed no file is `failed`.
  - An empty report is `failed`.
  - `RESULT: blocked` is `failed`.
  - `RESULT: partial` is `partial`.
- **Inside each agent:**
  - A `ContextKeeper` holds the agent to its window.
  - A `ProgressEngine` stops it repeating itself.
  - When it runs out of steps, it is asked for its report (`HERZIAN_AGENT_WRAP_UP`), and the most it can be is
    `partial`.
  - An unreachable cortex is retried (`HERZIAN_AGENT_RETRIES`); a refusal is final.
- **Board data.** `pool.graph()` gives each agent's contract, report, reason, tokens, start and end time, the last
  actions and its worktree.

## 11. Instrument Forge

`server/forge.py`:

- **Executable tools.**
  - Source and test must parse, and the test must import the tool.
  - The test runs in a sandbox (`python -I`, the tool's own folder, a timeout).
  - Parameters come from `run`'s own signature, with types taken from the annotations.
  - The source is scanned for what it reaches (processes, network, deletes, dynamic code), and the review notice
    says so.
- **Composed tools** (`compose_tool`).
  - A no-code sequence of existing tools, with `${param}` placeholders.
  - Every step goes through the ToolBox and the permission gate.
  - Limited to `HERZIAN_FORGE_STEPS_MAX` steps.
- **Versions.** Forging an existing name creates v2, v3 and so on. The newest approved version is the one in use.
- **Review.** Nothing reaches a job before the person approves it.

## 12. Inference engine (llama.cpp)

`server/engine_update.py`:

- **Feature detection.** `--help` of the installed build tells which flags it knows. Flags it does not know are
  dropped from the command and logged, rather than crashing the server.
- **Version.** `--version` gives the build number. One older than `HERZIAN_LLAMA_MIN_BUILD` is flagged.
- **Updates.** Only when the person asks (`models.engineUpdate`). The updater picks the release asset for the GPU
  backend (CUDA with its cudart zip, Vulkan or CPU), checks against zip-slip, verifies with `--version`, and records
  the build the runner then prefers (`HERZIAN_LLAMA_RELEASE`, `HERZIAN_LLAMA_REPO`).

## 13. Computer and browser control

- **Screen tools.** `screenshot(window)` returns an image the model sees, or that the vision specialist describes.
  `click_at` and `scroll_at` act on the screen. They sit alongside the existing desktop and browser tools.
- **The loop.** Screenshot, then `compare_images` against a reference, then fix, then repeat. This works for blind
  models through `describe_image`.

## 14. Web client

`server/webui.py` and `devserver.py`:

- **Attachments.** Pick, paste or drop files. The server reads them through the app's own `digest`: sized to the
  window, artifacts for big files (answered by search, since the web chat has no tools), and the vision specialist
  for blind models.
- **Voice.** The browser's speech recognition fills the same composer and sends; speech synthesis reads replies
  aloud. The same `send()` and the same saved chat keep the conversation whole when switching between text and
  voice.
- **Memory.** Through `MemoryRuntime`.

## 15. Observability

- **Mission view.** Every session's `mission.runtime` carries the progress engine's state, memory statistics, active
  skills, the agentic phase, the context (window, compactions, forced cuts), artifacts and the specialist monitor.
- **RPCs.** `specialists.jobs`, `tools.board`, `models.engineUpdate` and `models.vision`, all in
  `desktop/src/contract/methods.ts`.

## 16. Benchmark

`herzian/proof/harness_bench.py` runs the 16 required scenarios plus the long-running engineering task. Model
endpoints are replaced by stand-ins, so it runs offline in seconds. `herzian/tests/test_harness_bench.py` runs every
scenario on each test run.

| Scenario | Required outcome |
|---|---|
| Non-vision model asked about an image | Vision specialist supplies the answer |
| CPU-only vision specialist | Task waits (`loading`) and resumes |
| Vision specialist fails | Explicit failure with the server's reason; no guessing |
| Large attachment | Artifact, outline inline, search finds the needle, within budget |
| Window exceeded | `ensure_fit` brings it under the window; the job continues |
| CPU summarizer | The summary is written before continuing |
| MCP without native tools | Negotiated to emulated calls; `call_tool` reaches the MCP tool |
| Limited tool capacity | `tool_search` and `call_tool` kept; discovery finds the rest |
| Skill applies | Activated by itself; an unmet requirement is enforced |
| Agent claims success, no deliverable | `failed`: "changed no file" |
| Repeated failure | Strategy check, then stop |
| Model without a browser | Web, screen and vision tools exist for every model |
| Vision model needs an mmproj | Error recognised; the right projector chosen |
| Forge proposal | Parses; parameters and reach read; held for review |
| Browser-client attachments | Same digest pipeline as the app |
| Text to voice | Same composer, same saved chat |
| Long-running task | Attachment search, MCP via `call_tool`, skill, failing test, fix, rollover, done |

Run it:

```powershell
.venv/Scripts/python -m herzian.proof.harness_bench --json bench.json
```

The same scenarios can later be pointed at live models for before and after baselines.

## 17. Not done yet

- **Learned routing (P2).** The router and the backend choice use recorded scores (`ModelRouter.score`) but no
  trained policy.
- **Desktop UI.** The Agents canvas shows each run's contract, how it ended and why, its evidence and what is left.
  The Tools canvas has a States tab (the Tool Board). Neither has been type-checked: `desktop/node_modules` is not
  installed on this machine.
- **Live benchmark baselines** need the Legion's cortex and are not yet recorded.
