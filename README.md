# Herzian Code by Zashiron

Herzian Code is an agentic development platform: the connected LLM is in charge and writes the code; **AlphaMind** (memory, ontology, routing, verification, learning) makes it more capable. The redesign is specified in [`docs/superpowers/specs/2026-12-01-herzian-code-redesign-design.md`](docs/superpowers/specs/2026-12-01-herzian-code-redesign-design.md). The Python package is `herzian`; Herzian's settings are `HERZIAN_*` (old `ALPHA_AC_*` names are still read for one release).

## Background: Alpha

Alpha is an attempt to grow a **synthetic mind**: one unified, brain-inspired cognitive architecture that remembers, wants, feels, predicts, acts and learns from what happens. It is not an AI assistant and not a coding agent with memory attached.

Today Alpha borrows language and much of its reasoning from a connected model, its cortex. That is a stage of development, not the destination. The principle the whole project builds toward:

> **Alpha must never be architecturally dependent on an intelligence it does not own.** External intelligence may speed its development, but every borrowed capability needs a path toward internal acquisition, independent evaluation and, in the end, independence.

Every Alpha is an individual, generated with its own personality, values and name, and it grows from its own experience. The current live individual is **Briallaes**.

---

## Contents

- [Where things stand](#where-things-stand)
- [Principles](#principles)
- [The architecture](#the-architecture)
- [Proof](#proof)
- [Roadmap](#roadmap)
- [How Alpha was built](#how-alpha-was-built)
- [Tech stack](#tech-stack)
- [Project layout](#project-layout)
- [Running Alpha](#running-alpha)
- [Development workflow](#development-workflow)

---

## Where things stand

An honest summary, kept current:

| Part | State |
|---|---|
| **The harness** (`herzian/`) | Built and tested; one pathway: the router reads each message (chat, investigate, plan, or a job), the job loop runs tools through one permission gate, verification is sized to the change and calibrated by audits, and long jobs checkpoint and resume. |
| **Models** | Any OpenAI-compatible, Anthropic or Google model as the cortex; chat templates picked per model; a router ranks specialist, reasoning, vision and internal backends by judged quality, cost and latency, and falls through on a poor result. The backend zip carries Needle 3 (Cactus engine + weights, for the chat-vs-work router). The first launch downloads the specialist models once (LFM2.5-350M for summarize/review/extract, Qwen3-Embedding-0.6B for code search), pinned to a Hugging Face revision and checked by sha256, resuming after a dropped connection or a restart, behind a boot screen with a progress bar; they stay in your models folder. The backend runs them on llama-server, on the CPU so the GPU stays the cortex's (`herzian/models/bundled.py`); the llama.cpp runtime this computer needs (CUDA, Vulkan or CPU) is downloaded on the first run, and specialist calls wait for it. |
| **Agents** | Workers under the lead: `deploy_agent`, `delegate` and `spawn_subagent` never stall the lead (a helper still going hands back its run id). Jobs form a task graph (`after`); a failed dependency skips what needs it. Each editing agent works in its own git worktree; its change is checked there (syntax, affected tests) before it is merged, merges happen one at a time, and a conflicting change is redone on the current files. A record of who did which kind of job well ranks agents for the next one and goes into the ontology. |
| **Capabilities** (`herzian/instruments/capabilities.py`) | Capability Intelligence: one live registry of everything Herzian can do for a task, whatever provides it (native tools, MCP servers, plugins and their skills, specialist models, deployable agents, browser and computer control, installed applications, forged tools), each with its state (exposed, available, held back, disabled, disconnected, not installed, loading, failed) and the reason. The model sees a shortlist; `capability_search` finds and loads the rest by the outcome needed, and `capability` inspects, requests (reconnects a server, tells the person what is needed) or creates (combines tools, else the Forge, reviewed before anything runs it). The harness injects a live capability contract and prepares what a request plainly needs (vision for a model that cannot see, transcription for audio, web tools for a link). Tools > Capabilities shows the same registry. |
| **Ontology** | Learns: a seed schema (upper, software, CAD, Herzian itself) that grows. Repeated unknown types are promoted and placed, new relations widen with use, untyped things are typed from their relations or neighbours, names resolve, versions are kept, a model can extract typed facts. Herzian indexes its own models, tools, instruments, environments and agents, and links every episode and lesson to what it concerns. |
| **Permissions** | Plan, Ask first, Accept edits, **Auto** (Herzian decides: routine work goes ahead, dangerous or irreversible actions ask, unclear ones go to the model as a judge, and your answers teach it), Bypass. |
| **Environments** | Code repositories, and Blender (headless, with transactions: a change that breaks the scene is rolled back, undo survives restarts; scenes are indexed into the ontology). |
| **Desktop app** (`desktop/`) | Tauri 2 + React. Chat and Work layouts on one surface (Auto picks per message), first-run profile (Settings > Profile, or click your avatar, to change it), Routing tab, the Herzian icon pack (`desktop/branding/`). Packaged as a small NSIS installer (the window only). The frozen backend (AlphaVectis) ships apart as `herzian-backend-<version>-win-x64.zip` on each GitHub release: the app downloads it on its first run, and it updates itself from then on (Settings > Updates: notify, or install automatically, with a way back to the version before). Releases are read with a GitHub token: build the installer with `HERZIAN_GITHUB_TOKEN` set (it is in `.env.local`, never in the source); the app passes it to the backend. Without one GitHub allows 60 calls an hour per network and cannot read a private repository. |
| **Not yet proven live** | E5 (resume vs restart) and the routing gains need a running cortex: see `herzian/proof/`. |

Nothing is claimed ("Alpha learns on its own") until the matching proof says PROVEN.

---

## Principles

1. **The connected LLM leads the coding; AlphaMind supports it.** Since the Herzian redesign (`docs/superpowers/specs/2026-12-01-herzian-code-redesign-design.md`) the connected model (Claude, GPT, a local llama-server and others) is the cognitive authority for the work: it reads, plans, writes and decides. AlphaMind supplies memory, lessons, risk signals and verification, and the runtime (permissions, sandboxing, verification, journal) sits under both: neither the model nor AlphaMind can bypass it.
2. **The organs are not agents.** They don't speak, negotiate or decide on their own. They are functional parts of one cognitive process.
3. **No permanent cortex.** Alpha's identity, memory, objectives, learned lessons and history live outside any model's weights. Swap the model, and Alpha is still Alpha. Every capability Alpha borrows sits behind an interface Alpha could one day fill itself.
4. **Learning must change behaviour.** Storing that something failed is not learning. A lesson counts when it changes what Alpha does next time, in a situation it has not seen. Every learned change carries its provenance, is versioned, and can be rolled back.
5. **Prove it, causally.** An organ earns its place only when turning it off makes Alpha measurably worse, against baselines that have the same information but no learning. A strong model passing tasks proves nothing about Alpha.
6. **Brain-inspired, and honest about it.** Each organ is grounded in a real mechanism: predictive coding, reward-prediction error, reconsolidation, spreading activation, inhibitory control. The neuroscience is the design spec, not decoration.
7. **Local and private by default.** The mind, its memory and its organ models run on your machine. Connecting a cloud model is your choice, with your own key.
8. **One architecture, many environments.** Software is the first environment. Infrastructure, research, game characters and robots come later: the instruments change, and the mind stays recognisably Alpha.

---

## The architecture

The code is organised like the brain it models: one **drive** per brain system, each holding its organs.

> **Since P1** only `Memory_Drive` remains of the drives below; the Emotion, Executive, Language, Motivation and Self drives were retired. Jobs use operational signals (`herzian/organs/signals.py`: Health, Risk, Regulation) and `herzian/organs/evaluation.py` (Reward). The table is kept as the history of the design.

| Drive | Organs | What they do today |
|---|---|---|
| **Memory** | GraphMemory, Engine, Episodic, Working, Procedural, Plasticity, Reading | An associative graph whose links strengthen with use, plus spreading activation and hybrid retrieval. Episodes that fade and reconsolidate, habits, a bounded "now", and plastic networks (fast weights, predictive coding, a learned retriever). It reads its library and Wikipedia. |
| **Executive** | Workspace, CognitiveLoop, WorldModel, Goals, Imagination, Inquiry, Agency, Curriculum | One integrated moment per turn, and a perceive → reason → act → reflect loop. Situation → action → outcome statistics, with a MiniGrid map and forward model. Goals and follow-ups, foresight and mind-wandering, open questions, the intent gate and inhibition, and self-study. |
| **Motivation** | Drives, Reward | Curiosity aimed at what it is getting better at, and reward-prediction error. |
| **Emotion** | Affect, Arousal, Regulation | Valence and arousal driven by prediction error, a volatility alarm, aversion memory, and regulation of extremes. |
| **Self** | Identity, SelfModel | Big Five personality, values, temperament wired into its settings, a name. Confidence, an autobiography, the people it knows, and a model of the person it is talking to. |
| **Language** | LLMRunner | The interface to the cortex: a local GGUF model, or a remote llama-server. It is transitional, and replaceable. |

### One conversational turn (`GlobalWorkspace.process`)

1. **Perceive:** the message enters working memory.
2. **Appraise:** one model-driven read of intent, topic, sentiment and what is worth remembering.
3. **Recall:** the cue seeds the graph, and spreading activation pulls in linked concepts and episodes, re-ranked by recency and feeling.
4. **Respond** through the cortex, reasoning step by step first if the turn needs it.
5. **Reflect:** the predictive-coding network learns and reports surprise. Salience decides what to keep, and affect, drives, the self-model and the user model update.

When idle, Alpha reads, wanders and dreams. Sleep consolidates and replays.

### Herzian Code: the same mind, working on objectives

Herzian Code turns the mind from processing conversations into processing **objectives, actions, observations, consequences and experiences**. A task is one persistent cognitive process, and each step is a moment inside it.

```
 Tauri app (desktop/)  --JSON-RPC over WebSocket-->  Herzian Code sidecar (Python, downloaded and updated apart from the app)
                                                      |
   Environment adapters      software first; MiniGrid as a check that the contract stays general
        ^  cognitive contract: Objective · Observation · Action · Outcome · Permission
        v
   Alpha cognitive core      the persistent objective process + the organs
        |  internal-model interface: a pinned small local model, for organs that need language
        v
   Instrument layer          cortex adapters · tools · MCP · preset agents · subagents
        |  permission gate: may narrow a permission, never widen one
        v
   the outside world         files, shell, git, network, model providers
```

Each step perceives, remembers, appraises, predicts, decides, acts, observes, evaluates against ground truth, regulates, learns (under governance) and journals. The journal is written before each action runs, so a killed task resumes knowing what already happened, without repeating it.

Users bring their own model through a few adapters: Anthropic, Google, a custom endpoint, and OpenAI-compatible. The last covers OpenRouter, Groq, Together, DeepSeek, Mistral, Ollama, LM Studio, llama-server and vLLM. There is no separate hosted backend.

---

## Proof

### Today: `python -m Proof run`

The contestants think with the same model and the same seed per trial:
- **alpha:** the full mind
- **bare:** the model with only the current conversation
- **rag:** the model plus a vector store of everything it was told and read

Every answer is an invented word, checked by exact match, so neither luck nor the model's training can pass it.

The claims:
- **remembers:** a fact told once survives a night and a restart
- **updates:** after a fact changed, the new value is given
- **people:** two people on one machine; each one's facts stay theirs
- **reads:** what it read overnight is known the next day
- **who / now / links:** the harder versions

A claim is PROVEN when Alpha wins more paired trials, exact McNemar p < 0.05. The verdict goes to [PROOF.md](PROOF.md) and every transcript to `Proof/evidence/`. `python -m tools.memory_soak` checks, without a model, that personal facts survive months of reading and sleep.

### Next: the Herzian Code standard

The full standard is in the spec. In short, it is a **lesion study**.

**Contestants** (same model, equal compute):
- Full Alpha
- Alpha with one organ replaced by a neutral stand-in
- the model with the full history
- the model with retrieval at the same token budget
- an oracle-context ceiling that separates model failures from architecture failures

**Tasks:** invented repos with planted traps, judged by hidden regression tests.

**Statistics:**
- effect sizes with confidence intervals
- preregistered confirmatory runs
- Holm correction across claims

**Levels:** each organ alone, organs in interaction, and the whole system. The top measure is **Alpha's learning curve** over a sequence of unfamiliar objectives.

**Models:** local models by default (Qwen3.5-9B, DeepSeek-R1-8B). Stronger models are used only for confirmatory runs, and cross-model runs test that what Alpha learned survives a model swap.

---

## Roadmap

**Programme A: Herzian Code** (now). The order Nate set:

0. **The 30-minute proof:** Alpha fails on repo A, forms a lesson, and avoids the same trap on a different repo B in a fresh session, unreminded. Rolling the lesson back brings the mistake back.
1. **The cognitive contract**, plus a minimal set of instruments (one cortex adapter, the file, shell, git and test tools) and the permission gate.
2. **The proof harness**, with a working task environment.
3. **The persistent cognitive core:** the objective process, the step journal, and organs that can be lesioned.
4. **The full instrument layer:**
   - all the cortex adapters
   - about 100 tools, about 20 preset agents and 5–10 subagents
   - MCP
   - the sidecar serving the desktop app
5. **Organ by organ:** adapt each organ, prove it, then prove the interactions and the whole system.
6. **Real repos**, then Aretlyx as another environment.

Release gates:
- **Experimental:** safety, permission and recovery gates pass, and unproven organs are labelled.
- **Validated:** the core organs are confirmed PROVEN.
- **Mature:** the learning curve, model independence and real repositories all pass.

**Programme B: developmental intelligence** (research, deferred). It runs on the same architecture, not on a second Alpha:
- concepts before words
- words grounded in experience
- grammar discovered from examples, in controlled artificial languages first
- learning through interaction
- step by step, less reliance on external models

Language is meant to become one capability of the unified mind, not a homegrown LLM serving as its brain. This is a research objective with measurable milestones, not a promise.

---

## How Alpha was built

Each phase was a standalone, tested subsystem with a spec in `docs/superpowers/specs/` and a plan in `docs/superpowers/plans/`.

| Phase | What it added |
|---|---|
| 1–3 | GraphMemory; the CognitiveLoop (learning from prediction error); WorldModel, goals and a dopamine-style value layer |
| 4–6 | Identity, affect, episodic memory with reconsolidation and forgetting, drives, imagination, self and user models, mind-wandering, chain-of-thought |
| 7.2–7.5 | Plastic organs (fast weights, predictive coding on the GPU); one appraisal per turn; concept recall; hierarchical concepts; an ablation testbed |
| 8a–8c | Autonomous learning: reading its library, web learning, a self-planned curriculum |
| 9a–10-A | A cognitive battery; MiniGrid with a cognitive map; learned physics through a forward model; a 17-rung climb; transfer of lessons |
| 11–12 | The gridworld's lessons in the living mind (volatility, curiosity from progress, interleaved sleep, aversion); always-learning prediction |
| 13–15 | Predictive recall, audit fixes, memory provenance, people, consolidation, follow-ups |
| 16 | The old dashboards replaced by `Proof/`; false learning signals fixed; memory degradation found and fixed |
| Herzian Code | Plan 2: the desktop app on a mock backend (branch `herzian`). Plan 3: the backend and its proof (specified) |

---

## Tech stack

- **Mind:** Python 3.11, SQLite and NetworkX for the memory graph, numpy, PyTorch for the plastic organs.
- **Cortex (for now):** a GGUF model through llama-cpp-python, or llama.cpp's llama-server, the default: Qwen3.5-9B (`python -m tools.cortex_server`).
- **Embeddings:** `all-MiniLM-L12-v2`, local.
- **Speech:** OpenVox, fully offline.
- **Herzian Code app:** Tauri 2, React 18, TypeScript, xterm.js, 3d-force-graph. See [`desktop/README.md`](desktop/README.md).

---

## Project layout

```
Core/                 Alpha.py (the Brain), mind.py (wiring), config.py (settings), paths.py
Memory_Drive/         GraphMemory, Engine, Episodic, Working, Procedural, Plasticity, Reading
Executive_Drive/      Workspace, CognitiveLoop, WorldModel, Goals, Imagination, Inquiry, Agency, Curriculum
Motivation_Drive/     Drives, Reward
Emotion_Drive/        Affect, Arousal, Regulation
Self_Drive/           Identity, SelfModel
Language_Drive/       LLMRunner (the cortex interface)
Proof/                the proof harness: claims, contestants, statistics, evidence/
desktop/              the Herzian Code desktop app (Tauri + React), on branch herzian
Main.py               talk to Alpha in the terminal
state/                the live individual's memories and identity (committed)
models/               GGUF models and the embedder (not in git)
library/              what Alpha reads
tools/                cortex server, memory soak, predictive-coding tools
tests/  docs/         cross-drive tests; specs and plans
```

Each organ keeps its unit tests in its own `tests/` folder.

`state/` is a real individual's memories and identity. Handle it with care: tests and tools never touch it, and experiments sandbox through `ALPHA_STATE_DIR`.

---

## Running Alpha

Prerequisites: Python 3.11, the packages in `requirements.txt`, and a GGUF model in `models/`.

```bash
python -m venv .venv
```

```bash
.venv/Scripts/python -m pip install -r requirements.txt
```

Run the tests:

```bash
.venv/Scripts/python -m pytest -q
```

### The machine

Alpha runs on one laptop, the Legion (RTX 4060, 8 GB). It serves the cortex and runs the mind and the Herzian Code desktop app (`desktop/`; see `desktop/README.md`).

One-time setup:
1. Unzip llama.cpp's Windows CUDA build (`llama-*-bin-win-cuda-12.4-x64.zip` and `cudart-llama-bin-win-cuda-12.4-x64.zip`) into `tools/llama.cpp/`.
2. Put `Qwen3.5-9B-Q4_K_M.gguf` in `models/`.

Then start the cortex in one terminal:

```bash
.venv/Scripts/python -m tools.cortex_server
```

It serves llama-server's OpenAI-compatible API on port 8080, and refuses to start without `ALPHA_LLM_API_KEY` in `.env.local`.

`.env.local` overrides the shared `.env`, and it holds this machine's values:
- `ALPHA_LLM_BACKEND=remote`
- `ALPHA_LLM_URL`, pointing at that server
- the key

So the mind always thinks through that one llama-server and never loads a second model onto the GPU. Keep port 8080 closed on your router.

With the cortex up, talk to Alpha in a second terminal:

```bash
.venv/Scripts/python Main.py
```

Prove it:

```bash
.venv/Scripts/python -m Proof run --trials 10
```

---

## Development workflow

Each phase goes brainstorm → spec → plan → test-driven implementation → whole-branch review → live validation → merge. Specs and plans live in `docs/superpowers/`.

- **Every tunable lives in `.env`**, declared in code with `Core.config.setting("HERZIAN_...", default, "doc")`. Run `python -m Core.config sync` after adding one.
- **The injectable seam.** New cognition is added behind optional collaborators. With them absent, every gate falls back to prior behaviour byte for byte, which keeps the suite green as the mind grows.
- **Physics vs judgment.** Safety vetoes, numeric clamps and the identity "genome" stay fixed. Judgments about meaning move from hardcoded rules to learned ones.
- **LF line endings**, and tests run with `ALPHA_ENV_FILE=none`, so they see the code defaults.
