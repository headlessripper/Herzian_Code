"""
Value system the dopamine layer.

Brain analogy: dopamine encodes *reward prediction error* (RPE): the gap between
the reward you expected and the reward you got. That same error signal we used in
Phase 2 for *what will happen* now trains *how good it is*. This is textbook
temporal-difference learning:

    RPE = reward + gamma * V(next_state) - Q(state, action)
    Q(state, action) += alpha * RPE

Positive RPE (better than expected) strengthens the action's value; negative RPE
(worse than expected) weakens it. Over experience, Q converges to the long-run
value of each choice, which is what lets the planner prefer good actions.
"""

from __future__ import annotations

import math

from Core.config import setting

ALPHA = setting("ALPHA_VALUE_LEARNING_RATE", 0.3, "Temporal-difference learning rate of action values.")
GAMMA = setting("ALPHA_VALUE_DISCOUNT", 0.9, "Discount on future reward in value learning.")
ADAPTIVE = setting("ALPHA_VALUE_ADAPTIVE", True,
                   "Let the learning rate rise when the world changes (volatility), not with mere noise.")
ADAPT_RATE = setting("ALPHA_VALUE_ADAPT_RATE", 0.3, "How fast the volatility estimate tracks unexpected surprise.")
ALPHA_BOUNDS = setting("ALPHA_VALUE_ALPHA_BOUNDS", [0.05, 0.9], "Lowest and highest adaptive learning rate.")
RISK_RATE = setting("ALPHA_VALUE_RISK_RATE", 0.05, "How fast the expected size of an action's errors is learned.")
SURPRISE_MARGIN = setting("ALPHA_VALUE_SURPRISE_MARGIN", 1.5,
                          "How many times its usual error an outcome must miss by to count as unexpected.")
VOLATILITY_GAIN = setting("ALPHA_VALUE_VOLATILITY_GAIN", 2.5, "How much volatility speeds learning up.")


class ValueSystem:
    """TD values with a volatility-adaptive learning rate (Yu & Dayan 2005; Behrens
    et al. 2007). Each action learns the usual size of its prediction errors (risk:
    expected uncertainty); only errors well beyond that (unexpected uncertainty:
    the world changed) raise the state's volatility, which speeds learning up from
    the base rate (temperament). Plain Pearce-Hall, driven by raw |RPE|, mistook the
    Iowa gambling task's rare big losses for change and chased noise.
    adaptive=False keeps the classic fixed rate."""

    def __init__(self, alpha: float | None = None, gamma: float | None = None,
                 adaptive: bool | None = None, adapt_rate: float | None = None):
        alpha = ALPHA if alpha is None else alpha
        gamma = GAMMA if gamma is None else gamma
        self.alpha = alpha              # base learning rate
        self.gamma = gamma              # future discount
        self.adaptive = ADAPTIVE if adaptive is None else bool(adaptive)
        self.adapt_rate = ADAPT_RATE if adapt_rate is None else adapt_rate
        self.Q: dict[tuple[str, str], float] = {}
        self._actions_by_state: dict[str, set[str]] = {}
        self._risk: dict[tuple[str, str], float] = {}     # usual |RPE| per action
        self._volatility: dict[str, float] = {}           # recent unexpected surprise per state

    def rate(self, state: str) -> float:
        """The learning rate this state learns at right now (never below base)."""
        if not self.adaptive:
            return self.alpha
        lo, hi = ALPHA_BOUNDS
        boosted = self.alpha * (1.0 + VOLATILITY_GAIN * self._volatility.get(state, 0.0))
        return max(lo, min(hi, max(self.alpha, boosted)))

    def _track(self, state: str, action: str, rpe: float) -> None:
        err, key = abs(rpe), (state, action)
        risk = self._risk.get(key)
        excess = 0.0 if risk is None else max(0.0, err - SURPRISE_MARGIN * risk)
        self._risk[key] = err if risk is None else risk + RISK_RATE * (err - risk)
        vol = self._volatility.get(state, 0.0)
        self._volatility[state] = vol + self.adapt_rate * (min(excess, 2.0) - vol)

    def q(self, state: str, action: str) -> float:
        return self.Q.get((state, action), 0.0)

    def v(self, state: str) -> float:
        """State value = value of its best known action."""
        acts = self._actions_by_state.get(state)
        if not acts:
            return 0.0
        return max(self.q(state, a) for a in acts)

    def update(self, state: str, action: str, reward: float, next_state: str) -> float:
        """One TD update. Returns the reward prediction error (the dopamine signal)."""
        self._actions_by_state.setdefault(state, set()).add(action)
        rpe = reward + self.gamma * self.v(next_state) - self.q(state, action)
        self.Q[(state, action)] = self.q(state, action) + self.rate(state) * rpe
        if self.adaptive:
            self._track(state, action, rpe)
        return rpe

    def best_action(self, state: str, actions: list[str]) -> tuple[str | None, float]:
        if not actions:
            return None, 0.0
        scored = [(a, self.q(state, a)) for a in actions]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[0]

    def choose(self, state: str, actions: list[str], temperature: float, rng, bonus=None):
        """Softmax choice over learned value (+ an optional per-action bonus, e.g.
        habit strength): the exploration best_action lacks. temperature <= 0 is
        greedy, ties broken by rng."""
        if not actions:
            return None
        bonus = bonus or {}
        scores = [self.q(state, a) + bonus.get(a, 0.0) for a in actions]
        if temperature <= 0:
            top = max(scores)
            return rng.choice([a for a, s in zip(actions, scores) if s == top])
        m = max(scores)
        weights = [math.exp((s - m) / temperature) for s in scores]
        return rng.choices(actions, weights=weights, k=1)[0]
