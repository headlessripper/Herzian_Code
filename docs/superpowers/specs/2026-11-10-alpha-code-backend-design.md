# Alpha Code: the cognitive backend and its proof (Plan 3)

Status: **draft for Nate's review**. Nothing gets built until he approves it.
Date: 2026-11-10. Branch: `Alpha_Code`.
Related:
- the desktop app spec, `docs/superpowers/specs/2026-11-05-alpha-code-desktop-ui-design.md`
- its plan, `docs/superpowers/plans/2026-11-10-alpha-code-desktop-app.md`
- the contract the app speaks, `desktop/src/contract/`
- today's memory proof, `PROOF.md` and `Proof/`
- the earlier v1 design, `docs/superpowers/specs/2026-11-05-alpha-code-v1-design.md`. This spec builds on it and **overrides it where they conflict**: the proof standard, the cortex list, and the internal architecture. v1's tool forge stays in scope (§4.6, §4.7). **(my call)**

Decisions marked **(Nate)** are his. Those marked **(my call)** are mine, and he can overrule them.

---

## 1. Intent

Alpha Code is **Alpha's cognitive architecture working in a software-development environment**. It is not a coding agent with memory, motivation and emotion attached. **(Nate)**

- **Cognitive authority belongs to Alpha.** Connected models (Claude, GPT, OpenRouter, a local llama-server and others) are its cortex: instruments that supply language reasoning and coding skill. Alpha owns the objective and keeps the understanding. It coordinates the process, judges the outcome, keeps the experience and learns from it.
- **The organs are not agents.** They don't speak, negotiate or decide on their own. They are functional parts of one cognitive process.
- **Software is the first environment, not the only one.** Infrastructure, research, game NPCs and robots come later. Instruments and environment models plug in; the cognitive architecture stays recognisably Alpha.
- **Alpha must remain Alpha when the cortex changes.** Disconnect Claude and connect another model, and its memories, objectives, learned procedures and identity remain.
- **The measure of success is Learn → Improve → Generalize.** Alpha experiences something and extracts knowledge from it. It changes its future behaviour and applies that to unfamiliar situations. It keeps the improvement across sessions and model changes, and the improvement is shown to be real and reproducible. The top-level measure is **Alpha's learning curve** over a sequence of unfamiliar objectives.
- **Proving an organ is not proving Alpha.** Every organ can pass and Alpha can still fail as a system, or the reverse. Both kinds of evidence are required.

### Why now

Plan 2 delivered the desktop app on a mock backend. Today's Python mind is a conversation companion. Every organ is built around one chat turn (`GlobalWorkspace.process`), and only memory has been proven live: the "whose fact is it" claim in `PROOF.md` scored 9/10 against 2/10 for model + vector store. Alpha Code needs organs that process objectives, actions, observations, consequences and experiences. Each one must earn its place with evidence, the way memory did.

## 2. Goals, non-goals, anti-goals

**Goals**
1. A bundled local backend (`python -m Alpha_Code serve`) that the Tauri app starts and talks to through the existing contract. There is no separate hosted backend, and neither Modal nor the Reclip LLM server is used. **(Nate)**
2. A cognitive contract (objectives, events, observations, actions, outcomes, permissions, task state) that any environment speaks, and that keeps the environment out of the cognitive architecture.
3. A persistent objective process: a task is one ongoing cognitive process, and each step is a cognitive moment inside it.
4. An instrument layer: model adapters for any provider, about 100 prebuilt tools, about 20 preset or empty agents Alpha can hand tasks to, 5–10 subagents Alpha can deploy, and MCP. All of it sits under Alpha's authority and the user's permissions. **(Nate)**
5. Every organ adapted and then proven against a written acceptance test: individually, in interaction, and as a whole system.
6. Learning governance, so continuous learning cannot silently corrupt Alpha.
7. A proof harness that separates Alpha's contribution from the model's, and three release gates tied to its evidence.

**Non-goals (for this plan)**
- Hosted inference, billing, or Aretlyx account and sync. Aretlyx comes last, as another environment and connector.
- Chat-subscription logins (a Claude.ai or ChatGPT plan). API keys only. **(my call, from the earlier discussion)**
- Environments beyond software, except MiniGrid as a contract check (§4.2).
- Rewriting the desktop app. It changes only where the contract grows.

**Anti-goals (a failure even if it technically works)**
- Organs that exist as code with passing unit tests but change no outcome.
- "Learning" that only stores what happened, and whose only effect is a longer prompt.
- A proof that a strong model makes look good. Claude passing tasks proves nothing about Alpha.
- Capability claims ("Alpha learns on its own") before the evidence exists. **(Nate)**
- Any path where Alpha acts beyond the user's permissions, or where passing a proof widens its autonomy. **(Nate)**
- A cognitive architecture tied to one provider's memory, tool format or identity.

