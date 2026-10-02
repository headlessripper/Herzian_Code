"""Phase 13: memory searched by vector (a prediction becomes a query)."""
import numpy as np

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder


def test_nearest_texts_first_with_a_floor_and_new_memories_seen(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder())
    for t in ["I keep bees on my uncle's farm", "Football on Sundays with family", "Quadratic equations in class"]:
        mem.remember(t)
    q = mem.embedder.embed("bees on the farm")
    hits = mem.recall_by_vector(q, k=3)
    assert hits[0][1] == "I keep bees on my uncle's farm" and hits[0][2] >= hits[-1][2]
    assert all(s >= 0.99 for _, _, s in mem.recall_by_vector(q, k=3, min_sim=0.99)) 
    mem.remember("The bees swarm in the dry season on the farm")
    assert any("swarm" in t for _, t, _ in mem.recall_by_vector(q, k=2))   # cache refreshed
    assert mem.recall_by_vector(np.zeros(4), k=2) == []
    mem.close()
