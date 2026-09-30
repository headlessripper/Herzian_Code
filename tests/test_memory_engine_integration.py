import pytest

pytestmark = pytest.mark.integration


def test_retrieve_orders_on_topic_recent_over_offtopic_old(tmp_path):
    from Memory_Drive.GraphMemory.graph_memory import GraphMemory
    from Memory_Drive.Engine.memory_engine import MemoryController
    from Memory_Drive.Episodic.forgetting import ForgettingCurve
    from Emotion_Drive.Affect.affect import AffectiveState

    mem = GraphMemory(path=str(tmp_path / "g.sqlite"))  # real default embedder
    mem.remember("we discussed the memory engine architecture", mentions=["memory", "engine"], valence=0.2, arousal=0.3)
    mem.remember("the cat sat on the mat years ago", mentions=["cat", "mat"], valence=0.0, arousal=0.1)
    mc = MemoryController(memory=mem, forgetting=ForgettingCurve(), affect=AffectiveState())
    hits = mc.retrieve("tell me about the memory engine", k=2)
    assert hits and "memory engine" in hits[0].text
    mem.close()