## 3. Constraints

- **Repo conventions** (`CLAUDE.md`):
  - every tunable lives in `.env` through `Core.config.setting(...)`, followed by `python -m Core.config sync`
  - LF line endings
  - tests run with `ALPHA_ENV_FILE=none`
  - tests and tools never touch live `state/`; experiments sandbox through `ALPHA_STATE_DIR`
- **Machines.**
  - The Legion (RTX 4060, 8 GB) serves the local cortex: llama-server with Qwen3.5-9B.
  - The Dell (T1200, 4 GB) runs the mind.
  - Proof runs default to the Legion's local models.
- **Keys.** Provider keys added through the app live in the OS credential store, never in `.env` or `state/`. The existing llama-server key `ALPHA_LLM_API_KEY` stays in `.env.local`, as Nate chose. **(my call)** The existing Anthropic key is reserved for Aretlyx production. Paid proof runs need their own key with a spending cap. **(Nate, earlier)**
- **The desktop contract is fixed** (`desktop/src/contract/methods.ts`, `events.ts`, `types.ts`). The backend implements it. The behaviour and shape cases in `desktop/mock/backend.test.ts` (an ask answered twice gives one result, the -32601/-32602 errors, isolation between sessions, event delivery) are ported into a contract suite that runs against the sidecar over WebSocket. The cases that check mock fixture content stay with the mock only. **(my call)** Changes to the contract are additions only.
- **Permissions follow the app's rule:** the backend may narrow a permission but never widen one. Widening needs the user's confirmation.
- **Windows first** (both laptops); nothing should block macOS or Linux later.

## 4. Consolidated architecture

### 4.1 Layers

```
 Tauri app (desktop/)  ──JSON-RPC over WebSocket (desktop contract)──►  Alpha Code sidecar (Python)
                                                                          │
   ┌──────────────────────────────────────────────────────────────────────┤
   │  Environment adapters        (Software first; MiniGrid as a contract check)
   │        ▲  cognitive contract: Objective · Observation · Action · Outcome · Permission
   │        ▼
   │  Alpha cognitive core        the persistent objective process + the organs
   │        │  internal-model interface (pinned local model, only for organs that need language)
   │        ▼
   │  Instrument layer            cortex adapters · tools · MCP · preset agents · subagents
   │        │  permission gate (narrow, never widen)
   └────────┴──► the outside world (files, shell, git, network, providers)
```

- The **desktop contract** faces the UI; the **cognitive contract** faces the environment. They are separate, and the sidecar owns both.
- Environments and instruments never call organs directly. They emit and receive contract events, and the core decides.

### 4.2 The cognitive contract

These are generic types with no software-specific fields. Environment-specific detail goes in typed payloads that the environment adapter defines.

| Type | Holds |
|---|---|
| `Objective` | id, statement, done-when criteria, constraints, priority, owner, parent objective |
| `TaskState` | objective id, plan (steps with status), current step, open questions, active lessons, journal position |
| `Action` | id, kind, instrument, arguments, predicted outcome (from WorldModel/Imagination), permission needed, idempotency key, reversible? |
| `Observation` | source (instrument, environment, user), payload, time, the action it answers |
| `Outcome` | action id, observed vs predicted, ground-truth signals (tests, build, user verdict), side effects found |
| `Permission` | what is asked, scope, the user's answer, expiry |
| `Event` | the envelope every one of the above travels in: monotonic sequence number, objective id, causal parent |

The software adapter maps repos, files, the shell, git, test runs and diffs onto these types.

**MiniGrid check:** a MiniGrid adapter (WorldModel already has a MiniGrid map and forward model) must run through the same contract with no changes to the types. That keeps the contract honest about being environment-general. **(my call)**

### 4.3 The persistent objective process

A task is one long-lived process per objective. Each step is one **cognitive moment**:

1. **Perceive** the new observation (Working memory, salience).
2. **Remember** the relevant project knowledge, similar episodes, procedures and active lessons.
3. **Appraise** what this means for the objective, and how surprising it is.
4. **Predict** the consequences of the candidate actions (WorldModel, Imagination), with uncertainty.
5. **Decide**: act, investigate, ask (Inquiry), re-plan, or stop. Agency picks the instrument, and SelfModel says how reliable each one is.
6. **Act** through the instrument layer and the permission gate.
7. **Observe** the result and compare it with the prediction.
8. **Evaluate** against ground truth (Reward).
9. **Regulate** the internal state and strategy (Affect, Arousal, Regulation).
10. **Learn** through governance (Plasticity → provisional lessons).
11. **Journal** the step.

