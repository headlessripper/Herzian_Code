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
