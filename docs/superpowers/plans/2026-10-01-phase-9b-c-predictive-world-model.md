# Phase 9b-C Predictive World Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `predictive_organs` grid contestant that uses the cognitive map but learns its physics (what blocks it, how to use things) with Alpha's predictive-coding network, driven by curiosity, scored against the map organs (A).

**Architecture:** `CognitiveMap` gets pluggable physics (`InnatePhysics` default = A unchanged) and an external `moved` fact. A new organ `ForwardModel` wraps `PredictiveCodingMemory` as a local forward model. `PredictiveOrganContestant` subclasses `MapOrganContestant`: optic-flow odometry, learned routes and uses, curiosity babbling, sleep replay between episodes. The tier adds it plus `accuracy` and `matched_a_at` in the detail.

**Tech Stack:** Python 3, torch (CPU for this tiny net), minigrid 3.1.0, pytest.

**Spec:** `docs/superpowers/specs/2026-10-01-phase-9b-c-predictive-world-model-design.md`

## Global Constraints

- Every tunable is a module-level `Core.config.setting("ALPHA_...", default, "doc")`; then run `.venv/Scripts/python -m Core.config sync` (do NOT commit `.env.example`; the user deleted it on purpose).
- The organs (`Executive_Drive/...`) never import from `ProvingGround`.
- LF line endings.
- A (`MapOrganContestant`, `InnatePhysics`) must behave exactly as before: `tests/test_cognitive_map.py`, `ProvingGround/tests/test_grid_contestants.py` pass unchanged.
- World-anchored target: the model predicts the state of the cell that was in front before the action, read from the map after `observe` (after a move: the cell now stood on, unchanged).

---

### Task 1: Pluggable physics on the map

**Files:**
- Modify: `Executive_Drive/WorldModel/cognitive_map.py`
- Test: `tests/test_cognitive_map.py` (append)

**Interfaces:**
- Produces: `InnatePhysics` with `can_enter(cell, carrying=None) -> bool`; `CognitiveMap(physics=None)` with `.physics`; `observe(view, moved=None)`.

- [ ] **Step 1: Append failing tests** to `tests/test_cognitive_map.py`

```python
class _Nothing:
    @staticmethod
    def can_enter(cell, carrying=None):
        return False


def test_physics_decide_what_routes_may_enter():
    from Executive_Drive.WorldModel.cognitive_map import InnatePhysics
    m = _map(["#####", "#..G#", "#####"], pos=(1, 1), d=0)
    assert isinstance(m.physics, InnatePhysics)
    m.physics = _Nothing()
    assert m.route(Target("goal", (3, 1))) is None
    assert m.frontier() == set() or all(abs(p[0] - 1) + abs(p[1] - 1) == 1 for p in m.frontier())


def test_an_outside_movement_fact_overrides_the_rule():
    class V:
        cells = tuple(tuple(Cell("empty") for _ in range(7)) for _ in range(7))
        direction, carrying = 0, None
    m = CognitiveMap(physics=_Nothing())
    m.observe(V())
    m.note_action("forward")
    m.observe(V(), moved=True)
    assert m.pos == (1, 0)
    m.note_action("forward")
    m.observe(V(), moved=False)
    assert m.pos == (1, 0)
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q tests/test_cognitive_map.py -k "physics or outside"`
Expected: FAIL (`ImportError: cannot import name 'InnatePhysics'` / `TypeError: observe() got an unexpected keyword argument 'moved'`).

- [ ] **Step 3: Implement** in `cognitive_map.py`

After `passable` add:

```python
class InnatePhysics:
    """Built-in knowledge of what can be walked into (approach A). A learned
    forward model can take its place: anything with can_enter(cell, carrying)."""

    @staticmethod
    def can_enter(cell, carrying=None) -> bool:
        return passable(cell)
```

Change `CognitiveMap`:

```python
class CognitiveMap:
    def __init__(self, physics=None):
        self.physics = physics or InnatePhysics()
        self.clear()
```

add

```python
    def _open(self, pos) -> bool:
        cell = self.cells.get(pos)
        return cell is not None and self.physics.can_enter(cell, self.carrying)
```

