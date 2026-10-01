# Phase 9b MiniGrid Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `grid` Proving Ground tier where Alpha's organs (with a new hippocampus-like cognitive map), the bare model and the full mind play MiniGrid episodes, scored on beating a random walker and on improving across episodes.

**Architecture:** `Executive_Drive/WorldModel/cognitive_map.py` is the organ: path integration, an allocentric map, BFS routes. `ProvingGround/embodied/` holds the environment wrapper (`grid.py`), the contestants (`contestants.py`) and the tier (`tier.py`). The map organ chooses subgoals (goal, key, door, frontier) with the 9a `ValueSystem.choose`, learning over subgoals with TD.

**Tech Stack:** Python 3, `minigrid` 3.1.0 + `gymnasium` 1.3.0 (+ `pygame-ce` 2.5.8 for the watch window), pytest. Already installed and pinned.

**Spec:** `docs/superpowers/specs/2026-10-01-phase-9b-minigrid-design.md`

## Global Constraints

- Every tunable is a module-level `Core.config.setting("ALPHA_...", default, "doc")`; after adding settings run `.venv/Scripts/python -m Core.config example` and `.venv/Scripts/python -m Core.config sync`.
- Fixed instructions to the cortex live in `System_MSG/` (`msg()` / `render()` from `Core.system_msg`); the System_MSG guard test checks names, `used_by` and `placeholders`.
- LF line endings; write source files with `newline="\n"` when scripting.
- The organ (`Executive_Drive/...`) never imports from `ProvingGround`.
- Tests that need MiniGrid start with `pytest.importorskip("minigrid")`.
- Seeds: episode `k` of a run with seed `s` resets with seed `s * 1000 + k`, for every contestant.
- Actions: `left, right, forward, pickup, toggle` (MiniGrid ids 0, 1, 2, 3, 5). Directions: 0 east, 1 south, 2 west, 3 north; `left` is `(d - 1) % 4`.
- MiniGrid view geometry (verified): view cell `(col, row)` with agent at `(3, 6)` maps to world `agent + DIR*(6-row) + RIGHT*(col-3)` where `RIGHT = (-dy, dx)`; out-of-grid cells read as walls; the agent's own view cell holds what it carries.

---

### Task 1: The cognitive map organ

**Files:**
- Create: `Executive_Drive/WorldModel/cognitive_map.py`
- Test: `tests/test_cognitive_map.py`

**Interfaces:**
- Produces: `Cell(kind, colour="", state="")` (frozen dataclass), `passable(cell) -> bool`, `char(cell) -> str`, `LEGEND: str`, `VIEW_SIZE = 7`, `AGENT = (3, 6)`, `DIRS`, `Target(kind, pos, colour="", state="")`, `CognitiveMap` with `clear()`, `note_action(a)`, `observe(view)` (view has `.cells[col][row]`, `.direction`, `.carrying`), `front(pos=None, d=None)`, `frontier() -> set`, `targets() -> list[Target]`, `route(target) -> list[str] | None` (None unreachable, [] already in place), `nearest(kind) -> (Target, list[str]) | None`, `render() -> str`, attributes `pos`, `dir`, `carrying`, `cells`.

- [ ] **Step 1: Write the failing tests** (`tests/test_cognitive_map.py`)

```python
"""The cognitive map (Phase 9b): path integration, an allocentric map, routes."""
import random

import pytest

from Executive_Drive.WorldModel.cognitive_map import Cell, CognitiveMap, Target

_CELLS = {"#": Cell("wall"), ".": Cell("empty"), "K": Cell("key", "yellow"),
          "G": Cell("goal", "green"), "D": Cell("door", "yellow", "locked"),
          "/": Cell("door", "yellow", "open")}


def _map(rows, pos, d):
    """A map from ASCII rows, north up; a space is unknown."""
    m = CognitiveMap()
    for y, line in enumerate(rows):
        for x, ch in enumerate(line):
            if ch != " ":
                m.cells[(x, y)] = _CELLS[ch]
    m.pos, m.dir = pos, d
    return m


def test_route_is_the_shortest_way_to_face_a_thing():
    m = _map(["#####", "#...#", "#..K#", "#####"], pos=(1, 1), d=0)
    assert m.route(Target("key", (3, 2))) == ["forward", "forward", "right"]


def test_route_steps_onto_the_goal():
    m = _map(["#####", "#..G#", "#####"], pos=(1, 1), d=0)
    assert m.route(Target("goal", (3, 1))) == ["forward", "forward"]


def test_already_facing_is_an_empty_route_and_walled_off_is_none():
    assert _map(["####", "#.K#", "####"], pos=(1, 1), d=0).route(Target("key", (2, 1))) == []
    assert _map(["#####", "#.#K#", "#####"], pos=(1, 1), d=0).route(Target("key", (3, 1))) is None


def test_a_locked_door_blocks_and_an_open_one_does_not():
    assert _map(["#####", "#.DG#", "#####"], pos=(1, 1), d=0).route(Target("goal", (3, 1))) is None
    assert _map(["#####", "#./G#", "#####"], pos=(1, 1), d=0).route(Target("goal", (3, 1))) == ["forward", "forward"]


def test_frontier_is_unknown_space_next_to_known_open_floor():
    m = _map(["###", "#..", "###"], pos=(1, 1), d=0)
    assert m.frontier() == {(3, 1)}
    assert Target("frontier", (3, 1)) in m.targets()


def test_open_doors_are_not_targets():
    m = _map(["#####", "#./D#", "#####"], pos=(1, 1), d=0)
    assert [t.kind for t in m.targets() if t.kind == "door"] == ["door"]
    assert all(t.pos != (2, 1) for t in m.targets())


def test_render_marks_you_and_the_unknown():
    m = _map(["###", "#. ", "###"], pos=(1, 1), d=0)
    text = m.render()
    assert ">" in text and "?" in text and "#" in text


@pytest.mark.parametrize("name", ["empty", "doorkey", "multiroom"])
def test_path_integration_matches_the_true_position_and_grid(name):
    pytest.importorskip("minigrid")
    from ProvingGround.embodied.grid import ACTIONS, ENVS, GridEnv
    env, rng = GridEnv(ENVS[name], seed=0), random.Random(1)
    for ep in range(3):
        view = env.reset(ep)
        u = env.env.unwrapped
        start = tuple(int(v) for v in u.agent_pos)
        m = CognitiveMap()
        m.observe(view)
        for _ in range(80):
            a = rng.choice(ACTIONS)
            m.note_action(a)
            view, _, done = env.step(a)
            if done:
                break
            m.observe(view)
            ax, ay = (int(v) for v in u.agent_pos)
            assert m.pos == (ax - start[0], ay - start[1])
            for (x, y), cell in m.cells.items():
                wx, wy = x + start[0], y + start[1]
                if (x, y) == m.pos or not (0 <= wx < u.width and 0 <= wy < u.height):
                    continue
                true = u.grid.get(wx, wy)
                assert cell.kind == ("empty" if true is None else true.type)
                if cell.kind == "door":
                    assert cell.state == ("locked" if true.is_locked else "open" if true.is_open else "closed")
    env.close()


def test_following_frontiers_explores_until_the_goal_is_found():
    pytest.importorskip("minigrid")
    from ProvingGround.embodied.grid import ENVS, GridEnv
    env = GridEnv(ENVS["empty"], seed=0)
    for ep in range(3):
        m = CognitiveMap()
        m.observe(env.reset(ep))
        steps = 0
        while not any(c.kind == "goal" for c in m.cells.values()):
            target, route = m.nearest("frontier")
            for a in route or ["left"]:
                m.note_action(a)
                view, _, done = env.step(a)
                m.observe(view)
                steps += 1
            assert steps < env.max_steps
    env.close()
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q tests/test_cognitive_map.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'Executive_Drive.WorldModel.cognitive_map'`

- [ ] **Step 3: Implement** `Executive_Drive/WorldModel/cognitive_map.py`

