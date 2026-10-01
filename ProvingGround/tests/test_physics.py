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
    u.agent_pos, u.agent_dir = (1, 2), 2                       # facing the world's edge
    env.step(ID["forward"])
    assert tuple(u.agent_pos) == (1, 2)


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
                    if c is None or c.type in ("door", "key"):   # a key is picked up on the way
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
