"""WorldModel — Phase 3 of Alpha: world model + hierarchical goals + value (PFC).

Builds on GraphMemory (Phase 1) and CognitiveLoop (Phase 2). The Planner is a
Reasoner and plugs straight into the loop; value learning reuses the same
prediction-error signal, now as dopamine reward-prediction error.
"""

from .goals import GoalNode, GoalTree
from .integration import ValuedReflector, build_pfc_loop, make_reward_fn
from .planner import Planner
from .value import ValueSystem
from .world_model import Prediction, WorldModel

__all__ = [
    "WorldModel",
    "Prediction",
    "GoalNode",
    "GoalTree",
    "ValueSystem",
    "Planner",
    "ValuedReflector",
    "build_pfc_loop",
    "make_reward_fn",
]
