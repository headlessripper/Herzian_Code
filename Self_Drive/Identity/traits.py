"""
Big Five (OCEAN) traits the empirically dominant model of human personality.

Two things make the generation realistic rather than arbitrary:

  1. Traits are sampled as *correlated* Gaussians, not independent uniforms. Real
     Big Five dimensions are not orthogonal they load onto two higher-order
     factors (Digman, 1997): Plasticity (Openness + Extraversion) and Stability
     (Conscientiousness + Agreeableness + low Neuroticism). We encode a
     literature-inspired correlation matrix and draw from it via a Cholesky
     factorization, so a generated person hangs together the way people do.

  2. The latent Gaussian is mapped to a 0–100 percentile through the normal CDF,
     so "50" means genuinely average and the tails are rare the same shape
     trait scores take in the population.

Pure stdlib (random + math): no numpy, so this stays a dependency-free core.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass

# Order matters and is fixed everywhere below: O, C, E, A, N.
TRAITS = ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism")

# Literature-inspired correlation matrix (approximate meta-analytic values).
# Signs reflect the higher-order structure: N is negatively tied to C, E, A.
_CORR = [
    # O      C      E      A      N
    [1.00,  0.10,  0.22,  0.10, -0.08],  # Openness
    [0.10,  1.00,  0.20,  0.25, -0.30],  # Conscientiousness
    [0.22,  0.20,  1.00,  0.18, -0.25],  # Extraversion
    [0.10,  0.25,  0.18,  1.00, -0.25],  # Agreeableness
    [-0.08, -0.30, -0.25, -0.25, 1.00],  # Neuroticism
]


def _cholesky(a: list[list[float]]) -> list[list[float]]:
    """Lower-triangular L with L·Lᵀ = a. Assumes a is symmetric positive-definite."""
    n = len(a)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                L[i][j] = math.sqrt(max(a[i][i] - s, 1e-12))
            else:
                L[i][j] = (a[i][j] - s) / L[j][j]
    return L


_L = _cholesky(_CORR)

# Clamp the latent correlated value to +/-1.5 sigma before the CDF, so no trait
# lands in caricature territory (percentiles stay within ~[6.7, 93.3]) while
# individuality is preserved. Clamping is monotone per-axis, so the correlation
# structure is kept; only the extreme tails are removed.
from Core.config import setting

_Z_CLAMP = setting("ALPHA_TRAIT_Z_CLAMP", 1.5, "Personality trait scores are clamped to +/- this many SDs.")
DOMINANT_TRAITS = setting("ALPHA_TRAIT_DOMINANT", 2, "Traits named as the dominant ones.")


def _phi(z: float) -> float:
    """Standard-normal CDF, so a z-score becomes a 0–100 population percentile."""
    return 100.0 * 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


@dataclass
class BigFive:
    """A personality as five 0–100 trait scores (population percentiles)."""

    openness: float
    conscientiousness: float
    extraversion: float
    agreeableness: float
    neuroticism: float

    # ---- convenience: 0..1 views used by temperament ---------------------
    def unit(self) -> dict[str, float]:
        return {k: getattr(self, k) / 100.0 for k in TRAITS}

    def as_dict(self) -> dict[str, float]:
        return asdict(self)

    def dominant(self, n: int = DOMINANT_TRAITS) -> list[str]:
        """The n traits furthest from average what most defines this person."""
        ranked = sorted(TRAITS, key=lambda t: abs(getattr(self, t) - 50), reverse=True)
        return ranked[:n]

    @classmethod
    def sample(cls, rng: random.Random) -> "BigFive":
        """Draw one correlated Big Five profile."""
        z = [rng.gauss(0.0, 1.0) for _ in TRAITS]
        # Correlate: x = L·z gives the target covariance structure.
        x = [sum(_L[i][k] * z[k] for k in range(len(TRAITS))) for i in range(len(TRAITS))]
        # Bound the tails so no one is a caricature (98.9 neuroticism, etc.).
        x = [max(-_Z_CLAMP, min(_Z_CLAMP, xi)) for xi in x]
        scores = {t: round(_phi(x[i]), 1) for i, t in enumerate(TRAITS)}
        return cls(**scores)


# Short adjectives for describing a trait's pole used in the persona narrative.
_POLES = {
    "openness": ("grounded and practical", "curious and imaginative"),
    "conscientiousness": ("spontaneous and flexible", "disciplined and organized"),
    "extraversion": ("reserved and inward", "outgoing and energetic"),
    "agreeableness": ("frank and skeptical", "warm and cooperative"),
    "neuroticism": ("calm and unflappable", "sensitive and intense"),
}


def describe_trait(trait: str, score: float) -> str:
    low, high = _POLES[trait]
    if score >= 66:
        return high
    if score <= 33:
        return low
    return f"balanced in {trait.replace('neuroticism', 'temperament')}"
