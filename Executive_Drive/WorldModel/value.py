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

from Core.config import setting

ALPHA = setting("ALPHA_VALUE_LEARNING_RATE", 0.3, "Temporal-difference learning rate of action values.")
GAMMA = setting("ALPHA_VALUE_DISCOUNT", 0.9, "Discount on future reward in value learning.")


class ValueSystem:
    def __init__(self, alpha: float | None = None, gamma: float | None = None):
        alpha = ALPHA if alpha is None else alpha
        gamma = GAMMA if gamma is None else gamma
        self.alpha = alpha              # learning rate
        self.gamma = gamma              # future discount
        self.Q: dict[tuple[str, str], float] = {}
        self._actions_by_state: dict[str, set[str]] = {}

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
        self.Q[(state, action)] = self.q(state, action) + self.alpha * rpe
        return rpe

    def best_action(self, state: str, actions: list[str]) -> tuple[str | None, float]:
        if not actions:
            return None, 0.0
        scored = [(a, self.q(state, a)) for a in actions]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[0]