change the start of `observe`:

```python
    def observe(self, view, moved: bool | None = None) -> None:
        """moved: whether the last forward moved you, when something else knows
        (optic flow); otherwise the innate rule decides."""
        if self._pending == "forward":
            if moved is None:
                moved = passable(self.cells.get(self.front()))
            if moved:
                self.pos = self.front()
        self._pending = None
```

in `frontier` replace `if passable(c) or p == self.pos:` with `if p == self.pos or self.physics.can_enter(c, self.carrying):`, and in `route` replace `not passable(self.cells.get(nxt[0]))` with `not self._open(nxt[0])`.

- [ ] **Step 4: Run the map tests**

Run: `.venv/Scripts/python -m pytest -q tests/test_cognitive_map.py ProvingGround/tests/test_grid_contestants.py`
Expected: all pass (A unchanged).

- [ ] **Step 5: Commit**

```bash
git add Executive_Drive/WorldModel/cognitive_map.py tests/test_cognitive_map.py
git commit -m "feat(9b-C): pluggable physics and an outside movement fact on the cognitive map"
```

---

### Task 2: Optic flow and the forward model organ

**Files:**
- Modify: `ProvingGround/embodied/grid.py` (add `optic_flow`)
- Create: `Executive_Drive/WorldModel/forward_model.py`
- Test: `tests/test_forward_model.py`, `ProvingGround/tests/test_grid_env.py` (append)

**Interfaces:**
- Produces: `optic_flow(before: View, after: View) -> bool | None`; `ForwardModel()` with `predict(cell, carrying, action) -> Prediction(move, cell, carrying)`, `learn(cell, carrying, action, moved, cell_after, carrying_after) -> bool`, `can_enter(cell, carrying=None) -> bool`, `uncertainty(cell, carrying, action) -> float`, `use_action(cell, carrying) -> str | None`, `sleep() -> dict`, `take_accuracy() -> float | None`; `category(cell) -> str`, `CELLS`, `CARRIED`, `ACTIONS`.

- [ ] **Step 1: Append to `ProvingGround/tests/test_grid_env.py`**

```python
def test_optic_flow_is_never_wrong_and_ties_are_non_moves():
    import random
    from ProvingGround.embodied.grid import optic_flow
    wrong = ties_moved = decided = 0
    for name in ENVS:
        env, rng = GridEnv(ENVS[name], 0), random.Random(3)
        for ep in range(5):
            v = env.reset(ep)
            u = env.env.unwrapped
            for _ in range(120):
                a = rng.choice(["forward", "forward", "left", "right", "pickup", "toggle"])
                p0 = tuple(int(x) for x in u.agent_pos)
                v1, _, done = env.step(a)
                if a == "forward":
                    moved = tuple(int(x) for x in u.agent_pos) != p0
                    seen = optic_flow(v, v1)
                    if seen is None:
                        ties_moved += moved
                    else:
                        decided += 1
                        wrong += seen != moved
                v = v1
                if done:
                    break
        env.close()
    assert decided > 100 and wrong == 0 and ties_moved == 0
```

- [ ] **Step 2: Write `tests/test_forward_model.py`**

