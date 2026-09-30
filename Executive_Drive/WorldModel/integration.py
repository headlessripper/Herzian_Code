"""
Integration: wire the PFC layer (world model + goals + value) into the Phase 2
CognitiveLoop.

Two pieces:
  * ValuedReflector extends the Phase 2 Reflector. It keeps all of Phase 2's
    outcome-prediction learning (the world model), and additionally computes the
    reward prediction error and updates the value system (dopamine) and goal
    progress. One reflect() call now trains *both* what-will-happen and how-good.
  * build_pfc_loop assembles a ready-to-run loop: Planner as the reasoner,
    ValuedReflector as reflection, sharing one reward function.
"""

from __future__ import annotations

from typing import Callable

from Executive_Drive.CognitiveLoop.loop import CognitiveLoop
from Executive_Drive.CognitiveLoop.reflection import Reflector

from Core.config import setting

from .planner import GAMMA as _PLAN_GAMMA
from .planner import HORIZON as _PLAN_HORIZON
from .planner import Planner
from .value import ALPHA as _VALUE_ALPHA
from Executive_Drive.CognitiveLoop.reflection import LEARNING_RATE as _REFLECT_RATE

STEP_COST = setting("ALPHA_PLANNER_STEP_COST", -0.05, "Reward per step, discouraging dawdling plans.")
from .value import ValueSystem
from .world_model import WorldModel


def make_reward_fn(
    goal_tree, rewards: dict[str, float] | None = None, step_cost: float = STEP_COST
) -> Callable[[str], float]:
    """Single source of truth for reward, shared by planner and value learning.

    Precedence: explicit `rewards` map (e.g. distractors) > goal target rewards >
    a small per-step cost that discourages dawdling."""
    rewards = rewards or {}

    def reward_fn(state: str) -> float:
        if state in rewards:
            return rewards[state]
        gm = goal_tree.reward_map()
        if state in gm:
            return gm[state]
        return step_cost

    return reward_fn


class ValuedReflector(Reflector):
    def __init__(
        self,
        memory,
        value_system: ValueSystem,
        goal_tree,
        reward_fn: Callable[[str], float],
        learning_rate: float = _REFLECT_RATE,
    ):
        super().__init__(memory, learning_rate=learning_rate)
        self.value = value_system
        self.goal_tree = goal_tree
        self.reward_fn = reward_fn
        self.last_rpe = 0.0

    def reflect(self, percept, decision, result):
        # Phase 2 learning: update the world model (situation->action->outcome).
        error = super().reflect(percept, decision, result)

        # Phase 3 learning: dopamine reward-prediction error updates value.
        state = percept.situation
        action = decision.action
        next_state = result.outcome
        reward = self.reward_fn(next_state)
        self.last_rpe = self.value.update(state, action, reward, next_state)

        # Track goal achievement.
        self.goal_tree.mark_progress(next_state)
        return error


def build_pfc_loop(
    memory,
    effector,
    actions: list[str],
    goal_tree,
    rewards: dict[str, float] | None = None,
    horizon: int = _PLAN_HORIZON,
    gamma: float = _PLAN_GAMMA,
    alpha: float = _VALUE_ALPHA,
    step_cost: float = STEP_COST,
):
    """Assemble a CognitiveLoop driven by the PFC layer.

    Returns (loop, planner, value_system, world_model, reward_fn)."""
    world_model = WorldModel(memory)
    value_system = ValueSystem(alpha=alpha, gamma=gamma)
    reward_fn = make_reward_fn(goal_tree, rewards, step_cost)

    planner = Planner(
        world_model, value_system, goal_tree, reward_fn,
        actions=actions, horizon=horizon, gamma=gamma,
    )
    reflector = ValuedReflector(memory, value_system, goal_tree, reward_fn)

    loop = CognitiveLoop(
        memory,
        effector=effector,
        reasoner=planner,
        reflector=reflector,
        actions=actions,
    )
    return loop, planner, value_system, world_model, reward_fn
