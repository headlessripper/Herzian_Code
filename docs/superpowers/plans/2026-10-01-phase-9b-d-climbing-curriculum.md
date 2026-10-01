# Phase 9b-D Climbing Curriculum Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A 17-rung MiniGrid ladder (with generated mazes and per-rung random physics) that A and C climb, learning carried up, as a `climb` Proving Ground tier.

**Architecture:** `mazes.py` registers `AlphaMaze` worlds. `physics.py` has `RuleSet` and a `PhysicsEnv` wrapper that replaces MiniGrid's `step` under the rules (identical for normal rules). `View.hurt` is pain as a sense. The forward model learns turn and hurt, keeps a pain memory and finds the motor map; the cognitive map plans with `physics.motor()`. `climb.py` runs the ladder and the tier.

**Tech Stack:** Python 3, minigrid 3.1.0, gymnasium 1.3.0, torch (CPU), pytest.

**Spec:** `docs/superpowers/specs/2026-10-01-phase-9b-d-climbing-curriculum-design.md`

## Global Constraints

- Tunables via `Core.config.setting`; then `.venv/Scripts/python -m Core.config sync` (never commit `.env.example`).
- Organs (`Executive_Drive/...`) never import from `ProvingGround`.
- A (map organs, `InnatePhysics`) unchanged: `tests/test_cognitive_map.py`, `ProvingGround/tests/test_grid_contestants.py`, `test_grid_chat.py`, `test_grid_predictive.py`, `test_grid_tier.py` keep passing.
- With `RuleSet.normal()`, `PhysicsEnv` must equal MiniGrid step for step.
- Live runs use `--watch`.
- LF line endings.

---

### Task 1: Generated mazes

**Files:** Create `ProvingGround/embodied/mazes.py`; Test `ProvingGround/tests/test_mazes.py`.

**Interfaces:** Produces `AlphaMaze(size=9, keydoor=False, max_steps=None, **kw)`, `register()` (idempotent; ids `AlphaMaze-9-v0`, `AlphaMaze-13-v0`, `AlphaMaze-17-v0`, `AlphaMaze-21-KeyDoor-v0`), `STEPS_FACTOR`.

- [ ] **Step 1: Tests** (`ProvingGround/tests/test_mazes.py`)

```python
from collections import deque

import pytest

pytest.importorskip("minigrid")

import gymnasium as gym

from ProvingGround.embodied.mazes import register

register()


def _open(u, x, y, door_open=True):
    c = u.grid.get(x, y)
    return c is None or c.type == "goal" or (door_open and c.type == "door")


def _bfs(u, start, door_open=True):
    dist, q = {start: 0}, deque([start])
    while q:
        x, y = q.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (x + dx, y + dy)
            if n not in dist and _open(u, *n, door_open=door_open):
                dist[n] = dist[(x, y)] + 1
                q.append(n)
    return dist


def _find(u, kind):
    return [(x, y) for x in range(u.width) for y in range(u.height)
            if u.grid.get(x, y) is not None and u.grid.get(x, y).type == kind]


@pytest.mark.parametrize("env_id", ["AlphaMaze-9-v0", "AlphaMaze-13-v0", "AlphaMaze-17-v0"])
def test_mazes_are_seeded_connected_and_the_goal_is_farthest(env_id):
    a, b = gym.make(env_id), gym.make(env_id)
    a.reset(seed=4), b.reset(seed=4)
    ua, ub = a.unwrapped, b.unwrapped
    assert (ua.grid.encode() == ub.grid.encode()).all()
    start = tuple(int(v) for v in ua.agent_pos)
    dist = _bfs(ua, start)
    free = [(x, y) for x in range(ua.width) for y in range(ua.height) if _open(ua, x, y)]
    assert set(free) <= set(dist)                              # every open cell reachable
    (goal,) = _find(ua, "goal")
    assert dist[goal] == max(dist.values())
    a.reset(seed=5)
    assert not (ua.grid.encode() == ub.grid.encode()).all()


def test_the_key_door_maze_needs_the_key():
    env = gym.make("AlphaMaze-21-KeyDoor-v0")
    for seed in range(3):
        env.reset(seed=seed)
        u = env.unwrapped
        start = tuple(int(v) for v in u.agent_pos)
        (goal,), (door,), (key,) = _find(u, "goal"), _find(u, "door"), _find(u, "key")
        assert u.grid.get(*door).is_locked
        assert goal not in _bfs(u, start, door_open=False)     # the door blocks the only way
        before = _bfs(u, start, door_open=False)
        assert any(abs(key[0] - p[0]) + abs(key[1] - p[1]) == 1 for p in before)   # key reachable first


def test_the_map_organs_solve_the_mazes():
    from ProvingGround.embodied.contestants import MapOrganContestant, play_episode
    from ProvingGround.embodied.grid import GridEnv
    from Self_Drive.Identity import Identity
    t = Identity.generate(seed=11).temperament
    for env_id in ("AlphaMaze-9-v0", "AlphaMaze-13-v0", "AlphaMaze-21-KeyDoor-v0"):
        c, env = MapOrganContestant(t, 0), GridEnv(env_id, 0)
        assert all(play_episode(env, c, k)["solved"] for k in range(3))
        env.close(), c.close()
```

- [ ] **Step 2: Run, expect `ModuleNotFoundError`**: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_mazes.py`

- [ ] **Step 3: Implement `ProvingGround/embodied/mazes.py`**

```python
"""AlphaMaze: generated mazes for the climbing curriculum (Phase 9b-D).

A perfect maze (one way between any two cells) carved by a recursive
backtracker on the odd cells, seeded by the environment's RNG, so the same
seed gives the same maze. The agent starts in a corner, the goal is the cell
farthest from it. With keydoor=True a locked door sits on the way, halfway to
the goal, and its key in a dead end before the door. Walls block sight."""
from __future__ import annotations

