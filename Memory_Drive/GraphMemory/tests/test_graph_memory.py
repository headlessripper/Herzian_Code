from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Memory_Drive.GraphMemory.graph_memory import GraphMemory


def _mem(tmp_path):
    # Use the deterministic embedder so tests don't depend on a downloaded model.
    return GraphMemory(str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=512))


def test_relate_creates_nodes_and_edge(tmp_path):
    m = _mem(tmp_path)
    m.relate("Nate", "building", "Alpha")
    s = m.stats()
    assert s["entities"] == 2
    assert s["relations"] == 1
    m.close()


def test_relate_twice_strengthens_synapse(tmp_path):
    m = _mem(tmp_path)
    m.relate("Nate", "building", "Alpha", weight_delta=1.0)
    m.relate("Nate", "building", "Alpha", weight_delta=1.0)
    src = m.storage.upsert_entity("Nate")
    dst = m.storage.upsert_entity("Alpha")
    assert m.storage.get_edge_weight(src, dst, "building") == 2.0
    m.close()


def test_recall_finds_related_concepts(tmp_path):
    m = _mem(tmp_path)
    m.relate("Einstein", "studied", "Physics")
    m.relate("Physics", "includes", "Relativity")
    result = m.recall("Einstein")
    names = [c.name for c in result.concepts]
    assert "Einstein" in names
    # Physics is one hop away and should be pulled in by spreading activation.
    assert "Physics" in names
    m.close()


def test_remember_stores_and_recalls_observation(tmp_path):
    m = _mem(tmp_path)
    m.remember("Nate wants Alpha to have real intelligence", mentions=["Nate", "Alpha"])
    result = m.recall("Alpha")
    assert any("real intelligence" in o for o in result.observations)
    m.close()


def test_persistence_across_reopen(tmp_path):
    path = str(tmp_path / "g.sqlite")
    m = GraphMemory(path, embedder=HashingEmbedder(dim=512))
    m.relate("Nate", "building", "Alpha")
    m.close()

    m2 = GraphMemory(path, embedder=HashingEmbedder(dim=512))
    assert m2.stats()["entities"] == 2
    assert m2.stats()["relations"] == 1
    m2.close()


def test_decay_weakens_and_prunes(tmp_path):
    m = _mem(tmp_path)
    m.relate("A", "r", "B", weight_delta=0.06)  # near the floor
    pruned = m.decay(factor=0.5, floor=0.05)    # 0.06 -> 0.03, below floor
    assert pruned == 1
    assert m.stats()["relations"] == 0
    m.close()


def test_recall_reinforces_co_recalled_seeds(tmp_path):
    m = _mem(tmp_path)
    # Two unrelated-by-edge but cue-similar concepts.
    m.add_concept("memory graph")
    m.add_concept("memory storage")
    before = m.stats()["relations"]
    m.recall("memory", top_k_seeds=5, reinforce=True)
    after = m.stats()["relations"]
    # Co-recalled seeds should have wired together (fire together -> wire together).
    assert after > before
    m.close()
