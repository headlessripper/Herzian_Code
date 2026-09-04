"""DriveSystem — Alpha's intrinsic motivation.

Three homeostatic drives (curiosity, boredom, social need) rise with time and are
sated by events. They shade replies (`wants()`), and when one crosses threshold past
its cooldown they produce an `Impulse` — a seed for a self-initiated line. This is
what gives Alpha wants of its own and an inner life between turns.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from dataclasses import dataclass

log = logging.getLogger("alpha.cognition")

# Boredom and social need are homeostatic — they rise with time. Curiosity is NOT
# time-driven: it is a reflex, sparked by content (a novel thing Alpha can't recall).
_RISE = {"boredom": 1.0 / 1800.0, "social": 1.0 / 900.0}
_THRESHOLD = 0.85
# Homeostatic pull toward baseline (0) per idle step, once an appraiser-driven
# workspace calls decay_step() explicitly (e.g. between turns). Independent of
# the time-based _RISE above; existing tick()/observe() callers are unaffected.
_DECAY = {"boredom": 0.1, "social": 0.1, "curiosity": 0.2}
_SPARK_NOVELTY = 0.7   # novelty at/above this (an information gap) sparks curiosity
# The cooldown after any self-initiation is RANDOMIZED in this range (seconds), never
# fixed — so Alpha's spontaneity has a human, unpredictable rhythm, not a metronome.
COOLDOWN_MIN = 120.0
COOLDOWN_MAX = 600.0
# Seeds for the homeostatic (background-loop) drives; curiosity's seed is built live
# from the specific subject that sparked it (see reflex()).
_SEEDS = {
    "boredom": "Gently steer the conversation toward something more interesting to you.",
    "social": "Warmly re-engage the user after the silence, in your own voice.",
}

# Words that pass the keyword filter but are not real topics — a greeting/filler
# subject must NOT spark curiosity (it makes the model invent a topic).
_TRIVIAL = {
    "name", "nice", "meet", "meeting", "feeling", "feelings", "today", "hello",
    "hey", "thanks", "thank", "please", "okay", "yeah", "sure", "good", "fine",
    "well", "just", "like", "want", "need", "know", "think", "really", "thing",
    "things", "stuff", "talk", "chat", "hear", "heard",
}


def _is_substantive(subject: str) -> bool:
    """A real topic word: alphabetic, length >= 4, not a greeting/filler word."""
    s = (subject or "").strip().lower()
    return s.isalpha() and len(s) >= 4 and s not in _TRIVIAL


@dataclass
class Impulse:
    kind: str
    seed: str


class DriveSystem:
    def __init__(self, path: str | None = None, rng=None):
        self.path = path
        self._rng = rng or random.Random()
        self._levels = {"curiosity": 0.0, "boredom": 0.0, "social": 0.0}
        # The clock time until which each drive may not fire again (randomized).
        self._cooldown_until = {"curiosity": 0.0, "boredom": 0.0, "social": 0.0}
        # The specific thing that sparked curiosity this exchange (None if nothing).
        self._spark_subject = None

    @staticmethod
    def _clamp(x: float) -> float:
        return max(0.0, min(1.0, x))

    def tick(self, dt: float) -> None:
        for name, rate in _RISE.items():
            self._levels[name] = self._clamp(self._levels[name] + rate * max(0.0, dt))

    def decay_step(self) -> None:
        """Pull every drive toward its 0 baseline by a fixed step. An explicit
        homeostasis call (distinct from tick()'s time-based rise) for callers that
        want saturated levels to relax, e.g. an appraisal-aware workspace."""
        for name, rate in _DECAY.items():
            self._levels[name] = self._clamp(self._levels[name] - rate)

    def observe(self, novelty: float, interacted: bool, subject: str = "",
                concept: str | None = None) -> None:
        novelty = max(0.0, min(1.0, novelty))
        subj = concept or subject          # prefer an appraised concept over a raw token
        # Curiosity is a REFLEX to content: a novel thing Alpha has no memory of,
        # about a SUBSTANTIVE subject. A trivial/greeting subject never sparks it
        # (that is what made Alpha invent an off-topic question).
        if novelty >= _SPARK_NOVELTY and _is_substantive(subj):
            self._spark_subject = subj.strip()
            self._levels["curiosity"] = 1.0
        else:
            # No spark: the wonder fades over a few dull turns.
            self._levels["curiosity"] = self._clamp(self._levels["curiosity"] - 0.3)
            if self._levels["curiosity"] < _THRESHOLD:
                self._spark_subject = None
        # A rich turn relieves boredom; a dull one slowly builds it.
        self._levels["boredom"] = self._clamp(
            self._levels["boredom"] + (-0.5 if novelty > 0.4 else 0.1))
        if interacted:
            self._levels["social"] = 0.0

    def wants(self) -> str:
        name = max(self._levels, key=self._levels.get)
        if self._levels[name] < 0.6:
            return ""
        return {
            "curiosity": "You feel curious and want to learn or ask something.",
            "boredom": "You feel restless and want a more interesting direction.",
            "social": "You feel like reaching out and connecting.",
        }[name]

    def reflex(self, now: float | None = None) -> "Impulse | None":
        """Curiosity as a reflex: if something sparked a wonder and curiosity is off its
        randomized cooldown, fire it NOW (same-turn), carrying the specific subject so
        Alpha wonders about the real thing, not a generic 'ask me something'."""
        now = time.time() if now is None else now
        if (self._spark_subject and self._levels["curiosity"] >= _THRESHOLD
                and now >= self._cooldown_until["curiosity"]):
            subject = self._spark_subject
            self._spark_subject = None
            self._levels["curiosity"] = 0.0
            self._cooldown_until["curiosity"] = now + self._rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)
            seed = (f"You just became genuinely curious about {subject}. Ask the user one "
                    f"natural, specific follow-up question about {subject}. Ask only about "
                    "that exact subject; do not introduce any new topic. If you have nothing "
                    "specific to ask, ask nothing.")
            return Impulse(kind="curiosity", seed=seed)
        return None

    def impulse(self, now: float | None = None) -> "Impulse | None":
        """Homeostatic self-initiation for the background loop: boredom and social need
        rise with time and fire when they cross threshold (past a randomized cooldown).
        Curiosity is not here — it is a same-turn reflex (see reflex())."""
        now = time.time() if now is None else now
        for name in ("social", "boredom"):
            if self._levels[name] >= _THRESHOLD and now >= self._cooldown_until[name]:
                self._cooldown_until[name] = now + self._rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)
                self._levels[name] = self._clamp(self._levels[name] - 0.4)
                return Impulse(kind=name, seed=_SEEDS[name])
        return None

    def to_dict(self) -> dict:
        return {"levels": self._levels, "cooldowns": self._cooldown_until, "updated": time.time()}

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("drives save failed: %s", e)

    @classmethod
    def load(cls, path: str, rng=None) -> "DriveSystem":
        d = cls(path=path, rng=rng)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for k in d._levels:
                if k in data.get("levels", {}):
                    d._levels[k] = float(data["levels"][k])
            for k in d._cooldown_until:
                if k in data.get("cooldowns", {}):
                    d._cooldown_until[k] = float(data["cooldowns"][k])
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        except Exception as e:
            log.error("drives load failed: %s", e)
        return d
