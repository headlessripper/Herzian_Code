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
