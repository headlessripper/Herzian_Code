"""Phase 13: the learned retriever maps a turn to the memory that turns out useful."""
import numpy as np

from Memory_Drive.Plasticity import retriever as R


def _u(rng, n=8):
    v = rng.normal(size=n).astype(np.float32)
    return v / np.linalg.norm(v)


def test_it_learns_a_turn_to_memory_mapping_and_earns_trust(tmp_path):
    rng = np.random.default_rng(0)
    pairs = [(_u(rng), _u(rng)) for _ in range(5)]
    head = R.RetrievalHead(str(tmp_path / "r.pt"), dim=8, hidden=16)
    assert not head.ready
    first = [head.learn(t, m) for t, m in pairs]
    for _ in range(30):
        last = [head.learn(t, m) for t, m in pairs]
    assert np.mean(last) > np.mean(first) and head.lessons == 155
    assert head.ready == (head.quality >= R.MIN_QUALITY)
    again = R.RetrievalHead(str(tmp_path / "r.pt"), dim=8, hidden=16)
    assert again.lessons == head.lessons and abs(again.quality - head.quality) < 1e-9
    assert np.allclose(again.predict(pairs[0][0]), head.predict(pairs[0][0]), atol=1e-5)


def test_wrong_sizes_are_ignored():
    head = R.RetrievalHead(None, dim=8, hidden=16)
    assert head.predict(np.ones(5)) is None and head.learn(np.ones(5), np.ones(8)) == 0.0
