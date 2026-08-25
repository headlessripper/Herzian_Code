"""CognitiveLoop — perception→reasoning→action→reflection for Alpha (Phase 2).

A predictive loop that learns from a single signal: prediction error. Built
standalone on top of GraphMemory; hooked into Alpha in a later phase.
"""

from .action import Effector, Tool
from .loop import CognitiveLoop, Environment
from .perception import Perceptor
from .reasoning import HeuristicReasoner, Reasoner
from .reflection import Reflector
from .types import (
    ActionResult,
    Cycle,
    Decision,
    Goal,
    Observation,
    Percept,
    PredictionError,
)
from .working_memory import WorkingMemory

__all__ = [
    "CognitiveLoop",
    "Environment",
    "Perceptor",
    "Reasoner",
    "HeuristicReasoner",
    "Reflector",
    "Effector",
    "Tool",
    "WorkingMemory",
    "Observation",
    "Percept",
    "Decision",
    "ActionResult",
    "PredictionError",
    "Goal",
    "Cycle",
]