```python
import random

import pytest

from Executive_Drive.WorldModel.cognitive_map import Cell
from Executive_Drive.WorldModel.forward_model import ForwardModel, category

EMPTY, WALL, KEY = Cell("empty"), Cell("wall"), Cell("key", "yellow")
LOCKED, CLOSED, OPEN = Cell("door", "yellow", "locked"), Cell("door", "yellow", "closed"), Cell("door", "yellow", "open")


def _world(cell, carrying, action):
    """The true physics, for training the model in isolation."""
    if action == "forward":
        return category(cell) in ("empty", "floor", "goal", "door:open"), cell, carrying
    if action == "pickup" and cell.kind == "key" and carrying is None:
        return False, EMPTY, cell
    if action == "toggle" and cell.kind == "door":
        if cell.state == "open":
            return False, Cell("door", cell.colour, "closed"), carrying
        if cell.state == "closed" or (carrying is not None and carrying.kind == "key"):
            return False, Cell("door", cell.colour, "open"), carrying
    return False, cell, carrying


def _train(model, steps=1500, seed=0):
    rng = random.Random(seed)
    for _ in range(steps):
        cell = rng.choice([EMPTY, WALL, KEY, LOCKED, CLOSED, OPEN])
        carrying = rng.choice([None, KEY])
        a = rng.choice(["left", "right", "forward", "pickup", "toggle"])
        moved, after, carried = _world(cell, carrying, a)
        model.learn(cell, carrying, a, moved, after, carried)


def test_it_learns_what_blocks_and_how_to_use_things():
    m = ForwardModel()
    assert m.uncertainty(EMPTY, None, "forward") == 1.0       # nothing known yet
    _train(m)
    assert m.can_enter(EMPTY) and m.can_enter(OPEN)
    assert not m.can_enter(WALL) and not m.can_enter(LOCKED, None)
    assert m.use_action(CLOSED, None) == "toggle"
    assert m.use_action(LOCKED, KEY) == "toggle"
    assert m.use_action(KEY, None) == "pickup"
    assert m.use_action(WALL, None) is None
    assert m.uncertainty(EMPTY, None, "forward") < 0.25


def test_accuracy_is_reported_and_reset():
    m = ForwardModel()
    _train(m, steps=300)
    acc = m.take_accuracy()
    assert acc is not None and 0.0 <= acc <= 1.0
    assert m.take_accuracy() is None


def test_sleep_runs_and_keeps_the_model_working():
    m = ForwardModel()
    _train(m, steps=1500)
    stats = m.sleep()
    assert "rolled_back" in stats
    assert m.can_enter(EMPTY) and not m.can_enter(WALL)
```

- [ ] **Step 3: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q tests/test_forward_model.py ProvingGround/tests/test_grid_env.py -k "forward_model or optic or learns or accuracy or sleep"`
Expected: FAIL (`ModuleNotFoundError: ...forward_model`, `ImportError: cannot import name 'optic_flow'`).

- [ ] **Step 4: Add `optic_flow` to `ProvingGround/embodied/grid.py`**

```python
def optic_flow(before: View, after: View) -> bool | None:
    """Did a step forward move you? Self-motion from vision: if you moved, what
    was one row further ahead is now one row closer. True / False, or None when
    the views cannot tell (e.g. nose to a wall with nothing visible beyond)."""
    shifted = same = n_shifted = n_same = 0
    for c in range(VIEW_SIZE):
        for r in range(VIEW_SIZE):
            now = after.cells[c][r]
            if (c, r) == AGENT or now.kind == "unseen":
                continue
            was = before.cells[c][r]
            if was.kind != "unseen":
                n_same += 1
                same += was == now
            if r >= 1 and before.cells[c][r - 1].kind != "unseen":
                n_shifted += 1
                shifted += before.cells[c][r - 1] == now
    s = shifted / n_shifted if n_shifted else 0.0
    u = same / n_same if n_same else 0.0
    if abs(s - u) < 1e-9:
        return None
    return s > u
