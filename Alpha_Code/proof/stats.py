"""The proof's statistics: one-sided exact McNemar, Holm, a paired bootstrap."""
from __future__ import annotations

import random
from math import comb

from Core.config import setting

ALPHA = setting("ALPHA_AC_PROOF_ALPHA", 0.05, "Significance level of the proof's primary test.")
BOOTSTRAP = setting("ALPHA_AC_PROOF_BOOTSTRAP", 10000, "Bootstrap resamples for the proof's confidence intervals.")


def mcnemar_one_sided(only_a: int, only_b: int) -> float:
    """P(X >= only_a), X ~ Bin(only_a + only_b, 1/2): the chance of A winning at least
    this many discordant pairs if A and B were equally good."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    return sum(comb(n, k) for k in range(only_a, n + 1)) / 2 ** n


def holm(pvalues: dict[str, float], alpha: float) -> dict[str, bool]:
    order = sorted(pvalues, key=lambda k: pvalues[k])
    m, out, failed = len(order), {}, False
    for i, k in enumerate(order):
        ok = not failed and pvalues[k] <= alpha / (m - i)
        failed = failed or not ok
        out[k] = ok
    return out


def paired_risk_difference(a: dict[int, bool], b: dict[int, bool], n_boot: int = BOOTSTRAP,
                           seed: int = 0) -> tuple[float, float, float]:
    keys = sorted(set(a) & set(b))
    if not keys:
        return (0.0, 0.0, 0.0)
    diffs = [int(a[k]) - int(b[k]) for k in keys]
    rd = sum(diffs) / len(diffs)
    rng = random.Random(seed)
    boots = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(n_boot))
    lo, hi = boots[int(0.025 * (n_boot - 1))], boots[int(0.975 * (n_boot - 1))]
    return (round(rd, 4), round(lo, 4), round(hi, 4))


def discordant(a: dict[int, bool], b: dict[int, bool]) -> tuple[int, int]:
    keys = set(a) & set(b)
    return sum(1 for k in keys if a[k] and not b[k]), sum(1 for k in keys if b[k] and not a[k])
