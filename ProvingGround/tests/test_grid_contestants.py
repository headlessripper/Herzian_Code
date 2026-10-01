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