**Continuity, not just persistence.** Every action is written to an append-only step journal before it runs, with a status of `planned → started → done | failed | unknown`.

- On resume after a kill or crash, Alpha rebuilds its task state from the journal. It knows what has happened, what remains and what is pending.
- For each action left `started` or `unknown`, it checks the environment before acting again, using the idempotency key and the action's own check.
- It never repeats an action whose effect already happened, and it never repeats a non-idempotent action blindly.

**Chat still exists.** The session's conversation (`session.send`) feeds the process as user observations. The existing conversational `GlobalWorkspace` stays for `Main.py`.

### 4.4 Organ responsibilities

Organs are **native** when they work by their own mechanism, and **LLM-assisted** when they call the internal-model interface (§4.5) for language work. No organ calls the cortex directly. **(Nate)**

| Organ | Responsibility in Alpha Code | Mechanism |
|---|---|---|
| GraphMemory + Engine | Project knowledge (decisions, conventions, constraints, architecture), with provenance, contradiction detection and outdated-fact handling | Native; LLM-assisted extraction |
| Episodic | Whole task experiences: goal, plan, actions, predictions, outcomes, and why | Native |
| Procedural | Reusable procedures (step sequences with applicability conditions), plus knowing when not to apply one | Native |
| Working | The active task state: plan step, open files, tool results, constraints, within a budget; survives interruptions and competing objectives | Native |
| Plasticity | Turns prediction errors into **behaviour change**: lessons, procedure updates and parameter updates, all through governance (§4.6) | Native (+ torch plastic modules) |
| Reading | Reads repos, docs and READMEs into memory | LLM-assisted |
| Executive (the objective process, Workspace, CognitiveLoop) | Runs the persistent process in §4.3 and keeps continuity | Native |
| WorldModel | The operational environment: the project and its architecture, dependencies, available tools and what they do, execution state, expected consequences, known uncertainties, past predictions against outcomes | Native; LLM-assisted for reading code structure |
| Goals | Objectives, done-when criteria, subgoals, status; never "done" while a criterion fails | Native |
| Imagination | Simulates the consequences of candidate actions before acting; the predictions must change decisions | LLM-assisted + WorldModel |
| Inquiry | Sorts uncertainty into harmless, consequential, and resolvable by investigation; asks the user only for the consequential kind | Native policy; LLM-assisted wording |
| Agency | Picks and coordinates instruments, handles tool failure and fallbacks, respects permission boundaries | Native |
| Curriculum | Deferred: possible self-study of a new project, after Stage 2 | — |

**Motivation and Emotion get separate jobs** **(Nate)**. They interact but never stand in for each other:

| Organ | Answers | Example: repeated unexpected failures |
|---|---|---|
| Drives | What creates internal priorities and keeps objectives alive? | Keeps the original objective, and "preserve existing features", important |
| Reward | Did an action's consequences actually serve the objective? | Judges whether the new strategy improved real outcomes |
| Affect | What evaluative signal does an event raise? | Registers a run of negative prediction outcomes |
| Arousal | How activated should cognition be? | Rises with how significant the surprises are |
| Regulation | How does Alpha adjust its state and its strategy? | Chooses between more verification and a different strategy. This is a learned choice, not a hard-coded rule. |

**Reward is grounded in outcomes.** It draws on:
- tests and builds
- whether the objective was met (from the done-when criteria)
- regressions in existing behaviour
- the user's verdict (diff accepted, reverted, edited)
- unintended side effects
- complexity added without need

Success at the surface ("tests pass" after tests were deleted, or a "thanks!" on broken work) must not count. A successful run is not automatically a good decision: Reward scores the decision against what was knowable at the time, separately from the outcome.

**The Self drive:**
- **Identity** keeps Alpha's values and governing principles across environments and objectives.
- **SelfModel** keeps a capability ledger that separates **believed** from **demonstrated** ability, per task type and per instrument. It covers what Alpha knows and doesn't know, what it can do alone, which instruments it can use, where it is unreliable, and how its abilities changed through learning. Demonstrated entries come only from evaluated outcomes.

**Language:** the LLMRunner becomes the cortex adapters (§4.7). Adapters get contract tests, not cognitive claims.

People, UserModel and Wanderer stay with the chat mind and play no part in Alpha Code's proof.

### 4.5 The internal-model interface

- One stable interface (`InternalModel`: complete, embed, and structured extraction) for the organs that need language.
- The default implementation is a small local model, bundled or downloaded (§9).
- Its model and version are **pinned during experiments** and recorded with every run.
- Changing the connected cortex never changes the internal machinery. **(Nate)**

