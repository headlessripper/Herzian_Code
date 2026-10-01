import pytest

pytest.importorskip("minigrid")

from ProvingGround.embodied import climb as C
from ProvingGround.embodied.contestants import RandomWalker
from ProvingGround.store import ResultStore


def test_the_ladder_and_its_physics():
    assert len(C.LADDER) == 17 and C.LADDER[0][0] == "empty" and C.LADDER[-1][0] == "sixchain"
    assert C.rules_for(1, 0).is_normal()
    assert C.rules_for(5, 0) == C.rules_for(5, 0)
    assert any(not C.rules_for(r, 0).is_normal() for r in range(2, 18))


def _fake(monkeypatch, pattern):
    calls = []

    def fake_play(env, contestant, k):
        calls.append(k)
        return {"solved": pattern(len(calls)), "reward": 0.9, "steps": 3}
    monkeypatch.setattr(C, "play_episode", fake_play)


def test_promotion_after_the_minimum(monkeypatch):
    _fake(monkeypatch, lambda n: True)
    rungs = C.climb(RandomWalker(0))
    assert len(rungs) == 17 and all(r["promoted"] and r["episodes"] == C.MIN_EPISODES for r in rungs)


def test_a_plateau_ends_the_climb(monkeypatch):
    _fake(monkeypatch, lambda n: False)
    rungs = C.climb(RandomWalker(0))
    assert len(rungs) == 1 and not rungs[0]["promoted"] and rungs[0]["episodes"] == C.MAX_EPISODES


def test_the_tier_records_rungs_and_the_summary(monkeypatch, tmp_path):
    _fake(monkeypatch, lambda n: n <= 10)
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = C.run_climb_tier(store, configs=["random", "boom"],
                           contestant_factory=lambda cfg, s: RandomWalker(s) if cfg == "random" else 1 / 0,
                           model_id_fn=lambda: "fake")
    rows = {(r["scenario"], r["check_name"], r["config"]): r for r in store.results(rid)}
    assert rows[("r01-empty", "promoted", "random")]["outcome"] == "pass"
    assert rows[("climb", "reaches the top", "random")]["outcome"] == "fail"
    assert rows[("climb", "reaches the top", "boom")]["outcome"] == "error"
    assert store.run(rid)["tier"] == "climb" and store.run(rid)["finished"]


def test_a_crash_mid_climb_keeps_the_rungs_already_climbed(monkeypatch, tmp_path):
    n = {"eps": 0}

    def fake_play(env, contestant, k):
        n["eps"] += 1
        if n["eps"] > 12:
            raise AssertionError("boom")
        return {"solved": True, "reward": 0.9, "steps": 3}
    monkeypatch.setattr(C, "play_episode", fake_play)
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = C.run_climb_tier(store, configs=["random"], contestant_factory=lambda cfg, s: RandomWalker(s),
                           model_id_fn=lambda: "fake")
    rows = {(r["scenario"], r["check_name"]): r for r in store.results(rid)}
    assert rows[("r02-doorkey5", "promoted")]["outcome"] == "pass"
    assert rows[("climb", "reaches the top")]["outcome"] == "error"
    assert rows[("climb", "reaches the top")]["value"] == 2


def test_each_trial_is_a_climb_on_its_own_seed(monkeypatch, tmp_path):
    _fake(monkeypatch, lambda n: n % 30 <= 5)
    seen = []
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = C.run_climb_tier(store, configs=["random"], trials=2, model_id_fn=lambda: "fake",
                           contestant_factory=lambda cfg, s: seen.append(s) or RandomWalker(s))
    assert seen == [0, 1]
    tops = [r for r in store.results(rid) if r["scenario"] == "climb"]
    assert sorted(r["trial"] for r in tops) == [0, 1]
