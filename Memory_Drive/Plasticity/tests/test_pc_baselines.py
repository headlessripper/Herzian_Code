"""Phase 7.5 C0: the organ is scored against copy-last and running-mean
baselines, prequentially, without changing what learn() returns."""
import numpy as np
import pytest

pytest.importorskip("torch")
from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory


def _unit(rng, d=384):
    v = rng.standard_normal(d).astype(np.float32)
    return v / np.linalg.norm(v)


def test_first_learn_has_copy_baseline_but_no_mean_yet():
    pc = PredictiveCodingMemory(device="cpu")
    rng = np.random.default_rng(0)
    a, b = _unit(rng), _unit(rng)
    pc.learn(a, b)
    s = pc.last_stats
    assert s["err_copy"] == pytest.approx(float(np.linalg.norm(b - a)))
    assert s["err_mean"] is None and s["skill_mean"] is None
    assert s["skill_copy"] is not None


def test_untrained_net_loses_to_copy_on_a_repeated_turn():
    # target == cue: copy-last is perfect, so there's nothing to beat -> None;
    # a near-repeat makes copy-last almost perfect and the untrained net worse.
    pc = PredictiveCodingMemory(device="cpu")
    rng = np.random.default_rng(1)
    a = _unit(rng)
    near = a + 0.01 * _unit(rng)
    pc.learn(a, near)
    assert pc.last_stats["skill_copy"] < 0


def test_return_value_is_unchanged_by_scoring():
    rng = np.random.default_rng(2)
    a, b = _unit(rng), _unit(rng)
    x = PredictiveCodingMemory(device="cpu")
    y = PredictiveCodingMemory(device="cpu")
    y._score_baselines = lambda *args: None      # scoring switched off
    assert x.learn(a, b) == pytest.approx(y.learn(a, b))


def test_ema_persists_across_save_and_load(tmp_path):
    p = str(tmp_path / "pc.pt")
    rng = np.random.default_rng(3)
    pc = PredictiveCodingMemory(path=p, device="cpu")
    pc.learn(_unit(rng), _unit(rng))
    pc.learn(_unit(rng), _unit(rng))
    pc.save()
    again = PredictiveCodingMemory(path=p, device="cpu")
    assert again.ema_target is not None
    assert np.allclose(again.ema_target, pc.ema_target)


def test_old_checkpoint_without_ema_still_loads(tmp_path):
    import torch
    p = str(tmp_path / "pc.pt")
    pc = PredictiveCodingMemory(path=p, device="cpu")
    pc.save()
    data = torch.load(p, weights_only=False)
    data.pop("ema_target")
    torch.save(data, p)
    again = PredictiveCodingMemory(path=p, device="cpu")
    assert again.ema_target is None