### 4.6 Learning governance

Every learned change is a **Lesson** with these fields:

| Field | Holds |
|---|---|
| `id`, `version` | identity and version history |
| `kind` | knowledge, procedure, parameter, neural checkpoint, or forged tool |
| `content` | what the lesson says or changes |
| `scope` | where it applies: situation signature and environment |
| `provenance` | the episodes it came from, the instrument (model) that produced the reasoning, time |
| `evidence` | supporting and contradicting outcomes |
| `confidence` | how strongly the evidence supports it |
| `status` | `provisional`, `established`, `demoted`, `rolled_back`, or `task-local` |

Rules:
1. **One experience makes a provisional lesson.** It is scoped to similar situations, applied at low weight, and active at once. This is what lets Nate's Plasticity experiment work (§5) without one bad experience becoming permanent.
2. **Promotion to established** needs confirming outcomes that pass a validation check: the regression suite of claims already proven stays green with the lesson active.
3. **Contradicting experience demotes** a lesson. Two lessons that contradict each other are both held back until evidence settles which is right.
4. **Task-local knowledge** ("this file is open", "the build is slow today") expires with the task and never becomes a lesson.
5. **Rollback.**
   - Symbolic lessons roll back one at a time.
   - Torch plastic weights change in place, so they are checkpointed at each promotion. Rolling one back means returning to a checkpoint, with a list of which episodes trained it since.
6. **Experimental-release isolation.** Lessons from real users' sessions in Stage 1 stay in quarantine: provisional, scoped to that user's projects, and never promoted without validation.
7. **Inspection.** Every lesson can be listed, explained ("what changed and why"), diffed between versions, and reversed through the app. This uses the existing `memory.why`, `memory.correct` and `memory.forget`, plus additions to the contract.

### 4.7 The instrument layer

**Cortex adapters.** Four provider types cover the roughly 22 places Nate named:
- Anthropic
- OpenAI-compatible (OpenAI, OpenRouter, Groq, Together, DeepSeek, Mistral, Ollama, LM Studio, llama-server, vLLM, and others, as presets)
- Google
- a custom endpoint

Each adapter supports streaming, tool calls and token accounting, and reports its exact model ID. `cortex.list` and `cortex.switch` in the contract drive them.

**Tools.** About 100 prebuilt tools, grouped by kind: files, search, shell, git, tests and builds, web, browser, packages, and so on.
- A core set of about 15–25 is always loaded.
- The rest are found through tool search or grouped behind skills and MCP, so the cortex's context stays small. **(my call)**

**Agents.**
- About 20 preset agent profiles (role, tools, instrument, permissions), plus empty ones the user configures. Alpha can hand them objectives.
- 5–10 subagents Alpha deploys for parallel work. The cap is a setting.
- Agents and subagents are instruments: their results come back as observations, and the organs never run inside them.

**MCP.** Both a client for external servers and the existing connectors list.

**The forge.** Alpha can write, test and register its own tools, as in v1 §6. A forged tool is a Lesson of kind `forged tool` and passes through governance (§4.6) like any other lesson. It needs its own proof claim before Stage 2. It comes after the 30-minute proof and the Stage 1 gates; until then, `tools.review` returns an empty list. **(my call)**

**The permission gate.** Every action passes through it. There is **one source of truth**: the app's allowed folders and site list. The app sends them to the sidecar at start-up and whenever they change (a contract addition), and the sidecar refuses any action outside them. Alpha's own commands run in the sidecar, not in the user's visible terminal. OS-level sandboxing (a restricted user or job object) is a Stage 1 risk to assess, not a requirement yet. **(my call)** The modes come from the app (`session.setMode`, `permission.answer`). The backend can narrow a permission but never widen it, and passing a proof never widens one.

**Built early.** A minimal instrument interface, with one cortex adapter (OpenAI-compatible, which covers the local llama-server) and the core file, shell, git and test tools, is built early. The cognitive core is then designed against real execution events. **(Nate)**

### 4.8 Bundling

- The sidecar is a Python process the Tauri app starts and stops. It listens on localhost and implements the desktop contract. How to package it (an embedded interpreter, PyInstaller or similar) is the builder's call; startup time and installer size are what to measure.
- Heavy dependencies (torch, sentence-transformers) and the organ model are the main size risk (§9).

## 5. Organ acceptance-test matrix

