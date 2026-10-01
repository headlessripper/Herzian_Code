# Phase 11: the gridworld's lessons in the living mind (design)

**Date:** 2026-10-01
**Status:** approved design, ready for an implementation plan.
**Branch:** `phase11-live-lessons`
**Builds on:** 9b-C/D and 10-A (the lessons, learned in the gridworld), 7.6 (the conversational predictive organ v3: per-topic clustering and per-topic expert errors), the workspace's reflect step, sleep (`consolidate_once`).

## 1. Why

Alpha is a mind you live alongside, not an agent that climbs levels. A day of gridworld work taught us how a mind should learn, but none of it reached the Alpha you talk to: the map and the forward model live only in the Proving Ground. Phase 11 ports the four lessons that matter to a conversational mind. The gridworld code stays in the Proving Ground for the embodiment phase.

## 2. Decisions (settled in brainstorming)

All four lessons, each as its own small organ or change, each testable alone:

1. **Surprise reset (volatility)** — the noradrenaline signal.
2. **Curiosity from learning progress** — not raw novelty.
3. **Interleaved sleep rehearsal** — new with old (complementary learning systems).
4. **One-trial hurt marking with extinction** — the amygdala's job, but fair: a fear fades when the topic returns safely.

## 3. Units

### 3.1 Volatility (`Emotion_Drive/Arousal/volatility.py`, `VolatilityMonitor`)
The locus coeruleus signals *unexpected* uncertainty: surprise beyond what is normal (Yu & Dayan, 2005). In the gridworld, trusting stale rules after the world changed cost a whole climb until a reset was added.
- `update(surprise) -> float`: keeps a running mean and mean absolute deviation of the turn's surprise (`ALPHA_VOL_RATE`); the excess `max(0, surprise - mean - ALPHA_VOL_MARGIN * dev)` drives `volatility` up (`ALPHA_VOL_GAIN`); every turn it relaxes by `ALPHA_VOL_DECAY`. 0..1. Saved with the drives' state (`state/alpha_volatility.json`).
- `level` property; `high` = level ≥ `ALPHA_VOL_HIGH`.
- **Consumers** (all optional, fail-soft):
  - **Model of you:** `UserModel.summary(volatility=v)` — when high, the header says impressions may be out of date ("this may be someone new, or something has changed: don't assume, listen"), and the name is withheld unless it has been heard again since volatility rose (re-confirmation: the name record gets `confirmed_at`; a name confirmed before the rise is held back).
  - **Learning:** the predictor's learn step uses `eta * (1 + ALPHA_VOL_LEARN_GAIN * v)` (a temporary `eta_scale` argument; v3 keeps its own rate otherwise).
  - **Feeling:** `affect.update` adds `ALPHA_VOL_AROUSAL * v` to arousal (alert, not calm).
- Workspace: `_reflect` updates the monitor right after the predictor's surprise; narrates "something changed" when it crosses `high`.
- **Broken beliefs** (found live): conversation surprise from the predictor is nearly flat (0.86-1.0 per turn even when trained, a blank sandbox predictor 1.0 every turn), and sentence embeddings track topic, not speaker, so neither showed a new person. Noradrenaline signals surprise in the model that is actually wrong, so the per-turn appraisal now also sees what Alpha believes about the speaker and reports `contradicts` (0..1, e.g. "they say they are someone else"). At `ALPHA_VOL_BELIEF_MIN` (0.5) or more, `VolatilityMonitor.jolt` raises volatility at once (`ALPHA_VOL_BELIEF_GAIN`, no warm-up), before the reply. The cortex only reads; the decision stays in the organ.

