import numpy as np
from GraphMemory.storage import Observation
from Cognition.memory_engine import (
    MemoryController, MemoryHit, emotional_congruence, W_SEM, W_ACT, W_REC, W_EMO,
)


class FakeEmbedder:
    """Maps known cue text to a fixed unit vector."""
    def __init__(self, vec):
        self._vec = np.asarray(vec, dtype=np.float32)
    def embed(self, text):
        return self._vec


class FakeStorage:
    def __init__(self, rows):
        self._rows = rows
    def observations_with_meta(self):
        return list(self._rows)


class FakeMemory:
    def __init__(self, rows, cue_vec, recall_obs):
        self.storage = FakeStorage(rows)
        self.embedder = FakeEmbedder(cue_vec)
        self._recall_obs = recall_obs
    def recall(self, cue, reinforce=False):
        class R: pass
        r = R(); r.observations = list(self._recall_obs); return r


class FakeAffect:
    def __init__(self, valence, arousal):
        self.valence = valence
        self.arousal = arousal


def _row(oid, content, emb, strength=1.0, last_accessed=1000.0, valence=None, arousal=None):
    return Observation(id=oid, content=content, embedding=np.asarray(emb, dtype=np.float32),
                       created=1000.0, strength=strength, last_accessed=last_accessed,
                       recall_count=0, valence=valence, arousal=arousal)


class FakeForget:
    """retention = strength (so tests can set recency directly via strength)."""
    def retention(self, strength, last_accessed, now):
        return float(strength)


def test_semantic_dominates_when_other_signals_equal():
    cue = [1.0, 0.0]
    rows = [
        _row(1, "aligned", [1.0, 0.0]),      # cosine 1.0
        _row(2, "partial", [0.6, 0.8]),      # cosine 0.6 — clears the floor, ranks below row 1
    ]
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert [h.obs_id for h in hits] == [1, 2]
    assert hits[0].semantic > hits[1].semantic


def test_congruent_outranks_incongruent_at_equal_semantic():
    cue = [1.0, 0.0]
    rows = [
        _row(1, "same-sim happy", [1.0, 0.0], valence=0.8, arousal=0.6),
        _row(2, "same-sim sad", [1.0, 0.0], valence=-0.8, arousal=0.2),
    ]
    # current mood is happy/aroused -> row 1 is congruent
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=FakeAffect(0.8, 0.6))
    hits = mc.retrieve("q", k=2)
    assert hits[0].obs_id == 1
    assert hits[0].congruence > hits[1].congruence


def test_fresh_strong_outranks_stale_weak_at_equal_semantic():
    cue = [1.0, 0.0]
    rows = [
        _row(1, "fresh", [1.0, 0.0], strength=1.0),   # retention 1.0
        _row(2, "stale", [1.0, 0.0], strength=0.1),   # retention 0.1
    ]
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert hits[0].obs_id == 1
    assert hits[0].recency > hits[1].recency


def test_activation_from_recall_rank_map():
    cue = [1.0, 0.0]  # aligned with both rows -> semantic tied (and clears the floor) for both
    rows = [
        _row(1, "linked", [1.0, 0.0]),
        _row(2, "unlinked", [1.0, 0.0]),
    ]
    # recall surfaces "linked" first -> higher activation
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=["linked"]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert hits[0].obs_id == 1
    assert hits[0].activation > hits[1].activation


def test_empty_store_returns_empty():
    mc = MemoryController(memory=FakeMemory([], [1.0, 0.0], recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    assert mc.retrieve("q") == []
    assert mc.retrieve_texts("q") == []


def test_missing_affect_and_forgetting_still_ranks():
    cue = [1.0, 0.0]
    rows = [_row(1, "a", [1.0, 0.0]), _row(2, "b", [0.6, 0.8])]   # cosine 1.0 vs 0.6 — both clear the floor
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=None, affect=None)
    hits = mc.retrieve("q", k=2)
    assert [h.obs_id for h in hits] == [1, 2]  # ranked by semantic alone


def test_raising_embedder_is_failsoft():
    cue = [1.0, 0.0]
    rows = [_row(1, "a", [1.0, 0.0]), _row(2, "b", [1.0, 0.0])]
    mem = FakeMemory(rows, cue, recall_obs=["b"])
    def boom(text): raise RuntimeError("embed failed")
    mem.embedder.embed = boom  # semantic collapses to 0 for every row -> all below the floor
    mc = MemoryController(memory=mem, forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert hits == []  # fail-soft: no semantic signal means nothing clears the gate (did not raise)


def test_congruence_helper_bounds_and_nulls():
    assert emotional_congruence(None, None, FakeAffect(0.0, 0.1)) == 0.0
    assert emotional_congruence(0.0, 0.1, None) == 0.0
    exact = emotional_congruence(0.5, 0.5, FakeAffect(0.5, 0.5))
    assert abs(exact - 1.0) < 1e-6
    far = emotional_congruence(1.0, 1.0, FakeAffect(-1.0, 0.0))
    assert 0.0 <= far < exact


def test_retrieve_texts_matches_retrieve_order():
    cue = [1.0, 0.0]
    rows = [_row(1, "first", [1.0, 0.0]), _row(2, "second", [0.5, 0.5])]
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert mc.retrieve_texts("q", k=2) == [h.text for h in hits]


def test_weights_are_the_locked_starting_values():
    assert (W_SEM, W_ACT, W_REC, W_EMO) == (0.45, 0.20, 0.25, 0.10)


def test_mixed_dimension_embeddings_is_failsoft():
    cue = [1.0, 0.0]
    rows = [
        _row(1, "twodim", [1.0, 0.0]),
        _row(2, "threedim", [1.0, 0.0, 0.0]),  # ragged -> vstack raises -> semantic falls back to 0
    ]
    # recall-activation edge is irrelevant now: semantic collapse gates both rows out
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=["threedim"]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert hits == []  # fail-soft: semantic collapsed to 0 for every row -> all below the floor (did not raise)


def test_gate_drops_offtopic_below_floor():
    cue = [1.0, 0.0]
    rows = [_row(1, "on-topic", [1.0, 0.0]),      # cosine 1.0 — passes
            _row(2, "off-topic", [0.0, 1.0])]     # cosine 0.0 — gated
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=5)
    assert [h.obs_id for h in hits] == [1]        # only the on-topic memory survives


def test_gate_returns_empty_when_nothing_ontopic():
    cue = [1.0, 0.0]
    rows = [_row(1, "a", [0.0, 1.0]), _row(2, "b", [0.0, 1.0])]   # all orthogonal
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    assert mc.retrieve("q", k=5) == []            # nothing relevant -> recall nothing


def test_fusion_weights_are_tuned():
    from Cognition.memory_engine import W_ACT, W_REC
    assert W_ACT == 0.20 and W_REC == 0.25
