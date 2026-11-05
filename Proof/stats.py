"""The statistics a verdict rests on: Wilson intervals for pass rates and an
exact McNemar test for paired trials (same claim, same seed, two contestants)."""
from __future__ import annotations

import math


def wilson(passed: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for passed/n (honest at small n and at 0 or n)."""
    if n <= 0:
        return (0.0, 1.0)
    p = passed / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """Two-sided exact McNemar p-value from the discordant pairs: trials only A
    passed vs trials only B passed. 1.0 when there are none."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    k = min(only_a, only_b)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def compare(a: dict[int, bool], b: dict[int, bool]) -> dict:
    """Paired comparison of two contestants' outcomes keyed by trial; only
    trials both completed count."""
    common = sorted(set(a) & set(b))
    only_a = sum(1 for t in common if a[t] and not b[t])
    only_b = sum(1 for t in common if b[t] and not a[t])
    return {"pairs": len(common), "only_a": only_a, "only_b": only_b,
            "p": mcnemar_exact(only_a, only_b)}
