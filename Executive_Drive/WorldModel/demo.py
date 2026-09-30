"""
Live demonstration of the PFC layer. Run from Alpha_Project:

    python -m WorldModel.demo

Part 1 - inhibitory control / delayed gratification:
    A shortsighted agent grabs an immediate treat; a planning agent simulates
    ahead, sees the treat is a dead end, and walks to the far bigger goal.

Part 2 - dopamine value learning:
    Running the loop episode after episode, the reward-prediction error shrinks
    and the value of the good path climbs as the goal reward propagates back.
"""

from __future__ import annotations

import os
import tempfile

from Executive_Drive.CognitiveLoop.perception import Perceptor
from Executive_Drive.CognitiveLoop.types import ActionResult, Observation
from Executive_Drive.CognitiveLoop.action import Effector
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder

from .goals import GoalNode, GoalTree
from .integration import build_pfc_loop, make_reward_fn
from .planner import Planner
from .value import ValueSystem
from .world_model import WorldModel

TRANSITIONS = {
    ("start", "grab"): "treat",
    ("treat", "grab"): "dead_end",
    ("treat", "walk"): "dead_end",
    ("start", "walk"): "path_1",
    ("path_1", "walk"): "path_2",
    ("path_2", "walk"): "GOAL",
}
ACTIONS = ["grab", "walk"]
REWARDS = {"treat": 1.0, "dead_end": -1.0}  # 'GOAL' reward comes from the goal tree


def build_world(memory):
    for (s, a), nxt in TRANSITIONS.items():
        memory.relate(s, a, nxt, weight_delta=1.0)


def make_goal_tree():
    root = GoalNode("become capable", level="abstract", priority=1.0)
    mid = root.add(GoalNode("reach the objective", level="subgoal", priority=1.0))
    mid.add(GoalNode("stand on the GOAL", level="action", priority=10.0,
                     target_state="GOAL"))
    return GoalTree(root)


def make_effector():
    eff = Effector()
    for a in ACTIONS:
        eff.register(
            a,
            lambda obs, a=a: ActionResult(
                outcome=TRANSITIONS.get((obs.situation, a), obs.situation)
            ),
        )
    return eff


def main() -> None:
    path = os.path.join(tempfile.gettempdir(), "worldmodel_demo.sqlite")
    if os.path.exists(path):
        os.remove(path)
    memory = GraphMemory(path, embedder=HashingEmbedder(dim=512))
    build_world(memory)
    goal_tree = make_goal_tree()

    print("=" * 72)
    print("Alpha PFC layer - world model + goals + value")
    print("=" * 72)
    print("\nGoal hierarchy (CEO -> Manager -> Worker):")
    print(goal_tree.describe())

    # ---- Part 1: inhibitory control -------------------------------------
    print("\n" + "-" * 72)
    print("Part 1 - impulse vs. planning (same world, different foresight)")
    print("-" * 72)
    reward_fn = make_reward_fn(goal_tree, REWARDS, step_cost=-0.05)
    wm = WorldModel(memory)
    percept = Perceptor(memory).perceive(Observation(situation="start"))

    for horizon in (1, 4):
        planner = Planner(wm, ValueSystem(), goal_tree, reward_fn,
                          actions=ACTIONS, horizon=horizon)
        d = planner.decide(percept, None, ACTIONS)
        rollout = [p.next_state for p in wm.simulate("start", [d.action] * 4)]
        steps = [s for s in rollout if s is not None]
        path = " -> ".join(["start", *steps])
        if any(s is None for s in rollout):
            path += " -> (dead end)"
        label = "impulsive" if horizon == 1 else "planning "
        print(f"  {label} (horizon={horizon}): chooses '{d.action}'  "
              f"-> imagined path: {path}")

    print("\n  The planning agent inhibits the quick treat and walks to the GOAL.")

    # ---- Part 2: dopamine value learning --------------------------------
    print("\n" + "-" * 72)
    print("Part 2 - value learning by reward-prediction error (dopamine)")
    print("-" * 72)

    eff = make_effector()
    goal_tree2 = make_goal_tree()
    loop, planner, value, world_model, rfn = build_pfc_loop(
        memory, eff, ACTIONS, goal_tree2, rewards=REWARDS, horizon=4
    )
    reflector = loop.reflector

    def run_episode():
        state = "start"
        for _ in range(10):
            cycle = loop.tick(Observation(situation=state))
            state = cycle.result.outcome
            if state in ("GOAL", "dead_end"):
                break
        for g in goal_tree2.leaves():
            g.achieved = False
        return state

    print(f"  {'episode':<8}{'reached':<10}{'|RPE|':<10}"
          f"{'Q(start,walk)':<16}{'Q(start,grab)':<16}")
    for ep in range(1, 9):
        reached = run_episode()
        print(f"  {ep:<8}{reached:<10}{abs(reflector.last_rpe):<10.3f}"
              f"{value.q('start','walk'):<16.3f}{value.q('start','grab'):<16.3f}")

    print("\n  Q(start,walk) climbs as the GOAL reward propagates back step by step;")
    print("  the reward-prediction error shrinks as Alpha's value estimates settle.")
    memory.close()


if __name__ == "__main__":
    main()
