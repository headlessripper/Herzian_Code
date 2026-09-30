"""AdaptiveThreshold a trip point that learns from experience.

The frozen constant becomes the initial value and prior; the threshold slides
slowly toward the value that best separates useful samples from useless ones,
bounded by [lo, hi]. Fail-soft: bad input is ignored; unreadable state falls
back to the initial."""

from __future__ import annotations

import json
import logging

from Core.config import setting

log = logging.getLogger("alpha.adaptive")

LR = setting("ALPHA_THRESHOLD_LEARNING_RATE", 0.05,
             "How fast adaptive thresholds move toward the samples that proved useful.")


class AdaptiveThreshold:
    def __init__(self, name, initial, lo, hi, lr=LR):
        self.name = name
        self.initial = float(initial)
        self.lo = float(lo)
        self.hi = float(hi)
        self.lr = float(lr)
        self._value = float(initial)

    @property
    def value(self):
        return self._value

    def observe(self, sample, useful):
        try:
            s = float(sample)
        except (TypeError, ValueError):
            return
        # Useful sample below the bar -> the bar is too high, pull it down toward s.
        # Useless sample above the bar -> the bar is too low, push it up toward s.
        if useful and s < self._value:
            self._value += self.lr * (s - self._value)
        elif not useful and s > self._value:
            self._value += self.lr * (s - self._value)
        self._value = max(self.lo, min(self.hi, self._value))

    def to_dict(self):
        return {"name": self.name, "value": self._value,
                "initial": self.initial, "lo": self.lo, "hi": self.hi, "lr": self.lr}

    @classmethod
    def from_dict(cls, d):
        t = cls(d["name"], d.get("initial", d["value"]), d["lo"], d["hi"], d.get("lr", 0.05))
        t._value = max(t.lo, min(t.hi, float(d["value"])))
        return t


class ThresholdStore:
    def __init__(self, path=None):
        self.path = path
        self._items = {}
        if path:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    for name, d in json.load(f).items():
                        self._items[name] = AdaptiveThreshold.from_dict(d)
            except Exception as e:
                log.debug("threshold load skipped: %s", e)

    def get(self, name, initial, lo, hi, lr=LR):
        t = self._items.get(name)
        if t is None:
            t = self._items[name] = AdaptiveThreshold(name, initial, lo, hi, lr)
        elif (t.initial, t.lo, t.hi) != (float(initial), float(lo), float(hi)):
            # Persisted under older bounds: the declared ones win. A learned value
            # still inside them is kept; one outside restarts at the new initial.
            keep = float(lo) <= t.value <= float(hi)
            t.initial, t.lo, t.hi = float(initial), float(lo), float(hi)
            if not keep:
                t._value = t.initial
        return t

    def save(self):
        if not self.path:
            return
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({n: t.to_dict() for n, t in self._items.items()}, f)
        except Exception as e:
            log.error("threshold save failed: %s", e)
