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


def test_it_skips_a_door_its_key_does_not_fit():
    from Executive_Drive.WorldModel.cognitive_map import Cell, Target
    c = PredictiveOrganContestant(TEMP, 0)
    try:
        key = Cell("key", "yellow")
        for _ in range(40):
            for colour in ("yellow", "purple"):
                door = Cell("door", colour, "locked")
                for a in ACTIONS:
                    opens = a == "toggle" and colour == "yellow"
                    c.model.learn(door, key, a, False, Cell("door", colour, "open") if opens else door, key,
                                  turned=a if a in ("left", "right") else "none")
        c.map.carrying = key
        c.map.cells[(1, 0)], c.map.cells[(2, 0)] = Cell("door", "yellow", "locked"), Cell("door", "purple", "locked")
        assert c._wanted(Target("door", (1, 0), "yellow", "locked"))
        assert not c._wanted(Target("door", (2, 0), "purple", "locked"))
        assert c._wanted(Target("goal", (3, 0)))
    finally:
        c.close()
