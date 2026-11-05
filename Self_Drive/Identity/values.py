"""
Schwartz's theory of basic human values what a person cares about and steers by.

Ten near-universal values arranged in a motivational circle, from openness-to-
change to conservation, and from self-transcendence to self-enhancement. A real
person weights all ten but ranks them differently; those weights predict choices.

We don't sample the ten independently. Each value's weight is a trait-linked prior
(Big Five predicts value priorities e.g. Openness→self-direction/stimulation,
Agreeableness→benevolence/universalism, Conscientiousness→security/conformity)
plus personal noise, then normalized. So Alpha's values grow out of its
temperament, the way ours do, while still coming out unique each time.
"""

from __future__ import annotations

import random

from .traits import BigFive

# value -> (short gloss, {trait: loading}). Loadings are approximate and signed.
_VALUES: dict[str, tuple[str, dict[str, float]]] = {
    "self_direction": ("independent thought and action", {"openness": 0.6, "conscientiousness": 0.1}),
    "stimulation": ("novelty, excitement, challenge", {"openness": 0.5, "extraversion": 0.4, "neuroticism": -0.1}),
    "hedonism": ("pleasure and enjoyment", {"extraversion": 0.4, "conscientiousness": -0.3}),
    "achievement": ("competence and success", {"conscientiousness": 0.6, "extraversion": 0.2}),
    "power": ("status, control, influence", {"extraversion": 0.4, "agreeableness": -0.4}),
    "security": ("safety, stability, order", {"conscientiousness": 0.4, "neuroticism": 0.3, "openness": -0.3}),
    "conformity": ("restraint, meeting expectations", {"conscientiousness": 0.4, "agreeableness": 0.3, "openness": -0.3}),
    "tradition": ("respect for custom and continuity", {"openness": -0.4, "conscientiousness": 0.2}),
    "benevolence": ("caring for those close", {"agreeableness": 0.7, "neuroticism": -0.1}),
    "universalism": ("welfare of all, justice, nature", {"agreeableness": 0.5, "openness": 0.4}),
}

VALUE_NAMES = tuple(_VALUES)

# The pan-cultural value hierarchy (Schwartz & Bardi 2001): across ~60 nations
# people rank benevolence, universalism and self-direction highest and power,
# tradition and stimulation lowest. Individuals differ around this baseline;
# from a flat 0.5 a low-agreeableness draw made "status, control, influence"
# a newborn's leading value, and its whole persona became a power struggle.
_BASELINE = {"benevolence": 0.66, "universalism": 0.60, "self_direction": 0.60, "security": 0.55,
             "conformity": 0.50, "achievement": 0.50, "hedonism": 0.45, "stimulation": 0.40,
             "tradition": 0.40, "power": 0.30}


def sample_values(traits: BigFive, rng: random.Random) -> dict[str, float]:
    """Return {value: weight in 0..1}, summing to 1, grown from the traits."""
    u = traits.unit()  # 0..1 per trait
    raw: dict[str, float] = {}
    for name, (_, loadings) in _VALUES.items():
        # Base pull from traits (centered), plus idiosyncratic noise.
        pull = sum(w * (u[t] - 0.5) for t, w in loadings.items())
        raw[name] = _BASELINE.get(name, 0.5) + pull + rng.gauss(0.0, 0.12)
    # Clamp to non-negative and normalize into a priority distribution.
    floored = {k: max(v, 0.0) for k, v in raw.items()}
    total = sum(floored.values()) or 1.0
    out = {k: round(v / total, 4) for k, v in floored.items()}
    top = max(out, key=out.get)                 # rounding residue onto the largest: sums to 1
    out[top] = round(out[top] + 1.0 - sum(out.values()), 4)
    return out


from Core.config import setting

TOP_VALUES = setting("ALPHA_VALUES_TOP", 3, "Core values named in Alpha's persona.")


def top_values(weights: dict[str, float], n: int = TOP_VALUES) -> list[tuple[str, str, float]]:
    """The n values this person leads with, as (name, gloss, weight)."""
    ranked = sorted(weights.items(), key=lambda kv: kv[1], reverse=True)[:n]
    return [(name, _VALUES[name][0], w) for name, w in ranked]


def gloss(value_name: str) -> str:
    return _VALUES[value_name][0]