```

- [ ] **Step 5: Write `Executive_Drive/WorldModel/forward_model.py`**

```python
"""ForwardModel: Alpha's learned physics (Phase 9b-C).

The cerebellum and cortex predict what an action will do (a forward model) and
learn from the error; the brain uses those predictions to simulate before it
acts. This organ is Alpha's predictive-coding network used that way: given the
thing in front, what is carried and an action, it predicts whether you will move,
what that thing will look like afterwards and what you will carry. It learns
every step from its own prediction error, replays the day in sleep, and knows
where it is still unsure, which is what curiosity follows."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from Core.config import setting

HIDDEN = setting("ALPHA_FWD_HIDDEN", 32, "Hidden units in the learned forward model.")
ETA = setting("ALPHA_FWD_ETA", 0.2, "Learning rate of the forward model (0.5 diverged in testing).")
HELDOUT = setting("ALPHA_FWD_HELDOUT", 0.1, "Share of experience the forward model never trains on (judges sleep).")
ERROR_RATE = setting("ALPHA_FWD_ERROR_RATE", 0.5, "How fast the felt uncertainty of a situation follows its errors.")
SLEEP_S = setting("ALPHA_FWD_SLEEP_S", 1.0, "Most seconds the forward model replays between episodes.")
CONFIDENT = setting("ALPHA_FWD_CURIOSITY", 0.25,
                    "Uncertainty above which an outcome is unknown: curiosity tries it, plans do not rely on it.")

CELLS = ["unseen", "empty", "wall", "floor", "goal", "key", "ball", "box", "lava",
         "door:open", "door:closed", "door:locked"]
CARRIED = ["nothing", "key", "ball", "box"]
ACTIONS = ["left", "right", "forward", "pickup", "toggle"]
_IN = len(CELLS) + len(CARRIED) + len(ACTIONS)
_OUT = 1 + len(CELLS) + len(CARRIED)


def category(cell) -> str:
    if cell is None:
        return "unseen"
    name = f"door:{cell.state}" if cell.kind == "door" else cell.kind
    return name if name in CELLS else "unseen"


def carried(cell) -> str:
    return cell.kind if cell is not None and cell.kind in CARRIED else "nothing"


def _onehot(i: int, n: int) -> np.ndarray:
    v = np.zeros(n, dtype=np.float32)
    v[i] = 1.0
    return v


@dataclass(frozen=True)
class Prediction:
    move: float          # how sure it is that you will move
    cell: str            # the category the thing in front will have
    carrying: str        # what you will carry


class ForwardModel:
    def __init__(self, hidden: int = HIDDEN, eta: float = ETA, heldout: float = HELDOUT):
        from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
        self.net = PredictiveCodingMemory(sizes=[_IN, hidden, _OUT], eta=eta, delta=False, center=False,
                                          heldout_frac=heldout, device="cpu")
        self.errors: dict[tuple, float] = {}
        self._cache: dict[tuple, Prediction] = {}
        self._right = self._seen = 0

    @staticmethod
    def _x(cell, carrying, action) -> np.ndarray:
        return np.concatenate([_onehot(CELLS.index(category(cell)), len(CELLS)),
                               _onehot(CARRIED.index(carried(carrying)), len(CARRIED)),
                               _onehot(ACTIONS.index(action), len(ACTIONS))])

    @staticmethod
    def _y(moved, cell_after, carrying_after) -> np.ndarray:
        return np.concatenate([[1.0 if moved else 0.0],
                               _onehot(CELLS.index(category(cell_after)), len(CELLS)),
                               _onehot(CARRIED.index(carried(carrying_after)), len(CARRIED))]).astype(np.float32)

    @staticmethod
    def _key(cell, carrying, action) -> tuple:
        return (category(cell), carried(carrying), action)

    def predict(self, cell, carrying, action) -> Prediction:
        key = self._key(cell, carrying, action)
        if key not in self._cache:
            p = self.net.predict(self._x(cell, carrying, action))
            self._cache[key] = Prediction(float(p[0]), CELLS[int(np.argmax(p[1:1 + len(CELLS)]))],
                                          CARRIED[int(np.argmax(p[1 + len(CELLS):]))])
        return self._cache[key]

    def learn(self, cell, carrying, action, moved, cell_after, carrying_after) -> bool:
        """Predict, compare, learn. Returns whether the prediction was right."""
        p = self.predict(cell, carrying, action)
        right = ((p.move >= 0.5) == bool(moved) and p.cell == category(cell_after)
                 and p.carrying == carried(carrying_after))
        key = self._key(cell, carrying, action)
        old = self.errors.get(key, 1.0)
        self.errors[key] = old + ERROR_RATE * ((0.0 if right else 1.0) - old)
        self.net.learn(self._x(cell, carrying, action), self._y(moved, cell_after, carrying_after))
        self._cache.clear()
        self._seen += 1
        self._right += right
        return right

    def uncertainty(self, cell, carrying, action) -> float:
        return self.errors.get(self._key(cell, carrying, action), 1.0)

    def can_enter(self, cell, carrying=None) -> bool:
        return (cell is not None and self.uncertainty(cell, carrying, "forward") <= CONFIDENT
                and self.predict(cell, carrying, "forward").move >= 0.5)

    def use_action(self, cell, carrying) -> str | None:
        """The action it confidently predicts will change the thing in front or
        what you carry (open a door, pick up a key); None if it knows none."""
        for a in ACTIONS:
            if a == "forward" or self.uncertainty(cell, carrying, a) > CONFIDENT:
                continue
            p = self.predict(cell, carrying, a)
            if p.cell != category(cell) or p.carrying != carried(carrying):
                return a
        return None

    def sleep(self) -> dict:
        """Replay the day; rolled back by the network if held-out predictions got worse."""
        stats = self.net.replay(budget_s=SLEEP_S)
        self._cache.clear()
        return stats

    def take_accuracy(self) -> float | None:
        """Share of right predictions since the last call (None if none were made)."""
        acc = self._right / self._seen if self._seen else None
        self._right = self._seen = 0
        return acc
```

Note: `can_enter` also requires confidence, so an untried kind of cell is not planned through; curiosity tries it first.

- [ ] **Step 6: Run the tests**

Run: `.venv/Scripts/python -m pytest -q tests/test_forward_model.py ProvingGround/tests/test_grid_env.py`
Expected: all pass. If `use_action` on `LOCKED, KEY` fails, check the training counts per situation (`m.errors`) before changing settings.

- [ ] **Step 7: Settings and commit**

Run: `.venv/Scripts/python -m Core.config sync`

```bash
git add Executive_Drive/WorldModel/forward_model.py tests/test_forward_model.py ProvingGround/embodied/grid.py ProvingGround/tests/test_grid_env.py .env
git commit -m "feat(9b-C): forward model organ (learned physics) and optic-flow odometry"
```

---

### Task 3: The predictive organ contestant

**Files:**
- Modify: `ProvingGround/embodied/contestants.py`
- Test: `ProvingGround/tests/test_grid_predictive.py`

**Interfaces:**
- Consumes: Tasks 1-2.
- Produces: `MapOrganContestant` hooks `_use_action(option) -> str | None` and `_observe(action, view)`; `_Option.use`; `PredictiveOrganContestant(temperament, seed=0)` with `.model`, `.episode_accuracy: list`, `name = "predictive_organs"`.

- [ ] **Step 1: Write `ProvingGround/tests/test_grid_predictive.py`**

```python
import random

import pytest

pytest.importorskip("minigrid")

from ProvingGround.embodied.contestants import PredictiveOrganContestant, play_episode
from ProvingGround.embodied.grid import ACTIONS, ENVS, GridEnv
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


def _run(name, episodes, seed=0):
    c, env = PredictiveOrganContestant(TEMP, seed), GridEnv(ENVS[name], seed)
    try:
        return [play_episode(env, c, k) for k in range(episodes)], c.episode_accuracy
    finally:
        env.close()
        c.close()


def _mean(xs):
    return sum(xs) / len(xs)


def test_it_learns_the_empty_room():
    eps, acc = _run("empty", 20)
    assert _mean([e["solved"] for e in eps[5:]]) >= 0.9
    assert _mean([e["reward"] for e in eps[-5:]]) > _mean([e["reward"] for e in eps[:5]])
    assert len(acc) == 20 and acc[-1] >= 0.9


def test_it_learns_keys_and_doors():
    eps, _ = _run("doorkey", 20)
    assert _mean([e["solved"] for e in eps[10:]]) >= 0.8


def test_its_map_stays_true_while_it_learns():
    c, env, rng = PredictiveOrganContestant(TEMP, 0), GridEnv(ENVS["doorkey"], 0), random.Random(5)
    for ep in range(3):
        view = env.reset(ep)
        u = env.env.unwrapped
        start = tuple(int(v) for v in u.agent_pos)
        c.begin_episode(view)
        for _ in range(80):
            a = c.act(view) if rng.random() < 0.5 else rng.choice(ACTIONS)
            view, r, done = env.step(a)
            c.feedback(a, view, r, done)
            if done:
                break
            assert c.map.pos == (int(u.agent_pos[0]) - start[0], int(u.agent_pos[1]) - start[1])
        c.end_episode()
    env.close()
    c.close()
```

- [ ] **Step 2: Run it to see it fail**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_predictive.py`
Expected: FAIL with `ImportError: cannot import name 'PredictiveOrganContestant'`.

- [ ] **Step 3: Add hooks to `MapOrganContestant`** (behaviour for A unchanged)

- `_Option` gains `use: str | None = None`.
- In `_next_action`, replace `return route[0] if route else INTERACT.get(o.kind)` with:

```python
        if route:
            return route[0]
        o.use = self._use_action(o)
        return o.use
```

- Add:

```python
    def _use_action(self, o: _Option) -> str | None:
        """How to use a thing once facing it: innate for these organs."""
        return INTERACT.get(o.kind)

    def _observe(self, action, view) -> None:
        self.map.note_action(action)
        self.map.observe(view)
```

- In `feedback`, replace `if action == INTERACT.get(o.kind) and self.map.front() == o.target.pos:` with `if o.use is not None and action == o.use and self.map.front() == o.target.pos:` and replace the two lines `self.map.note_action(action)` / `self.map.observe(view)` with `self._observe(action, view)`.

Run `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_contestants.py ProvingGround/tests/test_grid_chat.py`: must still pass.

- [ ] **Step 4: Add `PredictiveOrganContestant`** after `MapOrganContestant` (imports: `from Executive_Drive.WorldModel.forward_model import CONFIDENT, ForwardModel` and `optic_flow` from `.grid`)

```python
class PredictiveOrganContestant(MapOrganContestant):
    """The map organs without innate physics: Alpha's predictive-coding network
    learns what blocks it and how to use things from its own prediction errors
    (a forward model), curiosity tries what it cannot yet predict (babbling),
    and the map plans with what it has learned. Self-motion comes from optic
    flow; sleep replays each episode."""
    name = "predictive_organs"

    def __init__(self, temperament, seed: int = 0):
        super().__init__(temperament, seed)
        self.model = ForwardModel()
        self.map = CognitiveMap(physics=self.model)
        self.episode_accuracy: list = []
        self._view = None

    def begin_episode(self, view) -> None:
        super().begin_episode(view)
        self._view = view

    def _use_action(self, o) -> str | None:
        return self.model.use_action(self.map.cells.get(o.target.pos), self.map.carrying)

    def act(self, view) -> str:
        self._view = view
        cell, carrying = self.map.cells.get(self.map.front()), self.map.carrying
        doubt = {a: self.model.uncertainty(cell, carrying, a) for a in ACTIONS}
        most = max(doubt.values())
        if most > CONFIDENT:                            # babble: find out what this does
            self.planned = self.organs.rng.choice([a for a, d in doubt.items() if d == most])
            return self.planned
        return super().act(view)

    def _observe(self, action, view) -> None:
        front, cell, carrying = self.map.front(), self.map.cells.get(self.map.front()), self.map.carrying
        moved = False
        if action == "forward":
            moved = optic_flow(self._view, view)
            if moved is None:                           # vision can't tell: trust the model
                moved = self.model.predict(cell, carrying, "forward").move >= 0.5
        self.map.note_action(action)
        self.map.observe(view, moved=moved)
        after = cell if moved else self.map.cells.get(front)
        self.model.learn(cell, carrying, action, moved, after, view.carrying)
        self._view = view

    def end_episode(self) -> None:
        super().end_episode()
        self.episode_accuracy.append(self.model.take_accuracy())
        self.model.sleep()
```

- [ ] **Step 5: Run the tests**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_predictive.py ProvingGround/tests/test_grid_contestants.py ProvingGround/tests/test_grid_chat.py`
Expected: all pass. If a threshold fails, print per-episode `solved`, `steps` and `episode_accuracy`, and find out where it is stuck (babbling too long? a use it never learns?) before changing any number; record any change in the spec.

- [ ] **Step 6: Commit**

```bash
git add ProvingGround/embodied/contestants.py ProvingGround/tests/test_grid_predictive.py
git commit -m "feat(9b-C): predictive organ contestant (learned physics, curiosity, sleep)"
```

---

### Task 4: Tier, README, live run

**Files:**
- Modify: `ProvingGround/embodied/tier.py`, `README.md`
- Test: `ProvingGround/tests/test_grid_tier.py` (append)

**Interfaces:**
- Consumes: Task 3.
- Produces: `GRID_CONFIGS` with `predictive_organs` second; `matched_at(rewards, reference, margin=MATCH_MARGIN, window=3) -> int | None`; `_play_one(...)` returns `(counts, metrics_or_None)`.

- [ ] **Step 1: Append failing tests** to `ProvingGround/tests/test_grid_tier.py`

```python
def test_matched_at():
    from ProvingGround.embodied.tier import matched_at
    ref = [0.9] * 6
    assert matched_at([0.0, 0.0, 0.9, 0.9, 0.9, 0.9], ref) == 3
    assert matched_at([0.0] * 6, ref) is None


def test_predictive_organs_report_accuracy_and_when_they_matched_a(tmp_path):
    from ProvingGround.embodied.contestants import PredictiveOrganContestant

    def f(config, seed):
        if config == "predictive_organs":
            return PredictiveOrganContestant(TEMP, seed)
        return factory(config, seed)
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = run_grid_tier(store, configs=["map_organs", "predictive_organs"], envs=["empty"], episodes=4,
                        contestant_factory=f, model_id_fn=lambda: "fake")
    row = next(r for r in store.results(rid) if r["config"] == "predictive_organs")
    import json
    d = row["detail"]
    d = (json.loads(d) if isinstance(d, str) else d)["detail"]
    assert len(d["accuracy"]) == 4 and "matched_a_at" in d
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_tier.py`
Expected: FAIL (`ImportError: cannot import name 'matched_at'`).

- [ ] **Step 3: Implement** in `tier.py`
- import `PredictiveOrganContestant`; `GRID_CONFIGS = ["map_organs", "predictive_organs", "raw_organs", "random", "bare_llm", "full"]`; `default_factory`: `if cfg == "predictive_organs": return PredictiveOrganContestant(load_temperament(seed), seed)`.
- add

```python
MATCH_MARGIN = setting("ALPHA_GRID_MATCH_MARGIN", 0.05,
                       "How close to the map organs' mean reward counts as matching them.")


def matched_at(rewards: list[float], reference: list[float], margin: float = MATCH_MARGIN,
               window: int = 3) -> int | None:
    """The first episode (1-based) from which a rolling `window` mean reward is
    within `margin` of the reference's mean on the same layouts; None if never."""
    if not reference:
        return None
    target = _mean(reference[:len(rewards)])
    for i in range(window - 1, len(rewards)):
        if _mean(rewards[i - window + 1:i + 1]) >= target - margin:
            return i - window + 2
    return None
