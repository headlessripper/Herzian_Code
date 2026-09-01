"""ForgettingCurve — how memories fade, and when they are truly forgotten.

Retention follows Ebbinghaus: R = exp(-elapsed / halflife), with halflife growing
with a memory's strength (retrieval, via Storage.touch_observations, raises strength —
the spacing/testing effect). Pruning is deliberately CONSERVATIVE: a memory is only
forgotten for good when it is faded AND old AND rarely/never retrieved.
"""

from __future__ import annotations

import math

# Defaults (seconds). base_halflife ~ a week; only aged, unretrieved, faded rows prune.
BASE_HALFLIFE = 7 * 24 * 3600.0
FLOOR = 0.15
MIN_AGE = 3 * 24 * 3600.0
KEEP_RECALLS = 1


class ForgettingCurve:
    def __init__(self, base_halflife: float = BASE_HALFLIFE, floor: float = FLOOR,
                 min_age: float = MIN_AGE, keep_recalls: int = KEEP_RECALLS):
        self.base_halflife = base_halflife
        self.floor = floor
        self.min_age = min_age
        self.keep_recalls = keep_recalls
        self.retention_k = -math.log(floor)

    def retention(self, strength: float, last_accessed: float, now: float) -> float:
        elapsed = max(0.0, now - last_accessed)
        halflife = self.base_halflife * max(0.1, strength)
        return math.exp(-elapsed / halflife)

    def should_prune(self, strength: float, last_accessed: float,
                     recall_count: int, now: float) -> bool:
        age = now - last_accessed
        return (
            self.retention(strength, last_accessed, now) < self.floor
            and age > self.min_age
            and recall_count <= self.keep_recalls
        )
