"""Expectations: what is normal for this mind right now (Phase 14).

Two running expectations, so feeling and learning respond to the unexpected
rather than to raw levels:

- Surprise. Neurons adapt: a signal that is always about 0.94 carries no news
  (sensory adaptation; Yu & Dayan, 2005 for expected vs unexpected
  uncertainty). `unexpected(s)` is how far this turn's surprise sits above its
  usual level, in units of its usual spread, squashed to 0..1.
- Outcome. A reward prediction error is the outcome minus what was expected
  (Schultz, Dayan & Montague, 1997), not the outcome itself. `rpe(o)` returns
  o minus the running expectation, then moves the expectation toward o.
"""
from __future__ import annotations

import json
import logging
import os

from Core.config import setting

log = logging.getLogger("alpha.cognition")

RATE = setting("ALPHA_EXPECT_RATE", 0.1, "How fast the usual surprise and the expected outcome are learned.")
MIN_DEV = setting("ALPHA_EXPECT_MIN_DEV", 0.05, "Smallest surprise spread assumed.")
SPREADS = setting("ALPHA_EXPECT_SPREADS", 3.0, "Spreads above the usual surprise that read as fully unexpected.")
WARMUP = setting("ALPHA_EXPECT_WARMUP", 3, "Surprises seen before the usual level is trusted (raw surprise until then).")


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(x)))


class Expectations:
    def __init__(self, path: str | None = None):
        self.path = path
        self.mean: float | None = None
        self.dev = 0.0
        self.n = 0
        self.outcome = 0.0

    def unexpected(self, surprise: float) -> float:
        """0..1: how far above its usual level this surprise is. Learns from it."""
        s = _clamp(surprise)
        if self.mean is None or self.n < WARMUP:
            out = s
        else:
            out = _clamp((s - self.mean) / (SPREADS * max(self.dev, MIN_DEV)))
        if self.mean is None:
            self.mean = s
        else:
            self.dev += RATE * (abs(s - self.mean) - self.dev)
            self.mean += RATE * (s - self.mean)
        self.n += 1
        return out

    def rpe(self, outcome: float) -> float:
        """Outcome minus expectation (-1..1); then the expectation learns."""
        o = _clamp(outcome, -1.0, 1.0)
        err = _clamp(o - self.outcome, -1.0, 1.0)
        self.outcome += RATE * (o - self.outcome)
        return err

    def to_dict(self) -> dict:
        return {"mean": self.mean, "dev": self.dev, "n": self.n, "outcome": self.outcome}

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("expectations save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "Expectations":
        e = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            e.mean, e.dev = d.get("mean"), float(d.get("dev", 0.0))
            e.n, e.outcome = int(d.get("n", 0)), float(d.get("outcome", 0.0))
        except FileNotFoundError:
            pass
        except Exception as ex:
            log.error("expectations load failed: %s", ex)
        return e
