import numpy as np
import pytest
from Memory_Drive.Plasticity.plasticity import FastWeightMemory, PredictiveMemory


def _unit(seed, dim=16):
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-8)


def test_conforms_to_protocol():
    assert isinstance(FastWeightMemory(), PredictiveMemory)


def test_untrained_surprise_is_max():
    m = FastWeightMemory()
    a, b = _unit(1), _unit(2)
    assert m.learn(a, b) == pytest.approx(1.0)


def test_repeated_pair_surprise_decreases():
    m = FastWeightMemory(eta=0.5)
    a, b = _unit(1), _unit(2)
    trail = [m.learn(a, b) for _ in range(6)]
    # monotonically non-increasing, and a large net drop from first to last
    assert all(trail[i + 1] <= trail[i] + 1e-6 for i in range(len(trail) - 1))
    assert trail[0] > 0.9 and trail[-1] < 0.2


def test_novel_cue_spikes_relative_to_settled():
    m = FastWeightMemory(eta=0.5)
    a, b = _unit(1), _unit(2)
    for _ in range(6):
        settled = m.learn(a, b)
    c, d = _unit(3), _unit(4)          # an association it has never seen
    spike = m.learn(c, d)
    assert spike > settled + 0.3


def test_surprise_always_bounded():
    m = FastWeightMemory(eta=2.0)       # aggressive rate, may overshoot
    a, b = _unit(5), _unit(6)
    for _ in range(20):
        s = m.learn(a, b)
        assert 0.0 <= s <= 1.0


def test_failsoft_bad_inputs_never_raise():
    m = FastWeightMemory()
    good = _unit(1)
    assert m.learn(None, good) is None
    assert m.learn(good, None) is None
    assert m.learn(np.array([]), good) is None
    assert m.learn(good, np.array([np.nan, np.nan])) is None
    assert m.learn(good, _unit(2, dim=8)) is None     # size mismatch
    assert np.allclose(m.predict(None), 0.0)


def test_persistence_roundtrip(tmp_path):
    p = str(tmp_path / "w.npz")
    m = FastWeightMemory(path=p, eta=0.5)
    a, b = _unit(1), _unit(2)
    for _ in range(3):
        m.learn(a, b)
    m.save()
    m2 = FastWeightMemory(path=p)
    assert m2.W is not None
    assert np.allclose(m2.W, m.W)
    assert m2.dim == m.dim


def test_dim_mismatch_load_resets(tmp_path, monkeypatch):
    p = str(tmp_path / "w.npz")
    np.savez(p, W=np.zeros((4, 4), dtype=np.float32))   # a 4-dim world
    m = FastWeightMemory(path=p)                         # loads the 4x4
    assert m.dim == 4
    # a 16-dim cue must not raise; it is refused against the established 4x4
    assert m.learn(_unit(1, dim=16), _unit(2, dim=16)) is None


def test_missing_file_starts_blank(tmp_path):
    m = FastWeightMemory(path=str(tmp_path / "nope.npz"))
    assert m.W is None and m.dim is None