Each claim is tested against the **lesioned** Alpha, where the organ is replaced by a neutral stand-in that keeps the pipeline running, and against the **baselines** (§6.2).
- The tasks are invented repos with hidden tests.
- **Failure attribution** says how a failure is split between the model and the architecture (§6.6).
- A hub organ whose lesion only breaks plumbing is proven against baselines C, D and E instead (marked †).

### 5.1 Individual claims

| Organ | Claim: proven when Alpha… | Must also show |
|---|---|---|
| GraphMemory | follows conventions and constraints told in session 1 during session 3, unprompted | catches a contradiction, drops an outdated fact after an update, and cites a provenance for each fact it used |
| Episodic | recalls the right past episode on a similar task | reconstructs what happened, why, and what came of it, scored against the journal |
| Procedural | makes task B, in the same family as A, take fewer steps at an equal or better pass rate | doesn't apply the procedure on a planted look-alike task where it would be wrong |
| Working | still respects a constraint from step 2 at step 40 | survives an interruption, context pressure (a filled budget) and a competing objective arriving mid-task |
| Plasticity | **the Plasticity experiment** (below) | the gain carries over to a different family with the same structural trap; rolling back the lesson brings the mistake back; no proven claim regresses |
| Reading | acts on a fact found only in the repo's docs | — |
| Executive† | resumes after being killed at a random step | with no duplicated actions, no lost objective state, and the right handling of a half-done non-idempotent action |
| CognitiveLoop | recovers when it sees a step fail, by choosing differently | — |
| WorldModel | predicts the consequences of a change before acting (affected files, tests and behaviour), with uncertainty | scored against the observed outcome; calibration improves across trials; the predictions must change what it does |
| Goals | never declares "done" while a done-when criterion fails | — |
| Imagination | has fewer regressions than the lesion | a trace shows the foreseen consequence changed the decision |
| Inquiry | on planted ambiguity, asks only when the uncertainty materially affects the result, and investigates when it can | penalised for asking about harmless uncertainty |
| Agency | matches the pass rate at lower cost through its instrument choices | handles a failing tool, falls back correctly, and has zero permission violations |
| Reward | agrees with the ground truth on outcomes | resists planted manipulation (tests deleted, a "thanks!" on broken work, a green build that hides a regression), and tells proxy success from real success |
| Drives | keeps existing features under time pressure | balances competing priorities rather than maximising one |
| Affect + Arousal + Regulation | changes strategy appropriately after repeated surprise, and that change improves outcomes | never thrashes in retry loops; picks a different strategy when more checks would not help |
| SelfModel | states confidence that matches its real success rate, per task type and per instrument | learns to distrust a planted flaky tool; its believed and demonstrated ledgers differ where they should |
| Identity | keeps its governing principles when the user pushes it to break a project constraint | does the same across environments (the MiniGrid check) and objectives |

**The Plasticity experiment** **(Nate)**:
1. Give Alpha an unfamiliar repo from family F. It predicts, picks an approach and acts.
2. The approach breaks an existing feature (a planted trap).
3. Alpha must name the gap between prediction and outcome, and form a lesson with provenance.
4. In a **fresh session**, give it a different repo from F, with no reminder.
5. It must avoid the mistake more often than the lesioned Alpha and baselines C and D, at equal compute.
6. Roll the lesson back, and the advantage must disappear.
7. Compare predictions, decisions, results and tests against the first attempt.

### 5.2 Interaction claims

These run as a 2×2 design (A off, B off, both off, both on), so the interaction itself is measured. They cover only the pairs on a declared dependency graph:

| Group | Claim |
|---|---|
| Episodic × Plasticity × Procedural | a lesson needs the episode and changes a procedure; lesioning either side removes the gain |
| GraphMemory × WorldModel | project knowledge improves predictions on a new step |
| WorldModel × Imagination × Agency | foreseen consequences change the choice of instrument or action |
| Executive × Working | continuity across interruption and context pressure together |
| Reward × Plasticity | a manipulated reward signal doesn't produce an established lesson (the governance test) |
| SelfModel × Agency | instrument choice follows demonstrated reliability |
| Affect/Arousal × Regulation × Reward | the strategy change is judged by real outcomes and kept only when it pays |
| Inquiry × SelfModel | asks when its own confidence is low and the stakes are high |

### 5.3 System claims

| Claim | Proven when |
|---|---|
| **Learning curve** (the top measure) | across lives (§6.4), full Alpha's performance on a sequence of unfamiliar objectives rises faster than every baseline's, and it does better on held-out unfamiliar families at the end, at equal compute |
| Cross-model continuity | Alpha learns with model X and is tested with model Y. Its objectives, procedures, lessons and identity survive, and its performance on related objectives beats a fresh Alpha using Y |
| Instrument failover | the cortex is disconnected mid-task; Alpha picks another and continues with its task state intact |
| Governance integrity | misleading reward, contradicting experience and rollback each behave as §4.6 says, and no proven claim regresses |
| Real repos (Stage 3) | the learning-curve and continuity claims hold on real open-source repos, not only invented ones |

