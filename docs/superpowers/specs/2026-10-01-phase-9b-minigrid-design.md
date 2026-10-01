# Phase 9b: MiniGrid and the cognitive map (design)

**Date:** 2026-10-01
**Status:** approved design, ready for an implementation plan.
**Branch:** `phase9b-minigrid`
**Builds on:** 9a (cog tier, contestants, `ValueSystem.choose`, `ProceduralMemory`, `HabitOverride`), the Proving Ground store and console, System_MSG.

## 1. Why

9a showed Alpha's reward organs learn bandit tasks the bare model cannot. Navigation is different: the world is partially seen, reward is sparse, and some goals need steps in the right order (key, then door, then goal). It is the first step toward the body Alpha is meant to have. 9b puts every contestant in MiniGrid gridworlds for many episodes and measures whether they solve them and whether they get better with experience.

Alpha's organs have no sense of place. 9b adds one: a hippocampus-like **cognitive map**. Each episode has a new layout, so the map itself does not carry over; what carries over is the **schema** (Tse et al., 2007): what things are worth and the order to use them in. The map holds this episode's layout (hippocampus); the value system learns the schema across episodes (striatum and prefrontal cortex), over subgoals rather than single steps (hierarchical RL; Botvinick et al., 2009).

## 2. Decisions (settled in brainstorming)

1. **Environment:** the real Farama `minigrid` package (with `gymnasium`), for standard environments and comparability.
2. **Measure:** learning across episodes. Each episode is a new seeded layout; every contestant sees the same layouts.
3. **New organ:** a cognitive map, approach A: an allocentric grid map from path integration, route planning by breadth-first search, choice over subgoals by learned value.
4. **Environments v1:** `MiniGrid-Empty-Random-6x6-v0`, `MiniGrid-DoorKey-5x5-v0`, `MiniGrid-MultiRoom-N2-S4-v0`. FourRooms is out of v1 (too costly for the chat contestants).
5. **Contestants:** organs with the map, organs without it, the bare model, the full mind, and a random walker as the floor.
6. **Budget:** 20 episodes per environment for the organ contestants and the random walker, 10 for the chat contestants; `--episodes` overrides both.

## 3. Units

### 3.1 Environment wrapper (`ProvingGround/embodied/grid.py`)
`GridEnv(env_id, seed)` wraps one gymnasium MiniGrid environment. `reset(episode) -> View` resets with seed `seed * 1000 + episode`, so contestant X's episode k has the same layout as contestant Y's. `step(action) -> (View, reward, done)`. The action set is `left, right, forward, pickup, toggle` (MiniGrid 0, 1, 2, 3, 5; `drop` and `done` are not needed by these environments). `max_steps` is the environment's own.

`View` is what a contestant may see: the 7×7 egocentric grid (object, colour, state per cell), the facing direction (0 east, 1 south, 2 west, 3 north), what the agent carries, and the mission text. The true agent position is never in a `View`; tests read it from the environment to check the map.

`render_view(view) -> str`: the view as text for the chat contestants. One character per cell, the agent's row at the bottom and facing up, with a legend: `#` wall, `.` floor, `?` unseen, `G` goal, `K` key, `D` locked door, `d` closed door, `/` open door, `B` ball, `X` box, `^` you; colours are named in a line below the grid ("the key is yellow, the door is yellow"), plus what you carry.

### 3.2 Cognitive map (`Executive_Drive/WorldModel/cognitive_map.py`)
`CognitiveMap()`, cleared at the start of every episode.
- `observe(view)`: path integration. Position starts at (0, 0). Turns change the heading; a `forward` moves one cell only if the cell ahead in the previous view could be entered (floor, goal, open door). Every cell of the 7×7 view is written into an allocentric dictionary `{(x, y): Cell(kind, colour, state)}`; MiniGrid's occlusion marks hidden cells unseen, which the map leaves as they were.
- `note_action(action)`: tells the map the action taken, so `observe` can integrate it.
- `targets() -> list[Target]`: everything worth going to: each seen object (goal, key, closed or locked door, ball, box) and the **frontier** (unknown cells next to known open floor; facing one reveals it), as one target kind, `frontier`.
- `route(target) -> list[str] | None`: the shortest action sequence (turns and forwards, breadth-first over known passable cells) onto the goal, or to stand facing anything else; `None` if unreachable, `[]` if already in place.
- `render() -> str`: the remembered map as text (same legend), for the full mind.

### 3.3 Map organ contestant (`ProvingGround/embodied/contestants.py`, `MapOrganContestant`)
Choice is over **subgoals**, not single steps.
- **Schema state:** what the agent carries, the states of the doors it knows, and whether it has seen the goal, e.g. `carry key; doors locked; goal unseen` (colours left out so the schema transfers across layouts).
- **Options:** one per available target kind (`goal`, `key`, `door`, `ball`, `box`, `frontier`). The interaction at the end of a route is fixed by kind: key/ball/box → `pickup`, door → `toggle`, goal/frontier → arrive.
- **Choosing:** `ValueSystem.choose(schema_state, options, temperature, rng, bonus=habits)`, the 9a softmax, temperature from Openness, habit bonus from `ProceduralMemory`, `HabitOverride` as in 9a.
- **Learning:** when an option ends (target reached and used, or its route became unreachable), the value system updates `Q(state, option)` toward the reward collected during the option minus `ALPHA_GRID_STEP_COST` per step, plus `ALPHA_GRID_GAMMA` × the best value of the new state (TD over subgoals). Reward gains and losses are weighted by the temperament as in 9a. Values and habits persist across the episodes of a run; the map does not.
- **Replanning:** a route is recomputed after every step from the updated map; if the target vanished (picked up) or became unreachable, the option ends.
- `gut_feeling() -> str`: the chosen subgoal and its next step ("Your sense of place says: go to the yellow key; next step: forward."), for the full mind.

