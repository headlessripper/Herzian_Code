# Phase 6.7: Cognitive-Level Reinforcement Learning — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Alpha an internal reward-prediction-error and let it learn from experience — action habits reinforced by real outcomes instead of a fake execution-success signal, and the chain-of-thought reasoning gate turned into a learned two-arm policy on top of its heuristic prior.

**Architecture:** A new `Cognition/reward.py` (sentiment helper + `RewardSignal`), a continuous `ProceduralMemory.reinforce`, a learned reasoning gate in `workspace`, and wiring in `Brain`. Learning rides the existing situation→action synapse substrate; no model weights. Fully fail-soft: absent reward machinery → today's behavior exactly.

**Tech Stack:** Python 3, GraphMemory (SQLite synapses), pytest with fake LLM / real `GraphMemory` + `HashingEmbedder`.

## Global Constraints

- **Branding:** Alpha is a **synthetic mind**, never an "AI assistant"/"chatbot" — no such wording in code, comments, or tests.
- **No new dependencies**; fully local/offline.
- **No model-weight training** — learning is only the cognitive/policy (procedural-synapse) layer.
- **Affect emotion dynamics stay unchanged** — `AffectiveState.update` and its `rpe` input are not modified; the sentiment helper is *relocated*, not changed in value.
- **Fail-soft everywhere:** bad input → reward `0.0` / no-op; no `reasoning_policy` → pure heuristic (today's behavior); learning is tanh-saturating and slow.
- **Reward = outcome − expectation**, both in `[-1, 1]`; expectation from self-model confidence (`high +0.3 / medium 0 / low -0.3`); reasoning arms are `"reason"` / `"answer_directly"`; `_LEARN_MIN = 0.1`.

---

### Task 1: `Cognition/reward.py` — sentiment helper + `RewardSignal`

**Files:**
- Create: `Cognition/reward.py`
- Modify: `Cognition/workspace.py` (relocate `_POS`/`_NEG`/`_valence` into `reward.py`; re-point `_valence`)
- Test: `Cognition/tests/test_reward.py` (new)

**Interfaces:**
- Produces: `text_valence(text: str) -> float` (in `[-1,1]`); `RewardSignal().evaluate(outcome_valence: float, confidence=None) -> float` (in `[-1,1]`). Module constant on the class: `_EXPECT = {"high":0.3,"medium":0.0,"low":-0.3}`.

- [ ] **Step 1: Write the failing tests**

```python
# Cognition/tests/test_reward.py
from Cognition.reward import text_valence, RewardSignal


class Conf:
    def __init__(self, level): self.level = level


def test_text_valence_signs():
    assert text_valence("thanks, this is great") > 0
    assert text_valence("no this is wrong and terrible") < 0
    assert abs(text_valence("the sky is up there")) < 1e-9


def test_reward_positive_outcome_neutral_expectation():
    assert RewardSignal().evaluate(0.6) > 0            # good outcome, no expectation baseline


def test_reward_confident_but_flat_is_disappointing():
    r = RewardSignal().evaluate(0.0, Conf("high"))     # expected 0.3, got 0.0
    assert r < 0 and r >= -1.0


def test_reward_unconfident_but_good_is_pleasant_surprise():
    surprise = RewardSignal().evaluate(0.3, Conf("low"))   # 0.3 - (-0.3) = 0.6
    plain = RewardSignal().evaluate(0.3, Conf("medium"))   # 0.3 - 0.0   = 0.3
    assert surprise > plain


def test_reward_failsoft_on_garbage():
    assert RewardSignal().evaluate(None) == 0.0
    assert RewardSignal().evaluate("nope") == 0.0
    assert RewardSignal().evaluate(0.5, object()) == 0.5   # confidence with no .level -> expected 0
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_reward.py -v`
Expected: FAIL — `Cognition/reward.py` does not exist (ImportError).

- [ ] **Step 3: Create `Cognition/reward.py`**

```python
"""Reward — Alpha's internal reward-prediction-error.

Reward = outcome - expectation, both in [-1, 1]. The outcome proxy is the coarse
sentiment of the turn (text_valence); the expectation is set by the self-model's
confidence. A better-than-expected turn is rewarding; a confident turn that lands
flat is mildly disappointing. This is a read-only consumer of signals Alpha already
has — it does not change affect. Fail-soft: bad input yields 0.0 (no learning)."""

from __future__ import annotations

import re

_POS = {"thanks", "thank", "good", "great", "love", "like", "happy", "nice",
        "awesome", "cool", "yes", "please", "wonderful", "glad"}
_NEG = {"no", "bad", "hate", "angry", "sad", "stop", "wrong", "terrible",
        "awful", "annoying", "worse", "worst"}


def text_valence(text: str) -> float:
    """Coarse sentiment of a message in [-1, 1] from positive/negative cue words."""
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    score = 0.3 * len(words & _POS) - 0.3 * len(words & _NEG)
    return max(-1.0, min(1.0, score))


class RewardSignal:
    """Turns an outcome and an expectation into a reward-prediction-error in [-1, 1]."""

    _EXPECT = {"high": 0.3, "medium": 0.0, "low": -0.3}

    def evaluate(self, outcome_valence, confidence=None) -> float:
        try:
            outcome = max(-1.0, min(1.0, float(outcome_valence)))
        except (TypeError, ValueError):
            return 0.0
        expected = self._EXPECT.get(getattr(confidence, "level", None), 0.0)
        return max(-1.0, min(1.0, outcome - expected))
```

- [ ] **Step 4: Relocate the sentiment helper in `workspace.py`**

In `Cognition/workspace.py`: delete the `_POS`, `_NEG` sets (lines ~30-33) and the `_valence` function (lines ~61-64), and re-point the name so the existing call at line ~353 (`rpe=_valence(user_text)`) is byte-identical in behavior. Add near the top imports:

```python
from .reward import text_valence as _valence
```

(The `_keywords`/`_STOPWORDS` code between them is unchanged; only `_POS`/`_NEG`/`_valence` move.)

- [ ] **Step 5: Run to verify reward tests pass and affect behavior is unchanged**

Run: `python -m pytest Cognition/tests/test_reward.py -v`
Expected: PASS.
Run: `python -m pytest Cognition/tests/test_workspace_drives.py Cognition/tests/test_workspace_controller.py -q`
Expected: PASS (the relocated `_valence` returns identical values, so the affect update is unchanged). If any test imported `_valence`/`_POS`/`_NEG` from `workspace`, update the import to `Cognition.reward`, preserving intent.

- [ ] **Step 6: Commit**

```bash
git add Cognition/reward.py Cognition/workspace.py Cognition/tests/test_reward.py
git commit -m "feat(rl): reward.py — text_valence + RewardSignal (internal RPE); relocate sentiment helper"
```

---

### Task 2: `ProceduralMemory.reinforce` — continuous reward

**Files:**
- Modify: `Cognition/procedural.py`
- Test: `Cognition/tests/test_procedural.py` (extend)

**Interfaces:**
- Produces: `ProceduralMemory.reinforce(situation: str, action: str, reward: float) -> None` — signed continuous delta (clamped `[-1,1]`); `reward == 0` is a no-op; fail-soft. `record`/`bias`/`strongest` unchanged.

- [ ] **Step 1: Write the failing tests (append to `test_procedural.py`)**

```python
def test_reinforce_positive_raises_bias(tmp_path):
    from GraphMemory.graph_memory import GraphMemory
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    before = pm.bias("greet", "wave")
    pm.reinforce("greet", "wave", 0.8)
    assert pm.bias("greet", "wave") > before


def test_reinforce_negative_lowers_bias(tmp_path):
    from GraphMemory.graph_memory import GraphMemory
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    pm.reinforce("greet", "wave", 1.0)      # build some strength
    high = pm.bias("greet", "wave")
    pm.reinforce("greet", "wave", -1.0)     # then punish
    assert pm.bias("greet", "wave") < high


def test_reinforce_zero_is_noop(tmp_path):
    from GraphMemory.graph_memory import GraphMemory
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    pm.reinforce("s", "a", 1.0)
    b = pm.bias("s", "a")
    pm.reinforce("s", "a", 0.0)
    assert pm.bias("s", "a") == b
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_procedural.py -k reinforce -v`
Expected: FAIL — `reinforce` does not exist.

- [ ] **Step 3: Add `reinforce`**

In `Cognition/procedural.py`, add after `record`:

```python
    def reinforce(self, situation: str, action: str, reward: float) -> None:
        """Reinforcement with a continuous signal: strengthen (reward>0) or weaken
        (reward<0) the situation->action synapse in proportion to the reward, clamped
        to [-1, 1]. reward==0 is a no-op. Fails soft."""
        try:
            delta = max(-1.0, min(1.0, float(reward)))
            if delta != 0.0:
                self.memory.relate(situation, self.relation, action, weight_delta=delta)
        except Exception as e:
            log.error("procedural reinforce failed: %s", e)
```

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest Cognition/tests/test_procedural.py -v`
Expected: PASS (existing + new).

- [ ] **Step 5: Commit**

```bash
git add Cognition/procedural.py Cognition/tests/test_procedural.py
git commit -m "feat(rl): ProceduralMemory.reinforce — continuous signed reward on habit synapses"
```

---

### Task 3: Learned reasoning gate in `workspace`

**Files:**
- Modify: `Cognition/workspace.py` (`_LEARN_MIN`; `_situation_bucket`; `_should_reason`; `reasoning_policy` param; `_respond` uses `_should_reason` + records the choice; `_reflect` reinforces it; `process` resets the per-turn choice)
- Test: `Cognition/tests/test_rl_reasoning.py` (new)

**Interfaces:**
- Consumes: `RewardSignal`/`text_valence` (Task 1); `ProceduralMemory.reinforce`/`bias` (Task 2).
- Produces: `GlobalWorkspace(..., reasoning_policy=None)`; `_situation_bucket(user_text)->str`; `_should_reason(user_text)->tuple[bool,str]`. Reasoning arms `"reason"`/`"answer_directly"`.

- [ ] **Step 1: Write the failing tests**

```python
# Cognition/tests/test_rl_reasoning.py
from GraphMemory.graph_memory import GraphMemory
from Cognition.procedural import ProceduralMemory
from Cognition.workspace import GlobalWorkspace


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"))


class FakeLLM:
    def ask(self, prompt, system=None, **kw): return "1. a\n2. b"
    def ask_stream(self, prompt, system=None, on_token=None, **kw):
        if on_token: on_token("ok")
        return "ok"


def test_bucket_labels(tmp_path):
    ws = GlobalWorkspace(llm=FakeLLM(), memory=_mem(tmp_path))
    assert ws._situation_bucket("why is the sky blue") == "cue:why"
    assert ws._situation_bucket("tell me your plans for today") == "plain"
    assert ws._situation_bucket("is that so?") == "long_q"


def test_should_reason_defaults_to_heuristic_without_policy(tmp_path):
    ws = GlobalWorkspace(llm=FakeLLM(), memory=_mem(tmp_path))     # reasoning_policy=None
    assert ws._should_reason("why is the sky blue")[0] is True    # heuristic True
    assert ws._should_reason("tell me your plans today")[0] is False  # heuristic False


def test_learned_reason_arm_overrides_heuristic(tmp_path):
    mem = _mem(tmp_path)
    pol = ProceduralMemory(mem, relation="reasoning")
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, reasoning_policy=pol)
    # a 'plain' turn the heuristic would NOT reason on:
    assert ws._should_reason("tell me your plans today")[0] is False
    for _ in range(5):
        pol.reinforce("plain", "reason", 0.8)      # learn that reasoning pays off here
    decision, bucket = ws._should_reason("tell me your plans today")
    assert bucket == "plain" and decision is True  # learned arm now overrides the heuristic


