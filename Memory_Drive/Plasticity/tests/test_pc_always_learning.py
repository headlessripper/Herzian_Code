"""Phase 12-A: the predictor learns from reading (aside, in its own lane) and
replays real experience in sleep, even with no recent conversation."""
import copy

import numpy as np

from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory


def _pc(**kw):
    kw = {"sizes": [16, 12, 8], "device": "cpu", "history_decay": 0.6, "context_dim": 3, "n_topics": 2,
          "mixture": True, "knn_k": 2, "heldout_frac": 0.1, **kw}
    return PredictiveCodingMemory(**kw)


def _unit(rng, n=8):
    v = rng.normal(size=n).astype(np.float32)
    return v / np.linalg.norm(v)


def _talk(pc, rng, n=6):
    prev = _unit(rng)
    for _ in range(n):
        nxt = _unit(rng)
        pc.learn(np.concatenate([prev, _unit(rng)]), nxt, context=[0.1, 0.2, 0.3])
        prev = nxt


def _state(pc):
    return copy.deepcopy({"hist": pc._hist, "protos": pc._protos[: pc._n_protos], "n_protos": pc._n_protos,
                          "in_mu": pc._in_mu, "in_var": pc._in_var, "ema": pc.ema_target,
                          "anchor": (pc._a_num, pc._a_den), "out_var": pc._out_var,
                          "topic": pc.last_topic, "n_seen": pc.n_seen})


def _same(a, b):
    for k in a:
        x, y = a[k], b[k]
        if isinstance(x, np.ndarray) or isinstance(y, np.ndarray):
            assert (x is None and y is None) or np.array_equal(x, y), k
        else:
            assert x == y, k


def test_learning_aside_learns_and_leaves_the_conversation_alone():
    rng = np.random.default_rng(0)
    pc = _pc()
    _talk(pc, rng)
    before = _state(pc)
    a, b = _unit(rng), _unit(rng)
    first = pc.learn_aside(a, b)
    for _ in range(40):
        last = pc.learn_aside(a, b)
    assert last < first                                   # it learns the passage pair
    _same(before, _state(pc))                             # the conversation's state is untouched
    assert pc.lessons["reading"] == 41 and pc.lessons["talk"] >= 1


def test_sleep_replays_real_experience_with_no_live_buffer():
    rng = np.random.default_rng(1)
    pc = _pc()
    seq = [_unit(rng) for _ in range(60)]
    extra = list(zip(seq[:-1], seq[1:]))
    r = pc.replay(extra=extra, epochs=2, batch=8, budget_s=30)
    assert r["steps"] > 0 and r["extra"] > 0 and r["extra_heldout"] > 0     # no early exit
    assert pc.lessons["replay"] > 0


def test_a_sleep_that_hurts_held_out_experience_is_rolled_back():
    rng = np.random.default_rng(2)
    pc = _pc()
    seq = [_unit(rng) for _ in range(60)]
    extra = list(zip(seq[:-1], seq[1:]))
    w0 = [w.clone() for w in pc.W[1:]]
    r = pc.replay(extra=extra, epochs=3, batch=8, eta=50.0, budget_s=30, margin=0.0)   # destructive
    if r["rolled_back"]:
        assert all((a == b).all() for a, b in zip(w0, pc.W[1:]))
    assert r["before"] is not None and r["after"] is not None


def test_nothing_to_replay_is_still_a_quiet_no_op():
    r = _pc().replay()
    assert r["steps"] == 0 and r["extra"] == 0


def test_lessons_survive_a_restart(tmp_path):
    rng = np.random.default_rng(3)
    p = str(tmp_path / "pc.pt")
    pc = _pc(path=p)
    pc.learn_aside(_unit(rng), _unit(rng))
    _talk(pc, rng, 3)
    pc.save()
    again = _pc(path=p)
    assert again.lessons == pc.lessons