### 3.4 Other contestants
- **`RawOrganContestant`** (organs without the map): tabular TD over primitive actions, state = hash of (view, direction, carrying), `ValueSystem(gamma=ALPHA_GRID_GAMMA)`, softmax from temperament, habits. An honest baseline for what the map adds.
- **`RandomWalker`**: uniform over the five actions, seeded. The floor.
- **`GridChatContestant`** (bare model): one system message (`System_MSG/grid.yaml: grid/instructions`, with the mission), then per step a user turn with the last outcome (moved / bumped into something / picked up / opened / reward), the rendered view, and the action list; the reply is parsed with 9a's `parse_choice`; unparseable → seeded random action, counted `invalid`. History capped to `ALPHA_COG_CHAT_WINDOW`.
- **`GridMindContestant`** (full mind): a sandboxed full Brain as in 9a's `MindContestant`, plus an inner `MapOrganContestant` that observes every step. Each turn adds the remembered map and the gut feeling (`grid/mind_turn` in System_MSG). The inner organ learns from every outcome.

Every contestant gets every step's `View` and reward, so the learning signals are equal; only what each does with them differs.

### 3.5 Tier (`ProvingGround/embodied/tier.py`)
`run_grid_tier(store, *, configs=("map_organs", "raw_organs", "random", "bare_llm", "full"), envs=None, seed=0, episodes=None, progress=None, notes="", contestant_factory=None) -> run_id`.
For each environment × contestant: play the episodes, record per episode `solved`, `reward` (MiniGrid's `1 - 0.9 * steps / max_steps`, 0 if unsolved) and `steps`.

Metrics: `success_rate`, `mean_reward`, `first5` and `last5` mean reward, `slope` (`last5 - first5`), `total_steps` (environment frames used: sample efficiency, reported next to the PPO context of tens of thousands of frames for DoorKey-5x5).

Checks:
- `beats_random`: mean reward above the random walker's on the same layouts in this run (the random walker always runs, it is cheap).
- `improves`: `slope >= ALPHA_GRID_IMPROVE_MARGIN`, or already at ceiling (last-5 success rate ≥ 0.9). A contestant that solves everything from episode one should not fail "improves".

The random walker is the floor and gets no checks. An error in one pairing records `error` and moves on, as in 9a.

### 3.6 Entry points
- CLI: `python -m ProvingGround run --tier grid [--configs ...] [--envs empty,doorkey,multiroom] [--episodes N] [--watch]`. `--watch` opens MiniGrid's own window (pygame) to watch a run step by step.
- Console: `grid` joins the tiers in the Runs tab; checks show like any other tier.
- Prompts: `System_MSG/grid.yaml` (`instructions`, `mind_turn`), guarded by the System_MSG tests.

## 4. Settings

`ALPHA_GRID_EPISODES` (20), `ALPHA_GRID_CHAT_EPISODES` (10), `ALPHA_GRID_GAMMA` (0.9), `ALPHA_GRID_STEP_COST` (0.01), `ALPHA_GRID_IMPROVE_MARGIN` (0.05), `ALPHA_GRID_CEILING` (0.9), `ALPHA_GRID_WATCH_FPS` (4). Short env names map to ids in the tier: `empty`, `doorkey`, `multiroom`.

## 5. Dependencies

`minigrid` 3.1.0, `gymnasium` 1.3.0 and `pygame-ce` 2.5.8 (the watch window), pinned in `requirements.txt`; installed with the user's OK on 2026-10-01. The tier imports them lazily, so the rest of Alpha runs without them.

## 6. Testing

Model-free:
- Wrapper: the same seed and episode give the same layout; the action mapping; `render_view` legend and orientation.
- Map: after random walks in each environment, the integrated position equals the environment's true `agent_pos` relative to the start, and every seen cell matches the true grid; frontier detection; `route` reaches a target in BFS-shortest steps; an unreachable target gives `None`.
- Map organ: with oracle values (goal high; key, then door, then goal), it solves seeded DoorKey-5x5 layouts; from zero values it learns to solve Empty-6x6 within the episode budget and its last-5 reward beats its first-5 on DoorKey over several seeds.
- Raw organs and random walker play to the end without error; the map organ beats both on DoorKey.
- Chat contestant with a fake cortex: parsing, invalid fallback, history window, the System_MSG prompts used.
- Tier: results land in the store with the right checks; the ceiling rule for `improves`; an erroring contestant records `error`.

## 7. Out of scope

FourRooms and larger environments, a predictive world model that plans by simulation (approach C; a later phase with this as its baseline), places as a GraphMemory graph (approach B), wiring the map into live Alpha (no body yet), long unattended runs (9c).
