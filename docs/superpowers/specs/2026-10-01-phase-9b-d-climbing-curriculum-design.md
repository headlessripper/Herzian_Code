# Phase 9b-D: the climbing curriculum, mazes and random physics (design)

**Date:** 2026-10-01
**Status:** approved design, ready for an implementation plan.
**Branch:** `phase9b-climb`
**Builds on:** 9b (grid tier, cognitive map, map organs = A), 9b-C (forward model, predictive organs = C).

## 1. Why

Both organs now solve the three 9b worlds, so those worlds stopped measuring anything. A curriculum that gets harder as the organ improves keeps it at the edge of what it can do (the zone of proximal development), and carrying learning from rung to rung measures transfer. Each rung also gets its own randomly drawn physics: innate rules (A) break there and only a learner (C) can cope, which tests the limits of Alpha's predictive-coding forward model: noticing that the world changed (surprise), re-exploring, unlearning and relearning, like prism adaptation.

## 2. Decisions (settled in brainstorming)

1. **Ladder:** "reach the goal square" worlds only: harder versions of the 9b skills, lava, and procedurally generated mazes. Worlds that need a drop action or a mission to read (key corridors, obstructed mazes) are later.
2. **Climbers:** A (`map_organs`) and C (`predictive_organs`). The full mind is a later option.
3. **Physics:** a new random rule set per rung (seeded, fixed within the rung); new physics every episode is a later phase. All four rule families vary (chosen by Claude at the user's request): motor remapping, how things are used, what hurts, what blocks.
4. **Every live run uses `--watch`** (the user's standing request).

## 3. Findings that shaped the design (checked 2026-10-01)

- A already solves almost every harder MiniGrid world on its first try (79 of 80 episodes over door-key 6/8/16, wall crossings, lava crossing, 4 and 6 rooms, four rooms); its innate physics plus exact route planning make it close to an oracle. With normal physics the ladder would barely separate A from anything; with random physics it is the control that shows innate rules failing.
- A never steps into lava (its innate rule only enters floor, goal and open doors); C's forward model predicts movement but not harm, so without a harm signal it would walk into lava every time.
- MiniGrid's own `step` is about 40 lines (turn, move if the cell can be overlapped, pick up into empty hands, toggle, goal/lava end the episode, truncate at the step limit, render, observe), so a rule-driven replacement is small.

## 4. Units

### 4.1 Mazes (`ProvingGround/embodied/mazes.py`)
`AlphaMaze(size, keydoor=False)`, a `MiniGridEnv` subclass registered as `AlphaMaze-9-v0`, `AlphaMaze-13-v0`, `AlphaMaze-17-v0`, `AlphaMaze-21-KeyDoor-v0`. A recursive-backtracker maze on the odd cells of a `size x size` grid (seeded by the env's RNG), agent in one corner facing a random way, the goal at the cell farthest from the start (BFS). With `keydoor`, a locked door sits on the solution path halfway to the goal and its key in a dead end reachable before the door. `max_steps = ALPHA_MAZE_STEPS_FACTOR * size * size`. Walls block sight. Mission: "get to the green goal square".

### 4.2 Physics (`ProvingGround/embodied/physics.py`)
- `RuleSet` (frozen dataclass):
  - `motor: dict[str, str]` action name → effect (`turn_left`, `turn_right`, `forward`, `pickup`, `use`); normal = identity (`left→turn_left`, `right→turn_right`, `forward→forward`, `pickup→pickup`, `toggle→use`).
  - `door_opens_by`: `use` | `pickup` | `forward` (walking into it); `locked_needs_key`: bool; `key_taken_by`: `pickup` | `use`.
  - `lava_deadly`: bool; `hazards`: bool (red floor tiles that end the episode); `walls_solid`: bool.
  - `RuleSet.normal()`; `RuleSet.draw(rng, p=ALPHA_CLIMB_PHYSICS_P)`: each family (motor, use, hurt, block) changes with probability p; `walls_solid=False` only with probability p/2 (it trivialises mazes); `describe() -> str` for the report.
- `PhysicsEnv(env, rules, hazard_rate=ALPHA_CLIMB_HAZARDS)`: a gymnasium wrapper. `reset` resets the MiniGrid world and, when `rules.hazards`, scatters red `Floor` tiles on a share of empty cells that are not on one BFS shortest path from the agent to the goal (doors counted passable), so the world stays solvable. `step(action)` carries out the action's effect under the rules on the unwrapped world (direction, position, grid, carrying, step count) exactly as MiniGrid's `step` does for normal rules: goal ends with MiniGrid's reward; deadly lava or a deadly hazard ends with 0; truncation at `max_steps`; `render()` in human mode; `gen_obs()`.
- With `RuleSet.normal()`, `PhysicsEnv` must match MiniGrid step for step (observation, reward, terminated, truncated) on random action sequences in every ladder world: this is A's guarantee.

### 4.3 Pain as a sense (`ProvingGround/embodied/grid.py`)
`View` gains `hurt: bool = False`; `GridEnv.step` sets it when the episode ended without reward before the step limit (terminated, reward 0). `GridEnv(env_id, seed, watch, rules=None)` wraps the world in `PhysicsEnv` when rules are given.

### 4.4 Forward model (`Executive_Drive/WorldModel/forward_model.py`)
- Outputs gain **turn** (one-hot left / none / right, learned from the sensed change of direction) and **hurt** (1); output = move 1 + turn 3 + cell 12 + carried 4 + hurt 1 = 21. The input is cell + carried + five constant inputs (21, the network needs input at least as wide as output; the shared predictive-coding organ is left untouched).
- `Prediction` gains `turn: str` and `hurt: float`. `learn(..., turned, hurt)`.
- **Pain memory** (one-trial aversive learning, the amygdala's job; Garcia effect): a set of `(cell, carried, action)` that hurt. Never babbled again, never planned. Like real avoidance, it also prevents extinction: a fear learned on one rung is kept on the next even if that rung's lava is harmless (reported, not "fixed").
- `motor() -> dict | None`: the actions it confidently predicts turn left, turn right, and move forward when facing empty floor; None until all three are known.
- `can_enter(cell, carrying)`: using `motor()["forward"]`; confident, move ≥ 0.5, not in pain memory, predicted hurt < 0.5.
- `use_action(cell, carrying)`: any confident action predicted to change that cell or what is carried (so walking into a door that opens by bumping counts).

### 4.5 Map and organs
- `CognitiveMap.route` plans with `physics.motor()` (a None motor → no routes); `InnatePhysics.motor()` is the identity, so A is unchanged.
- `PredictiveOrganContestant._observe`: optic flow after **every** action (a remapped action may move it), turn from the sensed direction, hurt from `view.hurt`; learns all of it.
- **World-changed reset** (found in testing): after the actions were shuffled, C kept pressing the one button it had re-learned and never re-tested the others, because it was still confident about them (stale rules, so no motor map and no routes). Like the locus coeruleus's noradrenaline network reset on unexpected uncertainty (Yu & Dayan 2005; Bouret & Sara 2005), `ALPHA_FWD_RESET_ERRORS` (2) confident-but-wrong predictions within `ALPHA_FWD_RESET_WINDOW` (20) reset every situation's uncertainty to at least `ALPHA_FWD_RESET_LEVEL` (0.5), so curiosity re-tests everything; and when no motor map is known C tries a random safe action instead of a fixed name. With it C solved 20 of 20 episodes after the shuffle and recovered the true motor map.
- Relearning then needs nothing new: on a new rung, prediction errors rise, uncertainty rises, curiosity and the novelty subgoal switch back on by themselves.

### 4.6 The ladder and the `climb` tier (`ProvingGround/embodied/climb.py`)
Ladder (17 rungs): 1 empty-6x6, 2 door-key 5x5, 3 two rooms (N2-S4), 4 door-key 6x6, 5 wall crossing S9N1, 6 wall crossing S9N3, 7 door-key 8x8, 8 lava crossing S9N1, 9 four-room chain (N4-S5-v1; MiniGrid's v0 actually builds 6 rooms), 10 four rooms, 11 maze 9, 12 maze 13, 13 wall crossing S11N5, 14 maze 17, 15 maze 21 with key and door, 16 door-key 16x16, 17 six-room chain (N6).
- Rung 1 has normal physics; rung r ≥ 2 draws `RuleSet.draw(Random(seed * 100 + r))`.
- `climb(contestant, seed, watch, progress) -> list[dict]`: one contestant climbs the whole ladder (values, habits and C's forward model carry over; the map is cleared per episode). On rung r, episode k uses layout seed `(seed * 100 + r) * 1000 + k`. **Promotion:** after at least `ALPHA_CLIMB_MIN_EPISODES` episodes, when `ALPHA_CLIMB_PASS` of the last `ALPHA_CLIMB_WINDOW` are solved. **Plateau:** `ALPHA_CLIMB_MAX_EPISODES` on one rung without promotion ends the climb. Per rung: name, rules (described), episodes, solved, rewards, steps, C's accuracy, promoted.
- `run_climb_tier(store, *, configs=("map_organs", "predictive_organs"), seed=0, progress=None, notes="", contestant_factory=None, watch=False) -> run_id`: one row per contestant per rung (scenario = `r07-doorkey8` etc., check `promoted`, value = episodes used) plus a summary row per contestant (scenario `climb`, check `reaches the top`, value = highest rung passed, detail = the whole climb). Errors record `error` and move on.
- CLI: `python -m ProvingGround run --tier climb [--configs ...] [--watch]`; console: `climb` joins the tier list (launch without watch).

## 5. Settings

`ALPHA_CLIMB_MIN_EPISODES` (5), `ALPHA_CLIMB_WINDOW` (5), `ALPHA_CLIMB_PASS` (4), `ALPHA_CLIMB_MAX_EPISODES` (30), `ALPHA_CLIMB_PHYSICS_P` (0.5), `ALPHA_CLIMB_HAZARDS` (0.05), `ALPHA_MAZE_STEPS_FACTOR` (4).

## 6. Testing

Model-free (MiniGrid installed):
- Mazes: same seed same maze; every open cell reachable; goal farthest; the key-door maze has the door on the only path and its key before it; A solves each maze size.
- Physics: with normal rules `PhysicsEnv` equals MiniGrid step for step in every ladder world; each family's rules do what they say (a remapped action turns, a bump opens a door, harmless lava, deadly hazards, walkable walls); every drawn rule set on every rung leaves it solvable (A given the true rules as its physics solves a seeded episode).
- Forward model: learns turn and hurt; `motor()` finds remapped actions; one touch of something hurtful puts it in pain memory and it is never chosen again.
- C on a remapped rung: after normal-physics training, a rung with shuffled actions is solved again within the episode budget (relearning), and its map stays true.
- Climb: promotion, plateau, rung/rules bookkeeping with fake contestants; results land in the store.

## 7. Out of scope

New physics every episode (later), drop and mission-reading worlds (key corridors, obstructed mazes), the full mind climbing, demotion, fear extinction.
