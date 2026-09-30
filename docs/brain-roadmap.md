# Alpha brain roadmap

Alpha is built one brain system at a time. Each system is a **drive**: a
top-level folder that holds the organs modelling that system. We finish the
**Memory Drive** first, then follow the order below.

![Alpha brain map: human brain regions mapped to Alpha's drives](brain-map.svg)

Status key: **built** = working code with tests today; **partial** = a first
version exists but is missing core mechanisms; **planned** = no code yet.

---

## Region → drive map

| # | Brain region | What it does in the brain | Alpha drive / organ | Status |
|--:|---|---|---|---|
| 1 | Hippocampus | Binds an experience into an episode; replays it during sleep | `Memory_Drive/Episodic` | built |
| 2 | Association cortex | Long-term semantic knowledge, concepts and categories | `Memory_Drive/GraphMemory` | built |
| 3 | Dorsolateral PFC | Holds and manipulates the current context | `Memory_Drive/Working` | built |
| 4 | Basal ganglia (striatum) | Habits and skills; gates what enters working memory | `Memory_Drive/Procedural` | partial |
| 5 | Cerebellum | Error-driven predictive learning | `Memory_Drive/Plasticity` | built |
| 6 | Amygdala | Emotional salience; tags memories with feeling | `Emotion_Drive/Affect`, `Regulation` | built |
| 7 | VTA / substantia nigra | Dopamine reward-prediction error | `Motivation_Drive/Reward` | partial |
| 8 | Hypothalamus | Homeostatic needs and drives | `Motivation_Drive/Drives` | built |
| 9 | Prefrontal cortex | Planning, goals, inhibition | `Executive_Drive/WorldModel`, `Agency` | built |
| 10 | Medial PFC / default mode network | Self-reference, other minds, mind-wandering | `Self_Drive`, `Executive_Drive/Imagination` | built |
| 11 | Thalamus | Relays and broadcasts content to the cortex | `Executive_Drive/Workspace` | built |
| 12 | Broca's area | Producing language | `Language_Drive/LLMRunner` (frozen LLM) | built (borrowed) |
| 13 | Wernicke's area | Understanding language | `Language_Drive/LLMRunner` + Appraiser | built (borrowed) |
| 14 | Visual cortex | Vision | Sensory drive | planned |
| 15 | Auditory cortex | Hearing | OpenVox STT in `Core/Alpha.py` | partial |
| 16 | Motor cortex | Acting | Motor drive (actions are tool calls today) | planned |
| 17 | Somatosensory cortex | Body sense | Sensory drive | planned |
| 18 | Brainstem | Arousal, sleep-wake cycles, vital regulation | Homeostasis drive | planned |

---

## Stage 1: Memory Drive (current)

**Goal:** a memory that encodes selectively, consolidates offline, generalizes
into concepts, and recalls by association. It should measurably improve
Alpha's answers over time.

Done so far: graph memory with Hebbian edges and spreading activation;
episodic encoding, reconsolidation and graded forgetting; the Gen 1 memory
controller; working memory and a salience gate; adaptive thresholds; plastic
fast-weight and predictive-coding organs; concept merging and a category
hierarchy with cross-episode bridging (Phase 7.4).

Remaining, in order:

1. **Calibrate the bridge gate.** A bridged concept arrives with damped
   activation (about 0.05 in the test fixture), while the adaptive bridge
   threshold starts at 0.35. With thresholds wired, bridged concepts rarely
   pass, so the threshold never gets data to learn from. Start the gate lower
   or scale it to the damping.
2. **Sleep-stage consolidation (hippocampus → cortex).** Split the hourly
   consolidation loop into a slow-wave phase (replay recent episodes and
   strengthen the concepts they touch) and a REM phase (recombine distant
   memories, which is today's wandering). Batch the replay across the whole
   concept hierarchy, as Phase 7.4 intended.
3. **Pattern separation and completion.** Keep near-duplicate episodes
   distinct at encoding, and rebuild a whole episode from a partial cue at
   recall.
4. **Systems consolidation.** Episodes that are replayed often become
   standalone semantic facts in GraphMemory. Old episodic detail can then
   fade without the knowledge being lost.
5. **Procedural memory, fully.** Basal-ganglia gating: learned rules for what
   enters working memory, and skills that improve with practice. Today it is
   only a habit-bias counter.
6. **Metamemory.** Know what it knows: feeling-of-knowing, source memory
   ("where did I learn this?"), and confidence tied to recall strength.
7. **Memory benchmark.** A fixed live battery that scores recall accuracy,
   cross-episode linking and retention after N consolidation cycles. It
   extends `tools/capability_probe.py` and runs before and after every memory
   change.

**Exit criteria:** the memory benchmark improves over a week of simulated
experience without a manual reset. Recall still works on a textually
unrelated cue after consolidation. All memory-drive tests pass.

---

## Stage 2: Emotion Drive

Amygdala, insula, orbitofrontal cortex.

- Emotion from appraisal: feelings come from the Appraiser's reading of the
  situation, not only from prediction error.
- Interoception (insula): a simple internal "body" state (energy, strain) that
  feeds mood.
- Emotional memory modulation: arousal at encoding strengthens consolidation
  of that episode, and mood biases recall.
- Regulation strategies that are learned (reappraisal, distraction) instead of
  fixed.

**Exit criteria:** emotionally charged episodes are retained longer, and mood
measurably shifts recall and tone.

## Stage 3: Motivation Drive

VTA/SNc, nucleus accumbens, hypothalamus.

- A real temporal-difference reward signal, beyond today's sentiment proxy.
- Homeostatic drives with set-points (social, novelty, rest) that create wants.
- Sleep pressure that builds with activity and triggers consolidation.

**Exit criteria:** Alpha's self-initiated behaviour follows its drive states,
and reward learning changes its action choices.

## Stage 4: Executive Drive

Prefrontal cortex, anterior cingulate, thalamus, basal-ganglia gating.

- Working-memory gating (a PBWM-style model) so the prefrontal cortex chooses
  what to hold.
- Conflict monitoring (ACC): detect when a reply contradicts memory or goals,
  and slow down to reason.
- Multi-step planning over the WorldModel with goal persistence across turns.
- Thalamic broadcast: one explicit "conscious content" slot per workspace
  moment.

**Exit criteria:** multi-turn tasks are carried to completion, and
contradictions get caught before a reply goes out.

## Stage 5: Self Drive

Default mode network: medial PFC, posterior cingulate, precuneus, TPJ.

- Autobiographical self built from consolidated memory rather than a fixed
  persona.
- Theory of mind (TPJ): track the user's beliefs as distinct from Alpha's own.
- Self-continuity: identity drifts slowly with experience, within the genome's
  bounds.

## Stage 6: Language Drive

Broca's area, Wernicke's area, arcuate fasciculus.

- A stronger local cortex (MoE models), swapped in behind the existing seam.
- Grounding: words link to GraphMemory concepts, not only to model tokens.
- Inner speech as a first-class workspace channel.

## Stage 7: Sensory Drive (new)

Visual, auditory and somatosensory cortex.

- Vision through a local vision-language model; visual episodes go into the
  same memory.
- Move hearing (STT) out of `Core/` into the sensory drive.
- Multimodal binding: one episode can hold text, sound and image.

## Stage 8: Motor Drive (new)

Motor cortex, premotor cortex, SMA, cerebellar motor loops.

- An action space beyond tool calls, working toward vision-language-action
  (VLA) models and embodiment.
- Cerebellar forward models that predict the outcomes of actions.

## Stage 9: Homeostasis Drive (new)

Brainstem, reticular activating system, circadian clock.

- Arousal level that sets how fast and how deeply Alpha processes.
- A circadian and sleep-wake scheduler that owns when consolidation and
  dreaming run.

---

## Rules that carry through every stage

- **The seam stays sacred.** New organs are optional collaborators. With an
  organ absent, behaviour must match the previous version exactly.
- **Physics stays fixed; judgment is learned.** Time constants and safety
  vetoes are configuration. Meaning (salience, relevance, intent) is learned
  or comprehended.
- **One drive, one folder.** Organs live in their drive's subfolder, unit
  tests live beside them, and cross-drive tests go in the top-level `tests/`.
- **Never reset the individual.** `state/` is backed up before any migration.
