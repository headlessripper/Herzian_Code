# GraphMemory/tests/test_boost_damping.py
from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


def _strength(mem, oid):
    return {o.id: o.strength for o in mem.storage.observations_with_meta()}[oid]


def test_repeated_recall_approaches_cap_with_shrinking_steps(tmp_path):
    mem = _mem(tmp_path)
    oid = mem.remember("a memory about roads and engines")
    cap = mem.storage._STRENGTH_CAP

    steps = []
    prev = _strength(mem, oid)
    for i in range(8):
        mem.storage.touch_observations([oid], now=1000.0 + i)
        cur = _strength(mem, oid)
        steps.append(cur - prev)
        prev = cur

    assert all(s > 0 for s in steps), "each recall should still strengthen the memory"
    assert all(b < a for a, b in zip(steps, steps[1:])), "steps must strictly shrink (diminishing)"
    assert prev < cap, "strength must stay below the cap, never saturating"
