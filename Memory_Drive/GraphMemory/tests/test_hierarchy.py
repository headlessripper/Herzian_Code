import numpy as np
from Memory_Drive.GraphMemory import GraphMemory


class VecEmbedder:
    """Deterministic embedder: maps known words to fixed vectors."""
    dim = 4
    _V = {
        "addition":    np.array([1, 0, 0, 0], dtype=np.float32),
        "subtraction": np.array([0.96, 0.28, 0, 0], dtype=np.float32),
        "sunset":      np.array([0, 0, 1, 0], dtype=np.float32),
        "math":        np.array([0.98, 0.15, 0, 0], dtype=np.float32),
    }
    def embed(self, text):
        return self._V.get(text.strip().lower(), np.array([0, 0, 0, 1], dtype=np.float32))


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=VecEmbedder())


def test_cluster_gets_named_parent_and_is_a_edges(tmp_path):
    m = _mem(tmp_path)
    m.add_concept("addition"); m.add_concept("subtraction")
    created = m.build_hierarchy(namer=lambda names: "math", cluster_threshold=0.8)
    assert created == 1
    # a category node named "math" exists and both children link to it via is_a
    assert m.storage.find_entity("math", "category") is not None
    assert m.edge_strength("addition", "math", "is_a", dst_type="category") > 0
    assert m.edge_strength("subtraction", "math", "is_a", dst_type="category") > 0


def test_singletons_and_dissimilar_get_no_parent(tmp_path):
    m = _mem(tmp_path)
    m.add_concept("addition"); m.add_concept("sunset")   # dissimilar -> no cluster
    created = m.build_hierarchy(namer=lambda names: "X", cluster_threshold=0.8)
    assert created == 0


def test_existing_parent_is_reused_not_renamed(tmp_path):
    m = _mem(tmp_path)
    m.add_concept("addition"); m.add_concept("subtraction")
    m.build_hierarchy(namer=lambda names: "math", cluster_threshold=0.8)
    calls = []
    created = m.build_hierarchy(namer=lambda names: calls.append(names) or "SHOULD_NOT",
                               cluster_threshold=0.8)
    assert created == 0 and calls == []      # reused existing "math", no new naming


class MisalignedEmbedder:
    """Embedder where label embeddings are far from the children's centroid."""
    dim = 4
    _V = {
        "addition":    np.array([1, 0, 0, 0], dtype=np.float32),
        "subtraction": np.array([0.96, 0.28, 0, 0], dtype=np.float32),
        "math":        np.array([0, 0, 0, 1], dtype=np.float32),  # far from children!
        "sunset":      np.array([0, 0, 1, 0], dtype=np.float32),
    }
    def embed(self, text):
        return self._V.get(text.strip().lower(), np.array([0, 0, 0, 1], dtype=np.float32))


def test_reuse_by_centroid_not_label_embedding(tmp_path):
    """Prove that reuse works by cluster centroid, not by the label's own embedding."""
    m = GraphMemory(str(tmp_path / "m.sqlite"), embedder=MisalignedEmbedder())
    # Add children whose centroid is in the [1, 0, 0, 0] direction
    m.add_concept("addition"); m.add_concept("subtraction")

    # First call: creates "math" parent, stores centroid (not "math"'s own [0,0,0,1] vector)
    created = m.build_hierarchy(namer=lambda names: "math", cluster_threshold=0.8)
    assert created == 1

    # Second call with same children: the category was stored with centroid embedding,
    # so it should match the new cluster's centroid despite "math" having a misaligned embedding
    calls = []
    created2 = m.build_hierarchy(namer=lambda names: calls.append(names) or "SHOULD_NOT",
                                cluster_threshold=0.8)
    assert created2 == 0, "Should reuse existing category by centroid, not by label embedding"
    assert calls == [], "Namer should not be called on reuse"


class FarClusterEmbedder:
    _V = {
        "addition":    np.array([1, 0, 0, 0], dtype=np.float32),
        "subtraction": np.array([0.96, 0.28, 0, 0], dtype=np.float32),
        "sunset":      np.array([0, 0, 1, 0], dtype=np.float32),
        "dusk":        np.array([0, 0, 0.96, 0.28], dtype=np.float32),
    }
    dim = 4
    def embed(self, text):
        return self._V.get(text.strip().lower(), np.array([0, 1, 0, 0], dtype=np.float32))


def test_same_label_for_distinct_clusters_counts_one_parent(tmp_path):
    """If the cortex names two unrelated clusters identically, only one
    category node is created and counted."""
    m = GraphMemory(str(tmp_path / "m.sqlite"), embedder=FarClusterEmbedder())
    for c in ("addition", "subtraction", "sunset", "dusk"):
        m.add_concept(c)
    created = m.build_hierarchy(namer=lambda names: "thing", cluster_threshold=0.9)
    assert created == 1
    cats = [n for n in m.storage.all_entities() if n.type == "category"]
    assert [n.name for n in cats] == ["thing"]
