import numpy as np

from Memory_Drive.GraphMemory.storage import Storage


def test_upsert_entity_is_idempotent(tmp_path):
    s = Storage(str(tmp_path / "g.sqlite"))
    a = s.upsert_entity("Einstein", "person")
    b = s.upsert_entity("Einstein", "person")
    assert a == b
    assert s.counts()["entities"] == 1
    s.close()


def test_entity_embedding_roundtrip(tmp_path):
    s = Storage(str(tmp_path / "g.sqlite"))
    vec = np.array([0.1, 0.2, 0.3], dtype=np.float32)
    eid = s.upsert_entity("Physics", "concept", vec)
    node = s.get_entity(eid)
    assert node is not None
    assert np.allclose(node.embedding, vec)
    s.close()


def test_upsert_edge_strengthens_weight(tmp_path):
    s = Storage(str(tmp_path / "g.sqlite"))
    a = s.upsert_entity("A")
    b = s.upsert_entity("B")
    s.upsert_edge(a, b, "related_to", 1.0)
    s.upsert_edge(a, b, "related_to", 2.0)
    assert s.get_edge_weight(a, b, "related_to") == 3.0
    assert s.counts()["relations"] == 1
    s.close()


def test_decay_prunes_weak_edges(tmp_path):
    s = Storage(str(tmp_path / "g.sqlite"))
    a = s.upsert_entity("A")
    b = s.upsert_entity("B")
    c = s.upsert_entity("C")
    s.upsert_edge(a, b, "r", 10.0)   # strong, survives
    s.upsert_edge(a, c, "r", 0.05)   # weak, should be pruned
    pruned = s.decay_edges(factor=0.5, floor=0.05)
    assert pruned == 1
    assert s.get_edge_weight(a, b, "r") == 5.0
    assert s.get_edge_weight(a, c, "r") is None
    s.close()


def test_observations_link_to_entities(tmp_path):
    s = Storage(str(tmp_path / "g.sqlite"))
    a = s.upsert_entity("Nate")
    b = s.upsert_entity("Alpha")
    s.add_observation("Nate is building Alpha", None, [a, b])
    got = s.observations_for_entities([a])
    assert len(got) == 1
    assert "building Alpha" in got[0].content
    s.close()
