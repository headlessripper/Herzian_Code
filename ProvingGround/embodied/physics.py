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
            if p != start and c is not None and c.type not in ("door", "goal", "floor", "lava", "key"):
                continue                                       # a key will be picked up: not a wall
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
    def _enterable(self, cell, pos) -> bool:
        if cell is None:
            return True
        if cell.type == "wall":                        # the world's edge is never walkable
            u = self.unwrapped
            inner = 0 < pos[0] < u.width - 1 and 0 < pos[1] < u.height - 1
            return not self.rules.walls_solid and inner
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
            elif self._enterable(fwd, fwd_pos):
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