def test_reflect_reinforces_the_chosen_arm(tmp_path):
    mem = _mem(tmp_path)
    calls = []
    class CapturePolicy:
        def bias(self, s, a): return 0.0
        def reinforce(self, s, a, r): calls.append((s, a, r))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, reasoning_policy=CapturePolicy())
    # a gated turn: _respond will choose an arm and stash it; positive-sentiment user text -> reward>0
    ws._respond("why is this so good and great", recalled=[], confidence=None)
    ws._reflect("why is this so good and great", "ok", recalled=[], cues=[])
    assert calls and calls[-1][0] == "cue:why" and calls[-1][1] == "reason" and calls[-1][2] > 0
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_rl_reasoning.py -v`
Expected: FAIL — `reasoning_policy` param / `_situation_bucket` / `_should_reason` don't exist.

- [ ] **Step 3: Implement the learned gate**

In `Cognition/workspace.py`:

Add the constant near the other module constants:

```python
_LEARN_MIN = 0.1   # learned reasoning-arm signal below this leaves the heuristic in charge
```

Add `reasoning_policy=None` to `GlobalWorkspace.__init__`'s signature and store it, plus a per-turn slot:

```python
    def __init__(self, llm, memory, affect=None, identity=None, narrate=None,
                 working=None, episodic=None, salience=None,
                 self_model=None, user_model=None, drives=None, simulator=None,
                 controller=None, reasoning_policy=None):
        ...
        self.reasoning_policy = reasoning_policy
        self._reward = RewardSignal()
        self._reasoning_choice = None   # (bucket, arm) chosen this turn, or None
