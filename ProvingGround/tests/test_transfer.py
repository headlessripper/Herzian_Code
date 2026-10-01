from collections import deque

import pytest

pytest.importorskip("minigrid")

from Executive_Drive.WorldModel.cognitive_map import Cell
from Executive_Drive.WorldModel.forward_model import ForwardModel
from ProvingGround.embodied import transfer as T
from ProvingGround.embodied.contestants import RandomWalker
from ProvingGround.embodied.grid import GridEnv
from ProvingGround.store import ResultStore


def _reachable(u, start, goal, through):
    """BFS over free cells, the goal and the one door that `through` opens."""
    seen, q = {start}, deque([start])
    while q:
        p = q.popleft()
        if p == goal:
            return True
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (p[0] + dx, p[1] + dy)
            c = u.grid.get(*n)
            if n not in seen and (c is None or c.type in ("goal", "key") or (c.type == "door" and c.color == through)):
                seen.add(n)
                q.append(n)
    return False


@pytest.mark.parametrize("env_id,palette", [("AlphaTwoDoors-Train-v0", T.TRAIN_PALETTE),
                                            ("AlphaTwoDoors-Test-v0", T.TEST_PALETTE)])
def test_two_doors_has_a_key_for_one_of_two_locked_doors(env_id, palette):
    env = GridEnv(env_id, 0)
    try:
        for k in range(10):
            env.reset(k)
            u = env.env.unwrapped
            cells = [u.grid.get(x, y) for x in range(u.width) for y in range(u.height)]
            doors = [c for c in cells if c is not None and c.type == "door"]
            keys = [c for c in cells if c is not None and c.type == "key"]
            assert len(doors) == 2 and all(d.is_locked for d in doors) and doors[0].color != doors[1].color
            assert len(keys) == 1 and keys[0].color in {d.color for d in doors}
            assert {d.color for d in doors} <= set(palette)
            start = tuple(int(v) for v in u.agent_pos)
            goal = (u.width - 2, u.height - 2)
            assert _reachable(u, start, goal, keys[0].color)
            assert not _reachable(u, start, goal, through=None)
    finally:
        env.close()


def test_the_same_seed_gives_the_same_two_doors():
    a, b = GridEnv("AlphaTwoDoors-Test-v0", 3), GridEnv("AlphaTwoDoors-Test-v0", 3)
    try:
        a.reset(2), b.reset(2)
        assert a.env.unwrapped.grid.encode().tolist() == b.env.unwrapped.grid.encode().tolist()
    finally:
        a.close(), b.close()


def test_savings_prefers_fewer_deaths_then_more_solved_then_fewer_steps():
    s = lambda d, v, st: {"deaths": d, "solved": v, "steps": st}
    assert T.savings(s(0, 5, 900), s(1, 9, 100))
    assert not T.savings(s(1, 9, 100), s(0, 5, 900))
    assert T.savings(s(0, 6, 900), s(0, 5, 100))
    assert T.savings(s(0, 5, 99), s(0, 5, 100))
    assert not T.savings(s(0, 5, 100), s(0, 5, 100))


def test_the_probes_read_the_model():
    fused = ForwardModel(features=False)
    assert not T._probe_tiles(fused)["right"] and not T._probe_doors(fused)["right"]
    m = ForwardModel()
    for _ in range(60):             # lava (red) hurts; a blue floor never seen; keys open their own colour
        m.learn(Cell("lava", "red"), None, "forward", True, Cell("lava", "red"), None, hurt=True)
        m.learn(Cell("empty"), None, "forward", True, Cell("empty"), None)
        for d in T.TRAIN_PALETTE:
            for k in T.TRAIN_PALETTE:
                door = Cell("door", d, "locked")
                m.learn(door, Cell("key", k), "toggle", False, Cell("door", d, "open") if d == k else door,
                        Cell("key", k))
    assert T._probe_doors(m)["right"]
    p = T._probe_tiles(m)
    assert p["red_hurt"] > p["blue_hurt"]


def test_a_scenario_runs_both_learners(monkeypatch):
    plays = []

    def fake_play(env, contestant, k):
        plays.append(env.env_id)
        return {"solved": k % 2 == 0, "reward": 0.5, "steps": 7, "hurt": False}
    monkeypatch.setattr(T, "play_episode", fake_play)
    rec = T.run_scenario(T.SCENARIOS["lava_to_tiles"], "random", lambda cfg, s: RandomWalker(s), train=2, test=3)
    assert plays == ["MiniGrid-LavaCrossingS9N1-v0"] * 2 + ["MiniGrid-SimpleCrossingS9N1-v0"] * 3 + \
        ["MiniGrid-SimpleCrossingS9N1-v0"] * 5
    assert rec["lesson"]["episodes"] == 3 and rec["control"]["solved"] == 2
    assert rec["lesson_probe"] is None and not rec["zero_shot"] and not rec["savings"]


def test_the_tier_records_both_checks(monkeypatch, tmp_path):
    monkeypatch.setattr(T, "play_episode", lambda env, c, k: {"solved": True, "reward": 0.9, "steps": 3,
                                                               "hurt": False})
    monkeypatch.setattr(T, "TRAIN", 1)
    monkeypatch.setattr(T, "TEST", 1)
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = T.run_transfer_tier(store, configs=["random", "boom"],
                              contestant_factory=lambda cfg, s: RandomWalker(s) if cfg == "random" else 1 / 0,
                              model_id_fn=lambda: "fake")
    rows = {(r["scenario"], r["check_name"], r["config"]): r for r in store.results(rid)}
    assert rows[("lava_to_tiles", "zero_shot", "random")]["outcome"] == "fail"
    assert rows[("door_colours", "savings", "random")]["outcome"] == "fail"
    assert rows[("door_colours", "zero_shot", "boom")]["outcome"] == "error"
    assert store.run(rid)["tier"] == "transfer" and store.run(rid)["finished"]
