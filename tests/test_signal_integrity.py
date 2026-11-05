"""The learning signals Alpha learns from must be true (audit of 2026-10-16):
a failed capability is a failure, held-out targets never reach fitted
predictors, and memory never compares vectors from two embedding spaces."""
from __future__ import annotations

import numpy as np

from Core.mind import is_failure


def test_failure_labels_are_failures():
    for bad in ("open_app_error", "web_search_error", "reminder_time_unclear", "failed", False, None):
        assert is_failure(bad), bad
    for good in ("assisted", "opened_app", "searched", "reminder_set", "respond_done"):
        assert not is_failure(good), good


def test_wrap_passes_on_a_returned_failure_label():
    from Core.Alpha import Brain
    wrap = Brain._wrap.__get__(object())
    assert wrap(lambda c: "open_app_error")("open x") == "open_app_error"
    assert wrap(lambda c: False)("x") == "failed"
    assert wrap(lambda c: (_ for _ in ()).throw(RuntimeError("boom")))("x") == "failed"
    assert wrap(lambda c: "opened_app")("open x") == "assisted"
    assert wrap(lambda c: None)("x") == "assisted"


def test_mind_marks_a_failure_label_unsuccessful():
    from Core.mind import AlphaMind
    from Executive_Drive.CognitiveLoop.types import Observation
    mind = AlphaMind.__new__(AlphaMind)
    captured = {}

    class Eff:
        def register(self, action, tool):
            captured[action] = tool

    class Router:
        def add_keyword(self, *a): pass
        def add_pattern(self, *a): pass

    mind._handlers, mind.actions, mind.effector, mind.router = {}, [], Eff(), Router()
    mind.register("open_app", lambda c: "open_app_error")
    mind.register("search", lambda c: "assisted")
    obs = Observation(situation="s", text="t")
    assert captured["open_app"](obs).success is False
    assert captured["search"](obs).success is True


def test_heldout_targets_never_reach_the_fitted_predictors():
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
    pc = PredictiveCodingMemory(sizes=[8, 16, 8], heldout_frac=0.5)
    rng = np.random.default_rng(0)
    for _ in range(40):
        pc.learn(rng.normal(size=8).astype(np.float32), rng.normal(size=8).astype(np.float32))
    i = pc.n_seen
    while not pc._is_heldout(i):
        i += 1
    while pc.n_seen < i:                       # advance to a held-out turn
        pc.learn(rng.normal(size=8).astype(np.float32), rng.normal(size=8).astype(np.float32))
    mean = None if pc.ema_target is None else pc.ema_target.copy()
    anchor = (pc._a_num, pc._a_den)
    pc.learn(rng.normal(size=8).astype(np.float32), np.full(8, 50.0, dtype=np.float32))
    assert (pc._a_num, pc._a_den) == anchor
    if mean is not None:
        assert np.allclose(pc.ema_target, mean)


def test_memory_reembeds_vectors_from_another_space(tmp_path):
    from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
    from Memory_Drive.GraphMemory.graph_memory import GraphMemory
    path = str(tmp_path / "g.sqlite")
    g = GraphMemory(path, embedder=HashingEmbedder(dim=64))
    g.remember("The beehives are on my uncle's farm in Enugu.")
    g.storage.conn.close()
    g2 = GraphMemory(path, embedder=HashingEmbedder(dim=32))     # the embedder changed
    widths = {len(r[0]) for r in g2.storage.conn.execute(
        "SELECT embedding FROM observations WHERE embedding IS NOT NULL")}
    assert widths == {32 * 4}
    assert g2.recall("Where are the beehives?")                   # no shape error, still found
