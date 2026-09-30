from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Memory_Drive.Episodic.episodic import EpisodicMemory
from Memory_Drive.Episodic.reconsolidation import Reconsolidator


def _mem(tmp_path):
    return GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))


def _obs(mem, oid):
    return next(o for o in mem.storage.observations_with_meta() if o.id == oid)


def test_graphmemory_remember_stores_emotion(tmp_path):
    mem = _mem(tmp_path)
    oid = mem.remember("a happy note about cats", mentions=["cats"], valence=0.7, arousal=0.5)
    o = _obs(mem, oid)
    assert abs(o.valence - 0.7) < 1e-6 and abs(o.arousal - 0.5) < 1e-6
    mem.close()


def test_reconsolidator_fresh_insert_stores_emotion(tmp_path):
    mem = _mem(tmp_path)
    rc = Reconsolidator(mem)
    mode, oid = rc.encode("totally novel statement about quasars", valence=-0.4, arousal=0.8)
    assert mode == "new"
    o = _obs(mem, oid)
    assert abs(o.valence - (-0.4)) < 1e-6 and abs(o.arousal - 0.8) < 1e-6
    mem.close()


def test_reconsolidator_merge_is_failsoft(tmp_path):
    mem = _mem(tmp_path)
    rc = Reconsolidator(mem, threshold=0.5)
    rc.encode("the weather is nice today", valence=0.2, arousal=0.2)
    mode, oid = rc.encode("the weather is nice today", valence=0.9, arousal=0.9)
    assert mode == "merged"  # near-duplicate updated, not duplicated; must not raise
    mem.close()


def test_episodic_encode_threads_emotion(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    oid = epi.encode("hi", "hello there", feeling="content",
                     mentions=["greeting"], valence=0.3, arousal=0.2)
    o = _obs(mem, oid)
    assert abs(o.valence - 0.3) < 1e-6 and abs(o.arousal - 0.2) < 1e-6
    mem.close()


def test_episodic_encode_without_emotion_is_null(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    oid = epi.encode("hi", "hello", feeling=None, mentions=["greeting"])
    o = _obs(mem, oid)
    assert o.valence is None and o.arousal is None
    mem.close()
