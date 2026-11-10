from Alpha_Code.gym.families import make
from Alpha_Code.proof import tune as T

from .conftest import FakeInternal
from .test_experiment import FamScripted


class _Exp:
    """Just enough of an experiment for FamScripted to know the dev tasks."""
    def __init__(self, pairs):
        from Alpha_Code.proof.experiment import Arm
        self.arms = [Arm(f"{i}_{k}", fa, fb, T.DEV_SEED + 100 * i + 10 * k, 1)
                     for i in range(pairs) for k, (fa, fb) in enumerate(T.PAIRS)]


def test_bench_plays_every_pair_with_all_organs():
    res = T.bench(1, FamScripted(_Exp(1)), FakeInternal())
    assert len(res["pairs"]) == len(T.PAIRS)
    within = [p for p in res["pairs"] if p["a"] == p["b"]]
    assert all(p["lesson"] and p["b_solved"] for p in within)
    assert 0 <= res["score"] <= 1.25


def test_search_keeps_a_value_only_when_it_scores_higher(monkeypatch, tmp_path):
    calls = []

    def fake(cfg, pairs):
        calls.append(cfg)
        good = cfg["ALPHA_AC_MAX_TOKENS"] == 1024 and cfg["ALPHA_AC_TEMPERATURE"] != 0.5
        return {"score": 1.0 if good else 0.5, "b_solved": 0, "a_solved": 0, "tokens": 1, "minutes": 0, "pairs": []}
    monkeypatch.setattr(T, "run_config", fake)
    out = T.search(1, str(tmp_path / "t.json"))
    assert out["best"]["ALPHA_AC_MAX_TOKENS"] == 1024 and out["best"]["ALPHA_AC_TEMPERATURE"] == 0.2
    assert len(calls) == 1 + sum(len(v) - 1 for _, v in T.SPACE)


def test_dev_seeds_never_touch_experiment_seeds():
    seeds = {T.DEV_SEED + 100 * i + 10 * k + d for i in range(5) for k in range(len(T.PAIRS)) for d in (0, 1)}
    assert min(seeds) >= 95000 and not seeds & set(range(7000, 20000))
