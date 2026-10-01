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
