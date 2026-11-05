"""ForgettingCurve how memories fade, and when they are truly forgotten.

Retention follows Ebbinghaus: R = exp(-elapsed / halflife), with halflife growing
with a memory's strength (retrieval, via Storage.touch_observations, raises strength —
the spacing/testing effect). Fading lowers how easily a memory is reached, never
whether it exists. Only facts learned from text are ever erased, and only when the
store is over its capacity: faded AND old AND rarely/never retrieved, weakest first.
A lived memory is never erased for age (Phase 16 fix: the old rule deleted every
personal fact not recalled twice within ~13 days).
"""

from __future__ import annotations

import math

from Core.config import setting

# Defaults (seconds). base_halflife ~ a week; only aged, unretrieved, faded rows prune.
BASE_HALFLIFE = setting("ALPHA_FORGET_HALFLIFE_S", 604800.0,
                        "Memory half-life in seconds at strength 1 (a week); retrieval lengthens it.")
FLOOR = setting("ALPHA_FORGET_RETENTION_FLOOR", 0.15,
                "Retention below which a memory counts as faded.")
MIN_AGE = setting("ALPHA_FORGET_MIN_AGE_S", 259200.0,
                  "A memory must be at least this old (seconds, 3 days) to be forgotten.")
KEEP_RECALLS = setting("ALPHA_FORGET_KEEP_RECALLS", 1,
                       "Memories retrieved more often than this are never forgotten.")
CAPACITY = setting("ALPHA_FORGET_CAPACITY", 50000,
                    "Memories held before learned facts (read/web) start to be forgotten; lived ones never are.")
MIN_STRENGTH = setting("ALPHA_FORGET_MIN_STRENGTH", 0.1,
                       "Strength floor used when stretching the half-life.")


class ForgettingCurve:
    def __init__(self, base_halflife: float = BASE_HALFLIFE, floor: float = FLOOR,
                 min_age: float = MIN_AGE, keep_recalls: int = KEEP_RECALLS, capacity: int = CAPACITY):
        self.base_halflife = base_halflife
        self.capacity = capacity
        self.floor = floor
        self.min_age = min_age
        self.keep_recalls = keep_recalls
        self.retention_k = -math.log(floor)

    def retention(self, strength: float, last_accessed: float, now: float) -> float:
        elapsed = max(0.0, now - last_accessed)
        halflife = self.base_halflife * max(MIN_STRENGTH, strength)
        return math.exp(-elapsed / halflife)

    def should_prune(self, strength: float, last_accessed: float,
                     recall_count: int, now: float) -> bool:
        age = now - last_accessed
        return (
            self.retention(strength, last_accessed, now) < self.floor
            and age > self.min_age
            and recall_count <= self.keep_recalls
        )