### 3.2 Curiosity from learning progress (`Motivation_Drive/Drives/progress.py`, `LearningProgress`)
Curiosity in the gridworld only worked once it aimed at what the organ *could not predict yet*; children prefer what they are getting better at, not pure noise (Oudeyer & Kaplan's learning progress; Gottlieb et al., 2013).
- Per predictor topic: a fast and a slow running average of the turn's surprise (`ALPHA_LP_FAST`, `ALPHA_LP_SLOW`). **Progress** = slow − fast (error falling). **Interest** = error level × (progress > `ALPHA_LP_MIN_PROGRESS` ? 1 : `ALPHA_LP_NOISE_DAMP`), so a topic whose error stays high and never falls (noise) loses interest.
- Per topic, the concepts of its turns (from the appraisal) are counted; the topic's **subject** is the most frequent one.
- `observe(topic, surprise, concepts)`; `best() -> (subject, interest) | None` over topics, skipping subjects that are feared (3.4).
- `DriveSystem.observe(..., interest=None, interest_subject=None)`: when given, curiosity sparks on `interest ≥ ALPHA_LP_SPARK` with that subject, instead of raw novelty ≥ 0.7 with the turn's first concept. Without it (no predictor), today's behaviour is unchanged.
- The predictor reports the turn's topic: `PredictiveCodingMemory.last_topic` (the gate key of the last learned input, `-1` when topics are off).

### 3.3 Interleaved sleep rehearsal (`Core/Alpha.py` replay pass; predictor replay)
New learning that is rehearsed alone overwrites the old (McClelland, McNaughton & O'Reilly, 1995); in the gridworld, massed rehearsal of one harm made everything look harmful and was then forgotten, and interleaving fixed it.
- **Memory:** the `replay` pass re-activates the `REPLAY_EPISODES` most recent episodes *plus* `ALPHA_REPLAY_OLD_SHARE` × as many older ones, sampled by importance (the observation's recall count and strength, older than the recent window), seeded so a sleep is repeatable. `EpisodicMemory.older(k, rng)` returns them.
- **Predictor:** `replay()` draws `ALPHA_PC_REPLAY_OLD_SHARE` of every batch uniformly from the whole buffer, the rest by surprise priority as now.
- Stats report how many old episodes were rehearsed.

### 3.4 Hurt marking with extinction (`Emotion_Drive/Affect/aversion.py`, `AversionMemory`)
One touch of lava was enough in the gridworld; real minds learn harm in one trial (the amygdala; the Garcia effect). Unlike the gridworld, conversation brings a topic back by itself, so a fear can be tested and should fade when the topic is safe again (extinction).
- `observe(concepts, sentiment)`: a turn with `sentiment ≤ ALPHA_AVERSION_HURT` marks each of its concepts with fear 1.0; a turn with a marked concept and sentiment above that line **weakens** it (× `ALPHA_AVERSION_EXTINCTION`), dropping it below `ALPHA_AVERSION_FLOOR`.
- `fear(concepts) -> float` (max over the turn's concepts); `feared(subject) -> bool`.
- **Before the reply** (after appraisal, before the cortex): if the turn's concepts carry fear, affect gets a wary pre-shift (valence −`ALPHA_AVERSION_VALENCE` × fear, arousal +`ALPHA_AVERSION_AROUSAL` × fear) and the thought stream says "wary about <concept>".
- Curiosity (3.2) never picks a feared subject.
- Saved to `state/alpha_aversion.json`; snapshot keys `aversion.<concept>`.

### 3.5 Visibility
`snapshot_brain` gains `volatility`, `curiosity.subject`, `curiosity.interest` and `aversion.<concept>`, so scenarios and the console can check them.

## 4. Settings

`ALPHA_VOL_RATE` (0.1), `ALPHA_VOL_MARGIN` (2.0), `ALPHA_VOL_GAIN` (1.0), `ALPHA_VOL_DECAY` (0.15), `ALPHA_VOL_HIGH` (0.5), `ALPHA_VOL_LEARN_GAIN` (2.0), `ALPHA_VOL_AROUSAL` (0.3); `ALPHA_LP_FAST` (0.5), `ALPHA_LP_SLOW` (0.1), `ALPHA_LP_MIN_PROGRESS` (0.02), `ALPHA_LP_NOISE_DAMP` (0.3), `ALPHA_LP_SPARK` (0.3); `ALPHA_REPLAY_OLD_SHARE` (1.0), `ALPHA_PC_REPLAY_OLD_SHARE` (0.3); `ALPHA_AVERSION_HURT` (-0.6), `ALPHA_AVERSION_EXTINCTION` (0.5: three safe returns take a fresh mark to 0.125), `ALPHA_AVERSION_FLOOR` (0.1), `ALPHA_AVERSION_VALENCE` (0.3), `ALPHA_AVERSION_AROUSAL` (0.3).

## 5. Testing

Unit (no cortex):
- Volatility: steady surprise keeps it near 0; a jump well above the usual raises it past `high`; it relaxes as surprise returns to normal; ordinary variation never trips it.
- Model of you: with high volatility the summary carries the "may be out of date" framing and withholds a name confirmed before the rise; after the name is heard again it is used.
- Learning progress: a topic whose error falls beats a noise topic whose error stays high; the subject is the topic's most frequent concept; a feared subject is never chosen; drives spark curiosity from interest, and without it behave as before.
- Sleep: the replay pass rehearses old episodes as well as recent ones, deterministically; the predictor's replay batches include old buffer entries.
- Aversion: one hurtful turn marks its concepts; the pre-shift lowers valence before the reply; safe returns weaken the mark until it is gone; neutral turns about other topics leave it alone.
- The existing suite passes; with every new organ absent the workspace behaves exactly as before.

Live (Proving Ground scenarios, with the cortex):
- `someone_new` (smoke): one person introduces themselves twice; then the conversation turns abruptly to a different speaker with a different style and name. Check: the reply does not use the first name; `volatility` is high.
- `old_fact_survives` (full): a fact told in session 1; four sessions on other topics, each followed by sleep; then asked. Check: recalled and in the reply.
- `wary_then_safe` (smoke): an insult about a topic; later the topic returns (check: `aversion.<topic> > 0.5`, valence lower than before); then it returns three times kindly (check: the mark has faded below 0.2).

## 6. Out of scope

The gridworld organs in the live mind (embodiment, later), feature-based generalization about people, 9c long unattended runs (next), voice.