```

Add the import at the top: `from .reward import RewardSignal` (and `text_valence` is already imported as `_valence` from Task 1).

Add the bucket + decision helpers (near `_needs_reasoning`):

```python
    def _situation_bucket(self, user_text: str) -> str:
        t = (user_text or "").strip().lower()
        for cue in _REASONING_CUES:
            if cue in t:
                return f"cue:{cue.strip()}"
        return "long_q" if t.endswith("?") else "plain"

    def _should_reason(self, user_text: str):
        """(decision, bucket). Heuristic is the prior; a learned arm overrides once a bucket
        has signal >= _LEARN_MIN."""
        bucket = self._situation_bucket(user_text)
        prior = self._needs_reasoning(user_text)
        if self.reasoning_policy is None:
            return prior, bucket
        try:
            r = self.reasoning_policy.bias(bucket, "reason")
            d = self.reasoning_policy.bias(bucket, "answer_directly")
        except Exception:
            return prior, bucket
        if max(r, d) < _LEARN_MIN:
            return prior, bucket
        return (r >= d), bucket
```

In `_respond`, replace the `if self._needs_reasoning(user_text):` gate with the learned decision, and stash the choice:

```python
        do_reason, _bucket = self._should_reason(user_text)
        self._reasoning_choice = (_bucket, "reason" if do_reason else "answer_directly")
        if do_reason:
            reasoning = self._reason(user_text, recalled, history)
            for step in reasoning:
                self._say_thought(step)
            if reasoning:
                parts.insert(len(parts) - 1,
                    "Your reasoning so far (use it, don't repeat it):\n"
                    + "\n".join(f"- {s}" for s in reasoning))
