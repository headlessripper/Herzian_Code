import numpy as np
import pytest

torch = pytest.importorskip("torch")  # skip cleanly where torch is absent

from Memory_Drive.Plasticity.plasticity import PredictiveMemory
from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory


def _unit(seed, dim=384):
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-8)


def _organ(**kw):
    kw.setdefault("device", "cpu")     # deterministic, portable
    return PredictiveCodingMemory(**kw)


def test_conforms_to_protocol():
    assert isinstance(_organ(), PredictiveMemory)


def test_predict_returns_finite_same_dim_vector():
    m = _organ()
    out = m.predict(_unit(1))
    assert out.shape == (384,)
    assert np.all(np.isfinite(out))


def test_untrained_surprise_is_high():
    m = _organ()
    s = m.learn(_unit(1), _unit(2))
    assert 0.7 <= s <= 1.0


def test_repeated_pair_surprise_drops_substantially():
    m = _organ(eta=0.3)
    a, b = _unit(1), _unit(2)
    trail = [m.learn(a, b) for _ in range(25)]
    assert trail[0] > 0.7
    assert trail[-1] < trail[0] - 0.3   # clear learning
    assert trail[-1] < 0.5


def test_novel_cue_spikes_relative_to_settled():
    m = _organ(eta=0.3)
    a, b = _unit(1), _unit(2)
    settled = 1.0
    for _ in range(25):
        settled = m.learn(a, b)
    spike = m.learn(_unit(3), _unit(4))   # never-seen association
    assert spike > settled + 0.2


def test_surprise_always_bounded():
    m = _organ(eta=1.0)                    # aggressive, may overshoot
    a, b = _unit(5), _unit(6)
    for _ in range(30):
        s = m.learn(a, b)
        assert 0.0 <= s <= 1.0


def test_learning_moves_multiple_layers():
    m = _organ(eta=0.3)
    before = [w.clone() for w in m.W[1:]]
    for _ in range(5):
        m.learn(_unit(1), _unit(2))
    changed = sum(1 for w0, w1 in zip(before, m.W[1:])
                  if not torch.allclose(w0, w1))
    assert changed >= 2               # guards the zero-init dead-layer trap


def test_failsoft_bad_inputs_never_raise():
    m = _organ()
    good = _unit(1)
    assert m.learn(None, good) is None
    assert m.learn(good, None) is None
    assert m.learn(np.array([]), good) is None
    assert m.learn(good, np.array([np.nan] * 384)) is None
    assert m.learn(good, _unit(2, dim=8)) is None      # size mismatch
    assert np.allclose(m.predict(None), 0.0)


def test_persistence_roundtrip(tmp_path):
    p = str(tmp_path / "pc.pt")
    m = _organ(path=p, eta=0.3)
    a, b = _unit(1), _unit(2)
    for _ in range(5):
        m.learn(a, b)
    m.save(replay=True)                       # the episodic expert recalls the buffer
    cue = _unit(7)
    expected = m.predict(cue)
    m2 = _organ(path=p)
    assert np.allclose(m2.predict(cue), expected, atol=1e-3)   # buffer is float16 on disk


def test_missing_file_starts_blank_and_usable(tmp_path):
    m = _organ(path=str(tmp_path / "nope.pt"))
    assert m.W[1] is not None                 # freshly initialised, not None
    assert np.all(np.isfinite(m.predict(_unit(1))))


def test_corrupt_file_starts_blank(tmp_path):
    p = tmp_path / "bad.pt"
    p.write_bytes(b"not a torch file")
    m = _organ(path=str(p))                    # must not raise
    assert m.W[1] is not None


def test_device_reported():
    m = _organ()
    assert m.device in ("cpu", "cuda")
    if torch.cuda.is_available():
        cm = PredictiveCodingMemory()          # default device
        assert cm.W[1].is_cuda
