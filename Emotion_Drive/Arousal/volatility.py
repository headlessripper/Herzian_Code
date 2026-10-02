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
from Core import clock

log = logging.getLogger("alpha.cognition")

RATE = setting("ALPHA_VOL_RATE", 0.1, "How fast the usual surprise (mean and spread) is learned.")
MARGIN = setting("ALPHA_VOL_MARGIN", 2.0, "Spreads above the usual surprise that count as unexpected.")
MIN_DEV = setting("ALPHA_VOL_MIN_DEV", 0.05, "Smallest spread assumed, so a very steady mind is not trigger-happy.")
GAIN = setting("ALPHA_VOL_GAIN", 1.0, "How much unexpected surprise raises volatility.")
DECAY = setting("ALPHA_VOL_DECAY", 0.15, "How fast volatility relaxes per turn.")
WARMUP = setting("ALPHA_VOL_WARMUP", 5, "Turns before volatility can rise (the usual surprise is still unknown).")
HIGH = setting("ALPHA_VOL_HIGH", 0.5, "Volatility at which Alpha treats its picture of things as out of date.")
AROUSAL = setting("ALPHA_VOL_AROUSAL", 0.3, "Arousal added per unit of volatility (alert, not calm).")
BELIEF_GAIN = setting("ALPHA_VOL_BELIEF_GAIN", 1.0, "Volatility added by a fully broken belief about the speaker.")
BELIEF_MIN = setting("ALPHA_VOL_BELIEF_MIN", 0.5, "How strongly a turn must contradict a belief to count.")
HALF_LIFE_S = setting("ALPHA_VOL_HALF_LIFE_S", 1800.0,
                      "Seconds for volatility to halve with time alone (an alarm fades between talks).")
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
        self.ts: float | None = None       # when the level was last brought up to date

    def relax(self, now: float | None = None) -> float:
        """Let the alarm fade with time, not only with turns: without this a
        spike at the end of one talk is still there at the start of the next."""
        now = clock.now() if now is None else now
        if self.ts is not None and HALF_LIFE_S > 0 and now > self.ts:
            self.level = _clamp(self.level * 0.5 ** ((now - self.ts) / HALF_LIFE_S))
        self.ts = now
        return self.level

    @property
    def high(self) -> bool:
        return self.level >= HIGH

    def update(self, surprise: float, now: float | None = None) -> float:
        s = _clamp(surprise)
        self.relax(now)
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
            self.risen_at = clock.now() if now is None else now
        return self.level

    def jolt(self, strength: float, now: float | None = None) -> float:
        """A belief about the speaker was broken (they say they are someone
        else): surprise in the model that is actually wrong, so volatility rises
        at once, no warm-up and no comparison with the usual surprise."""
        self.relax(now)
        was_high = self.high
        self.level = _clamp(self.level + BELIEF_GAIN * max(0.0, strength))
        if self.high and not was_high:
            self.risen_at = clock.now() if now is None else now
        return self.level

    def to_dict(self) -> dict:
        return {"mean": self.mean, "dev": self.dev, "level": self.level, "n": self.n, "risen_at": self.risen_at,
                "ts": self.ts}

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
            v.ts = d.get("ts", v.risen_at)
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("volatility load failed: %s", e)
        return v