```

In `process`, reset the slot at the top of the turn (right after the empty-guard):

```python
        self._reasoning_choice = None
```

In `_reflect`, after the existing body, reinforce the chosen arm with the turn's reward:

```python
        if self.reasoning_policy is not None and self._reasoning_choice is not None:
            try:
                bucket, arm = self._reasoning_choice
                reward = self._reward.evaluate(
                    _valence(user_text),
                    confidence=(self.self_model.assess(recalled, feeling)
                                if self.self_model is not None else None))
                self.reasoning_policy.reinforce(bucket, arm, reward)
            except Exception as e:
                log.error("reasoning reinforce failed: %s", e)
```

(`feeling` is already computed at the top of `_reflect`; reuse it.)

- [ ] **Step 4: Run to verify it passes**

Run: `python -m pytest Cognition/tests/test_rl_reasoning.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: No-regression on CoT + workspace suites**

Run: `python -m pytest Cognition/tests/test_reasoning.py Cognition/tests/test_workspace_controller.py Cognition/tests/test_workspace_streaming.py Cognition/tests/test_workspace_self.py -q`
Expected: PASS. `_should_reason` with no policy returns exactly the old heuristic decision, so the CoT tests are unaffected. If a test constructed `GlobalWorkspace` positionally past `controller`, it is unaffected (new param is last, keyword-defaulted).

- [ ] **Step 6: Commit**

```bash
git add Cognition/workspace.py Cognition/tests/test_rl_reasoning.py
git commit -m "feat(rl): reasoning gate learns per-situation which arm pays off (heuristic prior + reward)"
```

---

### Task 4: Wire the reward into the Brain (action path + workspace policy)

**Files:**
- Modify: `Alpha.py` (`Brain`: build `RewardSignal` + a `reasoning` `ProceduralMemory`, pass the policy to the workspace; action path reinforces with the real reward)
- Test: `Cognition/tests/test_rl_wiring.py` (new — source/AST-level assertions, no model load)

**Interfaces:**
- Consumes: `RewardSignal`/`text_valence` (Task 1), `ProceduralMemory.reinforce` (Task 2), `GlobalWorkspace(reasoning_policy=…)` (Task 3).

- [ ] **Step 1: Write the failing tests**

`Brain` construction loads the cognitive stack; assert the wiring at the source level (the pattern `test_processing_guard.py` uses for `Alpha.py`).