```

- `_play_one(store, run_id, factory, env_name, cfg, seed, episodes, floor_rewards, watch, reference=None)` returns `(counts, m)` (`m` None on error or for `random`, which still returns its metrics); after computing `m` add `"accuracy": getattr(contestant, "episode_accuracy", None)` (read before `close()`), and when `cfg == "predictive_organs"`: `m["matched_a_at"] = matched_at(m["rewards"], reference)`.
- in `run_grid_tier` keep `reference: dict[str, list[float]] = {}`; call `counts, m = _play_one(..., reference.get(env_name))`; `if cfg == "map_organs" and m: reference[env_name] = m["rewards"]`.

- [ ] **Step 4: Run tier tests, settings, full suite**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_tier.py`, `.venv/Scripts/python -m Core.config sync`, `.venv/Scripts/python -m pytest -q`
Expected: only the known `test_config` and `test_stale_lock_is_ignored` failures.

- [ ] **Step 5: Live run (no cortex):** `.venv/Scripts/python -m ProvingGround run --tier grid --configs map_organs,predictive_organs,raw_organs,random --notes "9b-C"`; then update the README 9b row with one sentence on the predictive organs (solved, matched A at episode N per world, final accuracy).

- [ ] **Step 6: Commit**

```bash
git add ProvingGround/embodied/tier.py ProvingGround/tests/test_grid_tier.py README.md .env
git commit -m "feat(9b-C): predictive organs in the grid tier (accuracy, matched_a_at), README"
```
