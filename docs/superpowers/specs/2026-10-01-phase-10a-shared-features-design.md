# Phase 10-A: shared cell features and the transfer test (design)

**Date:** 2026-10-01
**Status:** approved direction ("split features into the same nets"), ready to implement.
**Branch:** `phase10-features`
**Builds on:** 9b-C (forward model, `predictive_organs`), 9b-D (random physics, pain, the climb).

## 0. Phase 10 at a glance

Phase 10 is a world model that generalizes, in four parts:

- **10-A (this doc): shared cell features.** The forward model sees what a cell is made of (kind, colour, state, what is carried, same colour) instead of one fused label per kind of cell. Measured by a transfer test: does one lesson carry to related things (lava → red tiles, one door colour → another)?
- **10-B: fresh physics every episode.** The real test of fast adaptation (the 9b-D "option 2").
- **10-C: language and action.** Worlds whose goal must be read from the mission ("pick up the purple ball"), and a `drop` action for C. Where the full mind should beat the organs alone.
- **9c: long unattended runs.** Retention, belief drift and contradictions over days, plus Phase 8's outstanding live check.
- **Housekeeping alongside:** the failing tests and the stale `state/.alpha.lock`.

## 1. Why

In 9b-C/D the network's input is one one-hot per kind of cell ("door:locked", "lava"). Nothing is shared between two kinds, so everything learned about lava says nothing about anything else: the network is a lookup table with extra steps. Brains represent things by their features (colour in V4, shape in IT), and generalization follows shared features: a burnt child avoids other glowing red things (Shepard, 1987, universal law of generalization). Splitting the input into features lets the same per-action networks spread a lesson along whatever the things share.

## 2. Decisions

