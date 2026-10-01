# Phase 9b-C: a learned forward model on the cognitive map (design)

**Date:** 2026-10-01
**Status:** approved design, ready for an implementation plan.
**Branch:** `phase9b-predictive`
**Builds on:** 9b (cognitive map, `MapOrganContestant`, `grid` tier), the predictive-coding organ (`Memory_Drive/Plasticity/predictive_coding.py`).

## 1. Why

In 9b the map organs (approach A) solve every MiniGrid episode, but their physics are innate: a hand-written rule says what blocks you (`passable`) and a table says how to use things (key → pickup, door → toggle). A brain is not born knowing doors. It learns what its actions do with a forward model (cerebellum, predictive coding) and uses it to simulate before acting (hippocampal preplay). 9b-C keeps A's map and subgoal values and deletes both innate rules: Alpha's predictive-coding network learns the physics from its own experience, driven by curiosity, and the planner simulates routes with what it learned. A is the baseline to match.

## 2. Decisions (settled in brainstorming)

1. **Scope:** learned physics on the map (not pure egocentric imagination). Same memory as A; A's physics are innate, C's are learned.
2. **Learning:** inside the scored episodes, no free practice. While its predictions are poor C acts to find out (curiosity, like an infant's motor babbling); as they become reliable it plans with them. The scorecard shows the learning curve.
3. **Approach 1:** a local forward model (the cell in front, what is carried, the action → the outcome) on the existing `PredictiveCodingMemory`, not a whole-view model and not a lookup table.

## 3. Findings that shaped the design (prototyped 2026-10-01)

- **Self-motion from optic flow.** A tracks position with its innate rule ("forward moves only into an open cell"); C cannot, since that is a rule it has to learn. After a `forward`, C compares the new view with the old one shifted one row closer. Over 827 random forward steps in all three worlds it was right 726 times, wrong 0, and tied 101 times; every tie was facing an adjacent wall (nothing visible beyond it) and not moving. A tie is settled by the forward model's predicted move probability (no move before it has learned).
- **World-anchored targets.** The model predicts the state of the *same world cell* that was in front, after the action (after a left turn it is at view (4, 6), after a right turn at (2, 6); after a move it is the cell now stood on, unchanged). Predicting "whatever is in front afterwards" made turns unpredictable and capped accuracy near 70%.
- **One network per action (MOSAIC).** A single network over every action settled on "nothing ever changes" (it predicted a 0.33 chance of moving into empty floor): the interactions are conjunctions (forward AND floor) that a nearly linear net cannot hold. One small network per motor command, as in the cerebellum's paired forward models (Wolpert & Kawato, 1998), got 59 of 60 situations right after 1,500 steps; the miss (picking up a key while holding one) cannot happen in these worlds. Each takes the cell and carried one-hot plus a constant input (17 in, 17 out).
- **The network learns it.** `PredictiveCodingMemory(sizes=[21, 32, 17], eta=0.2, delta=False, center=False)` on random play reached 90-98% next-outcome accuracy after about 4 episodes; `eta=0.5` diverged.

## 4. Units

### 4.1 Map changes (`Executive_Drive/WorldModel/cognitive_map.py`)
- `CognitiveMap(physics=None)`: `physics` answers `can_enter(cell, carrying) -> bool`. The default, `InnatePhysics`, is today's `passable` rule, so A is unchanged.
- `observe(view, moved=None)`: if `moved` is given it decides whether the last `forward` moved the agent; otherwise the innate rule decides (today's behaviour).
- `route()` uses `physics.can_enter` for every forward step it plans.
- A's tests stay as they are and must pass unchanged.

### 4.2 Forward model (`Executive_Drive/WorldModel/forward_model.py`, `ForwardModel`)
- **Encoding:** input = one-hot cell category (12: unseen, empty, wall, floor, goal, key, ball, box, lava, open door, closed door, locked door) + one-hot carried kind (4: nothing, key, ball, box) + one-hot action (5) = 21. Output = moved (1) + next cell category (12) + next carried (4) = 17. Colours are left out: in these worlds a key opens the door of its colour and there is one of each.
- **Nets:** one `PredictiveCodingMemory(sizes=[17, ALPHA_FWD_HIDDEN, 17], eta=ALPHA_FWD_ETA, delta=False, center=False, heldout_frac=ALPHA_FWD_HELDOUT, device="cpu")` per action (input: cell + carried + a constant), path None (lives for one run).
- `learn(cell, carrying, action, moved, cell_after, carrying_after) -> bool`: predict first (was it right?), then one local learning step. Records the prediction error per situation key `(cell category, carried, action)` as a running average (`ALPHA_FWD_ERROR_RATE`), unknown = 1.0.
- `predict(cell, carrying, action) -> Prediction(move: float, cell: str, carrying: str)`.
- `can_enter(cell, carrying) -> bool`: confident (uncertainty ≤ `ALPHA_FWD_CURIOSITY`) and predicted move probability for `forward` ≥ 0.5, so an untried kind of cell is never planned through. This is the `physics` the map uses.
- `uncertainty(cell, carrying, action) -> float`: the running error for that situation.
- `use_action(cell, carrying) -> str | None`: the action predicted to change that cell or what is carried (e.g. `toggle` on a locked door while carrying a key), if any is predicted to with confidence; None otherwise. Replaces A's innate key→pickup, door→toggle table.
- `sleep()`: between episodes, `replay()` of the network's own buffer, with its held-out guard (rolled back if it hurts).
- `accuracy()`: share of correct predictions in the last episode.

### 4.3 Predictive organ contestant (`ProvingGround/embodied/contestants.py`, `PredictiveOrganContestant`, config `predictive_organs`)
A subclass of `MapOrganContestant` that differs in three places:
- **Map:** `CognitiveMap(physics=self.model)`; after every step it computes `moved` by optic flow (`grid.optic_flow(before, after)` -> True / False / None for a tie; None is settled by `model.predict(...).move`) and passes it to `observe`.
- **Using things:** an option on an object ends in `model.use_action(cell, carrying)` instead of the innate table; if the model has no confident answer, the option ends (the object is not usable as far as C knows).
- **Curiosity:** before following any option, if some action's `uncertainty` in the current situation (cell in front, carried) is above `ALPHA_FWD_CURIOSITY`, C takes the most uncertain one (babbling). Uncertainty falls as predictions improve, so curiosity fades by itself.
- **Novelty as a subgoal:** curiosity at the cell in front is not enough. In testing C saw the goal, could not predict whether it could step onto one (never tried), so the planner would not route there and it turned in place for the rest of every episode. So C also has a `novelty` option: go and face the nearest seen thing whose outcomes it cannot predict yet (information as a goal: the epistemic drive of active inference), where babbling takes over. It is resolved once that thing is predictable, and its value is learned like any other option.
- **Learning:** every step `model.learn(...)` with the world-anchored target (read from the map after `observe`); `end_episode` calls `model.sleep()`. Subgoal values learn as in A.

### 4.4 Tier
- `predictive_organs` joins `GRID_CONFIGS` (after `map_organs`), `ALPHA_GRID_EPISODES` episodes, no cortex needed.
- Its detail adds `accuracy` per episode and `matched_a_at`: the first episode from which its rolling 3-episode mean reward is within `ALPHA_GRID_MATCH_MARGIN` of map_organs' mean on the same layouts (None if never; only when map_organs runs earlier in the same run, which the default config order guarantees).
- Checks unchanged: `beats_random`, `improves`. Here `improves` is the real test, since C starts without physics.

## 5. Settings

`ALPHA_FWD_HIDDEN` (32), `ALPHA_FWD_ETA` (0.2), `ALPHA_FWD_HELDOUT` (0.1), `ALPHA_FWD_ERROR_RATE` (0.5: a situation is known after about three right predictions), `ALPHA_FWD_CURIOSITY` (0.25), `ALPHA_FWD_SLEEP_S` (1.0, replay budget per sleep), `ALPHA_GRID_MATCH_MARGIN` (0.05).

## 6. Testing

Model-free (MiniGrid installed):
- Map: with `InnatePhysics` everything in `tests/test_cognitive_map.py` passes unchanged; with a physics that forbids everything, routes are None; `observe(view, moved=...)` overrides the rule.
- Optic flow: over random play in the three worlds it is never wrong, and every tie is a non-move.
- Forward model: on random play it reaches ≥ 0.9 accuracy within 8 episodes; `can_enter` is True for empty and goal and False for walls and locked doors; `use_action` answers `toggle` for a closed door and `pickup` for a key once seen; `sleep` never lowers held-out accuracy (rollback).
- Contestant: on Empty-6x6 it solves ≥ 0.9 of episodes 6-20 and its last-5 reward beats its first-5; on DoorKey it solves ≥ 0.8 of episodes 11-20; its map stays true (position matches MiniGrid's) while it learns.
- Tier: `predictive_organs` results land in the store with `accuracy` and `matched_a_at` in the detail.

## 7. Out of scope

A whole-view forward model and pure imagination without a map (approach 2 / the "pure egocentric" option), a lookup-table check, carrying learned physics across worlds (each world starts fresh, like the other contestants), colour-specific keys, wiring into live Alpha.