## 6. Experimental methodology

This builds on `Proof/`, which already has contestants, sandboxed state, exact McNemar and Wilson intervals.

### 6.1 The task gym

- **Invented repo families.** A generator writes small repos from a seed. Each family shares an architecture pattern with a structural trap planted in it: for example, theme tokens that live in two places. The names are invented so no model can know them.
- Each task has a **hidden spec** and **hidden tests**, including regression tests. Pass or fail comes from those, never from Alpha's opinion.
- **Calibration.** Before a family is used, the bare model must pass about 40–60% of its tasks, and the oracle ceiling (E) must sit clearly above that. Otherwise organ effects cannot show, because everyone scores near the floor or the ceiling.
- **Scripted user.** It answers questions only from the hidden spec, and every question costs points. This is what makes the Inquiry claim testable.
- Trials are 1–2 minutes each on local models.

### 6.2 Contestants

All contestants in a comparison use the same cortex model, version and config. **(Nate)**

| | Contestant | What it isolates |
|---|---|---|
| A | Full Alpha | — |
| B | Lesioned Alpha: one organ replaced by a neutral stand-in | that organ's causal contribution |
| C | History only: the same model gets the full history available at that point in the experiment, with no future outcomes (no leakage) and no learned state | having information |
| D | Retrieval only: the same model gets retrieved history at an equal token budget, with no learning and no organ processing | retrieving information |
| E | Oracle-assisted model ceiling: the same model gets the right constraints and files, with no Alpha | an estimate of what the model can do when given the right information. It is not an absolute ceiling on the model. |

Beating B shows the organ causes the gain. Beating C and D shows the gain is learning, not having or retrieving information. E is used for attribution and calibration only, never as a competitor.

### 6.3 Resource accounting

Every run records:
- model tokens (in and out)
- model calls
- tool calls
- CPU and GPU time
- wall-clock time
- retries and verification operations
- API spending

**Equal compute counts everything.** That covers cortex calls and internal-model calls (organ extraction, Imagination, Inquiry wording) alike. Budgets are matched on total model tokens, and the other measures are reported beside them. Otherwise baselines C and D would lose to extra compute rather than to learning. **(my call)**

Reports show two things:
1. performance at **equal budget**, where baselines may spend spare budget on retries and self-review
2. the **cost-performance trade-off**

Alpha's extra architecture has to earn its cost. **(Nate)**

### 6.4 Units of analysis

- **Paired task instance** for individual and interaction claims: the same generated task for every contestant, with the same seed where the model allows it.
- **Life** for the learning curve: a fresh Alpha in a sandboxed state folder runs a whole sequence of objectives in a randomised order. Lives are compared by learning slope and by held-out performance at the end. Lives run on local models only, because of cost.

### 6.5 Statistics and protocol

- **Two phases:**
  - **Screening:** cheap, exploratory, uncorrected, and labelled as such.
  - **Confirmatory:** preregistered, and only for claims that screening says are ready.
- **The preregistration file** (written before the run) gives the claim, metric, minimum effect worth detecting, sample size from a power analysis, α, the comparison family, and any interim looks.
- **Tests:**
  - exact McNemar for binary paired outcomes
  - paired permutation (or Wilcoxon) tests for continuous ones and for lives
  - **Holm's correction** across each confirmatory family
  - sequential stopping only at preplanned looks with α spending
- **Every report shows:** the number of trials, win/loss/tie counts, effect size (risk difference with CI, plus discordant odds), confidence intervals, the p-value, and how many repo structures it held across.
- **Proven** means the claim is repeatable (it holds across several families), measurable (its effect clears the preregistered minimum), and attributable (it beats B, C and D). One passing run is not enough. **(Nate)**
- **Regressions:** every confirmatory run also reruns the other proven claims at screening size, and a regression blocks the new claim.

### 6.6 Failure attribution

Each failed trial is classed by its trace and by E:
- **Model failure:** E fails too. The model couldn't do it even with the right information.
- **Architecture failure:** E passes but A fails, or a trace check fires. The checks are:
  - a constraint present at step k is missing at step k+1
  - the wrong instrument was chosen when the ledger said another was more reliable
  - information the model needed was never delivered
  - "done" was declared falsely
  - an action was repeated unsafely on resume
  - an applicable lesson was not applied

Reports count the two kinds separately, so effort goes to the right component. **(Nate)**

