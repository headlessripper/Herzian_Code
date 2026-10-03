"""Phase 7.5 C1-C3: centred delta prediction, the reply-aware cue, batched
replay with a held-out guard, and v1 checkpoint migration."""
import os

import numpy as np
import pytest

torch = pytest.importorskip("torch")
from Memory_Drive.Plasticity.predictive_coding import VERSION, PredictiveCodingMemory


def _unit(rng, d=384):
    v = rng.standard_normal(d).astype(np.float32)
    return v / np.linalg.norm(v)


def _pc(**kw):
    kw.setdefault("device", "cpu")
    return PredictiveCodingMemory(**kw)


def _cycle(n, k=3, noise=0.05, seed=0):
    rng = np.random.default_rng(seed)
    protos = [_unit(rng) for _ in range(k)]
    out = []
    for i in range(n):
        v = protos[i % k] + noise * _unit(rng)
        out.append(v / np.linalg.norm(v))
    return out


def test_untrained_delta_net_starts_at_copy_last():
    rng = np.random.default_rng(0)
    a = _unit(rng)
    pred = _pc().predict(a)
    # zero-ish output + the last turn: "same as last time" is the default
    assert np.linalg.norm(pred - a) < 0.2 * np.linalg.norm(a)


def test_batch_of_one_equals_the_online_step():
    rng = np.random.default_rng(1)
    c, t = _unit(rng), _unit(rng)
    x = _pc(heldout_frac=0.0)
    y = _pc(heldout_frac=0.0)
    x.learn(c, t)
    y.learn_batch([c], [t], eta=y.eta)
    for wx, wy in zip(x.W[1:], y.W[1:]):
        assert torch.allclose(wx, wy, atol=1e-6)


def test_reply_aware_cue_predicts_a_user_sized_turn():
    rng = np.random.default_rng(2)
    pc = _pc(sizes=[768, 256, 128, 384])
    cue = np.concatenate([_unit(rng), _unit(rng)])
    assert pc.predict(cue).shape == (384,)
    assert 0.0 <= pc.learn(cue, _unit(rng)) <= 1.0
    assert pc.learn(_unit(rng), _unit(rng)) is None       # a 384 cue is rejected


def test_heldout_transitions_are_spread_and_never_trained():
    pc = _pc()
    flags = [pc._is_heldout(i) for i in range(1000)]
    assert 0.07 < sum(flags) / 1000 < 0.13
    rng = np.random.default_rng(3)
    first = pc._is_heldout(0)
    before = [w.clone() for w in pc.W[1:]]
    pc.learn(_unit(rng), _unit(rng))                      # transition 0
    moved = any(not torch.allclose(a, b) for a, b in zip(before, pc.W[1:]))
    assert moved != first


def test_replay_improves_heldout_skill_on_planted_structure():
    seq = _cycle(120)
    pc = _pc()
    for c, t in zip(seq[:-1], seq[1:]):
        pc.learn(c, t)
    before = pc.heldout_skill()
    stats = pc.replay(budget_s=60)          # the defaults sleep uses
    after = pc.heldout_skill()
    assert stats["steps"] > 0 and not stats["rolled_back"]
    assert after["net_copy"] > before["net_copy"]          # replay trains the net
    assert after["net_copy"] > 0.3 and after["net_mean"] > 0.0
    assert after["skill_copy"] > 0.3 and after["skill_mean"] > 0.0


def test_replay_that_hurts_is_rolled_back():
    seq = _cycle(80)
    pc = _pc(eta=0.05)
    for c, t in zip(seq[:-1], seq[1:]):
        pc.learn(c, t)
    pc.replay(epochs=5, batch=16, eta=0.05, budget_s=30)
    keep = [w.clone() for w in pc.W[1:]]

    def sabotage(cues, targets, eta=None):
        for l in range(1, len(pc.W)):
            pc.W[l] = torch.randn_like(pc.W[l])
        return len(cues)
    pc.learn_batch = sabotage
    stats = pc.replay(epochs=1, batch=16)
    assert stats["rolled_back"]
    assert all(torch.allclose(a, b) for a, b in zip(keep, pc.W[1:]))


def test_replay_buffer_round_trips_and_caps(tmp_path):
    p = str(tmp_path / "pc.pt")
    pc = _pc(path=p, replay_capacity=10)
    rng = np.random.default_rng(4)
    for _ in range(15):
        pc.learn(_unit(rng), _unit(rng))
    assert pc.replay_len == 10
    pc.save(replay=True)
    assert os.path.exists(str(tmp_path / "pc_replay.npz"))
    again = _pc(path=p, replay_capacity=10)
    assert again.replay_len == 10 and again.n_seen == 15
    assert np.allclose(again._buf_t[-1], pc._buf_t[-1], atol=1e-3)   # float16 on disk


def test_v1_checkpoint_is_archived_not_reused(tmp_path):
    p = str(tmp_path / "alpha_pc_net.pt")
    old = _pc(path=p, sizes=[384, 256, 128, 384])
    old.save()
    data = torch.load(p, weights_only=False)
    data.pop("version")                                  # what 7.2 wrote
    torch.save(data, p)
    new = _pc(path=p, sizes=[768, 256, 128, 384])
    assert os.path.exists(str(tmp_path / "alpha_pc_net.v1.pt"))
    assert new.W[1].shape == (256, new.in_dim)
    new.save()
    assert torch.load(p, weights_only=False)["version"] == VERSION


def test_config_not_checkpoint_sets_the_learning_rate(tmp_path):
    p = str(tmp_path / "pc.pt")
    _pc(path=p, eta=0.3).save()
    assert _pc(path=p, eta=0.02).eta == 0.02