```python
"""CognitiveMap: a hippocampus-like map of the place Alpha is in (Phase 9b).

Head-direction, grid and place cells give a mammal its position by path
integration (its own turns and steps) anchored to what it sees, and the map they
build lets it plan a route to something it is not looking at (O'Keefe & Nadel,
1978; Hafting et al., 2005). This organ does the same in a gridworld: it
integrates its own moves into a position, writes every seen cell into an
allocentric map, and plans shortest routes over what it knows. It never asks
the cortex. One map per place: clear() it when the place changes."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

DIRS = [(1, 0), (0, 1), (-1, 0), (0, -1)]       # 0 east, 1 south, 2 west, 3 north
VIEW_SIZE = 7
AGENT = (3, 6)                                  # (col, row) of self in the egocentric view, facing up
OBJECTS = ("goal", "key", "door", "ball", "box")
_CHAR = {"unseen": "?", "empty": ".", "floor": ".", "wall": "#", "goal": "G", "key": "K",
         "ball": "B", "box": "X", "lava": "~", "agent": "^"}
_DOOR_CHAR = {"locked": "D", "closed": "d", "open": "/"}
LEGEND = ("Legend: # wall, . floor, ? unseen, G goal, K key, D locked door, d closed door, "
          "/ open door, B ball, X box.")


@dataclass(frozen=True)
class Cell:
    kind: str
    colour: str = ""
    state: str = ""          # doors only: open, closed or locked


def passable(cell) -> bool:
    return cell is not None and (cell.kind in ("empty", "floor", "goal")
                                 or (cell.kind == "door" and cell.state == "open"))


def char(cell) -> str:
    return _DOOR_CHAR.get(cell.state, "d") if cell.kind == "door" else _CHAR.get(cell.kind, "?")


@dataclass(frozen=True)
class Target:
    kind: str                # goal, key, door, ball, box or frontier
    pos: tuple
    colour: str = ""
    state: str = ""


class CognitiveMap:
    def __init__(self):
        self.clear()

    def clear(self) -> None:
        self.pos, self.dir, self.carrying = (0, 0), 0, None
        self.cells: dict[tuple, Cell] = {}
        self._pending = None

    def note_action(self, action: str) -> None:
        """The action just taken, integrated by the next observe()."""
        self._pending = action

    def front(self, pos=None, d=None) -> tuple:
        pos = self.pos if pos is None else pos
        dx, dy = DIRS[self.dir if d is None else d]
        return (pos[0] + dx, pos[1] + dy)

    def _world(self, col: int, row: int) -> tuple:
        f, s = AGENT[1] - row, col - AGENT[0]
        dx, dy = DIRS[self.dir]
        return (self.pos[0] + dx * f - dy * s, self.pos[1] + dy * f + dx * s)

    def observe(self, view) -> None:
        # a step forward succeeds only into a cell that was open (it was in view)
        if self._pending == "forward" and passable(self.cells.get(self.front())):
            self.pos = self.front()
        self._pending = None
        self.dir, self.carrying = int(view.direction), view.carrying   # head direction is sensed
        for col in range(VIEW_SIZE):
            for row in range(VIEW_SIZE):
                cell = view.cells[col][row]
                if (col, row) != AGENT and cell.kind != "unseen":
                    self.cells[self._world(col, row)] = cell
        self.cells.setdefault(self.pos, Cell("empty"))

    def frontier(self) -> set:
        """Unknown cells next to known open floor: where looking would teach something."""
        out = set()
        for p, c in self.cells.items():
            if passable(c) or p == self.pos:
                for dx, dy in DIRS:
                    n = (p[0] + dx, p[1] + dy)
                    if n not in self.cells:
                        out.add(n)
        return out

    def targets(self) -> list[Target]:
        out = [Target(c.kind, p, c.colour, c.state) for p, c in self.cells.items()
               if c.kind in OBJECTS and not (c.kind == "door" and c.state == "open")]
        out += [Target("frontier", p) for p in self.frontier()]
        return sorted(out, key=lambda t: (t.kind, t.pos))

    def route(self, target: Target) -> list[str] | None:
        """Shortest turns and steps over known open cells: onto a goal, or to stand
        facing anything else. None if unreachable, [] if already in place."""
        onto = target.kind == "goal"

        def arrived(pos, d):
            return pos == target.pos if onto else self.front(pos, d) == target.pos

        start = (self.pos, self.dir)
        if arrived(*start):
            return []
        prev = {start: None}
        queue = deque([start])
        while queue:
            pos, d = queue.popleft()
            for act, nxt in (("left", (pos, (d - 1) % 4)), ("right", (pos, (d + 1) % 4)),
                             ("forward", (self.front(pos, d), d))):
                if nxt in prev or (act == "forward" and not passable(self.cells.get(nxt[0]))):
                    continue
                prev[nxt] = ((pos, d), act)
                if arrived(*nxt):
                    path, node = [], nxt
                    while prev[node] is not None:
                        node, a = prev[node]
                        path.append(a)
                    return path[::-1]
                queue.append(nxt)
        return None

    def nearest(self, kind: str):
        """(target, route) for the closest reachable target of a kind, or None."""
        best = None
        for t in self.targets():
            if t.kind == kind:
                r = self.route(t)
                if r is not None and (best is None or len(r) < len(best[1])):
                    best = (t, r)
        return best

    def render(self) -> str:
        xs = [p[0] for p in self.cells] + [self.pos[0]]
        ys = [p[1] for p in self.cells] + [self.pos[1]]
        rows = []
        for y in range(min(ys), max(ys) + 1):
            rows.append(" ".join(">v<^"[self.dir] if (x, y) == self.pos
                                 else char(self.cells[(x, y)]) if (x, y) in self.cells else "?"
                                 for x in range(min(xs), max(xs) + 1)))
        return "Your map of this place (north is up; the arrow is you):\n" + "\n".join(rows)
```

- [ ] **Step 4: Run the model-free tests**

Run: `.venv/Scripts/python -m pytest -q tests/test_cognitive_map.py -k "not path_integration and not frontiers_explores"`
Expected: 7 passed. (The two MiniGrid tests pass after Task 2.)

- [ ] **Step 5: Commit**

```bash
git add Executive_Drive/WorldModel/cognitive_map.py tests/test_cognitive_map.py
git commit -m "feat(9b): cognitive map organ (path integration, allocentric map, routes)"
```

---

### Task 2: MiniGrid wrapper, views as text, and the watch window

**Files:**
- Create: `ProvingGround/embodied/__init__.py` (docstring only), `ProvingGround/embodied/grid.py`
- Test: `ProvingGround/tests/test_grid_env.py`

**Interfaces:**
- Consumes: `Cell`, `passable`, `char`, `LEGEND`, `AGENT`, `VIEW_SIZE` from Task 1.
- Produces: `ENVS: dict[str, str]`, `ACTIONS: list[str]`, `View(cells, direction, carrying, mission)` with `.ahead()`, `from_obs(obs) -> View`, `GridEnv(env_id, seed=0, watch=False)` with `reset(episode) -> View`, `step(action) -> (View, float, bool)`, `max_steps`, `close()`, `.env`; `render_view(view) -> str`; `describe_outcome(action, before, after, reward) -> str`.

- [ ] **Step 1: Write the failing tests** (`ProvingGround/tests/test_grid_env.py`)

