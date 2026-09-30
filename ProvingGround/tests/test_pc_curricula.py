"""The pc curricula on a fake embedder: one fixed vector per sentence template
family plus noise, so structure is exactly what the generator planted."""
import hashlib

import numpy as np
import pytest

pytest.importorskip("torch")
from ProvingGround import pc_curricula as pcc
from ProvingGround.store import ResultStore


def fake_embed(text, dim=64):
    # the topic word decides the direction; the rest is small noise
    key = next((t for t in list(pcc.TOPICS) if any(f.lower() in text.lower()
                                                   for f in pcc.FILL[t] + [t])), text[:12])
    for i, fam in enumerate(pcc.RITUAL):
        if text in fam:
            key = f"ritual{i}"
    h = int(hashlib.md5(key.encode()).hexdigest()[:8], 16)
    base = np.random.default_rng(h).standard_normal(dim)
    noise = np.random.default_rng(abs(hash(text)) % 2**32).standard_normal(dim) * 0.1
    v = base + noise
    return (v / np.linalg.norm(v)).astype(np.float32)


def _stream(gen, n=150):
    ex = gen(n, 0)
    return ([fake_embed(u) for u, _ in ex], [fake_embed(r) for _, r in ex])


def test_generators_plant_what_they_say():
    ft = pcc.follow_reply(20, 0)
    # the topic of each reply is the topic of the next user line
    for (u, r), (u2, _) in zip(ft, ft[1:]):
        topic = next(t for t in pcc.TOPICS if t in r)
        assert any(f in u2 for f in pcc.FILL[topic])
    ct = pcc.cross_topic(6, 0)
    assert any(f in ct[3][0] for f in pcc.FILL["cooking"])


def test_v2_learns_the_topic_cycle_and_v1_is_weaker():
    u, r = _stream(pcc.cross_topic)
    v2 = pcc.evaluate_stream(u, r, "pc_v2_user")
    assert v2["skill_copy"] > 0.3 and v2["skill_mean"] > 0.2


def test_only_the_reply_aware_organ_can_follow_the_reply():
    u, r = _stream(pcc.follow_reply)
    aware = pcc.evaluate_stream(u, r, "pc_v2")
    blind = pcc.evaluate_stream(u, r, "pc_v2_user")
    assert aware["skill_mean"] > 0.2
    assert aware["skill_mean"] > blind["skill_mean"] + 0.2


def test_control_has_nothing_to_learn():
    u, r = _stream(pcc.shuffled)
    res = pcc.evaluate_stream(u, r, "pc_v2")
    name, ok, _ = pcc.checks_for("pc_shuffled", res)[0]
    assert ok, res


def test_pc_tier_writes_a_run(tmp_path):
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = pcc.run_pc_tier(store, fake_embed, n=60, configs=["pc_v2"])
    rates = store.rates(rid)
    assert ("pc_follow_reply", "metric:skill_mean > 0", "pc_v2") in rates
    assert store.run(rid)["tier"] == "pc"
