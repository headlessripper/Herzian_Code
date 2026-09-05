import numpy as np
from GraphMemory import GraphMemory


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
    assert m.edge_strength("addition", "math", "is_a") > 0
    assert m.edge_strength("subtraction", "math", "is_a") > 0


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