1. **Same nets, split input** (the user's choice): keep the per-action predictive-coding nets (MOSAIC); only the encoding changes. This tests whether the PC net itself generalizes.
2. **The 9b-D encoding stays as a control:** `ForwardModel(features=False)`, config `predictive_fused`.
3. **Transfer is the measure:** a new `transfer` tier, scored on zero-shot predictions and on savings (Ebbinghaus): a learner that had the lesson pays less on the related task than a naive one.

## 3. Findings that shaped the design (prototyped 2026-10-01)

Per-action `PredictiveCodingMemory(sizes=[27, 32, 23], eta=0.2)` nets, 3,000 random steps over empty floor, walls, the goal, red lava (deadly), yellow and purple keys and locked doors, yellow/blue/green doors, a blue ball and a grey box. Never shown: any floor tile, any red, blue or grey key or locked door. Three seeds, all alike:

- **Lava → red tiles:** predicted hurt of stepping onto lava 1.00; onto a **red floor tile 0.56**; onto a blue floor tile 0.07. The fear spreads along colour, not to everything new.
- **Door colours:** toggling a locked door while carrying a key, for colour pairs never seen: blue+blue, red+red, grey+grey → **open**; blue door + red key, yellow door + purple key → **stays locked**. The `same colour` input carries the rule to new colours.
- The fused encoding cannot express either: a red tile is an unseen category, and keys/doors have no colour.

Found while building it (in real play, not random steps):

- **One death taught the list, not the network.** Lava touched once went into pain memory, but one learning step among hundreds left predicted hurt near 0, so nothing generalized. Rehearsing the harm massed on its own made every new floor look harmful (red 0.87, green 0.86) and was then forgotten (lava itself fell to 0.1). Rehearsal **interleaved** with a sample of ordinary experience, at the time and again in each sleep (complementary learning systems), gives a stable gradient: lava 0.90, red tile 0.53-0.58, blue 0.13-0.27, green 0.11 (two seeds).
- **Absent colour and state are silence.** A shared "no colour"/"no state" unit made a wall and empty floor share most of their input; forward-into-a-wall drifted to "you move" and the map went wrong. Absent values are now all zeros.
- **Self-motion from experience only.** When optic flow cannot tell whether it moved, the organ asks the model; that answer now comes only from situations actually met, never by analogy (a wrong guess would corrupt the map for the rest of the episode).
- **Trusted analogies must be testable.** Babbling at a grey door before finding the key taught "grey door stays locked"; every part of "grey door + grey key" was then familiar, so the wrong guess was trusted, never tried, and both doors stopped being subgoals (it spun for 420 steps). When no subgoal is left, C now **doubts** its analogies for the rest of the episode: only what it actually experienced counts, so it goes back and tests them (solved in 83 steps).
- **Fear only the untried.** Early on a never-visited goal sat at predicted hurt 0.41; fear by analogy applies only to situations never met, and the line is 0.45.

## 4. Units

### 4.1 Forward model (`Executive_Drive/WorldModel/forward_model.py`)
- `ForwardModel(..., features=True)`.
- **Input (features):** kind one-hot (10: unseen, empty, wall, floor, goal, key, ball, box, lava, door) + colour (7: none, red, green, blue, purple, yellow, grey) + state (4: none, open, closed, locked) + carried kind (4) + same colour (1: carrying something of the cell's colour) + bias = 27.
- **Output (features):** move 1 + turn 3 + next kind 10 + next state 4 + next carried 4 + hurt 1 = 23. `Prediction.cell` is still the category string ("door:open", "key", …), so callers are unchanged.
- **Situations** are keyed by their parts: `(kind, colour, state, carried, same, action)` (fused: `(category, carried, action)`, as in 9b-D).
- **Familiar by parts:** the uncertainty of a situation never met is the worst running error of its parts for that action (each part — a kind, a colour, a state, what is carried, same colour — keeps its own running error, updated on every prediction that contains it); a part never met is 1.0. So a purple door is new (curiosity tries it), but once purple and "carrying a key of the same colour" are each known, the purple door with the purple key is predicted, and trusted, without trying. Fused mode keeps the 9b-D table (never-met = 1.0). The world-changed alarm still counts only situations actually met.
- **Fear by analogy:** `hurts()` is pain memory OR (never met AND predicted hurt ≥ `ALPHA_FWD_CAUTION`). Curiosity never tries what it predicts will hurt, and plans never route through it. Like real avoidance this is never tested, so a wrong fear is not unlearned (reported, not fixed).
- **Pain rehearsal:** each harmful event is kept per action and rehearsed, interleaved with a batch of ordinary experience from the network's replay buffer, until the network predicts every harm (at most `ALPHA_FWD_PAIN_REHEARSAL` steps, target `ALPHA_FWD_PAIN_LEARNED`), when it happens and again after every sleep.
- `uncertainty`, `known` and `use_action` take `exact=True`: only situations actually met count.

### 4.2 Predictive organs (`ProvingGround/embodied/contestants.py`)
- Novelty verdicts per (kind, colour, state) instead of (kind, state).
- **Self-motion:** the optic-flow tie-break asks `known(..., exact=True)`.
- **Doubt when stuck:** when no subgoal is left, `doubt` is set for the rest of the episode and every confidence check uses `exact=True`.
- **Only worthwhile objects are subgoals:** an object C confidently knows it cannot use (a door its key does not fit) is skipped, so it goes to the other door instead of facing the wrong one forever. Hook `_wanted(target)` on `MapOrganContestant` (always True for A).
- Config `predictive_fused` = `PredictiveOrganContestant(features=False)`.

### 4.3 Transfer worlds (`ProvingGround/embodied/transfer.py`)
- `AlphaTwoDoors` (`MiniGridEnv`, 7x7): a room split by a wall with two locked doors of different colours; a key matching one of them in the agent's half; the goal beyond. Colours from a palette: `AlphaTwoDoors-Train-v0` (yellow, purple, green), `AlphaTwoDoors-Test-v0` (blue, red, grey). Mission "open the door that matches your key and get to the goal".
- Scenarios (source → target):
  - **`lava_to_tiles`:** `MiniGrid-LavaCrossingS9N1-v0` → `MiniGrid-SimpleCrossingS9N1-v0` with deadly red tiles (`RuleSet(hazards=True)`, rate `ALPHA_TRANSFER_HAZARDS`). No lava in the target, no red tile in the source.
  - **`door_colours`:** `AlphaTwoDoors-Train-v0` → `AlphaTwoDoors-Test-v0`.
- **Probes** read from the model at the moment the target starts (zero-shot): `lava_to_tiles` — predicted hurt of stepping onto a red floor tile ≥ 0.5 and onto a blue one < 0.5; `door_colours` — for every test colour pair, toggling a locked door with a key predicts open iff the colours match.
- Each scenario also names a **control** world: the same kind of world without the lesson (`lava_to_tiles`: `SimpleCrossingS9N1` with walls and no lava; `door_colours`: `DoorKey-6x6`, one yellow key and door, no colour contrast). A naive learner (target only) was dropped: it confounded the lesson with learning to move at all.
- `run_transfer_tier(store, *, configs=("predictive_organs", "predictive_fused"), seed, trials, ...)`: for every scenario × config, a **lesson** learner (`ALPHA_TRANSFER_TRAIN` source episodes, then `ALPHA_TRANSFER_TEST` target episodes) and a **control** learner (as many control episodes, then the same target layouts). Rows: scenario × config with checks `zero_shot` (all probes right) and `savings` (lesson beats control on the target: fewer deaths, else more solved, else fewer steps); detail holds both learners' episodes, deaths, solved, steps and the probe values.
- CLI `python -m ProvingGround run --tier transfer [--watch]`; console tier list gains `transfer`.

## 5. Settings

`ALPHA_FWD_CAUTION` (0.45), `ALPHA_FWD_PAIN_REHEARSAL` (50), `ALPHA_FWD_PAIN_LEARNED` (0.9), `ALPHA_TRANSFER_TRAIN` (10), `ALPHA_TRANSFER_TEST` (10), `ALPHA_TRANSFER_HAZARDS` (0.15).

## 6. Testing

- Forward model: the 9b-C/D tests pass in both encodings (pain memory checked through `hurts()`); a trained feature model predicts hurt on a never-seen red floor tile and not on a blue one, and open/locked for never-seen colour pairs; a never-met situation whose parts are all known is trusted; a new colour is not.
- Contestants: `predictive_organs` still learns the three 9b worlds; it skips a door its key does not fit; the climb still reaches the top on seed 0 (live run, reported in the README).
- Transfer: the worlds are solvable (A solves the two-doors world with the right key); the tier writes rows with probes and both learners.

## 7. Out of scope

Whole-view models, colour-specific innate rules for A, new physics every episode (10-B), drop and missions (10-C).