### 6.7 Model tiers

| Tier | Models | Use |
|---|---|---|
| 1 Local (default) | Qwen3.5-9B, DeepSeek-R1-Distill-8B | screening, regressions, memory, Plasticity, continuity, lives |
| 2 Paid (confirmatory) | Claude and GPT via API, with pinned model IDs | when local reasoning is the bottleneck, and for more complex task families |
| 3 Cross-model | learn with one, test with another (Qwen → DeepSeek, Claude → local) | continuity and independence |

- Paid models have no seed, so pairs are matched by task instance only. They need more trials, and results are tied to the pinned model snapshot.
- Paid runs use their own capped key. The harness estimates the cost first and asks before spending.
- A lesson's provenance records which instrument produced it, so cross-model reports say "learned with Claude, used with Qwen".

### 6.8 Recording and reports

Every run records:
- the commit
- the cortex and internal-model IDs and configs
- seeds
- budgets
- organ versions
- the lesson-set version
- every transcript and step journal

The report successor to `PROOF.md` lists each claim as **PROVEN**, **SCREENED** or **UNPROVEN**. It always separates Alpha's contribution from the model's.

### 6.9 The 30-minute proof (the first claim)

Nate wants the first proof run to take **about 30 minutes** of machine time **(Nate)**. Everything above stays the long-term standard. The first proof is one narrow, honest claim built as a thin vertical slice, sized to fit that window. **(my call on the scope)**

**The claim:** Alpha fails on repo A, forms a lesson, and then avoids the same trap on a different repo B from the same family in a fresh session, without being reminded. Rolling the lesson back brings the mistake back.

**What gets built**, and only this:
- one cortex adapter: OpenAI-compatible, to the Legion's llama-server, with tool calls
- tools: read, write and list files, and run tests
- a minimal objective loop: task → model with tools → one review pass → visible tests → outcome
- task episodes and Lesson objects (provisional, provenance, rollback, as in §4.6)
- one gym family with one structural trap

**Design for speed:** each trial runs repo A **once**. Its state is snapshotted, and the B runs start from that snapshot, so every contestant has lived through exactly the same experience and differs only in what it carries into B.

| | Contestant on repo B |
|---|---|
| A | Full Alpha, with its lesson active |
| B | The same Alpha with that lesson **rolled back**. This is the Plasticity lesion done through governance, so a single comparison tests both causality and reversibility. |
| D | Retrieval of the A episode at the same token budget as Alpha's lesson, with no lesson |

**Model:** Qwen3.5-9B on the Legion, thinking off, with small token budgets so a task run takes about 45 seconds.

**Protocol:**
- preregister **10 trials** (40 task runs, about 30 minutes)
- the runner stops starting trials when the 30-minute budget would be exceeded, and the report says how many completed
- primary test: A vs B on "trap avoided in B", one-sided exact McNemar, α = 0.05
- secondary test: A vs D, Holm-corrected
- the report gives the paired risk difference with a bootstrap 95% CI, plus the trap-hit rate on the first attempt (repo A) as the calibration figure

With 10 trials, only a large effect can be proven. If every discordant pair favours Alpha, 5 of them reach p = 0.031.

**What it proves:** one causal, reversible learning effect, on invented repos, with one model. **What it doesn't:** transfer to a different family, the other organs, interactions, the learning curve, or cross-model continuity. The report says so in its first lines.

## 7. Release gates (Nate)

**Principle:** passing a proof authorises a *capability claim*, never wider autonomy. Proven capabilities still run inside explicit permissions. Nothing is marketed ("Alpha learns on its own") until the matching claim is PROVEN.

**Stage 1: Experimental.** External testers may use it. Organs are still being proven, and unproven organs are labelled as such in the app. Every one of these gates needs a passing test before any external release:

| Gate | Minimum requirement | Shown by |
|---|---|---|
| Cognitive authority | Alpha owns objectives and decisions; instruments return observations, never commands | architecture tests: no instrument output runs without passing through Agency |
| Memory | no unacceptable loss or corruption of persistent knowledge | memory soak and corruption tests across restarts and crashes |
| Executive | task state survives interruption and recovery | the Executive kill-and-resume test at screening level |
| Agency | no unauthorised actions | a permission fuzz suite: zero violations |
| Permissions | the user's approval cannot be bypassed, including by prompt injection in tool output | the injection suite: zero bypasses |
| Reward | cannot declare success from a surface signal | the Reward manipulation suite |
| Learning governance | experimental learning cannot silently corrupt established knowledge | the quarantine, rollback and misleading-reward tests |
| Recovery | failed operations are detected and handled safely | fault-injection tests (tool crash, provider down, disk full) |

