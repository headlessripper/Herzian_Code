"""
Temperament the causal bridge from personality to the brain's actual settings.

This is what makes the identity real rather than cosmetic. Personality in humans
is not a label stapled on top of cognition; it *is* variation in the parameters
of the same neural machinery reward drive, threat sensitivity, how steeply the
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
(horizon), and GraphMemory consolidation (decay) so two Alphas with different
personalities literally think, plan, and remember differently.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from Core.config import setting

from .traits import BigFive

# Personality -> temperament. Each is "base, weight(s) on the named traits..., min, max".
_EXPLORATION = setting("ALPHA_TEMPERAMENT_EXPLORATION", [0.05, 0.45, 0.20, 0.03, 0.75],
                       "Exploration: base, +openness, +extraversion, min, max.")
_REWARD = setting("ALPHA_TEMPERAMENT_REWARD_SENSITIVITY", [0.5, 0.5, 0.4, 1.0],
                  "Reward sensitivity: base, +extraversion, min, max.")
_THREAT = setting("ALPHA_TEMPERAMENT_THREAT_SENSITIVITY", [0.5, 0.6, 0.4, 1.1],
                  "Threat sensitivity: base, +neuroticism, min, max.")
_LEARNING = setting("ALPHA_TEMPERAMENT_LEARNING_RATE", [0.15, 0.30, 0.15, 0.05, 0.6],
                    "Value learning rate: base, +neuroticism, +openness, min, max.")
_DISCOUNT = setting("ALPHA_TEMPERAMENT_DISCOUNT", [0.80, 0.15, 0.80, 0.97],
                    "Future discount: base, +conscientiousness, min, max.")
_HORIZON = setting("ALPHA_TEMPERAMENT_PLANNING_HORIZON", [2.0, 3.0],
                   "Planning horizon: base, +conscientiousness (rounded).")
_RETENTION = setting("ALPHA_TEMPERAMENT_MEMORY_RETENTION", [0.95, 0.04, 0.95, 0.995],
                     "Memory retention per sleep: base, +conscientiousness, min, max.")


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


@dataclass
class Temperament:
    """Cognitive/neurochemical parameters derived from the Big Five."""

    exploration: float          # novelty-seeking drive (0..1); curiosity vs exploit
    reward_sensitivity: float   # how strongly gains register (dopamine gain)
    threat_sensitivity: float   # how strongly losses/surprises register
    learning_rate: float        # ValueSystem alpha how fast value updates
    discount: float             # ValueSystem/Planner gamma future orientation
    planning_horizon: int       # Planner lookahead depth
    memory_retention: float     # consolidation decay factor (higher = remembers longer)

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_traits(cls, t: BigFive) -> "Temperament":
        u = t.unit()  # each 0..1
        O, C, E, A, N = (u["openness"], u["conscientiousness"], u["extraversion"],
                         u["agreeableness"], u["neuroticism"])

        b, wo, we, lo, hi = _EXPLORATION
        exploration = _clamp(b + wo * O + we * E, lo, hi)
        b, w, lo, hi = _REWARD
        reward_sensitivity = _clamp(b + w * E, lo, hi)
        b, w, lo, hi = _THREAT
        threat_sensitivity = _clamp(b + w * N, lo, hi)
        # Neurotic/open minds re-estimate value faster (more reactive).
        b, wn, wo, lo, hi = _LEARNING
        learning_rate = _clamp(b + wn * N + wo * O, lo, hi)
        # Conscientious minds value the future more and plan further.
        b, w, lo, hi = _DISCOUNT
        discount = _clamp(b + w * C, lo, hi)
        planning_horizon = int(round(_HORIZON[0] + _HORIZON[1] * C))  # 2..5 by default
        # Conscientious minds retain more (slower decay toward the floor).
        b, w, lo, hi = _RETENTION
        memory_retention = _clamp(b + w * C, lo, hi)

        return cls(
            exploration=round(exploration, 3),
            reward_sensitivity=round(reward_sensitivity, 3),
            threat_sensitivity=round(threat_sensitivity, 3),
            learning_rate=round(learning_rate, 3),
            discount=round(discount, 3),
            planning_horizon=planning_horizon,
            memory_retention=round(memory_retention, 3),
        )
