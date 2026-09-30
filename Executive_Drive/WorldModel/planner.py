"""
Planner action selection with foresight and inhibitory control.

Brain analogy: the PFC simulates the future using the world model, weighs choices
against the active goal, and critically inhibits impulsive grabs at immediate
reward when a larger delayed reward can be reached. That inhibition falls straight
out of planning with a horizon > 1: a shortsighted agent takes the treat now; a
planning agent sees the treat leads nowhere and walks to the real goal.

The Planner is a Reasoner, so it drops directly into the Phase 2 CognitiveLoop in
place of the HeuristicReasoner.
"""

from __future__ import annotations

from typing import Callable

from Executive_Drive.CognitiveLoop.types import Decision, Percept
from Executive_Drive.CognitiveLoop.working_memory import WorkingMemory

from Core.config import setting

from .value import ValueSystem

HORIZON = setting("ALPHA_PLANNER_HORIZON", 3, "Steps the planner looks ahead.")
GAMMA = setting("ALPHA_PLANNER_DISCOUNT", 0.9, "Discount on rewards further ahead in a plan.")
from .world_model import WorldModel


class Planner:
    def __init__(
        self,
        world_model: WorldModel,
        value_system: ValueSystem,
        goal_tree,
        reward_fn: Callable[[str], float],
        actions: list[str] | None = None,
        horizon: int = HORIZON,
        gamma: float = GAMMA,
    ):
        self.world_model = world_model
        self.value = value_system
        self.goal_tree = goal_tree
        self.reward_fn = reward_fn
        self.actions = actions
        self.horizon = horizon
        self.gamma = gamma

    # ---- Reasoner interface ----------------------------------------------
    def decide(
        self, percept: Percept, working_memory: WorkingMemory, actions: list[str]
    ) -> Decision:
        state = percept.situation
        acts = self.actions or actions
        if not acts:
            return Decision(action="no_op", predicted_outcome=None, confidence=0.0)

        best_action, best_score, best_next = None, float("-inf"), None
        for a in acts:
            score, next_state = self._plan_value(state, a, self.horizon, frozenset())
            if score > best_score:
                best_action, best_score, best_next = a, score, next_state

        goal = self.goal_tree.active_goal()
        goal_desc = goal.description if goal else "no active goal"
        confidence = self.world_model.predict(state, best_action).confidence
        return Decision(
            action=best_action or "no_op",
            predicted_outcome=best_next,
            confidence=confidence,
            rationale=f"planned value {best_score:.2f} toward '{goal_desc}'",
        )

    # ---- simulation -------------------------------------------------------
    def _plan_value(
        self, state: str, action: str, depth: int, visited: frozenset
    ) -> tuple[float, str | None]:
        """Expected value of taking `action` in `state`, simulated to `depth`.

        Blends the model-based rollout with the learned dopamine value Q, weighted
        by how confident the model is in its prediction."""
        pred = self.world_model.predict(state, action)
        q = self.value.q(state, action)

        if pred.next_state is None:
            # Model has never seen this: fall back entirely to learned value.
            return q, None

        next_state = pred.next_state
        immediate = self.reward_fn(next_state)

        future = 0.0
        if depth > 1 and next_state not in visited:
            acts = self.actions or self.world_model.known_actions(next_state)
            branch = [
                self._plan_value(next_state, a2, depth - 1, visited | {state})[0]
                for a2 in acts
            ]
            future = max(branch) if branch else 0.0

        simulated = immediate + self.gamma * future
        # Trust the simulation in proportion to model confidence; otherwise the
        # learned value is the anchor.
        blended = pred.confidence * simulated + (1.0 - pred.confidence) * q
        return blended, next_state
