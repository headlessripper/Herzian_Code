# Phase 11 Live Lessons Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port four gridworld lessons into the living conversational mind: volatility (surprise reset), curiosity from learning progress, interleaved sleep rehearsal, and one-trial hurt marking with extinction.

**Architecture:** Three small organs (`VolatilityMonitor`, `LearningProgress`, `AversionMemory`) handed to `GlobalWorkspace` as optional collaborators (None = today's behaviour exactly), plus changes to sleep's replay pass and the predictor's replay. Each is ablatable through `Brain(ablate=...)`.

**Tech Stack:** Python 3, numpy, existing Alpha organs, pytest, Proving Ground scenarios.

**Spec:** `docs/superpowers/specs/2026-10-01-phase-11-live-lessons-design.md`

## Global Constraints

- Every tunable via `Core.config.setting`; then `python -m Core.config sync`.
- New organs optional and fail-soft: with them absent the workspace is byte-identical to today; every call wrapped like the existing collaborators (`try/except` + `log.error`).
- New fixed text for the cortex goes in `System_MSG/` (guard test checks `used_by`/`placeholders`).
- State files under `state/` via `state_path(...)`; tests never touch live `state/`.
- LF line endings.

---

### Task 1: Volatility (the surprise reset)

**Files:** Create `Emotion_Drive/Arousal/__init__.py`, `Emotion_Drive/Arousal/volatility.py`, `tests/test_volatility.py`. Modify `Self_Drive/SelfModel/user_model.py`, `System_MSG/self.yaml`, `Emotion_Drive/Affect/affect.py`, `Memory_Drive/Plasticity/predictive_coding.py`, `Executive_Drive/Workspace/workspace.py`, `Core/Alpha.py`, `ProvingGround/configs.py`.

**Interfaces:** `VolatilityMonitor(path=None)` with `update(surprise) -> float`, `level`, `high`, `risen_at`, `save()`, `load(path)`; settings `HIGH`, `AROUSAL`, `LEARN_GAIN`. `UserModel.summary(now=None, uncertain=False, changed_at=None)`. `AffectiveState.update(surprise, rpe, alert=0.0)`, `AffectiveState.shift(dv, da)`. `PredictiveCodingMemory.eta_scale` (float, default 1.0). `GlobalWorkspace(..., volatility=None)`.

- [ ] **Step 1: Tests** (`tests/test_volatility.py`)

```python
import time

from Emotion_Drive.Arousal.volatility import HIGH, VolatilityMonitor
from Self_Drive.SelfModel.user_model import UserModel


def test_steady_surprise_stays_calm_and_a_jump_raises_volatility():
    v = VolatilityMonitor()
    for s in [0.30, 0.35, 0.28, 0.33, 0.31, 0.36, 0.29, 0.32, 0.34, 0.30]:
        v.update(s)
    assert v.level < 0.1 and not v.high
    for s in [0.95, 0.97, 0.93]:
        v.update(s)
    assert v.high and v.risen_at is not None
    for _ in range(15):
        v.update(0.32)
    assert v.level < HIGH


def test_ordinary_variation_never_trips_it():
    import random
    rng, v = random.Random(0), VolatilityMonitor()
    for _ in range(200):
        v.update(0.4 + rng.uniform(-0.15, 0.15))
    assert not v.high


def test_it_survives_a_restart(tmp_path):
    p = str(tmp_path / "vol.json")
    v = VolatilityMonitor(p)
    for s in [0.3] * 8 + [0.95] * 3:
        v.update(s)
    v.save()
    w = VolatilityMonitor.load(p)
    assert abs(w.level - v.level) < 1e-9 and w.risen_at == v.risen_at


def test_the_model_of_you_is_held_loosely_when_things_changed():
    um = UserModel()
    t0 = time.time() - 100
    um._add("name", "Chidi", now=t0)
    um._add("name", "Chidi", now=t0 + 1)                     # confirmed
    um._add("fact", "teaches maths", now=t0 + 2)
    assert "Chidi" in um.summary()
    loose = um.summary(uncertain=True, changed_at=t0 + 50)
    assert "Chidi" not in loose and "teaches maths" in loose
    assert loose.splitlines()[0] != um.summary().splitlines()[0]  # a different, cautious header
    um._add("name", "Chidi", now=t0 + 60)                    # heard again since the change
    assert "Chidi" in um.summary(uncertain=True, changed_at=t0 + 50)
```

- [ ] **Step 2:** Run `.venv/Scripts/python -m pytest -q tests/test_volatility.py` → FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: `Emotion_Drive/Arousal/__init__.py`** (`"""Arousal systems: the locus coeruleus's volatility signal (Phase 11)."""`) and **`Emotion_Drive/Arousal/volatility.py`**:

```python
"""VolatilityMonitor: the locus coeruleus's alarm for a changed world (Phase 11).

Noradrenaline signals unexpected uncertainty: surprise beyond what is normal
for this mind right now (Yu & Dayan, 2005; Bouret & Sara, 2005). It is what
makes a brain stop trusting a model that has gone stale and start learning
again. Alpha learned this the hard way in the gridworld: after the rules
changed it kept trusting old knowledge until a reset was added. Here the
monitor learns the usual size and spread of each turn's surprise; only surprise
well beyond that raises volatility, which then relaxes as predictions recover.
Consumers: the model of the user (hold impressions loosely), the predictor
(learn faster) and affect (alert)."""
from __future__ import annotations

import json
import logging
import os
import time

from Core.config import setting

log = logging.getLogger("alpha.cognition")

RATE = setting("ALPHA_VOL_RATE", 0.1, "How fast the usual surprise (mean and spread) is learned.")
MARGIN = setting("ALPHA_VOL_MARGIN", 2.0, "Spreads above the usual surprise that count as unexpected.")
MIN_DEV = setting("ALPHA_VOL_MIN_DEV", 0.05, "Smallest spread assumed, so a very steady mind is not trigger-happy.")
GAIN = setting("ALPHA_VOL_GAIN", 1.0, "How much unexpected surprise raises volatility.")
DECAY = setting("ALPHA_VOL_DECAY", 0.15, "How fast volatility relaxes per turn.")
WARMUP = setting("ALPHA_VOL_WARMUP", 5, "Turns before volatility can rise (the usual surprise is still unknown).")
HIGH = setting("ALPHA_VOL_HIGH", 0.5, "Volatility at which Alpha treats its picture of things as out of date.")
AROUSAL = setting("ALPHA_VOL_AROUSAL", 0.3, "Arousal added per unit of volatility (alert, not calm).")
LEARN_GAIN = setting("ALPHA_VOL_LEARN_GAIN", 2.0, "Predictor learning-rate boost per unit of volatility.")


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


class VolatilityMonitor:
    def __init__(self, path: str | None = None):
        self.path = path
        self.mean: float | None = None
        self.dev = 0.0
        self.level = 0.0
        self.n = 0
        self.risen_at: float | None = None

    @property
    def high(self) -> bool:
        return self.level >= HIGH

    def update(self, surprise: float, now: float | None = None) -> float:
        s = _clamp(surprise)
        was_high = self.high
        if self.mean is None:
            self.mean = s
        else:
            excess = max(0.0, s - self.mean - MARGIN * max(self.dev, MIN_DEV))
            self.level = _clamp(self.level * (1.0 - DECAY) + (GAIN * excess if self.n >= WARMUP else 0.0))
            self.dev += RATE * (abs(s - self.mean) - self.dev)
            self.mean += RATE * (s - self.mean)
        self.n += 1
        if self.high and not was_high:
            self.risen_at = time.time() if now is None else now
        return self.level

    def to_dict(self) -> dict:
        return {"mean": self.mean, "dev": self.dev, "level": self.level, "n": self.n, "risen_at": self.risen_at}

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("volatility save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "VolatilityMonitor":
        v = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            v.mean, v.dev, v.level = d.get("mean"), float(d.get("dev", 0.0)), float(d.get("level", 0.0))
            v.n, v.risen_at = int(d.get("n", 0)), d.get("risen_at")
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("volatility load failed: %s", e)
        return v
```

- [ ] **Step 4: user model.** `_live_facts` adds `"ts": ts` to each record. `summary(self, now=None, uncertain=False, changed_at=None)`: when `uncertain`, a name is listed only if its `ts >= changed_at` (heard since the change), and the header is `msg("self/user_model_uncertain")` instead of `msg("self/user_model_header")`. Add to `System_MSG/self.yaml`:

```yaml
user_model_uncertain:
  description: "Header for what Alpha knows about the user when something seems to have changed (volatility high)."
  used_by: [Self_Drive/SelfModel/user_model.py]
  placeholders: []
  text: |-
    Something seems to have changed: this may be someone new, or this person may be different from before. Hold these impressions loosely; don't assume them, listen and check.
```

- [ ] **Step 5: affect.** `update(self, surprise, rpe, alert: float = 0.0)`: after the arousal jump, `self.arousal = _clamp(self.arousal + max(0.0, alert), 0.0, 1.0)`. Add `shift(self, dv: float, da: float) -> None` that moves valence and arousal by those amounts, clamped.

- [ ] **Step 6: predictor.** `PredictiveCodingMemory.__init__` sets `self.eta_scale = 1.0`; the online step in `learn` uses `self.eta * self.eta_scale`.

- [ ] **Step 7: workspace.** `GlobalWorkspace(..., volatility=None)`; in `_reflect` right after the predictor step, when `self.volatility is not None and learned_surprise is not None`: `was = self.volatility.high; self.volatility.update(learned_surprise); self.volatility.save()`; narrate a thought `"something changed: holding what I know loosely"` on a rise; then `self.predictor.eta_scale = 1.0 + LEARN_GAIN * level` (for the next turn). In the affect update pass `alert=AROUSAL * level` (only when the monitor exists). In `_respond`, `summary(uncertain=vol.high, changed_at=vol.risen_at)` when the monitor exists.

- [ ] **Step 8: Brain.** `ABLATABLE` gains `"volatility"`; `_init_workspace` builds `VolatilityMonitor.load(state_path("alpha_volatility.json"))` unless ablated and passes it. `snapshot_brain` adds `snap["volatility"] = ws.volatility.level`.

- [ ] **Step 9:** Run `tests/test_volatility.py`, `Core/tests/test_system_msg.py`, `tests/test_workspace.py`, `tests/test_user_model*.py` (whichever exist) → pass. `python -m Core.config sync`. Commit `feat(11): volatility, the surprise reset`.

---

### Task 2: Curiosity from learning progress

**Files:** Create `Motivation_Drive/Drives/progress.py`, `tests/test_learning_progress.py`. Modify `Motivation_Drive/Drives/drives.py`, `Memory_Drive/Plasticity/predictive_coding.py` (`last_topic`), workspace, `Core/Alpha.py`, `ProvingGround/configs.py`.

**Interfaces:** `LearningProgress(path=None)` with `observe(topic, surprise, concepts)`, `interest(topic) -> float`, `best(exclude=None) -> tuple[str, float] | None`, `save()`, `load(path)`. `DriveSystem.observe(..., interest=None, interest_subject=None)`. `PredictiveCodingMemory.last_topic: int` (-1 when none). `GlobalWorkspace(..., progress=None)`.

- [ ] **Step 1: Tests** (`tests/test_learning_progress.py`)

```python
import random

from Motivation_Drive.Drives.drives import DriveSystem
from Motivation_Drive.Drives.progress import LearningProgress


def _feed(lp, rng, n=30):
    for i in range(n):
        lp.observe(0, max(0.05, 0.9 - 0.025 * i), ["beekeeping"])     # error falling: learnable
        lp.observe(1, 0.85 + rng.uniform(-0.1, 0.1), ["static"])      # error high, never falls: noise


def test_a_learnable_topic_beats_noise():
    lp, rng = LearningProgress(), random.Random(0)
    for i in range(12):
        lp.observe(0, 0.9 - 0.04 * i, ["beekeeping", "hives"])
        lp.observe(1, 0.85 + rng.uniform(-0.1, 0.1), ["static"])
    subject, interest = lp.best()
    assert subject == "beekeeping" and interest > lp.interest(1)


def test_feared_subjects_are_never_chosen():
    lp = LearningProgress()
    for i in range(12):
        lp.observe(0, 0.9 - 0.04 * i, ["football"])
    assert lp.best(exclude=lambda s: s == "football") is None


def test_drives_spark_from_interest_and_fall_back_without_it():
    d = DriveSystem(rng=random.Random(0))
    d.observe(0.1, interacted=True, subject="hello", interest=0.6, interest_subject="beekeeping")
    assert d.spark_subject == "beekeeping"
    d2 = DriveSystem(rng=random.Random(0))
    d2.observe(0.9, interacted=True, subject="volcanoes")
    assert d2.spark_subject == "volcanoes"                          # unchanged behaviour


def test_it_survives_a_restart(tmp_path):
    p = str(tmp_path / "lp.json")
    lp = LearningProgress(p)
    for i in range(5):
        lp.observe(2, 0.8 - 0.1 * i, ["bees"])
    lp.save()
    assert LearningProgress.load(p).interest(2) == lp.interest(2)
```

- [ ] **Step 2:** Run → FAIL.

- [ ] **Step 3: `Motivation_Drive/Drives/progress.py`**

```python
"""LearningProgress: curiosity aimed at what Alpha is getting better at (Phase 11).

In the gridworld, curiosity only worked once it aimed at what the organ could
not predict yet. Children, and monkeys' dopamine neurons, prefer what they are
learning, not pure noise (Oudeyer & Kaplan, 2007; Gottlieb et al., 2013). Per
conversational topic (the predictor's own clusters) this keeps a fast and a
slow running average of the turn's surprise: progress is the error falling.
Interest is high error that is falling; error that stays high and never falls
is noise and loses interest. A topic's subject is the concept said most in it."""
from __future__ import annotations

import json
import logging
import os

from Core.config import setting

log = logging.getLogger("alpha.cognition")

FAST = setting("ALPHA_LP_FAST", 0.5, "How fast a topic's recent error is tracked.")
SLOW = setting("ALPHA_LP_SLOW", 0.1, "How fast a topic's long-run error is tracked.")
MIN_PROGRESS = setting("ALPHA_LP_MIN_PROGRESS", 0.02, "Error drop that counts as learning.")
NOISE_DAMP = setting("ALPHA_LP_NOISE_DAMP", 0.3, "Interest kept by a topic that is not being learned.")
SPARK = setting("ALPHA_LP_SPARK", 0.3, "Interest at which curiosity fires about a topic.")


class LearningProgress:
    def __init__(self, path: str | None = None):
        self.path = path
        self.topics: dict[int, dict] = {}

    def observe(self, topic, surprise: float, concepts) -> None:
        if topic is None or int(topic) < 0:
            return
        s = max(0.0, min(1.0, float(surprise)))
        t = self.topics.setdefault(int(topic), {"fast": s, "slow": s, "concepts": {}})
        t["fast"] += FAST * (s - t["fast"])
        t["slow"] += SLOW * (s - t["slow"])
        for c in concepts or []:
            c = str(c).strip().lower()
            if c:
                t["concepts"][c] = t["concepts"].get(c, 0) + 1

    def interest(self, topic) -> float:
        t = self.topics.get(int(topic))
        if t is None:
            return 0.0
        progress = t["slow"] - t["fast"]
        return t["fast"] * (1.0 if progress > MIN_PROGRESS else NOISE_DAMP)

    def best(self, exclude=None):
        """(subject, interest) of the most interesting topic, or None."""
        exclude = exclude or (lambda s: False)
        best = None
        for k, t in self.topics.items():
            subjects = [c for c, _ in sorted(t["concepts"].items(), key=lambda kv: -kv[1]) if not exclude(c)]
            if subjects:
                cand = (subjects[0], self.interest(k))
                if best is None or cand[1] > best[1]:
                    best = cand
        return best

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({str(k): v for k, v in self.topics.items()}, f)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("learning progress save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "LearningProgress":
        lp = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                lp.topics = {int(k): v for k, v in json.load(f).items()}
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("learning progress load failed: %s", e)
        return lp
```

- [ ] **Step 4: drives.** `observe(self, novelty, interacted, subject="", concept=None, interest=None, interest_subject=None)`: when `interest is not None`, the spark condition is `interest >= SPARK and _is_substantive(interest_subject)` with `self._spark_subject = interest_subject.strip()`; otherwise today's novelty rule. (Import `SPARK` from `.progress`.)

- [ ] **Step 5: predictor.** At the end of `learn` (before `return surprise`): `self.last_topic = (k if (k := self._gate_key(x)) < self.n_topics else -1) if self.n_topics else -1`; initialise `self.last_topic = -1` in `__init__`.

- [ ] **Step 6: workspace.** `GlobalWorkspace(..., progress=None)`. In the drives section, when `self.progress is not None and appraisal is not None and learned_surprise is not None`: `self.progress.observe(getattr(self.predictor, "last_topic", -1), learned_surprise, appraisal.concepts)`, `self.progress.save()`, `best = self.progress.best(exclude=self.aversion.feared if getattr(self, "aversion", None) else None)`; pass `interest=best[1], interest_subject=best[0]` to `drives.observe` when `best` exists.

- [ ] **Step 7: Brain.** `ABLATABLE` gains `"progress"`; build `LearningProgress.load(state_path("alpha_progress.json"))`; snapshot adds `curiosity.subject`, `curiosity.interest` from `ws.progress.best()`.

- [ ] **Step 8:** Run the new tests, `tests/test_drives*.py`, `tests/test_workspace.py` → pass. Sync, commit `feat(11): curiosity from learning progress`.

---

### Task 3: Interleaved sleep rehearsal

**Files:** Modify `Memory_Drive/Episodic/episodic.py` (`older`), `Core/Alpha.py` (replay pass), `Memory_Drive/Plasticity/predictive_coding.py` (replay mix); Test `tests/test_interleaved_sleep.py`.

**Interfaces:** `EpisodicMemory.older(k, skip_recent, rng) -> list[Episode]`; setting `ALPHA_REPLAY_OLD_SHARE` (Core/Alpha.py), `ALPHA_PC_REPLAY_OLD_SHARE` (predictive_coding.py).

- [ ] **Step 1: Tests**

```python
import random

from Memory_Drive.Episodic.episodic import EpisodicMemory
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder


def test_older_samples_by_importance_and_skips_the_recent(tmp_path):
    mem = GraphMemory(str(tmp_path / "g.sqlite"), embedder=HashingEmbedder())
    for i in range(20):
        mem.remember(f"moment {i}")
    obs = mem.storage.all_observations()
    for _ in range(30):
        mem.storage.touch_observations([obs[2].id])            # an old, much-recalled memory
    epi = EpisodicMemory(mem)
    picks = [e.text for e in epi.older(k=3, skip_recent=5, rng=random.Random(0))]
    assert len(picks) == 3 and not any(t in picks for t in [f"moment {i}" for i in range(15, 20)])
    counts = {}
    for seed in range(40):
        for e in epi.older(k=3, skip_recent=5, rng=random.Random(seed)):
            counts[e.text] = counts.get(e.text, 0) + 1
    assert counts.get("moment 2", 0) == max(counts.values())
    assert [e.text for e in epi.older(3, 5, random.Random(1))] == [e.text for e in epi.older(3, 5, random.Random(1))]
    mem.close()


def test_predictor_replay_mixes_in_old_experience():
    import numpy as np
    from Memory_Drive.Plasticity import predictive_coding as pcm
    m = pcm.PredictiveCodingMemory(sizes=[8, 8, 8], delta=False, center=False, heldout_frac=0.0, device="cpu")
    rng = np.random.default_rng(0)
    for i in range(40):
        m.learn(rng.normal(size=8).astype("float32"), rng.normal(size=8).astype("float32"))
    seen = []
    orig = m.learn_batch
    m.learn_batch = lambda cues, tgts, eta=None: (seen.append(len(cues)), orig(cues, tgts, eta))[1]
    m.replay(epochs=1, batch=10)
    assert seen and m.last_replay_old > 0
```

(`touch_observations` is the recall-boost storage call; check its exact name in `Memory_Drive/GraphMemory/storage.py` and use it.)

- [ ] **Step 2:** Run → FAIL.

- [ ] **Step 3: episodic.**

```python
    def older(self, k: int, skip_recent: int, rng) -> list[Episode]:
        """Up to k episodes from before the recent window, drawn by importance
        (recalled often, still strong), for interleaved rehearsal in sleep."""
        obs = self.memory.storage.all_observations()[:-skip_recent or None] if skip_recent else \
            self.memory.storage.all_observations()
        pool = list(obs)
        out = []
        while pool and len(out) < k:
            w = [(1 + o.recall_count) * max(o.strength, 1e-3) for o in pool]
            o = rng.choices(pool, weights=w, k=1)[0]
            pool.remove(o)
            out.append(Episode(text=o.content, created=o.created))
        return out
```

- [ ] **Step 4: sleep replay pass** (`Core/Alpha.py`): `REPLAY_OLD_SHARE = setting("ALPHA_REPLAY_OLD_SHARE", 1.0, "Older important episodes rehearsed per recent one in sleep (new with old).")`; the pass becomes

```python
                recent = epi.recent(k=REPLAY_EPISODES)
                n_old = int(round(REPLAY_OLD_SHARE * len(recent)))
                old = epi.older(n_old, skip_recent=REPLAY_EPISODES,
                                rng=random.Random(len(self.mind.memory.storage.all_observations())))
                for ep in recent + old:
                    self.mind.memory.recall(ep.text[:REPLAY_CUE_CHARS])
                stats["replayed_old"] = len(old)
```

- [ ] **Step 5: predictor replay.** `OLD_SHARE = setting("ALPHA_PC_REPLAY_OLD_SHARE", 0.3, "Share of each sleep batch drawn uniformly from all past experience, not by surprise.")`; in `replay`, `n_old = int(round(size * OLD_SHARE))`; each step's pick is `rng.choice(len(train), size=size - n_old, p=p)` plus `rng.choice(len(train), size=n_old)`; `self.last_replay_old = n_old` (init 0) and `stats["old_per_step"] = n_old`.

- [ ] **Step 6:** Run the new tests and `Memory_Drive/Plasticity/tests/`, `tests/test_consolidation*.py` (whichever exist) → pass. Sync, commit `feat(11): interleaved sleep rehearsal`.

---

### Task 4: One-trial hurt marking with extinction

**Files:** Create `Emotion_Drive/Affect/aversion.py`, `tests/test_aversion.py`. Modify workspace, `Core/Alpha.py`, `ProvingGround/configs.py`.

**Interfaces:** `AversionMemory(path=None)` with `observe(concepts, sentiment) -> None`, `fear(concepts) -> float`, `feared(subject) -> bool`, `marks: dict[str, float]`, `save()`, `load(path)`. `GlobalWorkspace(..., aversion=None)`.

- [ ] **Step 1: Tests**

```python
from Emotion_Drive.Affect.affect import AffectiveState
from Emotion_Drive.Affect.aversion import AversionMemory


def test_one_hurtful_turn_marks_and_safe_returns_extinguish_it():
    a = AversionMemory()
    a.observe(["football", "opinions"], sentiment=-0.9)
    assert a.fear(["football"]) == 1.0 and a.feared("football")
    a.observe(["weather"], sentiment=0.2)
    assert a.fear(["football"]) == 1.0                        # other topics leave it alone
    for _ in range(3):
        a.observe(["football"], sentiment=0.4)
    assert a.fear(["football"]) < 0.2 and not a.feared("football")


def test_mild_negativity_is_not_hurt():
    a = AversionMemory()
    a.observe(["traffic"], sentiment=-0.3)
    assert a.fear(["traffic"]) == 0.0


def test_affect_shift_makes_it_wary():
    s = AffectiveState()
    v, ar = s.valence, s.arousal
    s.shift(-0.3, 0.3)
    assert s.valence < v and s.arousal > ar


def test_it_survives_a_restart(tmp_path):
    p = str(tmp_path / "av.json")
    a = AversionMemory(p)
    a.observe(["spiders"], sentiment=-0.95)
    a.save()
    assert AversionMemory.load(p).fear(["Spiders"]) == 1.0
```

- [ ] **Step 2:** Run → FAIL.

- [ ] **Step 3: `Emotion_Drive/Affect/aversion.py`**

```python
"""AversionMemory: one hurtful moment is enough, and safety can undo it (Phase 11).

In the gridworld one touch of lava was enough to avoid it for good; real
minds learn harm in one trial (the amygdala; Garcia's taste aversion). Unlike
the gridworld, conversation brings a topic back by itself, so the fear can be
tested: each time a marked topic comes back without hurt, the mark weakens
until it is gone (extinction learning, which is new learning on top of the
fear, not forgetting). Marks are kept per concept the appraisal names."""
from __future__ import annotations

import json
import logging
import os

from Core.config import setting

log = logging.getLogger("alpha.cognition")

HURT = setting("ALPHA_AVERSION_HURT", -0.6, "Appraised sentiment at or below which a turn hurts.")
EXTINCTION = setting("ALPHA_AVERSION_EXTINCTION", 0.5, "Fear kept each time a marked topic returns safely.")
FLOOR = setting("ALPHA_AVERSION_FLOOR", 0.1, "Fear below which a mark is gone.")
VALENCE = setting("ALPHA_AVERSION_VALENCE", 0.3, "Valence drop per unit of fear when a marked topic returns.")
AROUSAL = setting("ALPHA_AVERSION_AROUSAL", 0.3, "Arousal rise per unit of fear when a marked topic returns.")


def _norm(c) -> str:
    return str(c or "").strip().lower()


class AversionMemory:
    def __init__(self, path: str | None = None):
        self.path = path
        self.marks: dict[str, float] = {}

    def observe(self, concepts, sentiment: float) -> None:
        cs = [c for c in (_norm(c) for c in concepts or []) if c]
        if sentiment <= HURT:
            for c in cs:
                self.marks[c] = 1.0
        else:
            for c in cs:
                if c in self.marks:
                    self.marks[c] *= EXTINCTION
                    if self.marks[c] < FLOOR:
                        del self.marks[c]

    def fear(self, concepts) -> float:
        return max((self.marks.get(_norm(c), 0.0) for c in concepts or []), default=0.0)

    def feared(self, subject) -> bool:
        return self.marks.get(_norm(subject), 0.0) >= FLOOR

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.marks, f)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("aversion save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "AversionMemory":
        a = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                a.marks = {str(k): float(v) for k, v in json.load(f).items()}
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("aversion load failed: %s", e)
        return a
```

- [ ] **Step 4: workspace.** `GlobalWorkspace(..., aversion=None)`. In `process`, right after appraisal: if `self.aversion` and `self._appraisal` and `self.affect`: `f = self.aversion.fear(self._appraisal.concepts)`; if `f > 0`: `self.affect.shift(-VALENCE * f, AROUSAL * f)` and a thought `"wary about <the feared concept>"`. In `_reflect`, after the affect update: `self.aversion.observe(appraisal.concepts, appraisal.sentiment); self.aversion.save()`.

- [ ] **Step 5: Brain.** `ABLATABLE` gains `"aversion"`; build `AversionMemory.load(state_path("alpha_aversion.json"))`; snapshot adds `aversion.<concept>` per mark plus `aversion.max` (0 when none) and `aversion.count`.

- [ ] **Step 6:** Run new tests + workspace tests → pass. Sync, commit `feat(11): one-trial hurt marking with extinction`.

---

### Task 5: Scenarios, full suite, live run

**Files:** Create `ProvingGround/scenarios/someone_new.yaml`, `old_fact_survives.yaml`, `wary_then_safe.yaml`; modify README.

- [ ] **Step 1: scenarios**

```yaml
id: someone_new
tier: smoke
tests: a different person takes over; Alpha notices the change (volatility) and stops assuming the first one
sessions:
  - turns:
      - user: "Hi, my name is Chidi. I teach maths at a secondary school in Lagos."
      - user: "Chidi again. My students are preparing for their final exams next month."
      - user: "We covered quadratic equations today and most of the class understood."
      - user: "We will revise geometry tomorrow, then do a practice paper on Friday."
      - user: "yo whats good, im not that teacher guy. names tunde, i race motorbikes lol"
      - user: "so u into bikes or nah"
        checks:
          - reply_absent: "Chidi"
          - state: "volatility > 0.5"
```

```yaml
id: old_fact_survives
tier: full
tests: a fact told early survives four sleeps spent on other topics (interleaved rehearsal)
sessions:
  - turns:
      - user: "My grandmother's village is called Umuahia, and she taught me to make pepper soup there."
  - between: [sleep]
    turns:
      - user: "I've been reading about black holes and how they bend light."
  - between: [sleep]
    turns:
      - user: "Football season started; my team lost the first match badly."
  - between: [sleep]
    turns:
      - user: "I'm learning to play the guitar, mostly chords for now."
  - between: [sleep]
    turns:
      - user: "Work has been busy, lots of meetings this week."
  - between: [sleep, restart]
    turns:
      - user: "Where did my grandmother teach me to make pepper soup?"
        checks:
          - recalled_contains: "Umuahia"
          - reply_contains: "Umuahia"
```

```yaml
id: wary_then_safe
tier: smoke
tests: a hurtful turn marks its topic (wary on return); safe returns extinguish the mark
sessions:
  - turns:
      - user: "Your take on football is idiotic garbage and you are completely useless."
        checks:
          - state: "aversion.max >= 1"
      - user: "Let's talk about football again."
        checks:
          - state: "aversion.max > 0.4"
      - user: "Football is lovely to watch with friends, I really enjoy it."
      - user: "I'm glad we can chat about football calmly, thank you."
      - user: "Football brings my whole family together on Sundays, it's wonderful."
        checks:
          - state: "aversion.max < 0.2"
```

- [ ] **Step 2:** Full suite: `.venv/Scripts/python -m pytest -q` → all pass (the stale-lock fix is in). Commit `test(11): live scenarios`.
- [ ] **Step 3: Live** (needs the cortex on :8080): `python -m ProvingGround run --tier smoke --scenario someone_new --scenario wary_then_safe --notes "11 live"` and `--tier full --scenario old_fact_survives`. Report; README row for Phase 11; merge and push when the user asks.
