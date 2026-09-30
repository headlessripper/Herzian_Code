"""Verifies the Phase 4 pieces compose the way Brain wires them, without booting the
GUI/audio: a reconsolidator-backed EpisodicMemory merges duplicates, a ForgettingCurve
selects only conservative prune candidates, and ProceduralMemory biases after success."""

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Episodic.episodic import EpisodicMemory
from Memory_Drive.Episodic.reconsolidation import Reconsolidator
from Memory_Drive.Episodic.forgetting import ForgettingCurve
from Memory_Drive.Procedural.procedural import ProceduralMemory


def test_pieces_compose(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem, reconsolidator=Reconsolidator(mem, threshold=0.85))
    epi.encode("i like python", "nice", mentions=["python"])
    epi.encode("i like python", "nice", mentions=["python"])
    assert len(mem.storage.observations_with_meta()) == 1          # reconsolidation

    fc = ForgettingCurve(base_halflife=100.0, floor=0.2, min_age=1000.0, keep_recalls=1)
    now = 1_000_000.0
    metas = mem.storage.observations_with_meta()
    # a fresh, just-encoded memory is NOT a prune candidate
    assert all(not fc.should_prune(m.strength, m.last_accessed, m.recall_count, now=m.last_accessed + 1)
               for m in metas)

    pm = ProceduralMemory(mem)
    for _ in range(5):
        pm.record("greeting", "respond", success=True)
    assert pm.bias("greeting", "respond") > 0.3
