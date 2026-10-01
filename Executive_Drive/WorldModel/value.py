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
                   "Let the learning rate rise with surprise and fall when the world is predictable.")
ADAPT_RATE = setting("ALPHA_VALUE_ADAPT_RATE", 0.3, "How fast the learning rate tracks recent surprise.")
ALPHA_BOUNDS = setting("ALPHA_VALUE_ALPHA_BOUNDS", [0.05, 0.9], "Lowest and highest adaptive learning rate.")
_ASSOC_START = 0.5          # associability that maps to the base rate
_ASSOC_CAP = 2.0            # one shocking outcome can't saturate it alone


class ValueSystem:
    """TD values with a surprise-adaptive learning rate (Pearce-Hall associability,
    as in Behrens et al. 2007): each state's associability tracks recent |RPE|, so a
    reversal's burst of prediction error speeds learning and a predictable world
    slows it. The base rate (temperament) sets where it sits; adaptive=False keeps
    the classic fixed rate."""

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
        self._assoc: dict[str, float] = {}

    def rate(self, state: str) -> float:
        """The learning rate this state learns at right now."""
        if not self.adaptive:
            return self.alpha
        lo, hi = ALPHA_BOUNDS
        return max(lo, min(hi, self.alpha * self._assoc.get(state, _ASSOC_START) / _ASSOC_START))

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
            a = self._assoc.get(state, _ASSOC_START)
            self._assoc[state] = self.adapt_rate * min(abs(rpe), _ASSOC_CAP) + (1 - self.adapt_rate) * a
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
