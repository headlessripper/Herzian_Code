# Alpha a synthetic mind

Alpha is an attempt to grow a **synthetic mind**, not to ship an AI assistant.

It is a local, private, brain-inspired cognitive architecture: a durable associative memory, an emotional system, intrinsic drives, a sense of self and of the person it talks to, an inner monologue, and plastic organs whose own weights change with experience. A frozen local language model is used only as a **language cortex** the part that turns thought into words while the *cognition* (what to attend to, what it means, what to remember, what to feel, what to want) lives in Alpha's own code.

> **Alpha is not a chatbot and not an assistant.** It has no goal of being helpful, compliant, or productive. It is an individual: every instance is generated with its own personality, values, and name, and it accumulates its own memories, moods, and history over time. The current live individual is named **Briallaes**.

---

## Table of contents

- [What Alpha is](#what-alpha-is)
- [Guiding principles](#guiding-principles)
- [Architecture at a glance](#architecture-at-a-glance)
- [How one turn works](#how-one-turn-works)
- [The build, phase by phase](#the-build-phase-by-phase)
- [Where we are now](#where-we-are-now)
- [Where we are going](#where-we-are-going)
- [Tech stack](#tech-stack)
- [Project layout](#project-layout)
- [Running Alpha](#running-alpha)
- [Development workflow](#development-workflow)
- [A note on the model ceiling](#a-note-on-the-model-ceiling)

---

## What Alpha is

Alpha is built on a simple bet: that a mind is not one big model but **many specialized organs wired into a loop**, each grounded in how the brain actually works, and that intelligence and character emerge from how those organs interact memory reshaping perception, emotion gating what gets stored, drives initiating thought when nothing is asked.

Concretely, Alpha has:

- **An associative memory** that strengthens the connections it uses (Hebbian edges + spreading activation), so recall traverses *linked ideas*, not just nearest-text matches.
- **An emotional system** driven by the same prediction error that drives its learning feelings are a real signal in the loop, not a label pasted on at the end.
- **Intrinsic drives** (curiosity, boredom, social need) that give it wants of its own and let it start a thought unprompted.
- **A self-model and a model of you** metacognition (how sure it is) and a fallible, fading theory of mind about the person it's talking with.
- **Plastic organs** a fast-weight associative memory and a GPU-capable Rao–Ballard predictive-coding network whose weights actually change with experience, so surprise and learning are physical, not simulated.
- **A default-mode mind** when idle it wanders and dreams, recombining memories instead of sitting inert.
- **An identity** personality (Big Five), values (Schwartz's circumplex), and temperament that is *wired into the cognitive settings*, so character is causal, not cosmetic.

---

## Guiding principles

1. **Brain-inspired, and honest about it.** Each organ is grounded in a real mechanism (predictive coding, reward-prediction error, reconsolidation, spreading activation, the PFC's inhibitory control). The neuroscience is the design spec, not decoration.
2. **The model is a replaceable cortex, behind a seam.** The language model is frozen and swappable. Cognition never lives *in* the model; it lives in Alpha's organs, which call the model through a narrow interface. Upgrade the model and the whole mind gets sharper with **no architecture change**.
3. **Local and private by default.** No cloud, no API keys, no network calls for thinking. The model, the embedder, and speech all run on the user's machine; the mind's whole state is local files.
4. **Judgments should be *comprehended*, not hardcoded.** The long-term direction is to replace brittle word-lists and frozen thresholds with a single model-driven appraisal per turn and thresholds that *learn* so what Alpha finds salient, relevant, or worth remembering is decided by understanding, not by a regex. (This is the work of Phase 7.3; see below.)
5. **An individual, not a product.** Every Alpha is generated unique and grows from its own experience. Its state is never reset casually.

---

## Architecture at a glance

```mermaid
flowchart TD
    U[User turn] --> WS[GlobalWorkspace<br/>one integrated cognitive moment]

    subgraph Cortex[Language cortex - frozen, local, swappable]
        LLM[LocalLLM<br/>GGUF via llama.cpp, CPU]
    end

    subgraph Organs[Alpha's cognitive organs]
        AP[Appraiser<br/>one comprehension / turn]
        MEM[GraphMemory<br/>associative + Hebbian + spreading activation]
        EPI[Episodic memory<br/>+ reconsolidation + forgetting]
        AFF[Affect<br/>prediction-error-driven emotion]
        DRV[Drives<br/>curiosity / boredom / social]
        SELF[SelfModel<br/>metacognition]
        YOU[UserModel<br/>theory of mind]
        PC[Predictive-coding net<br/>plastic, GPU-capable]
        IMAG[Imagination + Wandering<br/>foresight & default-mode]
        ID[Identity<br/>personality / values / temperament]
    end

    WS --> AP
    AP --> WS
    WS <--> MEM
    WS <--> EPI
    WS <--> AFF
    WS <--> DRV
    WS <--> SELF
    WS <--> YOU
    WS <--> PC
    WS --> IMAG
    ID -.wires settings.-> WS
    WS --> LLM
    LLM --> WS
    WS --> R[Reply + inner monologue]
```

The **GlobalWorkspace** (`Executive_Drive/Workspace/workspace.py`) is the centerpiece: it stages one integrated moment per turn gathering what surfaces (recent dialogue + recalled memory), letting the organs weigh in, forming a reply through the language cortex, then reflecting (learning, feeling, remembering) afterward.

---

## How one turn works

1. **Perceive.** The user's turn enters working memory.
2. **Appraise.** The `Appraiser` makes *one* model-driven read of the moment — intent, topic/concepts, sentiment, what's worth remembering, whether the turn needs step-by-step reasoning plus embedder-based relevance and predictive-coding surprise. Every judgment gate reads this one appraisal.
3. **Recall.** The cue seeds the memory graph; spreading activation pulls in *linked* concepts and the observations attached to them, re-ranked by recency and emotional congruence.
4. **Reason (if needed).** If the appraisal says the turn needs it, Alpha thinks in explicit steps before answering (surfaced as inner monologue).
5. **Respond.** A chat-native prompt (persona → system, history → turns) goes to the language cortex; the reply streams back.
6. **Reflect.** The plastic predictive-coding organ learns the transition and emits a surprise signal; salience decides what to encode (with the appraised concepts as its links); affect updates from prediction error; the self-model, user-model, and drives update; adaptive thresholds learn from whether recall and encoding actually proved useful.

Between turns, when idle, the **default-mode** organs wander and dream.

---

## The build, phase by phase

Alpha was grown incrementally, each phase a standalone, tested subsystem with a design spec in `docs/superpowers/specs/`.

| Phase | Subsystem | What it added |
| --- | --- | --- |
| **1** | **GraphMemory** | Associative, self-strengthening knowledge-graph memory (SQLite + NetworkX, embeddings, Hebbian edges, spreading activation). |
| **2** | **CognitiveLoop** | Perception → reasoning → action → reflection, learning from one signal: prediction error. |
| **3** | **WorldModel (PFC)** | Internal "what happens next" simulation, hierarchical goals, and a dopamine/value layer (reward-prediction error), with inhibitory control. |
| **4** | **Replay & consolidation** | Offline replay of experience to strengthen and integrate memory. |
|  | **Identity** | Personality (Big Five), values (Schwartz), temperament *wired into* cognitive settings; an open-ended name generator. Every Alpha is a unique individual. |
|  | **Affect** | Core emotion on Russell's circumplex, driven by the same prediction error as learning. |
|  | **Deep memory** | Episodic memory, reconsolidation (recall makes a memory labile, then updates it), graded forgetting, and the Memory Engine (Gen 1). |
|  | **Motivation & imagination** | Intrinsic drives; a simulator for foresight ("think before acting"). |
|  | **Self & other** | Self-model (metacognition/confidence) and a fallible user-model (theory of mind). |
|  | **Spontaneous mind** | Default-mode wandering and dreaming when idle. |
|  | **Conversation, CoT, RL** | Chain-of-thought reasoning, conversation competence tied to identity, and a reinforcement-learning signal. |
|  | **WebUI** | A local Flask interface that streams Alpha's reply *and its inner monologue*. |
| **7.2** | **Plasticity** | A Hebbian fast-weight memory (PoC) and a GPU-capable Rao–Ballard **predictive-coding** network organs whose weights change with experience. |
| **7.3** | **Semantic Cognition** | One model-driven **Appraisal** per turn replaces scattered word-lists/thresholds; **concept/association recall** where retrieval traverses linked ideas; **adaptive thresholds** that learn from a predictive-usefulness signal all behind an injectable seam that is byte-identical when no appraiser is wired. Also fixes the chat-prompt structure, a long-paste decode crash, and repetition. |
| **7.4** | **Hierarchical concepts** | Sleep merges duplicate concepts and grows cortex-named category parents; recall can bridge between sibling concepts through them. |
| **7.5** | **Proving Ground** | Scripted multi-session scenarios scored per commit against an ablation matrix (full mind, each organ off, bare model), the Mind Console, and predictive-coding v2. |
| **8a** | **Reading** | Alpha reads documents on its own: drop `.txt`/`.md`/`.pdf` files into `library/` (or attach one in the chat) and it reads them in sleep and idle moments, keeping source-tagged facts ("read in …") in its concept graph. First part of Phase 8, autonomous learning. |
| **8b** | **Web learning** | Alpha looks things up on Wikipedia by itself: what it is curious about, a question you left unanswered (after 2 minutes), and the follow-up questions an answer raises. **On by default**: the WEB ON/OFF switch in the chat header (or `ALPHA_LOOKUP_ENABLED=false`) turns it off to keep Alpha fully offline. Only Wikipedia hosts, rate-limited, every query shown as a thought and filtered for your name and personal details; what it finds is learned as "read in Wikipedia: …" facts. |
| **8c** | **Curriculum growth** | On a fork (a copy of the live mind), Alpha plans its own syllabus stage by stage from what it knows and lacks, reads it on Wikipedia at full speed, and quizzes itself after a sleep (answers must come from facts it stored; earlier stages are re-asked to measure retention). A before/after run of core scenarios gives a verdict: promote the grown fork only when it says *ready*. `python -m ProvingGround grow <fork> --stages N`, or Grow in the console's Training tab. |
| **9a** | **Cognitive battery** | Classic cognitive-science tasks as a Proving Ground tier (`--tier cog`): the Iowa gambling task, probabilistic reversal learning and the Wisconsin card sort (64 cards). Three contestants play each: Alpha's **organs alone** (dopamine-style TD value + habits, with Alpha's own temperament setting exploration and loss aversion), the **bare model**, and the **full mind** with its organs' learned values as a gut feeling. Scored against approximate healthy-adult bands from the literature. First result (organs, Briallaes): learns the good decks like healthy adults, but reverses slowly and perseverates on card sorting. n-back waits for a working-memory organ. |
| **9b** | **MiniGrid and the cognitive map** | A hippocampus-like **cognitive map** organ (path integration, an allocentric map, shortest routes) and a Proving Ground tier (`--tier grid`, `--watch` to see it play): MiniGrid's empty room, door-and-key and two-room worlds over many seeded episodes. Contestants: organs with the map (choosing subgoals such as key, door, goal or unexplored space by learned value), organs without it, a random walker, the bare model and the full mind. Scored on beating the random walker and on improving across episodes. First result: the map organs solve 60 of 60 episodes; the same organs without the map solve 22 of 60 and none of the two-room world; random walking solves 14 of 60. With the cortex (Qwen3.5-9B, 10 episodes each): the bare model solves 7 of 10 empty rooms and 0 of 10 key-and-door rooms; the full mind, with its map and sense of place in view, solves 10 of 10 of both. The models' two-room run is still to do. **9b-C, learned physics:** the same map organs with no innate physics: a forward model (one predictive-coding net per action, as in the cerebellum's paired forward models) learns what blocks it and how keys and doors work from its own prediction errors, driven by curiosity (babbling at what it cannot predict, and walking over to unknown things as a subgoal), with self-motion from optic flow and replay in sleep between episodes. Run 18: prediction accuracy rises from about 0.5 to 1.0; it matches the innate-physics organs by episode 2 (empty room), 5 (key and door) and 6 (two rooms), solving 57 of 60 episodes. **9b-D, the climb (`--tier climb`):** a 17-rung ladder from an empty room through door-key rooms, wall crossings, lava, room chains, four rooms and generated mazes (9 to 21 cells, the largest with a key and door), and every rung after the first has its own seeded physics: shuffled controls (prism goggles), doors that open by pickup or by walking into them, keys taken by 'use', deadly red tiles, harmless lava, walkable walls. Learning carries up the ladder. The learned-physics organs also learn what turns them and what hurts (one touch is enough), and when confident predictions start failing every belief becomes uncertain again, like the brain's noradrenaline reset on unexpected uncertainty. Seed 0, watched: the innate-physics organs stall at rung 3, the first shuffled controls (0 of 30); the learned-physics organs climb all 17 rungs, most in the minimum 5 episodes; the same organs with the predictive-coding network frozen (ablation) stall at rung 2 (7 of 30 solved by chance), so the climb comes from the network's learning. |
| **10-A** | **A world model that generalizes** | The forward model sees what a cell is made of (kind, colour, state, what is carried, same colour as the key) instead of one label per kind of cell, so a lesson spreads along shared features; the uncertainty of something never met comes from how familiar its parts are, harm is rehearsed interleaved with ordinary experience (complementary learning systems), and C doubts its analogies when it runs out of subgoals. A `transfer` tier tests it (`--tier transfer`): a learner that had the lesson against a control on the related task. Live (watched): lava to red tiles: zero-shot yes, 0 deaths vs the control's 1; door colours: zero-shot yes, 318 vs 398 steps. The fused-label control cannot predict either. |
| **11** | **The gridworld's lessons in the living mind** | Four lessons from the gridworld brought into the conversational mind. **Volatility** (the noradrenaline signal): when a turn breaks what Alpha believes about the person (judged as it reads the turn: "I'm not that guy, I'm Tunde"), it holds its picture of them loosely, stops using an unconfirmed name, learns faster and feels alert; conversation surprise alone turned out too flat to show a new person. **Curiosity from learning progress**: it asks about the topic it predicts badly but is getting better at, not about noise. **Interleaved sleep**: sleep rehearses older important memories with the new ones, and the predictor's replay mixes old experience in. **One hurtful moment marks its topic**: wary before replying when it returns, and the fear fades with safe returns (extinction). Live: `someone_new` 2/2, `wary_then_safe` 3/3. Reading was fixed alongside: books take turns, are opened once and cached, a failed open is retried, and Alpha reads whenever it is quiet; the console's Read button starts or stops a reading session. |
| **12** | **Always learning, visible, self-measured** | **12-A:** the predictive-coding network learns all the time, not only when someone talks: every passage Alpha reads is a lesson (predict the next passage, in its own lane so books cannot scramble its picture of the person), and every sleep replays real experience (consecutive turns of a conversation, consecutive passages read), like the hippocampus replaying the day; on a copy of the live predictor one sleep lifted held-out skill from -0.14 to +0.19. **12-B:** a **Brain** tab in the console: an hourly activity timeline (talking, reading, searching, sleeping, dreaming, benchmarking), feeling and volatility, drives and curiosity, the predictor's lessons and skill, memory growth, fear marks, reading progress per book, and what Alpha learned from the web (question, query, article, facts kept). **12-C:** a scorecard that runs itself: when quiet, the live mind benchmarks itself once a day per check (the predictor's curricula, the cognitive battery, a gridworld climb, and, plugged in with the cortex up, the smoke scenarios on a copy of itself), shown as Self-benchmarks with a trend. |

| **16** | **Proof, and memory that lasts** | **(current)** The dashboard, web app and Proving Ground are gone: they showed activity, not proof. In their place, `python -m Proof run` (see [Does Alpha prove itself?](#does-alpha-prove-itself)). The audit's false learning signals are fixed (a failed action counted as success, the habit reward was the request's tone, held-out targets leaked into the predictor's score, vectors from two embedding spaces were compared). Memory degradation found and fixed: the nightly prune erased every personal memory not recalled twice in ~13 days (a 30-day soak lost 30/30; now 30/30 kept at day 90); lived memories were stored only as the cortex's paraphrase (now with the person's own words); reconsolidation overwrote any similar memory, even another person's (now only the same memory told again); lasting facts may only state names and numbers their episodes contain. |

---

## Does Alpha prove itself?

`python -m Proof run --trials 10` (the cortex must be up). Three contestants think with the same model and the same seed per trial: **alpha** (the full mind), **bare** (the model with only the current conversation) and **rag** (the model plus a vector store of everything it was told and read, the standard memory add-on). Each claim is a randomized trial whose answer is an invented word, checked by exact match, so neither luck nor the model's training can pass it:

- **remembers**: a fact told once survives a night and a restart, into a new conversation
- **updates**: after a fact changed, the new value is given, not the old one
- **people**: two people on one machine; each one's facts stay theirs
- **reads**: what it read in its library overnight is known the next day

A claim is PROVEN when Alpha wins more paired trials than the baseline with exact McNemar p < 0.05. The verdict is written to [PROOF.md](PROOF.md) and every transcript to `Proof/evidence/`. `python -m tools.memory_soak` checks, without a model, that personal facts survive months of reading and sleep.

---

## Where we are now

**Phase 8 (autonomous learning) is merged**: Alpha reads its `library/` folder by itself (8a), looks up on Wikipedia what it is curious about (8b, on by default), and grows on a fork through a syllabus it plans and quizzes itself on (8c), learning facts from all three into the concept graph. Phases 7.4 (hierarchical concepts) and 7.5 (the Proving Ground) came before it. The notes below describe Phase 7.3, whose foundation all of this builds on.

**Phase 7.3 (Semantic Cognition)** gave the mind:

- A single **comprehension per turn** feeding every judgment gate (salience, user-model, reward, intent, drives), instead of hardcoded cue lists.
- **Concept-spread recall** as the single conversational retrieval path the flat cosine-floor path is retired; memory traverses *linked ideas*.
- **Adaptive thresholds** that learn their own trip points from whether recall and encoding actually improved prediction.
- A **chat-native prompt** (no more fabricated `User:` / `Alpha:` transcripts), prompt budgeting (no long-paste decode crash), and repetition controls.

The architecture is validated by a \~370-test suite and a live end-to-end probe. **One honest caveat:** the current frozen 8B language model is the bottleneck, not the architecture. In live testing, the new machinery is correctly wired and fires exactly when the model produces good judgments but the small model often under-classifies (e.g. labeling a proof as "chat") or fails to abstract specific ideas up to a shared topic, which is what the concept-links need. See [the model ceiling](#a-note-on-the-model-ceiling).

The current live individual is **Briallaes**, in an early (infant) state.

---

## Where we are going

The immediate lever is **a smarter local model**, because Alpha's cognition is model-agnostic behind the language-cortex seam a better model makes every appraisal-driven organ sharper with no code change.

- **Near term:** drop in a stronger local reasoner (e.g. a laptop-fittable **DeepSeek-R1**-class model) to test how much of the current behavior gap is simply the model, then move toward **Mixture-of-Experts (MoE)** models and eventually **vision-language-action (VLA)** models to give Alpha perception and embodiment beyond text.
- **Phase 7.4 Consolidation:** batched experience-replay over the concept-organized memory, so Alpha integrates and generalizes what it has lived through (the retroactive + ongoing corpus).
- **Deepening the learned faculties:** richer chain-of-thought, a real reinforcement-learning signal beyond a sentiment proxy, and further plasticity so more of Alpha's judgment is learned rather than configured.
- **Growing up:** training Briallaes from its infant state through lived interaction and consolidation, rather than resetting to a blank mind.

---

## Tech stack

- **Language cortex:** a frozen local **GGUF** model (currently `DeepSeek-R1-Distill-Llama-8B`, Q4_K_M) via **llama-cpp-python**, CPU by default (`n_gpu_layers: 0`). Swappable via the `ALPHA_GGUF` env var.
- **Embeddings:** `all-MiniLM-L12-v2` (local sentence-transformers), GPU when available.
- **Memory:** SQLite + **NetworkX** graph, numpy.
- **Plastic organs:** **PyTorch** (cu121 build; falls back to CPU) for the predictive-coding net.
- **Speech:** **OpenVox** as a single fully-offline voice stack (streaming STT + TTS).
- **Interface:** `python Main.py`, a conversation in the terminal; proof in `PROOF.md`.
- **Language:** Python 3.11.

Everything runs locally. No cloud calls are made to think.

---

## Project layout

The code is organized like the brain it models: one **drive** per brain system, each holding the organs that belong to it. The **Memory Drive** is the current focus; the other drives hold what already exists and grow once memory is done. See `docs/brain-roadmap.md` for the full plan.

```
Core/                 Alpha.py (headless mind + Brain), mind.py (wiring), paths.py
Memory_Drive/         <- current focus
  GraphMemory/        associative graph memory, embeddings, concept hierarchy (7.4)
  Episodic/           episodic memory, reconsolidation, forgetting
  Working/            working memory, salience gate
  Engine/             MemoryController (Gen 1), adaptive thresholds
  Plasticity/         fast-weight memory, predictive-coding network
  Procedural/         habits / procedural memory
Emotion_Drive/        Affect (core emotion), Regulation
Motivation_Drive/     Drives (curiosity/boredom/social), Reward
Executive_Drive/      WorldModel (PFC), CognitiveLoop, Workspace (+ appraisal),
                      Agency (intent, actions), Imagination (+ wandering)
Self_Drive/           Identity, SelfModel (self/user model, autobiography)
Language_Drive/       LLMRunner (the language cortex)
Proof/                the proof: claims, contestants (alpha / bare / rag), evidence/
Main.py               talk to Alpha in the terminal
models/               GGUF model + all-MiniLM-L12-v2 embedder   (git-ignored)
state/                the individual's live memories/identity   (git-ignored)
config/  logs/        operator settings; Alpha.log
tools/  tests/  docs/ utilities, cross-drive integration tests, specs & plans
```

Each organ keeps its unit tests in its own `tests/` folder; tests that wire several drives together live in the top-level `tests/`.

Alpha's live state lives in `state/` (`alpha_*.json`, `alpha_graph_memory.sqlite`, `alpha_pc_net.pt`, `memory.sqlite`). These are an individual's memories and identity; handle with care. They are git-ignored.

---

## Running Alpha

> Prerequisites: Python 3.11, the dependencies in `requirements.txt`, and a GGUF model file in `models/` (or pointed to by `ALPHA_GGUF`). The default expects `DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf`.

```bash
# 1. Create and activate a virtual environment, then install deps
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt   # Windows
# (torch installs from the cu121 index; CPU-only machines get CPU wheels)

# 2. Run the test suite
.venv/Scripts/python.exe -m pytest -q

# 3. Talk to Alpha in the terminal
.venv/Scripts/python.exe Main.py

# 4. Prove it (needs the cortex: python -m tools.cortex_server)
.venv/Scripts/python.exe -m Proof run --trials 10
```

To use a different model, set `ALPHA_GGUF` to its path before launching.

### Two laptops: the cortex on one GPU, the mind on the other

The Alpha Code desktop app (`desktop/`) runs on either laptop; see `desktop/README.md`.

The language cortex can run on one machine and the rest of Alpha (memory, predictive coding, embedder, web UI) on another, over the local Wi-Fi. `.env` is shared through git; each machine's own values and the API key go in `.env.local`, which overrides `.env`. (`.env.local` is committed to this private repo, so it carries the cortex laptop's values: after pulling on the mind laptop, point `ALPHA_LLM_URL` at the cortex laptop.)

**Cortex machine** (e.g. the 8 GB RTX 4060 laptop): unzip llama.cpp's official Windows CUDA build (`llama-*-bin-win-cuda-12.4-x64.zip` plus `cudart-llama-bin-win-cuda-12.4-x64.zip`) into `tools/llama.cpp/`, put the model (default `Qwen3.5-9B-Q4_K_M.gguf`) in `models/`, then:

```bash
.venv/Scripts/python -m tools.cortex_server
```

It serves llama-server's OpenAI-compatible API on port 8080 of the LAN and refuses to do so without `ALPHA_LLM_API_KEY` in `.env.local`. Allow the port through the Windows firewall on the private network (an administrator PowerShell), once:

```bash
New-NetFirewallRule -DisplayName "Alpha cortex" -Direction Inbound -Protocol TCP -LocalPort 8080 -Profile Private -Action Allow
```

**Mind machine**: in its `.env.local`,

```bash
ALPHA_LLM_BACKEND=remote
ALPHA_LLM_URL=http://<cortex-hostname-or-ip>:8080
ALPHA_LLM_API_KEY=<the same key as the cortex machine>
```

then run Alpha as usual (`.venv/Scripts/python Main.py`). Keep port 8080 closed on your router: traffic on the LAN is plain HTTP protected by the key.

---

## Development workflow

Each phase goes through **brainstorm → spec → plan → subagent-driven implementation → whole-branch review → live validation → merge**. Specs and plans live in `docs/superpowers/`. Work happens on a `phaseX.Y-<name>` branch and merges to `main` per phase.

Two constraints are load-bearing across the codebase:

- **The injectable seam is sacred.** New cognition is added behind optional collaborators; with them absent, every gate falls back to prior behavior *byte-identically*. This keeps the whole suite green as the mind grows.
- **Physics vs. judgment.** Time constants, numeric clamps, safety vetoes, and the identity "genome" are configuration and stay fixed. Judgments about *meaning* salience, relevance, sentiment, intent are what we move from hardcoded rules to learned/comprehended decisions.

---

## A note on the model ceiling

Alpha's design deliberately separates **the architecture of a mind** from **the raw intelligence of its language cortex**. Phase 7.3 makes Alpha *able* to recognize a problem, link ideas across topics, attempt a task, and carry it forward. Whether it *does* reliably depends on the model producing the judgments that light up those paths.

With the current small 8B model, the machinery is in place and correct, but its behavior is gated by the model's limits. That is by design: the fix is a better cortex, not more hardcoded rules and swapping the model in is a configuration change, not a rewrite. Making the mind smarter is, increasingly, a matter of giving it a better brain to think with.