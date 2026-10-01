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


class InnatePhysics:
    """Built-in knowledge of what can be walked into (approach A). A learned
    forward model can take its place: anything with can_enter(cell, carrying)."""

    @staticmethod
    def can_enter(cell, carrying=None) -> bool:
        return passable(cell)

    @staticmethod
    def motor(carrying=None) -> dict:
        """Which action turns left, turns right and steps forward: built in."""
        return {"left": "left", "right": "right", "forward": "forward"}


def char(cell) -> str:
    return _DOOR_CHAR.get(cell.state, "d") if cell.kind == "door" else _CHAR.get(cell.kind, "?")


@dataclass(frozen=True)
class Target:
    kind: str                # goal, key, door, ball, box or frontier
    pos: tuple
    colour: str = ""
    state: str = ""


class CognitiveMap:
    def __init__(self, physics=None):
        self.physics = physics or InnatePhysics()
        self.clear()

    def clear(self) -> None:
        self.pos, self.dir, self.carrying = (0, 0), 0, None
        self.cells: dict[tuple, Cell] = {}
        self._pending = None

    def _open(self, pos) -> bool:
        cell = self.cells.get(pos)
        return cell is not None and self.physics.can_enter(cell, self.carrying)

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

    def observe(self, view, moved: bool | None = None) -> None:
        """moved: whether the last forward moved you, when something else knows
        (optic flow); otherwise the innate rule decides."""
        if self._pending == "forward":
            if moved is None:
                moved = passable(self.cells.get(self.front()))
        if moved:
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
            if p == self.pos or self.physics.can_enter(c, self.carrying):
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
        found = self.route_to_any([target])
        return None if found is None else found[1]

    def route_to_any(self, targets) -> tuple[Target, list[str]] | None:
        """(target, route) for whichever target is reached first: one search for
        all of them, so many candidates cost no more than one."""
        onto = {t.pos: t for t in targets if t.kind == "goal"}
        facing = {t.pos: t for t in sorted(targets, key=lambda t: (t.kind, t.pos)) if t.kind != "goal"}
        if not onto and not facing:
            return None

        def arrived(pos, d):
            return onto.get(pos) or facing.get(self.front(pos, d))

        start = (self.pos, self.dir)
        hit = arrived(*start)
        if hit:
            return hit, []
        m = self.physics.motor(self.carrying)
        if m is None:
            return None                                  # it does not know how to move yet
        open_cache: dict = {}

        def is_open(p):
            if p not in open_cache:
                open_cache[p] = self._open(p)
            return open_cache[p]

        prev = {start: None}
        queue = deque([start])
        while queue:
            pos, d = queue.popleft()
            for act, nxt in ((m["left"], (pos, (d - 1) % 4)), (m["right"], (pos, (d + 1) % 4)),
                             (m["forward"], (self.front(pos, d), d))):
                if nxt in prev or (act == m["forward"] and not is_open(nxt[0])):
                    continue
                prev[nxt] = ((pos, d), act)
                hit = arrived(*nxt)
                if hit:
                    path, node = [], nxt
                    while prev[node] is not None:
                        node, a = prev[node]
                        path.append(a)
                    return hit, path[::-1]
                queue.append(nxt)
        return None

    def nearest(self, kind: str):
        """(target, route) for the closest reachable target of a kind, or None."""
        return self.route_to_any([t for t in self.targets() if t.kind == kind])

    def render(self) -> str:
        xs = [p[0] for p in self.cells] + [self.pos[0]]
        ys = [p[1] for p in self.cells] + [self.pos[1]]
        rows = []
        for y in range(min(ys), max(ys) + 1):
            rows.append(" ".join(">v<^"[self.dir] if (x, y) == self.pos
                                 else char(self.cells[(x, y)]) if (x, y) in self.cells else "?"
                                 for x in range(min(xs), max(xs) + 1)))
        return "Your map of this place (north is up; the arrow is you):\n" + "\n".join(rows)
