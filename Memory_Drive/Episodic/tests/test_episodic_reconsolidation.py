from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Episodic.episodic import EpisodicMemory
from Memory_Drive.Episodic.reconsolidation import Reconsolidator


def test_encode_without_reconsolidator_inserts(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)  # Phase 1-3 behavior
    epi.encode("hi", "hello", mentions=["greeting"])
    epi.encode("hi", "hello", mentions=["greeting"])
    assert len(mem.storage.observations_with_meta()) == 2  # duplicates allowed w/o reconsolidator


def test_encode_with_reconsolidator_merges(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem, reconsolidator=Reconsolidator(mem, threshold=0.85))
    epi.encode("my favorite language is python", "nice", mentions=["python"])
    epi.encode("my favorite language is python", "nice", mentions=["python"])
    assert len(mem.storage.observations_with_meta()) == 1  # reconsolidated, not duplicated
