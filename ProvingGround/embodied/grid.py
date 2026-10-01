"""MiniGrid for the Proving Ground (Phase 9b): a seeded environment wrapper and
what a contestant may see of it.

A View is the agent's own 7x7 egocentric view (self at the bottom middle, facing
up), its facing direction, what it carries and the mission. The true position is
never in a View. MiniGrid's encoding is copied here so views render without the
package; GridEnv imports it lazily. watch=True opens MiniGrid's own window."""
from __future__ import annotations

from dataclasses import dataclass, replace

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
    hurt: bool = False        # the step ended the episode badly: pain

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
    def __init__(self, env_id: str, seed: int = 0, watch: bool = False, rules=None, hazard_rate=None):
        import gymnasium as gym
        import minigrid  # noqa: F401  (registers the environments)
        from .mazes import register
        from .transfer import register as register_transfer
        register()
        register_transfer()
        kw = {"render_mode": "human"} if watch else {}
        self.env = gym.make(env_id, **kw)
        if watch:
            self.env.unwrapped.metadata["render_fps"] = WATCH_FPS
        if rules is not None:
            from .physics import PhysicsEnv
            self.env = (PhysicsEnv(self.env, rules) if hazard_rate is None
                        else PhysicsEnv(self.env, rules, hazard_rate=hazard_rate))
        self.env_id, self.seed = env_id, seed
        self.caption = ""                   # shown in the watch window's title

    @property
    def max_steps(self) -> int:
        return int(self.env.unwrapped.max_steps)

    def reset(self, episode: int) -> View:
        obs, _ = self.env.reset(seed=self.seed * 1000 + episode)
        if self.caption and self.env.unwrapped.render_mode == "human":
            import pygame
            pygame.display.set_caption(f"{self.caption} | episode {episode + 1}")
        return from_obs(obs)

    def step(self, action: str) -> tuple[View, float, bool]:
        obs, reward, terminated, truncated, _ = self.env.step(_ACTION_ID[action])
        view = from_obs(obs)
        if terminated and reward <= 0:                 # the episode ended badly: pain
            view = replace(view, hurt=True)
        return view, float(reward), bool(terminated or truncated)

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