```python
import numpy as np
import pytest

pytest.importorskip("minigrid")

from Executive_Drive.WorldModel.cognitive_map import DIRS, Cell, passable
from ProvingGround.embodied.grid import ACTIONS, ENVS, GridEnv, describe_outcome, from_obs, render_view


def _obs(cells=(), direction=3, carry=None):
    img = np.zeros((7, 7, 3), dtype=np.uint8)
    img[:, :, 0] = 1                                    # empty
    for (c, r), code in cells:
        img[c, r] = code
    if carry:
        img[3, 6] = carry
    return {"image": img, "direction": direction, "mission": "use the key"}


def _layout(env):
    u = env.env.unwrapped
    return u.grid.encode().tobytes(), tuple(int(v) for v in u.agent_pos)


def test_same_seed_and_episode_give_the_same_layout_and_episodes_differ():
    for env_id in ENVS.values():
        a, b = GridEnv(env_id, seed=3), GridEnv(env_id, seed=3)
        a.reset(2), b.reset(2)
        assert _layout(a) == _layout(b)
        seen = set()
        for k in range(5):
            a.reset(k)
            seen.add(_layout(a))
        assert len(seen) > 1
        a.close(), b.close()


def test_forward_moves_only_into_open_cells():
    env = GridEnv(ENVS["doorkey"], seed=0)
    view = env.reset(0)
    u = env.env.unwrapped
    for a in ["forward", "left", "forward", "forward", "right", "forward"] * 3:
        before, d = tuple(int(v) for v in u.agent_pos), view.direction
        view2, _, done = env.step(a)
        after = tuple(int(v) for v in u.agent_pos)
        if a == "forward" and passable(view.ahead()):
            assert after == (before[0] + DIRS[d][0], before[1] + DIRS[d][1])
        else:
            assert after == before
        view = view2
        if done:
            break
    env.close()


def test_from_obs_reads_doors_and_what_is_carried():
    v = from_obs(_obs([((3, 5), (4, 4, 2))], carry=(5, 4, 0)))
    assert v.ahead() == Cell("door", "yellow", "locked")
    assert v.carrying == Cell("key", "yellow")
    assert from_obs(_obs()).carrying is None


def test_render_view_puts_you_at_the_bottom_middle_facing_up():
    text = render_view(from_obs(_obs([((3, 5), (4, 4, 2))])))
    lines = text.splitlines()
    grid = lines[1:8]
    assert grid[6].split()[3] == "^" and grid[5].split()[3] == "D"
    assert "Colours: D yellow." in text and "You carry nothing." in text


def test_describe_outcome():
    wall = from_obs(_obs([((3, 5), (2, 5, 0))]))
    assert describe_outcome("forward", wall, wall, 0.0) == "You bumped into the wall."
    door = from_obs(_obs([((3, 5), (4, 4, 2))]))
    opened = from_obs(_obs([((3, 5), (4, 4, 0))]))
    assert describe_outcome("toggle", door, opened, 0.0) == "The yellow door is now open."
    key = from_obs(_obs([((3, 5), (5, 4, 0))]))
    held = from_obs(_obs(carry=(5, 4, 0)))
    assert describe_outcome("pickup", key, held, 0.0) == "You picked up the yellow key."
    assert describe_outcome("forward", held, held, 0.9).startswith("You reached the goal")
    assert describe_outcome("left", held, held, 0.0) == "You turned left."


def test_actions():
    assert ACTIONS == ["left", "right", "forward", "pickup", "toggle"]
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_env.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'ProvingGround.embodied'`

- [ ] **Step 3: Implement** `ProvingGround/embodied/__init__.py`

```python
"""Embodied tasks for the Proving Ground (Phase 9b): MiniGrid gridworlds."""
```

and `ProvingGround/embodied/grid.py`:

```python
"""MiniGrid for the Proving Ground (Phase 9b): a seeded environment wrapper and
what a contestant may see of it.

A View is the agent's own 7x7 egocentric view (self at the bottom middle, facing
up), its facing direction, what it carries and the mission. The true position is
never in a View. MiniGrid's encoding is copied here so views render without the
package; GridEnv imports it lazily. watch=True opens MiniGrid's own window."""
from __future__ import annotations

from dataclasses import dataclass

from Core.config import setting
from Executive_Drive.WorldModel.cognitive_map import AGENT, LEGEND, VIEW_SIZE, Cell, char, passable

WATCH_FPS = setting("ALPHA_GRID_WATCH_FPS", 4, "Frames per second of the MiniGrid watch window.")

ENVS = {"empty": "MiniGrid-Empty-Random-6x6-v0",
        "doorkey": "MiniGrid-DoorKey-5x5-v0",
        "multiroom": "MiniGrid-MultiRoom-N2-S4-v0"}
ACTIONS = ["left", "right", "forward", "pickup", "toggle"]
_ACTION_ID = {"left": 0, "right": 1, "forward": 2, "pickup": 3, "toggle": 5}
KINDS = ["unseen", "empty", "wall", "floor", "door", "key", "ball", "box", "goal", "lava", "agent"]
COLOURS = ["red", "green", "blue", "purple", "yellow", "grey"]
DOOR_STATES = ["open", "closed", "locked"]
CARRIABLE = ("key", "ball", "box")


@dataclass(frozen=True)
class View:
    cells: tuple              # cells[col][row], VIEW_SIZE x VIEW_SIZE
    direction: int            # 0 east, 1 south, 2 west, 3 north
    carrying: Cell | None
    mission: str

    def ahead(self) -> Cell:
        return self.cells[AGENT[0]][AGENT[1] - 1]


def _cell(code) -> Cell:
    kind = KINDS[int(code[0])]
    if kind in ("unseen", "empty", "wall", "agent"):
        return Cell(kind)
    return Cell(kind, COLOURS[int(code[1])], DOOR_STATES[int(code[2])] if kind == "door" else "")


def from_obs(obs) -> View:
    img = obs["image"]
    cells = tuple(tuple(_cell(img[c][r]) for r in range(VIEW_SIZE)) for c in range(VIEW_SIZE))
    own = cells[AGENT[0]][AGENT[1]]
    return View(cells, int(obs["direction"]), own if own.kind in CARRIABLE else None, str(obs["mission"]))


class GridEnv:
    def __init__(self, env_id: str, seed: int = 0, watch: bool = False):
        import gymnasium as gym
        import minigrid  # noqa: F401  (registers the environments)
        kw = {"render_mode": "human"} if watch else {}
        self.env = gym.make(env_id, **kw)
        if watch:
            self.env.unwrapped.metadata["render_fps"] = WATCH_FPS
        self.env_id, self.seed = env_id, seed

    @property
    def max_steps(self) -> int:
        return int(self.env.unwrapped.max_steps)

    def reset(self, episode: int) -> View:
        obs, _ = self.env.reset(seed=self.seed * 1000 + episode)
        return from_obs(obs)

    def step(self, action: str) -> tuple[View, float, bool]:
        obs, reward, terminated, truncated, _ = self.env.step(_ACTION_ID[action])
        return from_obs(obs), float(reward), bool(terminated or truncated)

    def close(self) -> None:
        self.env.close()


def _name(cell) -> str:
    if cell is None or cell.kind == "unseen":
        return "something"
    if cell.kind == "wall":
        return "the wall"
    if cell.kind == "door":
        return f"the {cell.state} {cell.colour} door"
    return f"the {cell.colour} {cell.kind}".replace("  ", " ")


def render_view(view: View) -> str:
    rows = [" ".join("^" if (c, r) == AGENT else char(view.cells[c][r]) for c in range(VIEW_SIZE))
            for r in range(VIEW_SIZE)]
    coloured = sorted({f"{char(cell)} {cell.colour}" for c, col in enumerate(view.cells)
                       for r, cell in enumerate(col)
                       if (c, r) != AGENT and cell.kind in ("door", "key", "ball", "box")})
    lines = ["Your view (you are ^ at the bottom middle, facing up; the rows above you are ahead):",
             *rows, LEGEND]
    if coloured:
        lines.append(f"Colours: {', '.join(coloured)}.")
    lines.append(f"You carry a {view.carrying.colour} {view.carrying.kind}." if view.carrying
                 else "You carry nothing.")
    return "\n".join(lines)


def describe_outcome(action: str, before: View, after: View, reward: float) -> str:
    """What happened, in words, for the chat contestants."""
    if reward > 0:
        return f"You reached the goal. Reward {reward:.2f}."
    if action in ("left", "right"):
        return f"You turned {action}."
    if action == "forward":
        return "You moved forward." if passable(before.ahead()) else f"You bumped into {_name(before.ahead())}."
    if action == "pickup":
        if after.carrying is not None and after.carrying != before.carrying:
            return f"You picked up {_name(after.carrying)}."
        return "There was nothing to pick up."
    b, a = before.ahead(), after.ahead()
    if b.kind == "door" and a.kind == "door" and a.state != b.state:
        return f"The {b.colour} door is now {a.state}."
    return "Nothing happened."
```

