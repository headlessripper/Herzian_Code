# Alpha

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
| **The mind** (`Main.py`) | Works. A conversation in the terminal, with 6 drives and about 25 organs wired into one turn. |
| **Memory** | **Proven.** A fact told once survives a night and a restart (proven against the bare model). Alpha also knows whose fact it is when two people share a computer: 9/10, against 2/10 for model + vector store. See [PROOF.md](PROOF.md). |
| **The other organs** | Built and unit-tested, but **not yet proven** to change an outcome. Almost all of them are shaped around a single chat turn. |
| **Alpha Code desktop app** (`desktop/`) | Built on a mock backend: Tauri 2 + React, all 21 approved screens. It lives on branch `Alpha_Code` and has not been run live as an installed app yet. |
| **Alpha Code backend** | Specified, not built. Spec: [`2026-11-10-alpha-code-backend-design.md`](docs/superpowers/specs/2026-11-10-alpha-code-backend-design.md). The first build is the 30-minute proof: [`2026-11-10-alpha-code-30-minute-proof.md`](docs/superpowers/plans/2026-11-10-alpha-code-30-minute-proof.md). |

Nothing is claimed ("Alpha learns on its own") until the matching proof says PROVEN.

---

## Principles

1. **Cognitive authority belongs to Alpha.** Connected models (Claude, GPT, a local llama-server and others) are instruments. They supply language and reasoning. Alpha owns the objective, keeps the understanding, coordinates the work, judges the outcome, keeps the experience and learns from it.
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

### Alpha Code: the same mind, working on objectives

Alpha Code turns the mind from processing conversations into processing **objectives, actions, observations, consequences and experiences**. A task is one persistent cognitive process, and each step is a moment inside it.

```
 Tauri app (desktop/)  --JSON-RPC over WebSocket-->  Alpha Code sidecar (Python, bundled with the app)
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

### Next: the Alpha Code standard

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

**Programme A: Alpha Code** (now). The order Nate set:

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
| Alpha Code | Plan 2: the desktop app on a mock backend (branch `Alpha_Code`). Plan 3: the backend and its proof (specified) |

---

## Tech stack

- **Mind:** Python 3.11, SQLite and NetworkX for the memory graph, numpy, PyTorch for the plastic organs.
- **Cortex (for now):** a GGUF model through llama-cpp-python, or llama.cpp's llama-server over the LAN. The default cortex is Qwen3.5-9B (`python -m tools.cortex_server`).
- **Embeddings:** `all-MiniLM-L12-v2`, local.
- **Speech:** OpenVox, fully offline.
- **Alpha Code app:** Tauri 2, React 18, TypeScript, xterm.js, 3d-force-graph. See [`desktop/README.md`](desktop/README.md).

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
desktop/              the Alpha Code desktop app (Tauri + React), on branch Alpha_Code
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

Talk to Alpha:

```bash
.venv/Scripts/python Main.py
```

Prove it (the cortex must be up):

```bash
.venv/Scripts/python -m Proof run --trials 10
```

### Two laptops: the cortex on one GPU, the mind on the other

The Alpha Code desktop app (`desktop/`) runs on either laptop; see `desktop/README.md`.

`.env` is shared through git. Each machine's own values and the API key go in `.env.local`, which overrides `.env`. `.env.local` is committed to this private repo with the cortex laptop's values, so after pulling on the mind laptop, point `ALPHA_LLM_URL` at the cortex laptop.

**Cortex machine** (the Legion, RTX 4060, 8 GB):
1. Unzip llama.cpp's Windows CUDA build (`llama-*-bin-win-cuda-12.4-x64.zip` and `cudart-llama-bin-win-cuda-12.4-x64.zip`) into `tools/llama.cpp/`.
2. Put `Qwen3.5-9B-Q4_K_M.gguf` in `models/`.
3. Start the server:

```bash
.venv/Scripts/python -m tools.cortex_server
```

It serves llama-server's OpenAI-compatible API on port 8080 of the LAN, and refuses to start without `ALPHA_LLM_API_KEY` in `.env.local`. Allow the port through the Windows firewall on the private network, once, from an administrator PowerShell:

```bash
New-NetFirewallRule -DisplayName "Alpha cortex" -Direction Inbound -Protocol TCP -LocalPort 8080 -Profile Private -Action Allow
```

**Mind machine** (the Dell): put these in its `.env.local`:

```bash
ALPHA_LLM_BACKEND=remote
ALPHA_LLM_URL=http://Headless-X7:8080
ALPHA_LLM_API_KEY=<the same key as the cortex machine>
```

Then run `Main.py` as usual. Keep port 8080 closed on your router: LAN traffic is plain HTTP, protected only by the key.

---

## Development workflow

Each phase goes brainstorm → spec → plan → test-driven implementation → whole-branch review → live validation → merge. Specs and plans live in `docs/superpowers/`.

- **Every tunable lives in `.env`**, declared in code with `Core.config.setting("ALPHA_...", default, "doc")`. Run `python -m Core.config sync` after adding one.
- **The injectable seam.** New cognition is added behind optional collaborators. With them absent, every gate falls back to prior behaviour byte for byte, which keeps the suite green as the mind grows.
- **Physics vs judgment.** Safety vetoes, numeric clamps and the identity "genome" stay fixed. Judgments about meaning move from hardcoded rules to learned ones.
- **LF line endings**, and tests run with `ALPHA_ENV_FILE=none`, so they see the code defaults.
