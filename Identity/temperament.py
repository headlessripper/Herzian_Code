"""
Temperament — the causal bridge from personality to the brain's actual settings.

This is what makes the identity real rather than cosmetic. Personality in humans
is not a label stapled on top of cognition; it *is* variation in the parameters
of the same neural machinery — reward drive, threat sensitivity, how steeply the
future is discounted, how readily novelty is sought. So each Big Five trait is
mapped, through established biological correlates, onto a knob the existing
cognitive loop already exposes:

  Extraversion      → dopaminergic reward drive (behavioral activation).
                      Sets reward_sensitivity and lifts exploration.
  Neuroticism       → threat / negative-affect sensitivity (amygdala, serotonin).
                      Sets threat_sensitivity and speeds value updating (reactive).
  Openness          → novelty-seeking, cognitive flexibility (Plasticity factor).
                      Main driver of exploration.
  Conscientiousness → prefrontal control and goal persistence.
                      Sets the discount factor (future orientation), the planning
                      horizon, and memory retention.
  Agreeableness     → prosocial weighting; colors tone more than control params.

These feed straight into WorldModel's ValueSystem (alpha, gamma), the Planner
(horizon), and GraphMemory consolidation (decay) — so two Alphas with different
personalities literally think, plan, and remember differently.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .traits import BigFive


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


@dataclass
class Temperament:
    """Cognitive/neurochemical parameters derived from the Big Five."""

    exploration: float          # novelty-seeking drive (0..1); curiosity vs exploit
    reward_sensitivity: float   # how strongly gains register (dopamine gain)
    threat_sensitivity: float   # how strongly losses/surprises register
    learning_rate: float        # ValueSystem alpha — how fast value updates
    discount: float             # ValueSystem/Planner gamma — future orientation
    planning_horizon: int       # Planner lookahead depth
    memory_retention: float     # consolidation decay factor (higher = remembers longer)

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_traits(cls, t: BigFive) -> "Temperament":
        u = t.unit()  # each 0..1
        O, C, E, A, N = (u["openness"], u["conscientiousness"], u["extraversion"],
                         u["agreeableness"], u["neuroticism"])

        exploration = _clamp(0.05 + 0.45 * O + 0.20 * E, 0.03, 0.75)
        reward_sensitivity = _clamp(0.5 + 0.5 * E, 0.4, 1.0)
        threat_sensitivity = _clamp(0.5 + 0.6 * N, 0.4, 1.1)
        # Neurotic/open minds re-estimate value faster (more reactive).
        learning_rate = _clamp(0.15 + 0.30 * N + 0.15 * O, 0.05, 0.6)
        # Conscientious minds value the future more and plan further.
        discount = _clamp(0.80 + 0.15 * C, 0.80, 0.97)
        planning_horizon = int(round(2 + 3 * C))  # 2..5
        # Conscientious minds retain more (slower decay toward the floor).
        memory_retention = _clamp(0.95 + 0.04 * C, 0.95, 0.995)

        return cls(
            exploration=round(exploration, 3),
            reward_sensitivity=round(reward_sensitivity, 3),
            threat_sensitivity=round(threat_sensitivity, 3),
            learning_rate=round(learning_rate, 3),
            discount=round(discount, 3),
            planning_horizon=planning_horizon,
            memory_retention=round(memory_retention, 3),
        )
