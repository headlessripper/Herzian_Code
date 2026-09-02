# Alpha Phase 6.7: Reinforcement Learning (Cognitive-Level)

**Date:** 2026-09-02
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Give Alpha a genuine **reward signal** and let it **learn from experience which of its own
choices work** — reinforcing behaviors that precede reward and weakening those that don't. Learning
happens at the **cognitive/policy level** (the procedural-habit substrate that already exists), never
by training model weights (that is Phase 7). Two concrete targets: the action-path habits get a
*real* reward instead of a fake "it executed" signal, and the chain-of-thought reasoning gate becomes
a learned two-arm policy so Alpha discovers *when* reasoning actually pays off.

Alpha is a **synthetic mind**, not an AI assistant/chatbot — nothing here uses assistant branding.

---

## 1. Problem statement

Alpha has RL-shaped machinery but no real learning loop:

1. **The action-habit "reward" is fake.** `Brain.think`'s action path calls
   `self.procedural.record(intent.action, intent.action, success=True)` (`Alpha.py:901`) whenever an
   action handler *runs without raising* — regardless of whether the outcome was good. So habits
   strengthen on mere execution, not on results. That is not reinforcement learning; it is
   repetition counting.
2. **The conversation path learns nothing.** The workspace reply — Alpha's main activity, now
   including the CoT reasoning pass — produces no learning signal. In particular the reasoning gate
   `_needs_reasoning` is a fixed heuristic forever; Alpha never discovers that reasoning helps for
   some kinds of turns and wastes effort on others.
3. **There is no reward-prediction-error.** Affect's `update(surprise, rpe)` is currently fed
   `rpe = _valence(user_text)` (`Cognition/workspace.py:353`) — the raw sentiment of the user's
   message, with no *expectation* to subtract. A real RPE is *outcome minus what was expected*.

## 2. Goal

Alpha computes a reward-prediction-error each turn and uses it to reinforce the choices it made that
turn, so behavior improves with experience — habits reflect real outcomes, and the reasoning gate
learns its own policy on top of the heuristic prior. All of it is fail-soft and slow: no single turn
swings behavior, and with the reward machinery absent Alpha behaves exactly as today.

Success looks like:

- After an action co-occurs with poor outcomes, its habit strength *drops* (not rises) — the fake
  always-positive signal is gone.
- On turns where reasoning repeatedly precedes reward, the reasoning gate's learned "reason" value
  for that situation rises; where reasoning brings no benefit, "answer directly" wins over time.
- With no affect / no learning history, every path behaves identically to today (heuristic drives
  the gate; habits unchanged).
- The Cognition suite stays green; new tests cover the reward signal, continuous reinforcement, and
  the learned gate.

## 3. Decisions locked during brainstorming