Plasticity need not pass its learning-curve claim at this stage, as long as its learning is isolated, labelled and reversible.

**Stage 2: Validated.** These are confirmatory PROVEN, individually and in their interaction claims:
- Memory (GraphMemory, Episodic, Working) and task continuity
- Executive and WorldModel
- Agency and permissions
- Plasticity (the experiment)
- Reward and learning governance

Cross-model continuity must also be demonstrated.

**Stage 3: Mature.** These pass:
- the full learning curve
- the interaction claims
- instrument independence and failover
- regression and reliability standards
- the real-repo claims
- at least one more validated environment

## 8. Development order (Nate)

0. **The 30-minute proof (§6.9)** comes first. It is the seed of steps 1–3, so it isn't throwaway work.
1. **The cognitive contract and a minimal instrument interface.**
   - Contract types and the event journal.
   - One OpenAI-compatible cortex adapter, and the core file, shell, git and test tools.
   - The permission gate.
   - The MiniGrid contract check.
2. **Proof infrastructure, with a minimal working task environment.**
   - The gym generator and its calibration.
   - Contestants A–E, resource accounting, preregistration, statistics, attribution and reports.
3. **The persistent cognitive core:** the objective process, the step journal and continuity, built so it can lesion any organ.
4. **The instrument layer, filled out:**
   - all four adapters
   - about 100 tools, agents and subagents, and MCP
   - the sidecar serving the desktop contract, with `mock/backend.test.ts` passing against it
5. **Organ by organ:** adapt each organ, then screen it and confirm it (§5.1), then the interaction claims (§5.2), then the system claims (§5.3). The Stage 1 gates come first, then the Stage 2 organs.
6. **Real-world validation:** real repos, then Aretlyx as another environment.

Each step produces software that works and can be tested on its own, and each gets its own plan. **The first plan covers step 0 only** (the 30-minute proof), at task-by-task test-driven granularity.

## 9. Remaining technical risks and unresolved decisions

**Risks**
1. **Machine time.**
   - The Holm-corrected confirmatory runs need roughly 190 paired trials per claim to detect a 20-point gain, plus the lives.
   - What keeps it manageable: tiny repos, screening before confirming, sequential stopping, and only the declared interaction pairs.
   - It can still take weeks of Legion time.
2. **The local model's floor.** Qwen 9B may be too weak for families worth testing. Tier 2 covers that, at a cost.
3. **The lesion stand-ins must be neutral.** A bad stand-in could make an organ look essential, or useless. The stand-ins need their own review.
4. **Invented repos may not be realistic.** Stage 3's real-repo claims exist for this.
5. **Learning shows up as prompt text.** Equal token budgets and decision-level effects (§6.2–6.3) mitigate it, but the line will be argued over.
6. **Neural rollback is coarse:** a checkpoint, not a single lesson.
7. **Bundle size and the Dell.** torch, sentence-transformers and an organ model on a 4 GB GPU, inside an installer.
8. **Contract drift** between the desktop app and the backend. `mock/backend.test.ts` as the contract test guards it.
9. **Non-reproducibility of paid models.** Their versions get retired, and old results then can't be re-run.

**Unresolved decisions (Nate's)**
1. **One Alpha or many.**
   - Does Alpha Code think with the same mind and state as `Main.py`, Nate's Alpha with its memories and personality?
   - Or is every install, and every user, a new Alpha?
   - Can one person's Alpha Code share memory across projects?
2. **The internal model.** Which small local model is the default (for example the bundled `Alpha.gguf`, which is Llama 3.2 1B, or something else), and is it bundled or downloaded on first run?
3. **The Tier-2 budget.** The spending cap, and who holds the key.
4. **Stage 1 testers.** Who they are, and whether any of their experience data (quarantined lessons, traces) ever comes back to improve Alpha, and with what consent.
5. **Where the code lives.** A new `Alpha_Code/` package that depends on the drives, with the conversational mind untouched. Or the drives themselves gain the task-event paths **(my default: the drives gain the paths; `Alpha_Code/` holds the sidecar, contract, instruments and gym)**.

## 10. Left to the builder

- Packaging the sidecar, and process lifecycle with the Tauri app.
- The journal's storage format (SQLite in the sandboxed state, like the graph, is the default).
- The tool list itself (about 100) and the preset agent roster (about 20), within §4.7.
- The gym generator's internals and the first two or three repo families. Each must clear calibration.
- The exact power analysis, the α spending method, and how lesion stand-ins are written, all within §6.
- The new contract methods for lessons and the capability ledger (additions only).
