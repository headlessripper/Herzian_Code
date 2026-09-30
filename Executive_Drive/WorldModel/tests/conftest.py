"""Shared fixtures for Phase 3 tests. Fast hashing embedder; a tiny deterministic
transition world used across planner/value/loop tests.

The world (the classic delayed-gratification setup):
    start --grab--> treat   (small immediate reward +1)
    treat --grab--> dead    (dead end, -1)
    treat --walk--> dead
    start --walk--> p1
    p1    --walk--> p2
    p2    --walk--> goal     (big reward +10)
An impulsive agent grabs the treat; a planning agent walks to the goal.
"""

import pytest

from Executive_Drive.CognitiveLoop.action import Effector
from Executive_Drive.CognitiveLoop.types import ActionResult, Observation
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Executive_Drive.WorldModel.goals import GoalNode, GoalTree

TRANSITIONS = {
    ("start", "grab"): "treat",
    ("treat", "grab"): "dead",
    ("treat", "walk"): "dead",
    ("start", "walk"): "p1",
    ("p1", "walk"): "p2",
    ("p2", "walk"): "goal",
}
ACTIONS = ["grab", "walk"]
REWARDS = {"treat": 1.0, "dead": -1.0}  # 'goal' reward comes from the goal tree


@pytest.fixture
def memory(tmp_path):
    m = GraphMemory(str(tmp_path / "pfc.sqlite"), embedder=HashingEmbedder(dim=512))
    yield m
    m.close()


@pytest.fixture
def seeded_memory(memory):
    """Memory pre-loaded with the world's transitions (as if already explored)."""
    for (state, action), nxt in TRANSITIONS.items():
        memory.relate(state, action, nxt, weight_delta=1.0)
    return memory


@pytest.fixture
def goal_tree():
    root = GoalNode("reach the real goal", level="abstract", priority=1.0)
    root.add(GoalNode("get to the goal state", level="action",
                      priority=10.0, target_state="goal"))
    return GoalTree(root)


@pytest.fixture
def effector():
    eff = Effector()
    for a in ACTIONS:
        eff.register(
            a,
            lambda obs, a=a: ActionResult(
                outcome=TRANSITIONS.get((obs.situation, a), obs.situation)
            ),
        )
    return eff
