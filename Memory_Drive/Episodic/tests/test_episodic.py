from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Episodic.episodic import EpisodicMemory


def test_encode_then_recall(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)
    epi.encode("my favorite language is python", "great choice",
               feeling="curious", mentions=["python", "language"])
    eps = epi.recall("python", k=3)
    assert any("python" in e.text for e in eps)


def test_encode_grows_semantic_graph(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)
    epi.encode("i live in Lagos", "noted", mentions=["lagos"])
    # the mention became a concept entity + an observation exists
    assert mem.stats()["observations"] >= 1
    assert mem.stats()["entities"] >= 1


def test_recent_is_newest_first(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)
    epi.encode("first thing", "r1", mentions=["alpha"])
    epi.encode("second thing", "r2", mentions=["beta"])
    recent = epi.recent(k=2)
    assert recent[0].text.startswith("[user] second thing")
    assert recent[1].text.startswith("[user] first thing")