from collections import deque

from Core.config import setting

STEPS_FACTOR = setting("ALPHA_MAZE_STEPS_FACTOR", 4, "Maze step limit = this x size x size.")
MAZES = {"AlphaMaze-9-v0": {"size": 9}, "AlphaMaze-13-v0": {"size": 13},
         "AlphaMaze-17-v0": {"size": 17}, "AlphaMaze-21-KeyDoor-v0": {"size": 21, "keydoor": True}}
MISSION = "get to the green goal square"


def _env_class():
    from minigrid.core.grid import Grid
    from minigrid.core.mission import MissionSpace
    from minigrid.core.world_object import Door, Goal, Key, Wall
    from minigrid.minigrid_env import MiniGridEnv

    class AlphaMaze(MiniGridEnv):
        def __init__(self, size: int = 9, keydoor: bool = False, max_steps: int | None = None, **kw):
            self.keydoor = keydoor
            super().__init__(mission_space=MissionSpace(mission_func=lambda: MISSION), grid_size=size,
                             max_steps=max_steps or int(STEPS_FACTOR) * size * size,
                             see_through_walls=False, **kw)

        def _bfs(self, start, blocked=()):
            dist, prev, q = {start: 0}, {start: None}, deque([start])
            while q:
                x, y = q.popleft()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    n = (x + dx, y + dy)
                    if n not in dist and n not in blocked and self.grid.get(*n) is None:
                        dist[n], prev[n] = dist[(x, y)] + 1, (x, y)
                        q.append(n)
            return dist, prev

        def _gen_grid(self, width, height):
            self.grid = Grid(width, height)
            for x in range(width):
                for y in range(height):
                    self.grid.set(x, y, Wall())
            start = (1, 1)
            self.grid.set(*start, None)
            stack, seen = [start], {start}
            while stack:
                x, y = stack[-1]
                nbrs = [(x + dx, y + dy) for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2))
                        if 0 < x + dx < width - 1 and 0 < y + dy < height - 1 and (x + dx, y + dy) not in seen]
                if not nbrs:
                    stack.pop()
                    continue
                nx, ny = nbrs[self._rand_int(0, len(nbrs))]
                self.grid.set((x + nx) // 2, (y + ny) // 2, None)
                self.grid.set(nx, ny, None)
                seen.add((nx, ny))
                stack.append((nx, ny))
            dist, prev = self._bfs(start)
            goal = max(sorted(dist), key=lambda p: dist[p])
            if self.keydoor:
                path, p = [], goal
                while p is not None:
                    path.append(p)
                    p = prev[p]
                path.reverse()                                   # start .. goal
                door = path[len(path) // 2]
                before, _ = self._bfs(start, blocked={door})
                ends = [p for p in sorted(before) if p not in path and sum(
                    self.grid.get(p[0] + dx, p[1] + dy) is None
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))) == 1]
                spots = ends or [p for p in sorted(before) if p not in path] or path[1:len(path) // 2]
                key = spots[self._rand_int(0, len(spots))]
                self.put_obj(Door("yellow", is_locked=True), *door)
                self.put_obj(Key("yellow"), *key)
            self.put_obj(Goal(), *goal)
            self.agent_pos, self.agent_dir = start, self._rand_int(0, 4)
            self.mission = MISSION

    return AlphaMaze


def register() -> None:
    import gymnasium as gym
    cls = _env_class()
    for env_id, kw in MAZES.items():
        if env_id not in gym.registry:
            gym.register(env_id, entry_point=cls, kwargs=kw)
```

Note: a key in the path's first half would block the path; `spots` falls back to path cells only when the maze has no side branch before the door (tiny mazes), which the 21x21 maze never lacks; the test asserts the key is reachable before the door.

- [ ] **Step 4:** In `ProvingGround/embodied/grid.py` `GridEnv.__init__`, after `import minigrid`, add `from .mazes import register; register()`.

- [ ] **Step 5: Run** `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_mazes.py` → pass; `python -m Core.config sync`.

- [ ] **Step 6: Commit** `git add ProvingGround/embodied/mazes.py ProvingGround/embodied/grid.py ProvingGround/tests/test_mazes.py .env && git commit -m "feat(9b-D): generated mazes (recursive backtracker, key-door variant)"`

---

### Task 2: Random physics and pain as a sense

**Files:** Create `ProvingGround/embodied/physics.py`; Modify `ProvingGround/embodied/grid.py` (`View.hurt`, `GridEnv(rules=...)`); Test `ProvingGround/tests/test_physics.py`.

**Interfaces:** Produces `EFFECTS`, `NAMES`, `RuleSet` (fields `motor`, `door_opens_by`, `locked_needs_key`, `key_taken_by`, `lava_deadly`, `hazards`, `walls_solid`; `effect(name)`, `normal()`, `draw(rng, p)`, `is_normal()`, `describe()`), `PhysicsEnv(env, rules, hazard_rate)`; `View.hurt: bool`; `GridEnv(env_id, seed=0, watch=False, rules=None)`.

- [ ] **Step 1: Tests** (`ProvingGround/tests/test_physics.py`)

```python
import random
from collections import deque

import numpy as np
import pytest

pytest.importorskip("minigrid")

import gymnasium as gym
from minigrid.core.world_object import Door, Floor, Key, Lava, Wall

from ProvingGround.embodied.grid import GridEnv
from ProvingGround.embodied.mazes import register
from ProvingGround.embodied.physics import NAMES, PhysicsEnv, RuleSet

register()
LADDER_IDS = ["MiniGrid-Empty-Random-6x6-v0", "MiniGrid-DoorKey-5x5-v0", "MiniGrid-MultiRoom-N2-S4-v0",
              "MiniGrid-SimpleCrossingS9N1-v0", "MiniGrid-LavaCrossingS9N1-v0", "MiniGrid-FourRooms-v0",
              "AlphaMaze-9-v0", "AlphaMaze-21-KeyDoor-v0"]
ID = {"left": 0, "right": 1, "forward": 2, "pickup": 3, "toggle": 5}


@pytest.mark.parametrize("env_id", LADDER_IDS)
def test_normal_rules_are_exactly_minigrid(env_id):
    plain, ruled = gym.make(env_id), PhysicsEnv(gym.make(env_id), RuleSet.normal())
    rng = random.Random(0)
    for ep in range(3):
        o1, _ = plain.reset(seed=ep)
        o2, _ = ruled.reset(seed=ep)
        assert (o1["image"] == o2["image"]).all()
        for _ in range(150):
            a = ID[rng.choice(NAMES)]
            r1 = plain.step(a)
            r2 = ruled.step(a)
            assert (r1[0]["image"] == r2[0]["image"]).all() and r1[0]["direction"] == r2[0]["direction"]
            assert r1[1:4] == r2[1:4]
            if r1[2] or r1[3]:
                break


def _facing(rules, obj):
    env = PhysicsEnv(gym.make("MiniGrid-Empty-Random-6x6-v0"), rules)
    env.reset(seed=1)
    u = env.unwrapped
    u.agent_pos, u.agent_dir = (2, 2), 0
    if obj is not None:
        u.grid.set(3, 2, obj)
    return env, u


def test_a_remapped_action_turns():
    motor = dict(zip(NAMES, ["forward", "turn_right", "turn_left", "pickup", "use"]))
    env, u = _facing(RuleSet(motor=tuple(motor.items())), None)
    env.step(ID["right"])                                        # still turns right
    assert u.agent_dir == 1
    env.step(ID["forward"])                                      # now turns left
    assert u.agent_dir == 0 and tuple(u.agent_pos) == (2, 2)
    env.step(ID["left"])                                         # now steps forward
    assert tuple(u.agent_pos) == (3, 2)


def test_a_door_that_opens_by_walking_into_it():
    env, u = _facing(RuleSet(door_opens_by="forward", locked_needs_key=False), Door("yellow", is_locked=True))
    env.step(ID["forward"])
    assert u.grid.get(3, 2).is_open and u.agent_pos == (2, 2)
    env.step(ID["forward"])
    assert tuple(u.agent_pos) == (3, 2)


def test_harmless_lava_and_walkable_walls():
    env, u = _facing(RuleSet(lava_deadly=False), Lava())
    _, _, term, _, _ = env.step(ID["forward"])
    assert not term and tuple(u.agent_pos) == (3, 2)
    env, u = _facing(RuleSet(walls_solid=False), Wall())
    env.step(ID["forward"])
    assert tuple(u.agent_pos) == (3, 2)


def test_deadly_hazards_leave_a_safe_way_and_hurt():
    for seed in range(5):
        env = PhysicsEnv(gym.make("MiniGrid-DoorKey-8x8-v0"), RuleSet(hazards=True), hazard_rate=0.3)
        env.reset(seed=seed)
        u = env.unwrapped
        tiles = [(x, y) for x in range(u.width) for y in range(u.height)
                 if isinstance(u.grid.get(x, y), Floor)]
        assert tiles
        start = tuple(int(v) for v in u.agent_pos)
        seen, q = {start}, deque([start])
        while q:
            x, y = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (x + dx, y + dy)
                c = u.grid.get(*n)
                if n not in seen and (c is None or c.type in ("goal", "door", "key")):
                    seen.add(n)
                    if c is None or c.type == "door":
                        q.append(n)
        kinds = {u.grid.get(*p).type for p in seen if u.grid.get(*p) is not None}
        assert {"goal", "key"} <= kinds                         # goal and key reachable without hazards
    g = GridEnv("MiniGrid-Empty-Random-6x6-v0", 0, rules=RuleSet(hazards=True))
    g.reset(0)
    u = g.env.unwrapped
    u.agent_pos, u.agent_dir = (2, 2), 0
    u.grid.set(3, 2, Floor("red"))
    view, reward, done = g.step("forward")
    assert done and reward == 0 and view.hurt


def test_drawn_rules_differ_and_describe_themselves():
    drawn = [RuleSet.draw(random.Random(s), p=0.5) for s in range(40)]
    assert any(not r.is_normal() for r in drawn) and RuleSet.normal().describe() == "normal physics"
    assert all(sorted(dict(r.motor).values()) == sorted(["turn_left", "turn_right", "forward", "pickup", "use"])
               for r in drawn)
```

- [ ] **Step 2: Run, expect `ModuleNotFoundError`**: `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_physics.py`

- [ ] **Step 3: Implement `ProvingGround/embodied/physics.py`**

```python
"""Random physics for the climbing curriculum (Phase 9b-D).

A RuleSet says what each action does (motor remapping, like prism goggles),
how things are used (doors, keys), what hurts (lava, red hazard tiles) and what
blocks (walls). PhysicsEnv carries actions out under those rules on a MiniGrid
world; with RuleSet.normal() it is exactly MiniGrid. Rewards, step limits,
observations and the watch window stay MiniGrid's own."""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, replace

import numpy as np

from Core.config import setting

PHYSICS_P = setting("ALPHA_CLIMB_PHYSICS_P", 0.5, "Chance each family of physics changes on a new rung.")
HAZARDS = setting("ALPHA_CLIMB_HAZARDS", 0.05, "Share of free cells that become deadly red tiles when hazards are on.")

NAMES = ["left", "right", "forward", "pickup", "toggle"]
EFFECTS = ["turn_left", "turn_right", "forward", "pickup", "use"]
_ID_NAME = {0: "left", 1: "right", 2: "forward", 3: "pickup", 5: "toggle"}


@dataclass(frozen=True)
class RuleSet:
    motor: tuple = tuple(zip(NAMES, EFFECTS))
    door_opens_by: str = "use"          # use | pickup | forward (walking into it)
    locked_needs_key: bool = True
    key_taken_by: str = "pickup"        # pickup | use
    lava_deadly: bool = True
    hazards: bool = False               # deadly red tiles scattered off the safe way
    walls_solid: bool = True

    def effect(self, name: str) -> str:
        return dict(self.motor)[name]

    @classmethod
    def normal(cls) -> "RuleSet":
        return cls()

    def is_normal(self) -> bool:
        return self == RuleSet()

    @classmethod
    def draw(cls, rng: random.Random, p: float = PHYSICS_P) -> "RuleSet":
        r = cls()
        if rng.random() < p:
            eff = EFFECTS[:]
            while eff == EFFECTS:
                rng.shuffle(eff)
            r = replace(r, motor=tuple(zip(NAMES, eff)))
        if rng.random() < p:
            r = replace(r, door_opens_by=rng.choice(["use", "pickup", "forward"]),
                        locked_needs_key=rng.random() < 0.5, key_taken_by=rng.choice(["pickup", "use"]))
        if rng.random() < p:
            r = replace(r, lava_deadly=rng.random() < 0.5, hazards=True)
        if rng.random() < p / 2:
            r = replace(r, walls_solid=False)
        return r

    def describe(self) -> str:
        n, out = RuleSet(), []
        if self.motor != n.motor:
            out.append("actions: " + ", ".join(f"{a}={e}" for a, e in self.motor if dict(n.motor)[a] != e))
        if self.door_opens_by != n.door_opens_by:
            out.append(f"doors open by {self.door_opens_by}")
        if not self.locked_needs_key:
            out.append("locked doors need no key")
        if self.key_taken_by != n.key_taken_by:
            out.append(f"keys taken by {self.key_taken_by}")
        if not self.lava_deadly:
            out.append("lava harmless")
        if self.hazards:
            out.append("deadly red tiles")
        if not self.walls_solid:
            out.append("walls walkable")
        return "; ".join(out) or "normal physics"


class PhysicsEnv:
    """A MiniGrid world under a RuleSet (a minimal gymnasium-style wrapper)."""

    def __init__(self, env, rules: RuleSet, hazard_rate: float = HAZARDS):
        self.env, self.rules, self.hazard_rate = env, rules, hazard_rate

    @property
    def unwrapped(self):
        return self.env.unwrapped

    def close(self) -> None:
        self.env.close()

    def reset(self, **kw):
        obs, info = self.env.reset(**kw)
        if self.rules.hazards:
            self._scatter_hazards()
            obs = self.unwrapped.gen_obs()
            if self.unwrapped.render_mode == "human":
                self.unwrapped.render()
        return obs, info

    # ---- hazards, never on the safe way to the goal or a key ----------------
    def _path(self, u, start, target_types):
        prev, q = {start: None}, deque([start])
        while q:
            p = q.popleft()
            c = u.grid.get(*p)
            if p != start and c is not None and c.type in target_types:
                out = []
                while p is not None:
                    out.append(p)
                    p = prev[p]
                return out
            if p != start and c is not None and c.type not in ("door", "goal", "floor", "lava"):
                continue
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (p[0] + dx, p[1] + dy)
                if 0 <= n[0] < u.width and 0 <= n[1] < u.height and n not in prev:
                    cn = u.grid.get(*n)
                    if cn is None or cn.type in ("door", "goal", "key", "floor", "lava"):
                        prev[n] = p
                        q.append(n)
        return []

    def _scatter_hazards(self) -> None:
        from minigrid.core.world_object import Floor
        u = self.unwrapped
        start = tuple(int(v) for v in u.agent_pos)
        safe = set(self._path(u, start, ("goal",))) | set(self._path(u, start, ("key",))) | {start}
        free = [(x, y) for x in range(u.width) for y in range(u.height)
                if u.grid.get(x, y) is None and (x, y) not in safe]
        k = int(round(self.hazard_rate * len(free)))
        if k:
            for i in u.np_random.choice(len(free), size=k, replace=False):
                u.grid.set(*free[int(i)], Floor("red"))

    # ---- one step under the rules ------------------------------------------
    def _enterable(self, cell) -> bool:
        if cell is None:
            return True
        if cell.type == "wall":
            return not self.rules.walls_solid
        if cell.type == "door":
            return cell.is_open
        return cell.type in ("goal", "floor", "lava")

    def _use_door(self, u, door) -> None:
        from minigrid.core.world_object import Key
        if door.is_locked:
            if not self.rules.locked_needs_key or (isinstance(u.carrying, Key) and u.carrying.color == door.color):
                door.is_locked, door.is_open = False, True
        else:
            door.is_open = not door.is_open

    def step(self, action):
        u, r = self.unwrapped, self.rules
        effect = r.effect(_ID_NAME[int(action)] if not isinstance(action, str) else action)
        u.step_count += 1
        reward, terminated, truncated = 0, False, False
        fwd_pos = u.front_pos
        fwd = u.grid.get(*fwd_pos)
        if effect == "turn_left":
            u.agent_dir = (u.agent_dir - 1) % 4
        elif effect == "turn_right":
            u.agent_dir = (u.agent_dir + 1) % 4
        elif effect == "forward":
            if fwd is not None and fwd.type == "door" and not fwd.is_open and r.door_opens_by == "forward":
                self._use_door(u, fwd)                         # a bump opens it; you stay
            elif self._enterable(fwd):
                u.agent_pos = tuple(fwd_pos)
                if fwd is not None and fwd.type == "goal":
                    terminated, reward = True, u._reward()
                elif fwd is not None and fwd.type == "lava" and r.lava_deadly:
                    terminated = True
                elif fwd is not None and fwd.type == "floor" and fwd.color == "red" and r.hazards:
                    terminated = True
        elif fwd is not None:                                  # pickup or use
            if fwd.type == "key":
                if effect == r.key_taken_by and u.carrying is None:
                    u.carrying = fwd
                    u.carrying.cur_pos = np.array([-1, -1])
                    u.grid.set(fwd_pos[0], fwd_pos[1], None)
            elif fwd.type == "door":
                if effect == r.door_opens_by:
                    self._use_door(u, fwd)
            elif effect == "pickup":
                if fwd.can_pickup() and u.carrying is None:
                    u.carrying = fwd
                    u.carrying.cur_pos = np.array([-1, -1])
                    u.grid.set(fwd_pos[0], fwd_pos[1], None)
            else:
                fwd.toggle(u, fwd_pos)
        if u.step_count >= u.max_steps:
            truncated = True
        if u.render_mode == "human":
            u.render()
        return u.gen_obs(), reward, terminated, truncated, {}
```

- [ ] **Step 4: `grid.py`**: `View` gains `hurt: bool = False` (last field). `GridEnv.__init__(self, env_id, seed=0, watch=False, rules=None)`: after `gym.make`, `if rules is not None: self.env = PhysicsEnv(self.env, rules)` (import inside). `step`:

```python
    def step(self, action: str) -> tuple[View, float, bool]:
        obs, reward, terminated, truncated, _ = self.env.step(_ACTION_ID[action])
        view = from_obs(obs)
        if terminated and reward <= 0:                 # the episode ended badly: pain
            view = replace(view, hurt=True)
        return view, float(reward), bool(terminated or truncated)
```

(`from dataclasses import dataclass, replace`.) `max_steps` stays `self.env.unwrapped.max_steps`.

- [ ] **Step 5: Run** `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_physics.py ProvingGround/tests/test_grid_env.py ProvingGround/tests/test_grid_contestants.py` → pass; `python -m Core.config sync`.

- [ ] **Step 6: Commit** `git add ProvingGround/embodied/physics.py ProvingGround/embodied/grid.py ProvingGround/tests/test_physics.py .env && git commit -m "feat(9b-D): random physics (RuleSet, PhysicsEnv) and pain as a sense"`

---

### Task 3: Forward model learns turns, hurt and the motor map; C uses them

**Files:** Modify `Executive_Drive/WorldModel/forward_model.py`, `Executive_Drive/WorldModel/cognitive_map.py`, `ProvingGround/embodied/contestants.py`; Test `tests/test_forward_model.py` (append), `ProvingGround/tests/test_grid_predictive.py` (append).

**Interfaces:** `Prediction(move, turn, cell, carrying, hurt)`; `ForwardModel.learn(cell, carrying, action, moved, cell_after, carrying_after, turned="none", hurt=False)`; `ForwardModel.pain: set`; `ForwardModel.motor(carrying=None) -> dict | None` (keys `left`, `right`, `forward`); `InnatePhysics.motor(carrying=None)`; `CognitiveMap.route` plans with `physics.motor(self.carrying)`.

- [ ] **Step 1: Append tests** to `tests/test_forward_model.py`

```python
SHUFFLED = {"left": "forward", "right": "turn_left", "forward": "turn_right", "pickup": "use", "toggle": "pickup"}
LAVA = Cell("lava")


def _world2(cell, carrying, action, motor):
    """True physics with a motor map: returns moved, turned, after, carried, hurt."""
    effect = motor[action]
    if effect in ("turn_left", "turn_right"):
        return False, "left" if effect == "turn_left" else "right", cell, carrying, False
    if effect == "forward":
        moved = category(cell) in ("empty", "goal", "door:open", "lava")
        return moved, "none", cell, carrying, cell is LAVA
    moved, after, carried = _world(cell, carrying, "pickup" if effect == "pickup" else "toggle")[:3]
    return False, "none", after, carried, False


def test_it_finds_remapped_actions_and_plans_with_them():
    m = ForwardModel()
    rng = random.Random(1)
    for _ in range(2500):
        cell = rng.choice([EMPTY, WALL, KEY, CLOSED])
        carrying = None
        a = rng.choice(list(SHUFFLED))
        moved, turned, after, carried, hurt = _world2(cell, carrying, a, SHUFFLED)
        m.learn(cell, carrying, a, moved, after, carried, turned=turned, hurt=hurt)
    assert m.motor() == {"forward": "left", "left": "right", "right": "forward"}
    assert m.can_enter(EMPTY) and not m.can_enter(WALL)
    assert m.use_action(CLOSED, None) == "pickup"            # the shuffled 'use'


def test_one_touch_of_pain_is_enough():
    m = ForwardModel()
    _train(m)
    assert m.can_enter(EMPTY)
    m.learn(LAVA, None, "forward", True, LAVA, None, hurt=True)
    assert ("lava", "nothing", "forward") in m.pain
    assert not m.can_enter(LAVA)
```

and to `ProvingGround/tests/test_grid_predictive.py`

```python
def test_it_relearns_when_the_actions_are_shuffled():
    from ProvingGround.embodied.physics import RuleSet
    c = PredictiveOrganContestant(TEMP, 0)
    env = GridEnv(ENVS["empty"], 0)
    for k in range(8):
        play_episode(env, c, k)
    env.close()
    shuffled = RuleSet(motor=(("left", "forward"), ("right", "turn_left"), ("forward", "turn_right"),
                              ("pickup", "use"), ("toggle", "pickup")))
    env = GridEnv(ENVS["empty"], 1, rules=shuffled)
    eps = [play_episode(env, c, k) for k in range(20)]
    env.close()
    c.close()
    assert _mean([e["solved"] for e in eps[10:]]) >= 0.8
    assert c.model.motor() == {"forward": "left", "left": "right", "right": "forward"}
```

(Also `from ProvingGround.embodied.grid import ACTIONS, ENVS, GridEnv` already present.)

- [ ] **Step 2: Run, expect failures** (`motor` missing, `learn() got an unexpected keyword argument 'turned'`).

- [ ] **Step 3: Forward model** (`forward_model.py`) changes:
- `TURNS = ["left", "none", "right"]`; `_OUT = 1 + len(TURNS) + len(CELLS) + len(CARRIED) + 1` (21); `_IN = _OUT` with the input = cell (12) + carried (4) + five constant ones (the network needs input at least as wide as output; constants are bias inputs).
- `_x`: `np.concatenate([cell one-hot, carried one-hot, np.ones(_IN - len(CELLS) - len(CARRIED))])`.
- `_y(moved, turned, cell_after, carrying_after, hurt)`: move, turn one-hot, cell, carried, hurt.
- `Prediction(move: float, turn: str, cell: str, carrying: str, hurt: float)`; `predict` decodes in that order.
- `learn(self, cell, carrying, action, moved, cell_after, carrying_after, turned="none", hurt=False)`: right also needs `p.turn == turned` and `(p.hurt >= 0.5) == bool(hurt)`; `if hurt: self.pain.add(key)`.
- `self.pain: set = set()` in `__init__`.
- add

```python
_FLOOR = Cell("empty")          # from Executive_Drive.WorldModel.cognitive_map import Cell

    def known(self, cell, carrying, action) -> Prediction | None:
        """A confident prediction: for this carried thing, else from experience
        with empty hands (moving and turning do not depend on what you hold)."""
        for carry in ((carrying, None) if carrying is not None else (None,)):
            if self.uncertainty(cell, carry, action) <= CONFIDENT:
                return self.predict(cell, carry, action)
        return None

    def hurts(self, cell, carrying, action) -> bool:
        return any(self._key(cell, c, action) in self.pain for c in (carrying, None))

    def motor(self, carrying=None) -> dict | None:
        """Which action turns left, turns right and steps forward, as learned
        facing open floor; None until all three are known."""
        roles: dict[str, str] = {}
        for a in ACTIONS:
            p = self.known(_FLOOR, carrying, a)
            if p is None:
                continue
            role = "forward" if p.move >= 0.5 else {"left": "left", "right": "right"}.get(p.turn)
            if role:
                roles.setdefault(role, a)
        return roles if len(roles) == 3 else None

    def can_enter(self, cell, carrying=None) -> bool:
        m = self.motor(carrying)
        if cell is None or m is None or self.hurts(cell, carrying, m["forward"]):
            return False
        p = self.known(cell, carrying, m["forward"])
        return p is not None and p.move >= 0.5 and p.hurt < 0.5

    def use_action(self, cell, carrying) -> str | None:
        for a in ACTIONS:
            if self.hurts(cell, carrying, a) or self.uncertainty(cell, carrying, a) > CONFIDENT:
                continue
            p = self.predict(cell, carrying, a)
            if p.move < 0.5 and (p.cell != category(cell) or p.carrying != carried(carrying)):
                return a
        return None
```

(replacing the old `can_enter` and `use_action`).

- [ ] **Step 4: Map** (`cognitive_map.py`):
- `InnatePhysics.motor(carrying=None)` returns `{"left": "left", "right": "right", "forward": "forward"}`.
- `observe`: `if moved is None: moved = self._pending == "forward" and passable(self.cells.get(self.front()))` then `if moved: self.pos = self.front()` (so an outside fact counts whatever the action's name).
- `route`: after the `arrived(*start)` check, `m = self.physics.motor(self.carrying)`; `if m is None: return None`; the moves become `((m["left"], (pos, (d - 1) % 4)), (m["right"], (pos, (d + 1) % 4)), (m["forward"], (self.front(pos, d), d)))` and the forward check is `act == m["forward"]`.

- [ ] **Step 5: C** (`contestants.py`, `PredictiveOrganContestant`):
- `_observe`:

```python
    def _observe(self, action, view) -> None:
        front, cell, carrying = self.map.front(), self.map.cells.get(self.map.front()), self.map.carrying
        turned = {3: "left", 1: "right"}.get((int(view.direction) - self.map.dir) % 4, "none")
        moved = False
        if turned == "none":                            # one effect per action: a turn never moves
            moved = optic_flow(self._view, view)
            if moved is None:                           # vision can't tell: trust the model
                k = self.model.known(cell, carrying, action)
                moved = k is not None and k.move >= 0.5
        self.map.note_action(action)
        self.map.observe(view, moved=moved)
        after = cell if moved else self.map.cells.get(front)
        self.model.learn(cell, carrying, action, moved, after, view.carrying, turned=turned, hurt=view.hurt)
        self._view = view
```

- `act`: babbling ignores actions in pain: `doubt = {a: self.model.uncertainty(cell, carrying, a) for a in ACTIONS if not self.model.hurts(cell, carrying, a)}`; if `doubt` is empty fall through to planning.
- `_unknown(cell)`: same exclusion: `max((u for a, u in ...), default=0.0) > CONFIDENT` over actions not in pain.
- When no option and no motor is known, `act` returns the most uncertain action rather than a fixed name (the base fallback `"left"` may be anything under remapped physics): in `act`, after `super().act(view)` returns, keep it.

- [ ] **Step 6: Run** `.venv/Scripts/python -m pytest -q tests/test_forward_model.py tests/test_cognitive_map.py ProvingGround/tests/test_grid_predictive.py ProvingGround/tests/test_grid_contestants.py ProvingGround/tests/test_grid_chat.py` → pass. If the relearning test fails, print per-episode solved/steps and `c.model.motor()` before touching thresholds; record changes in the spec.

- [ ] **Step 7: Commit** `git add Executive_Drive/WorldModel/forward_model.py Executive_Drive/WorldModel/cognitive_map.py ProvingGround/embodied/contestants.py tests/test_forward_model.py ProvingGround/tests/test_grid_predictive.py && git commit -m "feat(9b-D): forward model learns turns, pain and the motor map; C plans with learned actions"`

---

### Task 4: The ladder, the climb tier, CLI, console, README

**Files:** Create `ProvingGround/embodied/climb.py`; Modify `ProvingGround/__main__.py`, `Interface/WebUI/console.py`, `Interface/WebUI/templates/console.html`, `README.md`; Test `ProvingGround/tests/test_climb.py`.

**Interfaces:** `LADDER: list[tuple[str, str]]`, `rules_for(rung, seed) -> RuleSet`, `climb(contestant, seed=0, watch=False, progress=None) -> list[dict]`, `CLIMB_CONFIGS`, `run_climb_tier(store, *, configs=None, seed=0, progress=None, notes="", contestant_factory=None, watch=False, model_id_fn=None) -> int`.

- [ ] **Step 1: Tests** (`ProvingGround/tests/test_climb.py`)

```python
import pytest

pytest.importorskip("minigrid")

from ProvingGround.embodied import climb as C
from ProvingGround.embodied.contestants import RandomWalker
from ProvingGround.store import ResultStore


def test_the_ladder_and_its_physics():
    assert len(C.LADDER) == 17 and C.LADDER[0][0] == "empty" and C.LADDER[-1][0] == "sixchain"
    assert C.rules_for(1, 0).is_normal()
    assert C.rules_for(5, 0) == C.rules_for(5, 0)
    assert any(not C.rules_for(r, 0).is_normal() for r in range(2, 18))


def _fake(monkeypatch, pattern):
    calls = []

    def fake_play(env, contestant, k):
        calls.append(k)
        return {"solved": pattern(len(calls)), "reward": 0.9, "steps": 3}
    monkeypatch.setattr(C, "play_episode", fake_play)


def test_promotion_after_the_minimum(monkeypatch):
    _fake(monkeypatch, lambda n: True)
    rungs = C.climb(RandomWalker(0))
    assert len(rungs) == 17 and all(r["promoted"] and r["episodes"] == C.MIN_EPISODES for r in rungs)


def test_a_plateau_ends_the_climb(monkeypatch):
    _fake(monkeypatch, lambda n: False)
    rungs = C.climb(RandomWalker(0))
    assert len(rungs) == 1 and not rungs[0]["promoted"] and rungs[0]["episodes"] == C.MAX_EPISODES


def test_the_tier_records_rungs_and_the_summary(monkeypatch, tmp_path):
    _fake(monkeypatch, lambda n: n <= 10)
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = C.run_climb_tier(store, configs=["random", "boom"],
                           contestant_factory=lambda cfg, s: RandomWalker(s) if cfg == "random" else 1 / 0,
                           model_id_fn=lambda: "fake")
    rows = {(r["scenario"], r["check_name"], r["config"]): r for r in store.results(rid)}
    assert rows[("r01-empty", "promoted", "random")]["outcome"] == "pass"
    assert rows[("climb", "reaches the top", "random")]["outcome"] == "fail"
    assert rows[("climb", "reaches the top", "boom")]["outcome"] == "error"
    assert store.run(rid)["tier"] == "climb" and store.run(rid)["finished"]
```

- [ ] **Step 2: Run, expect `ImportError`**.

- [ ] **Step 3: Implement `ProvingGround/embodied/climb.py`**

```python
"""The climbing curriculum (Phase 9b-D): 17 rungs of MiniGrid worlds and
generated mazes, each with its own seeded physics after the first. One
contestant climbs them all, so what it learned carries up; it is promoted when
it solves enough of its recent episodes and stops when it plateaus."""
from __future__ import annotations

import logging
import random

from Core.config import setting

from .contestants import play_episode
from .grid import GridEnv
from .physics import RuleSet

MIN_EPISODES = setting("ALPHA_CLIMB_MIN_EPISODES", 5, "Fewest episodes on a rung before promotion.")
WINDOW = setting("ALPHA_CLIMB_WINDOW", 5, "Recent episodes promotion looks at.")
PASS = setting("ALPHA_CLIMB_PASS", 4, "Solved episodes in the window that earn promotion.")
MAX_EPISODES = setting("ALPHA_CLIMB_MAX_EPISODES", 30, "Episodes on one rung without promotion that end the climb.")

LADDER = [("empty", "MiniGrid-Empty-Random-6x6-v0"), ("doorkey5", "MiniGrid-DoorKey-5x5-v0"),
          ("tworooms", "MiniGrid-MultiRoom-N2-S4-v0"), ("doorkey6", "MiniGrid-DoorKey-6x6-v0"),
          ("crossing1", "MiniGrid-SimpleCrossingS9N1-v0"), ("crossing3", "MiniGrid-SimpleCrossingS9N3-v0"),
          ("doorkey8", "MiniGrid-DoorKey-8x8-v0"), ("lava", "MiniGrid-LavaCrossingS9N1-v0"),
          ("fourchain", "MiniGrid-MultiRoom-N4-S5-v0"), ("fourrooms", "MiniGrid-FourRooms-v0"),
          ("maze9", "AlphaMaze-9-v0"), ("maze13", "AlphaMaze-13-v0"),
          ("crossing5", "MiniGrid-SimpleCrossingS11N5-v0"), ("maze17", "AlphaMaze-17-v0"),
          ("maze21key", "AlphaMaze-21-KeyDoor-v0"), ("doorkey16", "MiniGrid-DoorKey-16x16-v0"),
          ("sixchain", "MiniGrid-MultiRoom-N6-v0")]
CLIMB_CONFIGS = ["map_organs", "predictive_organs"]

log = logging.getLogger("alpha.climb")


def rules_for(rung: int, seed: int) -> RuleSet:
    """Rung 1 is normal physics, so there is a baseline to learn; every later
    rung draws its own, fixed for that rung."""
    return RuleSet.normal() if rung == 1 else RuleSet.draw(random.Random(seed * 100 + rung))


def climb(contestant, seed: int = 0, watch: bool = False, progress=None) -> list[dict]:
    rungs = []
    for r, (name, env_id) in enumerate(LADDER, 1):
        rules = rules_for(r, seed)
        env = GridEnv(env_id, seed * 100 + r, watch=watch, rules=rules)
        eps, promoted = [], False
        try:
            while len(eps) < MAX_EPISODES:
                eps.append(play_episode(env, contestant, len(eps)))
                if len(eps) >= MIN_EPISODES and sum(e["solved"] for e in eps[-WINDOW:]) >= PASS:
                    promoted = True
                    break
        finally:
            env.close()
        acc = getattr(contestant, "episode_accuracy", None)
        rec = {"rung": r, "name": name, "env": env_id, "rules": rules.describe(), "episodes": len(eps),
               "solved": sum(e["solved"] for e in eps), "rewards": [e["reward"] for e in eps],
               "steps": [e["steps"] for e in eps], "promoted": promoted,
               "accuracy": acc[-len(eps):] if acc else None}
        rungs.append(rec)
        if progress:
            progress(rec)
        if not promoted:
            break
    return rungs


def run_climb_tier(store, *, configs=None, seed: int = 0, progress=None, notes: str = "",
                   contestant_factory=None, watch: bool = False, model_id_fn=None) -> int:
    from .tier import default_factory
    configs = list(configs or CLIMB_CONFIGS)
    factory = contestant_factory or default_factory
    run_id = store.start_run("climb", 1, configs, notes=notes)
    for cfg in configs:
        try:
            contestant = factory(cfg, seed)
            try:
                rungs = climb(contestant, seed, watch,
                              progress=(lambda rec, cfg=cfg: progress({"event": "rung", "config": cfg, **rec}))
                              if progress else None)
            finally:
                contestant.close()
            for rec in rungs:
                store.add_result(run_id, f"r{rec['rung']:02d}-{rec['name']}", "promoted", cfg, 0,
                                 "pass" if rec["promoted"] else "fail", rec["episodes"], 0.0, {"detail": rec})
            top = max((rec["rung"] for rec in rungs if rec["promoted"]), default=0)
            store.add_result(run_id, "climb", "reaches the top", cfg, 0, "pass" if top == len(LADDER) else "fail",
                             top, 0.0, {"detail": {"highest": top, "episodes": sum(r["episodes"] for r in rungs),
                                                   "rungs": rungs}})
        except Exception as e:
            log.exception("climb %s failed", cfg)
            store.add_result(run_id, "climb", "reaches the top", cfg, 0, "error", None, 0.0,
                             {"detail": f"{type(e).__name__}: {e}"})
    try:
        store.set_model(run_id, (model_id_fn or (lambda: "organs-only"))())
    except Exception:
        pass
    store.finish_run(run_id)
    return run_id
```

- [ ] **Step 4: CLI** (`ProvingGround/__main__.py`): add `"climb"` to `--tier` choices; docstring line `python -m ProvingGround run --tier climb [--configs map_organs,predictive_organs] [--watch]`; before the `grid` branch:

```python
    if args.tier == "climb":
        # the climbing curriculum: harder worlds, mazes, new physics on every rung (Phase 9b-D)
        from .embodied.climb import CLIMB_CONFIGS, LADDER, run_climb_tier

        def climb_progress(ev):
            print(f"{ev['config']}: rung {ev['rung']}/{len(LADDER)} {ev['name']} [{ev['rules']}] "
                  f"{'promoted' if ev['promoted'] else 'PLATEAU'} after {ev['episodes']} episodes "
                  f"({ev['solved']} solved)", flush=True)
        run_id = run_climb_tier(store, configs=args.configs.split(",") if args.configs else CLIMB_CONFIGS,
                                progress=climb_progress, notes=args.notes, watch=args.watch)
        print()
        return _report(store, run_id)
```

- [ ] **Step 5: Console**: `"climb"` in the tier tuple, `if tier == "climb": return _launch_climb(data)`, and

```python
def _launch_climb(data):
    """Phase 9b-D: the climbing curriculum (organs only, no window)."""
    from ProvingGround.embodied.climb import CLIMB_CONFIGS, run_climb_tier
    configs = [c for c in (data.get("configs") or []) if c in CLIMB_CONFIGS] or CLIMB_CONFIGS
    notes = str(data.get("notes") or "")[:200]

    def fn():
        store = _store()
        try:
            return {"run_id": run_climb_tier(store, configs=configs, progress=_progress, notes=notes)}
        finally:
            store.close()

    return _start_job("run", fn, tier="climb", configs=configs, trials=1, fork=None)
```

and `<option>climb</option>` after `<option>grid</option>` in `console.html`.

- [ ] **Step 6: Run** `.venv/Scripts/python -m pytest -q ProvingGround/tests/test_climb.py`, `python -m Core.config sync`, full suite (only the 2 known failures).

- [ ] **Step 7: Commit** `git add ProvingGround/embodied/climb.py ProvingGround/__main__.py Interface/WebUI/console.py Interface/WebUI/templates/console.html ProvingGround/tests/test_climb.py .env && git commit -m "feat(9b-D): the climbing curriculum tier (17 rungs, per-rung physics)"`

- [ ] **Step 8: Live climb with the window:** `ALPHA_GRID_WATCH_FPS=12 .venv/Scripts/python -m ProvingGround run --tier climb --watch --notes "9b-D climb"` (12 fps keeps a full climb watchable); report rung by rung; README 9b row: one sentence per climber (highest rung, episodes, where A stopped and why); commit.