- [ ] **Step 4: Run the tests (and Task 1's MiniGrid tests)**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_env.py tests/test_cognitive_map.py`
Expected: all pass. If `test_path_integration...` fails, compare `CognitiveMap._world` with the verified geometry in Global Constraints before changing anything else.

- [ ] **Step 5: Settings and commit**

Run: `.venv/Scripts/python -m Core.config example` then `.venv/Scripts/python -m Core.config sync`

```bash
git add ProvingGround/embodied/ ProvingGround/tests/test_grid_env.py .env .env.example
git commit -m "feat(9b): MiniGrid wrapper, text views, watch window"
```

---

### Task 3: Organ contestants (map organs, raw organs, random walker)

**Files:**
- Create: `ProvingGround/embodied/contestants.py`
- Test: `ProvingGround/tests/test_grid_contestants.py`

**Interfaces:**
- Consumes: Task 1 (`CognitiveMap`, `Target`), Task 2 (`GridEnv`, `ENVS`, `ACTIONS`, `render_view`), 9a `TEMP_MIN`, `TEMP_MAX`, `HABIT_WEIGHT`, `load_temperament` from `ProvingGround.cognition.contestants`, `ValueSystem`, `ProceduralMemory`, `HabitOverride`.
- Produces: contestant protocol `begin_episode(view)`, `act(view) -> str`, `feedback(action, view, reward, done)`, `end_episode()`, `close()`, `invalid: int`, `name: str`; `play_episode(env, contestant, episode) -> {"solved": bool, "reward": float, "steps": int}`; `MapOrganContestant(temperament, seed=0)` with `.map`, `.organs`, `.option`, `state() -> str`, `gut_feeling() -> str`; `RawOrganContestant(temperament, seed=0)`; `RandomWalker(seed=0)`; `TERMINAL = "end"`; settings `GAMMA`, `STEP_COST`.

- [ ] **Step 1: Write the failing tests** (`ProvingGround/tests/test_grid_contestants.py`)

```python
import random

import pytest

pytest.importorskip("minigrid")

from ProvingGround.embodied.contestants import (MapOrganContestant, RandomWalker, RawOrganContestant,
                                                play_episode)
from ProvingGround.embodied.grid import ACTIONS, ENVS, GridEnv
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


def _play(name, contestant, episodes, seed=0):
    env = GridEnv(ENVS[name], seed=seed)
    try:
        return [play_episode(env, contestant, k) for k in range(episodes)]
    finally:
        env.close()
        contestant.close()


def _mean(eps, key="reward"):
    return sum(float(e[key]) for e in eps) / len(eps)


def test_random_walker_plays_to_the_end():
    eps = _play("empty", RandomWalker(0), 3)
    assert all(0 < e["steps"] <= 144 and 0.0 <= e["reward"] <= 1.0 for e in eps)
    assert eps == _play("empty", RandomWalker(0), 3)


@pytest.mark.parametrize("name,floor", [("empty", 0.9), ("doorkey", 0.9), ("multiroom", 0.7)])
def test_map_organs_solve_the_environments(name, floor):
    assert _mean(_play(name, MapOrganContestant(TEMP, 0), 10), "solved") >= floor


def test_map_organs_beat_random_and_raw_organs_on_doorkey():
    m = _mean(_play("doorkey", MapOrganContestant(TEMP, 0), 10))
    assert m > _mean(_play("doorkey", RandomWalker(0), 10))
    assert m > _mean(_play("doorkey", RawOrganContestant(TEMP, 0), 10))


def test_map_organs_learn_the_goal_is_worth_going_to():
    c = MapOrganContestant(TEMP, 0)
    env = GridEnv(ENVS["empty"], seed=0)
    for k in range(10):
        play_episode(env, c, k)
    s = "carry nothing; doors none; goal seen"
    assert c.organs.value.q(s, "goal") > c.organs.value.q(s, "frontier")
    env.close(), c.close()


def test_map_organs_improve_on_doorkey():
    slopes = []
    for seed in range(3):
        eps = _play("doorkey", MapOrganContestant(TEMP, seed), 20, seed=seed)
        slopes.append(_mean(eps[-5:]) - _mean(eps[:5]))
    assert sum(slopes) / len(slopes) > 0


def test_the_map_stays_true_when_someone_else_picks_the_actions():
    c, env, rng = MapOrganContestant(TEMP, 0), GridEnv(ENVS["doorkey"], seed=0), random.Random(2)
    view = env.reset(0)
    u = env.env.unwrapped
    start = tuple(int(v) for v in u.agent_pos)
    c.begin_episode(view)
    for _ in range(60):
        c.act(view)                                   # the organ's suggestion, ignored
        a = rng.choice(ACTIONS)
        view, r, done = env.step(a)
        c.feedback(a, view, r, done)
        if done:
            break
        assert c.map.pos == (int(u.agent_pos[0]) - start[0], int(u.agent_pos[1]) - start[1])
    env.close(), c.close()


def test_raw_organs_play_without_error():
    eps = _play("empty", RawOrganContestant(TEMP, 0), 3)
    assert len(eps) == 3
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_contestants.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'ProvingGround.embodied.contestants'`

- [ ] **Step 3: Implement** `ProvingGround/embodied/contestants.py` (organ part; Task 4 appends the chat contestants)

```python
"""Who plays a gridworld (Phase 9b): Alpha's organs with the cognitive map,
the organs without it, a random walker, the bare model and the full mind.

Protocol: begin_episode(view), act(view) -> action, feedback(action, view,
reward, done), end_episode(), close(); `invalid` counts unparseable answers."""
from __future__ import annotations

import hashlib
import os
import random
import shutil
import tempfile
from dataclasses import dataclass

from Core.config import setting
from Executive_Drive.WorldModel.cognitive_map import CognitiveMap, Target
from Executive_Drive.WorldModel.value import ValueSystem
from ProvingGround.cognition.contestants import HABIT_WEIGHT, TEMP_MAX, TEMP_MIN

from .grid import ACTIONS, render_view

GAMMA = setting("ALPHA_GRID_GAMMA", 0.9, "Discount on future reward between subgoals in the grid tier.")
STEP_COST = setting("ALPHA_GRID_STEP_COST", 0.01, "Cost per step the grid organs learn from (time is effort).")
TERMINAL = "end"
INTERACT = {"key": "pickup", "ball": "pickup", "box": "pickup", "door": "toggle"}
MAX_OPTION_TRIES = 8


class _Organs:
    """Value (TD, volatility-adaptive) + habits + habit override, with Alpha's
    temperament: exploration from Openness, gains and losses weighted."""

    def __init__(self, temperament, seed: int, gamma: float):
        from Executive_Drive.Agency.override import HabitOverride
        from Memory_Drive.GraphMemory import GraphMemory
        from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
        from Memory_Drive.Procedural.procedural import ProceduralMemory
        self.t, self.rng = temperament, random.Random(seed)
        self.value = ValueSystem(alpha=temperament.learning_rate, gamma=gamma)
        self.override = HabitOverride()
        self._tmp = tempfile.mkdtemp(prefix="grid_organs_")
        self.memory = GraphMemory(os.path.join(self._tmp, "habits.sqlite"), embedder=HashingEmbedder())
        self.habit = ProceduralMemory(self.memory)
        self.temperature = TEMP_MIN + temperament.exploration * (TEMP_MAX - TEMP_MIN)

    def choose(self, state: str, options: list[str]) -> str:
        bonus = {a: HABIT_WEIGHT * self.habit.bias(state, a) * self.override.gate(state, a) for a in options}
        return self.value.choose(state, options, self.temperature, self.rng, bonus)

    def learn(self, state: str, action: str, reward: float, next_state: str) -> float:
        r = reward * (self.t.reward_sensitivity if reward > 0 else self.t.threat_sensitivity)
        rpe = self.value.update(state, action, r, next_state)
        self.habit.reinforce(state, action, r)
        self.override.observe(state, action, rpe)
        return rpe

    def close(self) -> None:
        try:
            self.memory.close()
        finally:
            shutil.rmtree(self._tmp, ignore_errors=True)


@dataclass
class _Option:
    state: str
    kind: str
    target: Target
    reward: float = 0.0
    steps: int = 0
    used: bool = False


class MapOrganContestant:
    """The cognitive map holds this episode's place; the value system chooses
    subgoals (goal, key, door, unexplored space) and learns their worth across
    episodes: the schema (Tse et al., 2007), over options (Botvinick et al., 2009)."""
    name = "map_organs"

    def __init__(self, temperament, seed: int = 0):
        self.organs = _Organs(temperament, seed, GAMMA)
        self.map = CognitiveMap()
        self.option: _Option | None = None
        self.planned = "left"
        self.invalid = 0

    def begin_episode(self, view) -> None:
        self.map.clear()
        self.map.observe(view)
        self.option = None

    def state(self) -> str:
        doors = sorted({c.state for c in self.map.cells.values() if c.kind == "door"})
        goal = any(c.kind == "goal" for c in self.map.cells.values())
        carry = self.map.carrying.kind if self.map.carrying else "nothing"
        return f"carry {carry}; doors {','.join(doors) or 'none'}; goal {'seen' if goal else 'unseen'}"

    def _options(self) -> dict:
        out = {}
        for kind in sorted({t.kind for t in self.map.targets()}):
            best = self.map.nearest(kind)
            if best is not None:
                out[kind] = best
        return out

    def _resolved(self, o: _Option) -> bool:
        cell = self.map.cells.get(o.target.pos)
        if o.kind == "frontier":
            return cell is not None
        if o.kind in INTERACT:
            return o.used or cell is None or cell.kind != o.kind
        return False                                   # the goal: arriving ends the episode

    def _next_action(self, o: _Option) -> str | None:
        if self._resolved(o):
            return None
        route = self.map.route(o.target)
        if route is None:
            return None
        return route[0] if route else INTERACT.get(o.kind)

    def _start(self) -> bool:
        opts = self._options()
        if not opts:
            return False
        s = self.state()
        kind = self.organs.choose(s, list(opts))
        self.option = _Option(s, kind, opts[kind][0])
        return True

    def _finish(self, next_state: str) -> None:
        o, self.option = self.option, None
        self.organs.learn(o.state, o.kind, o.reward - STEP_COST * o.steps, next_state)

    def act(self, view) -> str:
        self.planned = "left"                          # nothing known to go to: look around
        for _ in range(MAX_OPTION_TRIES):
            if self.option is None and not self._start():
                break
            a = self._next_action(self.option)
            if a is not None:
                self.planned = a
                break
            self._finish(self.state())
        return self.planned

    def feedback(self, action, view, reward, done) -> None:
        o = self.option
        if o is not None:
            if action == INTERACT.get(o.kind) and self.map.front() == o.target.pos:
                o.used = True
            o.reward += reward
            o.steps += 1
        self.map.note_action(action)
        self.map.observe(view)
        if done and self.option is not None:
            self._finish(TERMINAL)

    def end_episode(self) -> None:
        self.option = None

    def gut_feeling(self) -> str:
        o = self.option
        if o is None:
            return "Your sense of place has no goal yet: look around."
        what = {"frontier": "unexplored space", "goal": "the goal"}.get(
            o.kind, f"the {o.target.colour} {o.kind}".replace("  ", " "))
        return f"Your sense of place says: go to {what}; next step: {self.planned}."

    def close(self) -> None:
        self.organs.close()


class RawOrganContestant:
    """The same organs without a map: TD over single actions keyed on the raw view.
    The baseline for what the cognitive map adds."""
    name = "raw_organs"

    def __init__(self, temperament, seed: int = 0):
        self.organs = _Organs(temperament, seed, GAMMA)
        self.invalid = 0
        self._s = TERMINAL

    @staticmethod
    def _state(view) -> str:
        return "view " + hashlib.sha1(f"{view.direction}|{render_view(view)}".encode()).hexdigest()[:12]

    def begin_episode(self, view) -> None:
        self._s = self._state(view)

    def act(self, view) -> str:
        return self.organs.choose(self._s, ACTIONS)

    def feedback(self, action, view, reward, done) -> None:
        nxt = TERMINAL if done else self._state(view)
        self.organs.learn(self._s, action, reward - STEP_COST, nxt)
        self._s = nxt

    def end_episode(self) -> None:
        pass

    def close(self) -> None:
        self.organs.close()


class RandomWalker:
    """Uniform over the five actions: the floor every contestant must beat."""
    name = "random"

    def __init__(self, seed: int = 0):
        self.rng, self.invalid = random.Random(seed), 0

    def begin_episode(self, view) -> None:
        pass

    def act(self, view) -> str:
        return self.rng.choice(ACTIONS)

    def feedback(self, action, view, reward, done) -> None:
        pass

    def end_episode(self) -> None:
        pass

    def close(self) -> None:
        pass


def play_episode(env, contestant, episode: int) -> dict:
    """One episode to the end (success or MiniGrid's step limit)."""
    view = env.reset(episode)
    contestant.begin_episode(view)
    total, steps, done = 0.0, 0, False
    while not done:
        action = contestant.act(view)
        view, reward, done = env.step(action)
        steps += 1
        total += reward
        contestant.feedback(action, view, reward, done)
    contestant.end_episode()
    return {"solved": total > 0, "reward": total, "steps": steps}
```

- [ ] **Step 4: Run the tests**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_contestants.py`
Expected: all pass. If a threshold test fails, find out why before touching the number (print per-episode `solved/steps` and the chosen options); lower a threshold only when the behaviour is right and the number was the guess. Record any change in the spec.

- [ ] **Step 5: Settings and commit**

Run: `.venv/Scripts/python -m Core.config example` then `.venv/Scripts/python -m Core.config sync`

```bash
git add ProvingGround/embodied/contestants.py ProvingGround/tests/test_grid_contestants.py .env .env.example
git commit -m "feat(9b): map organs, raw organs and random walker contestants"
```

---

### Task 4: Chat contestants (bare model, full mind) and their prompts

**Files:**
- Create: `System_MSG/grid.yaml`
- Modify: `ProvingGround/cognition/contestants.py` (extract `MindSandbox` from `MindContestant`)
- Modify: `ProvingGround/embodied/contestants.py` (append `GridChatContestant`, `GridMindContestant`)
- Test: `ProvingGround/tests/test_grid_chat.py`

**Interfaces:**
- Consumes: Task 2 (`render_view`, `describe_outcome`, `ACTIONS`), Task 3 (`MapOrganContestant`), 9a `parse_choice`, `CHAT_WINDOW`, `CHAT_MAX_TOKENS`.
- Produces: `MindSandbox(seed, adapter_factory=None)` with `.adapter`, `turn(text) -> str`, `close()`; `GridChatContestant(llm, seed=0)`; `GridMindContestant(temperament, seed=0, adapter_factory=None)` with `.organs` (a `MapOrganContestant`). System messages `grid/instructions` (`$mission`) and `grid/mind_turn` (`$map`, `$feeling`).

- [ ] **Step 1: Write the failing tests** (`ProvingGround/tests/test_grid_chat.py`)

```python
import os

import pytest

pytest.importorskip("minigrid")

from Core.system_msg import msg
from ProvingGround.embodied.contestants import GridChatContestant, GridMindContestant, play_episode
from ProvingGround.embodied.grid import ENVS, GridEnv
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def chat(self, messages, **kw):
        self.calls.append(messages)
        return self.reply


class FakeAdapter:
    def __init__(self, reply):
        self.reply, self.turns, self.closed = reply, [], False

    def turn(self, text):
        self.turns.append(text)
        return type("R", (), {"reply": self.reply})()

    def close(self):
        self.closed = True


def test_bare_model_gets_the_rules_and_its_view_and_its_answer_is_used():
    llm = FakeLLM("forward")
    c = GridChatContestant(llm, seed=0)
    env = GridEnv(ENVS["empty"], seed=0)
    play_episode(env, c, 0)
    system = llm.calls[0][0]
    assert system["role"] == "system" and "get to the green goal square" in system["content"]
    assert msg("grid/instructions").split("$")[0] in system["content"]
    assert "Your view" in llm.calls[0][-1]["content"]
    assert c.invalid == 0
    assert max(len(m) for m in llm.calls) <= 2 + 40
    env.close()


def test_an_unparseable_answer_is_counted_and_replaced():
    c = GridChatContestant(FakeLLM("I am not sure what to do here at all, honestly, it is hard"), seed=0)
    env = GridEnv(ENVS["empty"], seed=0)
    eps = play_episode(env, c, 0)
    assert c.invalid == eps["steps"]
    env.close()


def test_full_mind_sees_its_map_and_gut_and_falls_back_on_the_organs():
    adapters = []

    def factory(name, state_dir):
        adapters.append(FakeAdapter("hmm, let me think about the whole situation for a while first"))
        return adapters[-1]

    before = os.environ.get("ALPHA_STATE_DIR")
    c = GridMindContestant(TEMP, seed=0, adapter_factory=factory)
    env = GridEnv(ENVS["empty"], seed=0)
    eps = play_episode(env, c, 0)
    text = adapters[0].turns[0]
    assert "get to the green goal square" in text
    assert "Your map of this place" in text and "Your sense of place" in text
    assert c.invalid == eps["steps"]
    assert eps["solved"]                       # the organs' suggestion carried it
    c.close()
    env.close()
    assert adapters[0].closed and os.environ.get("ALPHA_STATE_DIR") == before
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_chat.py`
Expected: FAIL with `ImportError: cannot import name 'GridChatContestant'`

- [ ] **Step 3: Add the prompts** `System_MSG/grid.yaml`

```yaml
# System messages: grid
# Every fixed instruction Alpha sends its language cortex lives in System_MSG/.
# Edit `text` to change how Alpha is instructed (takes effect on restart).
# $name placeholders are filled by the code listed under used_by.

instructions:
  description: "Rules of a gridworld episode for the chat contestants (Phase 9b)."
  used_by: [ProvingGround/embodied/contestants.py]
  placeholders: [mission]
  text: |-
    You are in a small grid world, seen through your own eyes: each turn you get the 7 by 7 cells around you, with you at the bottom middle facing up. Your mission: $mission.
    Each turn choose exactly one action: left (turn left), right (turn right), forward (step one cell ahead), pickup (pick up the object right in front of you), toggle (open the door right in front of you; a locked door needs the key of its colour, carried).
    Walls and closed doors block you. Reaching the goal ends the episode; fewer steps score more.
    Answer with the action word only.

mind_turn:
  description: "The full mind's extra context each grid step: its remembered map and its organs' suggestion."
  used_by: [ProvingGround/embodied/contestants.py]
  placeholders: [feeling, map]
  text: |-
    $map
    $feeling
    Answer with one action word: left, right, forward, pickup or toggle.
```

- [ ] **Step 4: Extract `MindSandbox`** in `ProvingGround/cognition/contestants.py`: move the body of `MindContestant.__init__` that builds the sandbox (temp dir, saved env vars, empty web fixture, env update, adapter) and the env-restoring part of `close()` into:

```python
class MindSandbox:
    """A full Brain in a throwaway state dir (temp state and library, empty web
    fixture, seeded identity); close() restores the environment and deletes it."""

    def __init__(self, seed: int = 0, adapter_factory=None):
        from ProvingGround.configs import make_adapter
        self._dir = tempfile.mkdtemp(prefix="cog_mind_")
        self._prev = {k: os.environ.get(k) for k in
                      ("ALPHA_STATE_DIR", "ALPHA_LIBRARY_DIR", "ALPHA_LOOKUP_FIXTURE", "ALPHA_IDENTITY_SEED")}
        fixture = os.path.join(self._dir, "web_fixture.json")
        with open(fixture, "w", encoding="utf-8") as f:
            json.dump({"pages": []}, f)
        os.environ.update({"ALPHA_STATE_DIR": self._dir,
                           "ALPHA_LIBRARY_DIR": os.path.join(self._dir, "library"),
                           "ALPHA_LOOKUP_FIXTURE": fixture, "ALPHA_IDENTITY_SEED": str(seed)})
        self.adapter = (adapter_factory or make_adapter)("full", self._dir)

    def turn(self, text: str) -> str:
        return self.adapter.turn(text).reply

    def close(self) -> None:
        try:
            self.adapter.close()
        finally:
            for k, v in self._prev.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            shutil.rmtree(self._dir, ignore_errors=True)
```

`MindContestant.__init__` becomes `self.organs = OrganContestant(temperament, seed); self.rng = random.Random(seed); self.invalid = 0; self.sandbox = MindSandbox(seed, adapter_factory); self.adapter = self.sandbox.adapter`; `choose` calls `self.sandbox.turn(...)`; `close()` is `try: self.sandbox.close() finally: self.organs.close()`. Run `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_cog_contestants.py ProvingGround/tests/test_cog_tier.py`: must still pass.

- [ ] **Step 5: Append the chat contestants** to `ProvingGround/embodied/contestants.py` (add imports `from Core.system_msg import render`, `from ProvingGround.cognition.contestants import CHAT_MAX_TOKENS, CHAT_WINDOW, MindSandbox, parse_choice` and `from .grid import describe_outcome`)

```python
_ACTION_LIST = "Actions: " + ", ".join(ACTIONS) + "."


class GridChatContestant:
    """The cortex alone: the rules, then one chat turn per step with what just
    happened and what it sees now."""
    name = "bare_llm"

    def __init__(self, llm, seed: int = 0):
        self.llm, self.rng, self.invalid = llm, random.Random(seed), 0

    def begin_episode(self, view) -> None:
        self.system = {"role": "system", "content": render("grid/instructions", mission=view.mission)}
        self.history: list[dict] = []
        self._last, self._view = None, view

    def act(self, view) -> str:
        self._view = view
        text = "\n".join(p for p in (self._last, render_view(view), _ACTION_LIST) if p)
        user = {"role": "user", "content": text}
        reply = self.llm.chat([self.system, *self.history[-CHAT_WINDOW:], user],
                              max_tokens=CHAT_MAX_TOKENS, temperature=0.2) or ""
        self.history += [user, {"role": "assistant", "content": reply}]
        choice = parse_choice(reply, ACTIONS)
        if choice is None:
            self.invalid += 1
            choice = self.rng.choice(ACTIONS)
        return choice

    def feedback(self, action, view, reward, done) -> None:
        self._last = describe_outcome(action, self._view, view, reward)

    def end_episode(self) -> None:
        pass

    def close(self) -> None:
        pass


class GridMindContestant:
    """The full mind in a sandbox, over chat, with its cognitive map and its
    organs' suggested next step in view; the organs map and learn from every step
    whatever the mind chose. One mind for all episodes, so it can remember them."""
    name = "full"

    def __init__(self, temperament, seed: int = 0, adapter_factory=None):
        self.organs = MapOrganContestant(temperament, seed)
        self.sandbox = MindSandbox(seed, adapter_factory)
        self.rng, self.invalid = random.Random(seed), 0

    def begin_episode(self, view) -> None:
        self.organs.begin_episode(view)
        self._intro = render("grid/instructions", mission=view.mission)
        self._last, self._view = None, view

    def act(self, view) -> str:
        self._view = view
        suggestion = self.organs.act(view)
        turn = render("grid/mind_turn", map=self.organs.map.render(), feeling=self.organs.gut_feeling())
        parts = [p for p in (self._intro, self._last, render_view(view), turn) if p]
        self._intro = None
        choice = parse_choice(self.sandbox.turn("\n".join(parts)), ACTIONS)
        if choice is None:
            self.invalid += 1
            choice = suggestion                      # fall back on the sense of place
        return choice

    def feedback(self, action, view, reward, done) -> None:
        self._last = describe_outcome(action, self._view, view, reward)
        self.organs.feedback(action, view, reward, done)

    def end_episode(self) -> None:
        self.organs.end_episode()

    def close(self) -> None:
        try:
            self.sandbox.close()
        finally:
            self.organs.close()
```

- [ ] **Step 6: Run the tests (incl. the System_MSG guard)**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_chat.py Core/tests/test_system_msg.py ProvingGround/tests/test_cog_contestants.py`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add System_MSG/grid.yaml ProvingGround/cognition/contestants.py ProvingGround/embodied/contestants.py ProvingGround/tests/test_grid_chat.py
git commit -m "feat(9b): bare-model and full-mind grid contestants; MindSandbox"
```

---

### Task 5: The `grid` tier, CLI (with `--watch`), console, README

**Files:**
- Create: `ProvingGround/embodied/tier.py`
- Modify: `ProvingGround/__main__.py` (tier choice, `--envs`, `--episodes`, `--watch`, grid branch)
- Modify: `Interface/WebUI/console.py` (`grid` tier, `_launch_grid`), `Interface/WebUI/templates/console.html` (option)
- Modify: `README.md` (9b row in the phase table; `--tier grid` usage)
- Test: `ProvingGround/tests/test_grid_tier.py`

**Interfaces:**
- Consumes: Tasks 2-4; `ResultStore` (`start_run(tier, trials, configs, notes=)`, `add_result(run_id, scenario, check, config, trial, outcome, value, latency, extra)`, `set_model`, `finish_run`), `load_temperament`.
- Produces: `GRID_CONFIGS`, `CHAT_CONFIGS`, `CHECKS = ["beats_random", "improves"]`, `n_episodes(cfg, episodes=None)`, `metrics(eps) -> dict`, `checks_for(m, floor) -> list[(name, ok, value)]`, `default_factory(cfg, seed)`, `run_grid_tier(store, *, configs=None, envs=None, seed=0, episodes=None, progress=None, notes="", contestant_factory=None, model_id_fn=None, watch=False) -> int`.

- [ ] **Step 1: Write the failing tests** (`ProvingGround/tests/test_grid_tier.py`)

```python
import pytest

pytest.importorskip("minigrid")

from ProvingGround.embodied.contestants import MapOrganContestant, RandomWalker
from ProvingGround.embodied.tier import checks_for, metrics, run_grid_tier
from ProvingGround.store import ResultStore
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


def factory(config, seed):
    if config == "map_organs":
        return MapOrganContestant(TEMP, seed)
    if config == "boom":
        raise RuntimeError("no cortex")
    return RandomWalker(seed)


def test_metrics_and_the_ceiling_rule():
    eps = [{"solved": True, "reward": r, "steps": 5} for r in (0.5, 0.5, 0.5, 0.5, 0.5, 0.9, 0.9, 0.9, 0.9, 0.9)]
    m = metrics(eps)
    assert m["first5"] == 0.5 and m["last5"] == 0.9 and abs(m["slope"] - 0.4) < 1e-9
    assert m["success_rate"] == 1.0 and m["total_steps"] == 50
    flat = metrics([{"solved": True, "reward": 0.9, "steps": 5}] * 10)
    assert dict((n, ok) for n, ok, _ in checks_for(flat, 0.1))["improves"]          # at ceiling
    stuck = metrics([{"solved": False, "reward": 0.0, "steps": 5}] * 10)
    assert not dict((n, ok) for n, ok, _ in checks_for(stuck, 0.0))["improves"]
    assert not dict((n, ok) for n, ok, _ in checks_for(stuck, 0.0))["beats_random"]


def test_every_env_and_contestant_is_scored_into_the_store(tmp_path):
    store = ResultStore(str(tmp_path / "r.sqlite"))
    events = []
    rid = run_grid_tier(store, configs=["map_organs", "random", "boom"], envs=["empty"], episodes=3,
                        contestant_factory=factory, progress=events.append, model_id_fn=lambda: "fake")
    rows = store.results(rid)
    by = {(r["scenario"], r["check_name"], r["config"]): r["outcome"] for r in rows}
    assert by[("empty", "beats_random", "map_organs")] in ("pass", "fail")
    assert by[("empty", "improves", "map_organs")] in ("pass", "fail")
    assert by[("empty", "floor", "random")] == "skip"
    assert by[("empty", "beats_random", "boom")] == "error"
    assert by[("empty", "improves", "boom")] == "error"
    assert len(events) == 3 and events[-1]["done"] == 3
    run = store.run(rid)
    assert run["tier"] == "grid" and run["finished"]


def test_unknown_env_is_refused(tmp_path):
    with pytest.raises(ValueError):
        run_grid_tier(ResultStore(str(tmp_path / "r.sqlite")), envs=["fourrooms"], contestant_factory=factory)
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_tier.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'ProvingGround.embodied.tier'`

- [ ] **Step 3: Implement** `ProvingGround/embodied/tier.py`

```python
"""The `grid` tier (Phase 9b): every MiniGrid environment x contestant for many
seeded episodes (the same layouts for everyone), scored on beating a random
walker on those layouts and on improving from the first episodes to the last."""
from __future__ import annotations

import logging

from Core.config import setting

from .contestants import (GridChatContestant, GridMindContestant, MapOrganContestant, RandomWalker,
                          RawOrganContestant, play_episode)
from .grid import ENVS, GridEnv

EPISODES = setting("ALPHA_GRID_EPISODES", 20, "Episodes per environment for the organ contestants.")
CHAT_EPISODES = setting("ALPHA_GRID_CHAT_EPISODES", 10,
                        "Episodes per environment for the chat contestants (one cortex call per step).")
IMPROVE_MARGIN = setting("ALPHA_GRID_IMPROVE_MARGIN", 0.05,
                         "Last-5 minus first-5 mean reward that counts as improving.")
CEILING = setting("ALPHA_GRID_CEILING", 0.9, "Last-5 success rate that counts as already at ceiling.")

GRID_CONFIGS = ["map_organs", "raw_organs", "random", "bare_llm", "full"]
CHAT_CONFIGS = ("bare_llm", "full")
CHECKS = ["beats_random", "improves"]
WINDOW = 5

log = logging.getLogger("alpha.grid")


def _mean(xs) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def n_episodes(cfg: str, episodes: int | None = None) -> int:
    return episodes or (CHAT_EPISODES if cfg in CHAT_CONFIGS else EPISODES)


def metrics(eps: list[dict]) -> dict:
    k = min(WINDOW, len(eps))
    rewards = [float(e["reward"]) for e in eps]
    solved = [1.0 if e["solved"] else 0.0 for e in eps]
    first, last = _mean(rewards[:k]), _mean(rewards[-k:]) if k else 0.0
    return {"episodes": len(eps), "success_rate": _mean(solved), "mean_reward": _mean(rewards),
            "first5": first, "last5": last, "slope": last - first,
            "last5_success": _mean(solved[-k:]) if k else 0.0,
            "total_steps": sum(int(e["steps"]) for e in eps), "rewards": rewards}


def checks_for(m: dict, floor: float) -> list[tuple[str, bool, float]]:
    return [("beats_random", m["mean_reward"] > floor, m["mean_reward"]),
            ("improves", m["slope"] >= IMPROVE_MARGIN or m["last5_success"] >= CEILING, m["slope"])]


def default_factory(cfg: str, seed: int):
    from ProvingGround.cognition.contestants import load_temperament
    if cfg == "map_organs":
        return MapOrganContestant(load_temperament(seed), seed)
    if cfg == "raw_organs":
        return RawOrganContestant(load_temperament(seed), seed)
    if cfg == "random":
        return RandomWalker(seed)
    if cfg == "bare_llm":
        from Core import Alpha
        return GridChatContestant(Alpha.get_local_llm(), seed)
    if cfg == "full":
        return GridMindContestant(load_temperament(seed), seed)
    raise ValueError(f"unknown grid contestant {cfg!r}")


def _play(env_name: str, contestant, episodes: int, seed: int, watch: bool = False) -> list[dict]:
    env = GridEnv(ENVS[env_name], seed, watch=watch)
    try:
        return [play_episode(env, contestant, k) for k in range(episodes)]
    finally:
        env.close()


def _model_id(configs) -> str:
    if not any(c in CHAT_CONFIGS for c in configs):
        return "organs-only"
    from ..configs import cortex_model_id
    return cortex_model_id()


def _play_one(store, run_id, factory, env_name, cfg, seed, episodes, floor_rewards, watch) -> dict:
    """One environment x contestant into the store. Never raises."""
    counts = {"pass": 0, "fail": 0, "error": 0, "skip": 0}
    n = n_episodes(cfg, episodes)
    try:
        contestant = factory(cfg, seed)
        try:
            eps = _play(env_name, contestant, n, seed, watch)
        finally:
            contestant.close()
        m = {**metrics(eps), "invalid": getattr(contestant, "invalid", 0)}
        if cfg == "random":
            store.add_result(run_id, env_name, "floor", cfg, 0, "skip", m["mean_reward"], 0.0, {"detail": m})
            counts["skip"] += 1
            return counts
        floor = _mean(floor_rewards[:n])
        for name, ok, val in checks_for(m, floor):
            outcome = "pass" if ok else "fail"
            counts[outcome] += 1
            store.add_result(run_id, env_name, name, cfg, 0, outcome, val, 0.0,
                             {"detail": {**m, "random_mean": floor}})
    except Exception as e:
        log.exception("grid %s/%s failed", env_name, cfg)
        for name in (["floor"] if cfg == "random" else CHECKS):
            counts["error"] += 1
            store.add_result(run_id, env_name, name, cfg, 0, "error", None, 0.0,
                             {"detail": f"{type(e).__name__}: {e}"})
    return counts


def run_grid_tier(store, *, configs=None, envs=None, seed: int = 0, episodes: int | None = None,
                  progress=None, notes: str = "", contestant_factory=None, model_id_fn=None,
                  watch: bool = False) -> int:
    configs, envs = list(configs or GRID_CONFIGS), list(envs or ENVS)
    bad = [e for e in envs if e not in ENVS]
    if bad:
        raise ValueError(f"unknown grid environments {bad}; known: {sorted(ENVS)}")
    factory = contestant_factory or default_factory
    run_id = store.start_run("grid", 1, configs, notes=notes)
    longest = max(n_episodes(c, episodes) for c in configs)
    jobs = [(e, c) for e in envs for c in configs]
    floors: dict[str, list[float]] = {}
    for done, (env_name, cfg) in enumerate(jobs, 1):
        if env_name not in floors:      # the random walker on the same layouts: the floor
            floors[env_name] = [e["reward"] for e in _play(env_name, RandomWalker(seed), longest, seed)]
        counts = _play_one(store, run_id, factory, env_name, cfg, seed, episodes, floors[env_name], watch)
        if progress:
            progress({"event": "done", "scenario": env_name, "config": cfg, "trial": 0,
                      "done": done, "total": len(jobs), "run_id": run_id, **counts})
    try:
        store.set_model(run_id, (model_id_fn or (lambda: _model_id(configs)))())
    except Exception:
        pass
    store.finish_run(run_id)
    return run_id
```

- [ ] **Step 4: Run the tier tests**

Run: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_grid_tier.py`
Expected: 3 passed.

- [ ] **Step 5: CLI** in `ProvingGround/__main__.py`
- `choices=["smoke", "full", "pc", "cog", "grid"]`
- add arguments:

```python
    r.add_argument("--envs", default=None, help="grid tier: comma list of empty,doorkey,multiroom")
    r.add_argument("--episodes", type=int, default=None, help="grid tier: episodes per environment")
    r.add_argument("--watch", action="store_true", help="grid tier: show MiniGrid's window while playing")
```

- before the `pc` branch:

```python
    if args.tier == "grid":
        # MiniGrid gridworlds: the cognitive map vs raw organs vs random vs the models (Phase 9b)
        from .embodied.tier import GRID_CONFIGS, run_grid_tier

        def grid_progress(ev):
            print(f"[{ev['done']}/{ev['total']}] {ev['scenario']} {ev['config']}: "
                  f"pass={ev['pass']} fail={ev['fail']} error={ev['error']}", flush=True)
        run_id = run_grid_tier(store, configs=args.configs.split(",") if args.configs else GRID_CONFIGS,
                               envs=args.envs.split(",") if args.envs else None,
                               episodes=args.episodes, progress=grid_progress, notes=args.notes,
                               watch=args.watch)
        print()
        return _report(store, run_id)
```

- update the module docstring usage line: `python -m ProvingGround run --tier grid [--envs empty,doorkey] [--episodes N] [--watch]`.

- [ ] **Step 6: Console** in `Interface/WebUI/console.py`: add `"grid"` to the tier tuple, `if tier == "grid": return _launch_grid(data)`, and

```python
def _launch_grid(data):
    """Phase 9b: MiniGrid, the cognitive map vs raw organs vs random vs the models."""
    from ProvingGround.embodied.grid import ENVS
    from ProvingGround.embodied.tier import GRID_CONFIGS, run_grid_tier
    configs = [c for c in (data.get("configs") or []) if c in GRID_CONFIGS] or GRID_CONFIGS
    envs = [e for e in (data.get("envs") or []) if e in ENVS] or None
    episodes = int(data["episodes"]) if data.get("episodes") else None
    notes = str(data.get("notes") or "")[:200]

    def fn():
        store = _store()
        try:
            return {"run_id": run_grid_tier(store, configs=configs, envs=envs, episodes=episodes,
                                            progress=_progress, notes=notes)}
        finally:
            store.close()

    return _start_job("run", fn, tier="grid", configs=configs, trials=1, fork=None)
```

and in `console.html` add `<option>grid</option>` after `<option>cog</option>`.

- [ ] **Step 7: README**: add a `9b` row after `9a` in the phase table (move **(current)** to it):

`| **9b** | **MiniGrid and the cognitive map** | **(current)** A hippocampus-like **cognitive map** organ (path integration, an allocentric map, shortest routes) and a Proving Ground tier (`--tier grid`, `--watch` to see it play): MiniGrid's empty room, door-and-key and two-room worlds, many seeded episodes. Contestants: organs with the map (choosing subgoals by learned value), organs without it, a random walker, the bare model and the full mind. Scored on beating the random walker and on improving across episodes. |`

and next to the cog usage, `python -m ProvingGround run --tier grid --configs map_organs,raw_organs,random` (no cortex needed).

- [ ] **Step 8: Settings, full suite, commit**

Run: `.venv/Scripts/python -m Core.config example`, `.venv/Scripts/python -m Core.config sync`, then `.venv/Scripts/python -m pytest -q`
Expected: only the known `test_stale_lock_is_ignored` failure (and `test_config` passes now that `.env.example` is regenerated).

```bash
git add ProvingGround/embodied/tier.py ProvingGround/__main__.py Interface/WebUI/console.py Interface/WebUI/templates/console.html README.md ProvingGround/tests/test_grid_tier.py .env .env.example
git commit -m "feat(9b): grid tier, CLI (--envs/--episodes/--watch), console, README"
```

---

### Task 6: Live runs

- [ ] **Step 1: Organs only (no cortex):** `.venv/Scripts/python -m ProvingGround run --tier grid --configs map_organs,raw_organs,random --notes "9b organs"`. Expected: map organs pass `beats_random` on all three environments.
- [ ] **Step 2: Watch one:** `.venv/Scripts/python -m ProvingGround run --tier grid --configs map_organs --envs doorkey --episodes 3 --watch --notes "9b watch"`. Expected: the MiniGrid window shows the agent finding the key, opening the door, reaching the goal.
- [ ] **Step 3: With the cortex up:** `.venv/Scripts/python -m ProvingGround run --tier grid --notes "9b full"`. Report the scorecard (success rate, slope, invalid counts per contestant).
- [ ] **Step 4: Merge and push** when asked.
