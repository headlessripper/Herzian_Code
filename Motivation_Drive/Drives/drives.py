"""DriveSystem Alpha's intrinsic motivation.

Three homeostatic drives (curiosity, boredom, social need) rise with time and are
sated by events. They shade replies (`wants()`), and when one crosses threshold past
its cooldown they produce an `Impulse` a seed for a self-initiated line. This is
what gives Alpha wants of its own and an inner life between turns.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import time
from dataclasses import dataclass

from Core.config import setting
from Core.system_msg import msg, render

from .progress import SPARK as _INTEREST_SPARK
from Core import clock

log = logging.getLogger("alpha.cognition")

_BOREDOM_RISE_S = setting("ALPHA_DRIVE_BOREDOM_RISE_S", 1800.0,
                          "Seconds of silence for boredom to rise from 0 to 1.")
_SOCIAL_RISE_S = setting("ALPHA_DRIVE_SOCIAL_RISE_S", 900.0,
                         "Seconds of silence for the need to reach out to rise from 0 to 1.")
_DECAY_STEPS = setting("ALPHA_DRIVE_DECAY_STEP", [0.1, 0.1, 0.2],
                       "Per-turn relaxation of boredom, social need, curiosity.")
_CURIOSITY_FADE = setting("ALPHA_DRIVE_CURIOSITY_FADE", 0.3, "Curiosity lost per dull turn.")
_BOREDOM_RELIEF = setting("ALPHA_DRIVE_BOREDOM_RELIEF", 0.5, "Boredom relieved by a novel turn.")
_BOREDOM_BUILD = setting("ALPHA_DRIVE_BOREDOM_BUILD", 0.1, "Boredom added by a dull turn.")
_RICH_TURN_NOVELTY = setting("ALPHA_DRIVE_RICH_TURN_NOVELTY", 0.4,
                             "Novelty above which a turn counts as rich (relieves boredom).")
_WANT_LEVEL = setting("ALPHA_DRIVE_WANT_LEVEL", 0.6,
                      "Drive level at which Alpha mentions wanting something in its reply.")
_DISCHARGE = setting("ALPHA_DRIVE_DISCHARGE", 0.4, "Drive level spent by acting on an impulse.")

# Boredom and social need are homeostatic they rise with time. Curiosity is NOT
# time-driven: it is a reflex, sparked by content (a novel thing Alpha can't recall).
_RISE = {"boredom": 1.0 / _BOREDOM_RISE_S, "social": 1.0 / _SOCIAL_RISE_S}
_THRESHOLD = setting("ALPHA_DRIVE_THRESHOLD", 0.85, "Drive level at which an impulse fires.")
# Homeostatic pull toward baseline (0) per idle step, once an appraiser-driven
# workspace calls decay_step() explicitly (e.g. between turns). Independent of
# the time-based _RISE above; existing tick()/observe() callers are unaffected.
_DECAY = dict(zip(("boredom", "social", "curiosity"), _DECAY_STEPS))
_SPARK_NOVELTY = setting("ALPHA_DRIVE_SPARK_NOVELTY", 0.7,
                         "Novelty at or above which a substantive subject sparks curiosity.")
# The cooldown after any self-initiation is RANDOMIZED in this range (seconds), never
# fixed so Alpha's spontaneity has a human, unpredictable rhythm, not a metronome.
COOLDOWN_MIN = setting("ALPHA_DRIVE_COOLDOWN_MIN_S", 120.0,
                       "Shortest randomized cooldown after Alpha speaks unprompted.")
COOLDOWN_MAX = setting("ALPHA_DRIVE_COOLDOWN_MAX_S", 600.0,
                       "Longest randomized cooldown after Alpha speaks unprompted.")
# Seeds for the homeostatic (background-loop) drives; curiosity's seed is built live
# from the specific subject that sparked it (see reflex()).
_SEEDS = {"boredom": msg("drives/boredom"), "social": msg("drives/social")}

# Words that pass the keyword filter but are not real topics a greeting/filler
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
    subject: str = ""   # what sparked it (curiosity), so it can also be looked up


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
        """Need rises with time and levels off (it approaches 1, a time
        constant of the RISE setting), so a long silence reads as a strong
        need rather than a level pinned at the ceiling."""
        for name, rate in _RISE.items():
            gap = 1.0 - math.exp(-rate * max(0.0, dt))
            self._levels[name] = self._clamp(self._levels[name] + (1.0 - self._levels[name]) * gap)

    def decay_step(self) -> None:
        """Pull every drive toward its 0 baseline by a fixed step. An explicit
        homeostasis call (distinct from tick()'s time-based rise) for callers that
        want saturated levels to relax, e.g. an appraisal-aware workspace."""
        for name, rate in _DECAY.items():
            self._levels[name] = self._clamp(self._levels[name] - rate)

    def observe(self, novelty: float, interacted: bool, subject: str = "",
                concept: str | None = None, interest: float | None = None,
                interest_subject: str | None = None) -> None:
        """interest / interest_subject (Phase 11): curiosity from learning progress,
        the topic Alpha predicts badly but is getting better at. When given they
        replace the raw-novelty spark; without them behaviour is unchanged."""
        novelty = max(0.0, min(1.0, novelty))
        subj = concept or subject          # prefer an appraised concept over a raw token
        if interest is not None:
            if interest >= _INTEREST_SPARK and _is_substantive(interest_subject or ""):
                novelty, subj = 1.0, interest_subject
            else:
                novelty = 0.0
        # Curiosity is a REFLEX to content: a novel thing Alpha has no memory of,
        # about a SUBSTANTIVE subject. A trivial/greeting subject never sparks it
        # (that is what made Alpha invent an off-topic question).
        if novelty >= _SPARK_NOVELTY and _is_substantive(subj):
            self._spark_subject = subj.strip()
            self._levels["curiosity"] = 1.0
        else:
            # No spark: the wonder fades over a few dull turns.
            self._levels["curiosity"] = self._clamp(self._levels["curiosity"] - _CURIOSITY_FADE)
            if self._levels["curiosity"] < _THRESHOLD:
                self._spark_subject = None
        # A rich turn relieves boredom; a dull one slowly builds it.
        self._levels["boredom"] = self._clamp(
            self._levels["boredom"] + (-_BOREDOM_RELIEF if novelty > _RICH_TURN_NOVELTY
                                       else _BOREDOM_BUILD))
        if interacted:
            self._levels["social"] = 0.0

    def wants(self) -> str:
        name = max(self._levels, key=self._levels.get)
        if self._levels[name] < _WANT_LEVEL:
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
        now = clock.now() if now is None else now
        if (self._spark_subject and self._levels["curiosity"] >= _THRESHOLD
                and now >= self._cooldown_until["curiosity"]):
            subject = self._spark_subject
            self._spark_subject = None
            self._levels["curiosity"] = 0.0
            self._cooldown_until["curiosity"] = now + self._rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)
            seed = render("drives/curiosity", subject=subject)
            return Impulse(kind="curiosity", seed=seed, subject=subject)
        return None

    @property
    def spark_subject(self) -> str | None:
        """What sparked curiosity and has not been voiced yet (None if nothing)."""
        return self._spark_subject

    def impulse(self, now: float | None = None) -> "Impulse | None":
        """Homeostatic self-initiation for the background loop: boredom and social need
        rise with time and fire when they cross threshold (past a randomized cooldown).
        Curiosity is not here it is a same-turn reflex (see reflex())."""
        now = clock.now() if now is None else now
        for name in ("social", "boredom"):
            if self._levels[name] >= _THRESHOLD and now >= self._cooldown_until[name]:
                self._cooldown_until[name] = now + self._rng.uniform(COOLDOWN_MIN, COOLDOWN_MAX)
                self._levels[name] = self._clamp(self._levels[name] - _DISCHARGE)
                return Impulse(kind=name, seed=_SEEDS[name])
        return None

    def to_dict(self) -> dict:
        return {"levels": self._levels, "cooldowns": self._cooldown_until, "updated": clock.now()}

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
