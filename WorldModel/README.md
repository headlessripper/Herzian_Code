# WorldModel — Phase 3 of Alpha

The prefrontal-cortex layer: a **world model**, a **hierarchical goal tree**, and
a **dopamine value system**, tied together by a **planner** that chooses actions
with foresight. Standalone and tested; builds on GraphMemory (Phase 1) and
CognitiveLoop (Phase 2).

## The idea: value is just prediction error again

Phase 2 learned *what will happen* from prediction error. Phase 3 learns *how
good it is* from the same kind of error — now **reward prediction error**, which
is what dopamine actually encodes:

```
RPE = reward + γ·V(next_state) − Q(state, action)
Q(state, action) += α·RPE
```

One error signal, two uses: outcome learning (Phase 2) and value learning
(Phase 3). That is the through-line of the whole build.

## Stage → brain → code

| Piece | Brain | Code |
|---|---|---|
| **World model** | internal simulation; active inference; mental time travel | `world_model.py` — `predict`, `simulate` over the learned graph |
| **Goals** | PFC hierarchy: CEO → Manager → Worker | `goals.py` — `GoalTree` of abstract → subgoal → concrete `target_state` |
| **Value** | dopamine reward-prediction error | `value.py` — `ValueSystem`, TD learning of Q/V |
| **Planning** | simulate options, weigh against goal | `planner.py` — bounded-horizon rollout scored by reward + learned value |
| **Inhibitory control** | suppress impulse for delayed reward | falls out of planning with horizon > 1 |
| **Wiring** | — | `integration.py` — `ValuedReflector`, `build_pfc_loop` |

The world model is **not** a new store — it *is* the situation→action→outcome
graph that Phase 2's reflection already writes into GraphMemory. Phase 2 builds
it; Phase 3 exploits it for planning.

## Try it

```bash
# from the Alpha_Project folder
python -m WorldModel.demo
python -m pytest WorldModel/tests -q
```

The demo shows two things:
1. **Inhibitory control** — a horizon-1 agent grabs an immediate treat into a
   dead end; a horizon-4 agent simulates ahead and walks to the far larger goal.
2. **Value learning** — over episodes, `Q(start, walk)` climbs from 0 → ~3.5 as
   the goal reward propagates back, while the reward-prediction error shrinks
   from 10 → ~0.8.

## Use it — the planner is a drop-in Reasoner

```python
from WorldModel import build_pfc_loop, GoalNode, GoalTree

root = GoalNode("reach the objective")
root.add(GoalNode("stand on GOAL", level="action", priority=10.0, target_state="GOAL"))
goals = GoalTree(root)

loop, planner, value, world_model, reward_fn = build_pfc_loop(
    memory, effector, actions=["grab", "walk"], goal_tree=goals,
    rewards={"treat": 1.0, "dead_end": -1.0}, horizon=4,
)
loop.tick(Observation(situation="start"))   # plans, acts, and learns value
```

`build_pfc_loop` returns a Phase 2 `CognitiveLoop` whose reasoner is the Planner
and whose reflector also does dopamine value learning. Everything below it is
unchanged.

## The seams to Alpha (final hook-up phase)

- **Reasoner**: today the Planner selects from a fixed action list by simulation.
  Alpha's **LLM** can propose candidate actions and subgoals in language, which
  the Planner then evaluates against the world model and value — LLM for
  imagination, this layer for grounded scoring.
- **Goals**: `GoalTree` is populated by hand here; Alpha's LLM will decompose a
  high-level user goal into the subgoal/action hierarchy.
- **Reward**: `make_reward_fn` centralizes what Alpha "wants". Real deployment
  wires this to goal satisfaction and any explicit feedback.

## What all three phases now give Alpha

1. **Memory** (Phase 1): an associative, self-strengthening knowledge graph.
2. **A mind loop** (Phase 2): perceive → reason → act → reflect, learning from
   prediction error.
3. **Foresight and drive** (Phase 3): a world model to imagine with, goals to aim
   at, and a value system to tell good from bad.

Next: the **hook-up phase** — replace the heuristic/hand-built seams with Alpha's
LLM and real tools, and connect all three into Alpha's `Brain`.
```