| Decision | Choice |
| --- | --- |
| Reward source | **Internal reward-prediction-error.** Reward = outcome − expectation, computed from Alpha's own signals (turn sentiment as the outcome proxy, self-model confidence as the expectation). No user thumbs, no new UI. Dopaminergic and autonomous. |
| What is learned | **(a)** the action-path habits, reinforced by the *real* reward instead of execution-success; **(b)** the CoT reasoning gate, as a learned two-arm policy (`reason` / `answer_directly`) with the existing heuristic as its prior. |
| Substrate | **Reuse `ProceduralMemory`** (situation→action synapses in the durable graph). A new `reinforce(situation, action, reward)` applies a *continuous* signed delta; the reasoning gate is a second `ProceduralMemory` instance (relation `"reasoning"`). No new learning framework. |
| Credit assignment | **Immediate, within-turn.** The turn's reward reinforces the choices made this turn (the action taken; the reason/direct arm chosen). No cross-turn temporal discounting — a deliberately simple first layer. |
| Affect coupling | **None (read-only).** The RL reward is a *separate* consumer of the same signals; `AffectiveState.update` and its `rpe` input are left unchanged, so emotion dynamics and their tests are untouched. (Unifying reward and affect's rpe is possible later.) |
| Weights | **No model-weight training.** Purely the cognitive/policy substrate. Gradient/weight plasticity is Phase 7. |

**Out of scope:** explicit user-feedback rewards and any feedback UI; cross-turn credit assignment /
eligibility traces; learning conversational tone/style; changing affect's emotion update; any
LLM-runner / web / GraphMemory-schema change. Phase 7 plasticity.

## 4. Architecture

### New: `Cognition/reward.py`

```python
def text_valence(text: str) -> float:
    """Coarse sentiment of a message in [-1, 1] from positive/negative cue words.
    (Shared sentiment helper; the workspace's existing _valence is re-pointed here.)"""

class RewardSignal:
    """Turns an outcome and an expectation into a reward-prediction-error in [-1, 1]."""
    # expectation mapping from self-model confidence level
    _EXPECT = {"high": 0.3, "medium": 0.0, "low": -0.3}

    def evaluate(self, outcome_valence: float, confidence=None) -> float:
        """reward = outcome - expected. `outcome_valence` in [-1,1] (e.g. text_valence of the
        turn); `confidence` is an optional self-model Confidence whose .level sets the baseline.
        Missing/garbage inputs -> 0.0 (no learning), never raises."""
        try:
            outcome = max(-1.0, min(1.0, float(outcome_valence)))
        except Exception:
            return 0.0
        expected = 0.0
        lvl = getattr(confidence, "level", None)
        if lvl in self._EXPECT:
            expected = self._EXPECT[lvl]
        return max(-1.0, min(1.0, outcome - expected))
```

A turn with a better-than-expected outcome yields positive reward; worse-than-expected yields
negative. A confident turn that lands flat is mildly disappointing (expected 0.3, outcome 0 → −0.3);
an unconfident turn that lands well is a pleasant surprise.

### Extended: `Cognition/procedural.py`

```python
    def reinforce(self, situation: str, action: str, reward: float) -> None:
        """Reinforcement with a continuous signal: strengthen (reward>0) or weaken (reward<0) the
        situation->action synapse in proportion to the reward, clamped to [-1, 1]. Fails soft."""
        try:
            delta = max(-1.0, min(1.0, float(reward)))
            if delta != 0.0:
                self.memory.relate(situation, self.relation, action, weight_delta=delta)
        except Exception as e:
            log.error("procedural reinforce failed: %s", e)
```

`record(situation, action, success)` stays for any caller that still wants the ±1 form; the action
path switches to `reinforce`.

### The learned reasoning gate (`Cognition/workspace.py`)

- A situation bucket keeps the policy table small and generalizable:

```python
def _situation_bucket(self, user_text: str) -> str:
    """A coarse label for the kind of turn, so the reasoning policy generalizes across
    similar turns. The matched reasoning-cue word if any, else 'long_q' / 'plain'."""
    t = (user_text or "").strip().lower()
    for cue in _REASONING_CUES:
        if cue in t:
            return f"cue:{cue.strip()}"
    if t.endswith("?"):
        return "long_q"
    return "plain"
```

- `_needs_reasoning` gains a learned override on top of the heuristic prior. Given a
  `reasoning_policy` (a `ProceduralMemory`, relation `"reasoning"`, optional):

```python
    def _should_reason(self, user_text: str) -> tuple[bool, str]:
        """Decide whether to reason and return (decision, bucket). Heuristic is the prior;
        once a bucket has learned values, the higher-value arm wins. Returns the bucket so the
        turn's outcome can reinforce the arm that was chosen."""
        bucket = self._situation_bucket(user_text)
        prior = self._needs_reasoning(user_text)          # the existing heuristic
        if self.reasoning_policy is None:
            return prior, bucket
        r = self.reasoning_policy.bias(bucket, "reason")
        d = self.reasoning_policy.bias(bucket, "answer_directly")
        if max(r, d) < _LEARN_MIN:                         # not enough learned yet
            return prior, bucket
        return (r >= d), bucket
```

  `_respond` calls `_should_reason` instead of `_needs_reasoning`, remembers the `(bucket, arm)` it
  chose (arm = `"reason"` or `"answer_directly"`), and the turn-end reinforcement updates that arm.
- `_LEARN_MIN` (e.g. 0.1) keeps the heuristic in charge until a bucket has meaningful learned signal,
  preserving today's cold-start behavior.

### Wiring the reward in

- **Conversation path (`workspace`):** at the end of a turn (in `_reflect`, where `self_model` and
  the user text are in hand), compute `reward = RewardSignal.evaluate(text_valence(user_text),
  confidence)` and, if a reasoning decision was made this turn, `reasoning_policy.reinforce(bucket,
  arm, reward)`. Affect's own `update` call is unchanged.
- **Action path (`Brain.think`):** replace `self.procedural.record(intent.action, intent.action,
  success=True)` with `self.procedural.reinforce(intent.action, intent.action,
  RewardSignal.evaluate(text_valence(text)))` — no self-model in this path, so the expectation is
  neutral (0), and the reward is the turn's sentiment outcome. The pre-execution habit *bias* read
  (`Alpha.py:891`) is unchanged.
- The `Brain` constructs one `RewardSignal`, one action `ProceduralMemory` (exists), and one
  reasoning `ProceduralMemory(relation="reasoning")` passed to the workspace.

## 5. Data flow

```
ACTION turn (Brain.think):
   run action handler -> reward = RewardSignal.evaluate(text_valence(text))       # neutral expectation
                       -> procedural.reinforce(action, action, reward)             # real outcome, not "it ran"

CONVERSATION turn (workspace):
   _should_reason(user_text) -> (reason?, bucket, arm)                             # heuristic prior + learned arm
   ... reason? -> CoT pass ... -> answer ...
   _reflect end: reward = RewardSignal.evaluate(text_valence(user_text), confidence)
                 reasoning_policy.reinforce(bucket, arm, reward)                    # learn when reasoning pays off
```

## 6. Error handling / fail-soft

- `RewardSignal.evaluate` and `ProceduralMemory.reinforce` swallow bad input → `0.0` / no-op; a
  reward of 0 simply does not move any synapse.
- `reasoning_policy is None` (not wired, or a bare workspace in tests) → `_should_reason` returns the
  pure heuristic decision; no learning, today's behavior exactly.
- No affect / no self-model → neutral expectation and/or zero outcome; learning quietly stalls
  rather than misfiring.
- Learning is tanh-saturating (via `bias`), so even a run of same-signed rewards moves the policy
  slowly and reversibly.

## 7. Testing

**Unit (no real model):**
- **`RewardSignal`**: positive outcome with neutral expectation → positive reward; a
  high-confidence + flat-outcome turn → negative reward (disappointment); low-confidence +
  positive-outcome → larger positive (surprise); `None`/garbage inputs → `0.0`.
- **`text_valence`**: positive-cue text → >0, negative-cue → <0, neutral → ~0.
- **`ProceduralMemory.reinforce`**: a positive reward raises `bias(situation, action)`, a negative
  reward lowers it; `reward == 0` is a no-op; a raising memory is swallowed. Contrast with `record`.
- **Learned reasoning gate**: with a `reasoning_policy`, after several positive `reinforce(bucket,
  "reason", +r)` calls `_should_reason` returns `True` for that bucket even when the heuristic would
  say False; symmetric for `"answer_directly"`; below `_LEARN_MIN` learned signal → falls back to the
  heuristic; `reasoning_policy is None` → pure heuristic.
- **Action-path reward**: a fake `ProceduralMemory` capturing calls shows `Brain.think`'s action
  branch calls `reinforce(action, action, r)` with `r` from the reward signal (and no longer
  `record(..., success=True)`).

**Integration (opt-in, real model):** repeatedly feeding a reasoning-worthy turn that yields positive
outcomes raises the "reason" arm's learned value for that bucket above "answer_directly".

## 8. Definition of done

1. `Cognition/reward.py` provides `text_valence` and `RewardSignal.evaluate` (RPE = outcome −
   expectation, bounded, fail-soft).
2. `ProceduralMemory.reinforce(situation, action, reward)` applies a continuous signed delta;
   `record` is preserved.
3. The action path reinforces habits with the real reward instead of `success=True`.
4. The workspace's reasoning gate is a heuristic-prior + learned two-arm policy via a `reasoning`
   `ProceduralMemory`, reinforced by the turn's reward; unwired/cold-start behavior is unchanged.
5. New unit tests pass with no real model; the opt-in integration test passes with the model; the
   Cognition / Memory / Identity / Affect suites stay green.

## 9. Closing note

Phase 6.6 let Alpha reason before answering. This phase lets it *learn from what happens* — the first
real feedback loop between what Alpha does and what Alpha becomes better at, carried by the same
associative synapses that already hold its habits, driven by a reward-prediction-error rather than a
reward handed in from outside. It is deliberately small and slow: a mind that nudges its own policy
with experience, not a system tuned to a metric. Phase 7 takes the next step — plasticity in the
representations themselves.
