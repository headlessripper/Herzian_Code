"""tools/pc_eval.py on synthetic sequences: planted structure is learnable,
order-free data is not, and copy-last wins when turns just repeat."""
import numpy as np
import pytest

pytest.importorskip("torch")
from tools.pc_eval import evaluate, history_texts, shuffled_control


def _unit(rng, d=384):
    v = rng.standard_normal(d).astype(np.float32)
    return v / np.linalg.norm(v)


def _cycle(n, k=3, noise=0.05, seed=0):
    rng = np.random.default_rng(seed)
    protos = [_unit(rng) for _ in range(k)]
    out = []
    for i in range(n):
        v = protos[i % k] + noise * _unit(rng)
        out.append(v / np.linalg.norm(v))
    return out


def test_planted_cycle_beats_copy_last():
    r = evaluate(_cycle(90), epochs=3)
    assert r["skill_copy"] > 0.3
    assert r["n_train"] + r["n_test"] == 89


def test_shuffled_control_loses_the_structure():
    seq = _cycle(90)
    real = evaluate(seq, epochs=3)["skill_copy"]
    ctrl = shuffled_control(seq, epochs=3)["skill_copy"]
    assert ctrl < real - 0.2


def test_topic_drift_is_copy_lasts_game():
    # a random walk (each turn = the last one plus fresh drift) has no structure
    # beyond persistence: copy-last is optimal, so the organ cannot beat it.
    rng = np.random.default_rng(1)
    seq = [_unit(rng)]
    for _ in range(60):
        v = seq[-1] + 0.1 * _unit(rng)
        seq.append(v / np.linalg.norm(v))
    assert evaluate(seq)["skill_copy"] < 0.05


def test_too_short_is_rejected():
    with pytest.raises(ValueError):
        evaluate(_cycle(3))


def test_history_empty_state_dir_is_fail_soft(tmp_path):
    texts, source = history_texts(str(tmp_path))
    assert texts == [] and source == "telemetry"


def test_verdict_requires_both_baselines_and_the_control():
    from tools.pc_eval import verdict
    lose_mean = {"skill_copy": 0.07, "skill_mean": -0.05}
    assert "running mean" in verdict(lose_mean, {"skill_copy": 0.3, "skill_mean": 0.0})
    both = {"skill_copy": 0.4, "skill_mean": 0.2}
    assert "not sequential" in verdict(both, {"skill_copy": 0.5, "skill_mean": 0.3})
    assert "learning sequential" in verdict(both, {"skill_copy": 0.3, "skill_mean": -0.1})