```python
# Cognition/tests/test_rl_wiring.py
import ast


def _src():
    return open("Alpha.py", encoding="utf-8").read()


def test_action_path_reinforces_with_reward_not_success():
    src = _src()
    # the fake "success=True" record in the action path is gone
    assert "record(intent.action, intent.action, success=True)" not in src
    # and the action path now reinforces with a reward signal
    assert "reinforce(intent.action, intent.action" in src
    assert "RewardSignal" in src and "text_valence" in src


def test_workspace_gets_a_reasoning_policy():
    src = _src()
    assert 'ProceduralMemory(self.mind.memory, relation="reasoning")' in src
    assert "reasoning_policy=" in src


def test_reward_symbols_imported():
    src = _src()
    tree = ast.parse(src)
    imported = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and "reward" in n.module:
            imported.update(a.name for a in n.names)
    assert {"RewardSignal", "text_valence"} <= imported
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest Cognition/tests/test_rl_wiring.py -v`
Expected: FAIL — the action path still uses `record(..., success=True)`; no reasoning policy wired; reward symbols not imported.

- [ ] **Step 3: Wire the Brain**

In `Alpha.py`:

Add the import (near the other `from Cognition import …`):

```python
from Cognition.reward import RewardSignal, text_valence
```

Construct one `RewardSignal` where `self.procedural` is built (around `Alpha.py:266`):

```python
        self.procedural = ProceduralMemory(self.mind.memory) if self.mind is not None else None
        self._reward = RewardSignal()
```

In `_init_workspace`, build the reasoning policy and pass it (extend the existing `GlobalWorkspace(...)` construction):

```python
            reasoning_policy = ProceduralMemory(self.mind.memory, relation="reasoning")
            self.workspace = GlobalWorkspace(
                ...,                      # existing args unchanged
                reasoning_policy=reasoning_policy,
            )
```

In `Brain.think`'s action branch, replace the success-record (the line at `Alpha.py:901`
`self.procedural.record(intent.action, intent.action, success=True)`) with a real-reward reinforce:

```python
                    if self.procedural is not None and intent.action:
                        try:
                            reward = self._reward.evaluate(text_valence(text))
                            self.procedural.reinforce(intent.action, intent.action, reward)
                        except Exception as e:
                            logging.error(f"Procedural reinforce failed: {e}")
```

(The pre-execution `bias` read a few lines above is unchanged.)

- [ ] **Step 4: Run to verify it passes, then no-regression**

Run: `python -m pytest Cognition/tests/test_rl_wiring.py -v`
Expected: PASS.
Run: `python -m pytest Cognition/tests/test_processing_guard.py Cognition/tests/test_brain_wiring.py Cognition/tests/test_brain_agency.py -q`
Expected: PASS (the action path still records a habit — now via `reinforce` — and the intent/agency behavior is unchanged).

- [ ] **Step 5: Commit**

```bash
git add Alpha.py Cognition/tests/test_rl_wiring.py
git commit -m "feat(rl): Brain reinforces action habits with real reward; passes a reasoning policy to the workspace"
```

---

## Final verification

- [ ] **Run the full suite**

Run: `python -m pytest -q`
Expected: all green except the known pre-existing live-model flake `LLMRunner/tests/test_llm_live.py::test_extractor_populates_graph` (unrelated to this phase).

- [ ] **Confirm the definition of done** (spec §8): `reward.py` provides `text_valence` + `RewardSignal` (T1); `ProceduralMemory.reinforce` continuous signed delta (T2); the action path reinforces with the real reward not `success=True` (T4); the reasoning gate is a heuristic-prior + learned two-arm policy reinforced by reward, unchanged when unwired (T3); affect dynamics untouched (T1 relocation preserves `_valence`).

## Self-review notes (author)

- **Spec coverage:** §4 `reward.py` → T1; §4 `ProceduralMemory.reinforce` → T2; §4 learned reasoning gate → T3; §4 wiring (action path + reasoning policy) → T4. §6 fail-soft → each component's try/except + None-guards, tested in T1-T3. §3 "affect unchanged" → T1 relocates `_valence` without changing its value (verified by running the affect/workspace suites in T1 Step 5).
- **Placeholder scan:** every code and test block is concrete; constants (`_EXPECT`, `_LEARN_MIN`, arm names) are fixed values.
- **Type/name consistency:** `RewardSignal.evaluate(outcome_valence, confidence)` and `text_valence` identical across T1 (def), T3 (`_reflect`), T4 (action path); `reinforce(situation, action, reward)` identical across T2 (def), T3 (reasoning), T4 (action); arms `"reason"`/`"answer_directly"` identical between `_should_reason`, `_respond`, and the T3 tests; `reasoning_policy` param name identical between `GlobalWorkspace.__init__` (T3) and the `Brain` wiring (T4).
