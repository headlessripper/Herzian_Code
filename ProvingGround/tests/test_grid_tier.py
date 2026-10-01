import pytest

pytest.importorskip("minigrid")

from ProvingGround.embodied.contestants import MapOrganContestant, RandomWalker
from ProvingGround.embodied.tier import checks_for, metrics, run_grid_tier
from ProvingGround.store import ResultStore
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


def factory(config, seed):
    if config == "map_organs":
        return MapOrganContestant(TEMP, seed)
    if config == "boom":
        raise RuntimeError("no cortex")
    return RandomWalker(seed)


def test_metrics_and_the_ceiling_rule():
    eps = [{"solved": True, "reward": r, "steps": 5} for r in (0.5, 0.5, 0.5, 0.5, 0.5, 0.9, 0.9, 0.9, 0.9, 0.9)]
    m = metrics(eps)
    assert m["first5"] == 0.5 and m["last5"] == 0.9 and abs(m["slope"] - 0.4) < 1e-9
    assert m["success_rate"] == 1.0 and m["total_steps"] == 50
    flat = metrics([{"solved": True, "reward": 0.9, "steps": 5}] * 10)
    assert dict((n, ok) for n, ok, _ in checks_for(flat, 0.1))["improves"]          # at ceiling
    stuck = metrics([{"solved": False, "reward": 0.0, "steps": 5}] * 10)
    assert not dict((n, ok) for n, ok, _ in checks_for(stuck, 0.0))["improves"]
    assert not dict((n, ok) for n, ok, _ in checks_for(stuck, 0.0))["beats_random"]


def test_every_env_and_contestant_is_scored_into_the_store(tmp_path):
    store = ResultStore(str(tmp_path / "r.sqlite"))
    events = []
    rid = run_grid_tier(store, configs=["map_organs", "random", "boom"], envs=["empty"], episodes=3,
                        contestant_factory=factory, progress=events.append, model_id_fn=lambda: "fake")
    rows = store.results(rid)
    by = {(r["scenario"], r["check_name"], r["config"]): r["outcome"] for r in rows}
    assert by[("empty", "beats_random", "map_organs")] in ("pass", "fail")
    assert by[("empty", "improves", "map_organs")] in ("pass", "fail")
    assert by[("empty", "floor", "random")] == "skip"
    assert by[("empty", "beats_random", "boom")] == "error"
    assert by[("empty", "improves", "boom")] == "error"
    assert len(events) == 3 and events[-1]["done"] == 3
    run = store.run(rid)
    assert run["tier"] == "grid" and run["finished"]


def test_unknown_env_is_refused(tmp_path):
    with pytest.raises(ValueError):
        run_grid_tier(ResultStore(str(tmp_path / "r.sqlite")), envs=["fourrooms"], contestant_factory=factory)


def test_matched_at():
    from ProvingGround.embodied.tier import matched_at
    ref = [0.9] * 6
    assert matched_at([0.0, 0.0, 0.9, 0.9, 0.9, 0.9], ref) == 3
    assert matched_at([0.0] * 6, ref) is None


def test_predictive_organs_report_accuracy_and_when_they_matched_a(tmp_path):
    from ProvingGround.embodied.contestants import PredictiveOrganContestant

    def f(config, seed):
        if config == "predictive_organs":
            return PredictiveOrganContestant(TEMP, seed)
        return factory(config, seed)
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = run_grid_tier(store, configs=["map_organs", "predictive_organs"], envs=["empty"], episodes=4,
                        contestant_factory=f, model_id_fn=lambda: "fake")
    row = next(r for r in store.results(rid) if r["config"] == "predictive_organs")
    import json
    d = row["detail"]
    d = (json.loads(d) if isinstance(d, str) else d)["detail"]
    assert len(d["accuracy"]) == 4 and "matched_a_at" in d
