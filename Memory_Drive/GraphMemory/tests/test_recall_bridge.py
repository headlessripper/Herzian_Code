import numpy as np
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.tests.test_hierarchy import VecEmbedder


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=VecEmbedder())


def test_recall_bridges_to_sibling_through_category(tmp_path):
    m = _mem(tmp_path)
    # two math observations under distinct concepts, linked by a shared parent
    m.remember("proof about subtraction", mentions=["subtraction"])
    m.remember("fact about addition", mentions=["addition"])
    m.build_hierarchy(namer=lambda names: "math", cluster_threshold=0.8)
    # Use top_k_seeds=1 to exclude subtraction from direct seeds, forcing it to be reached via hierarchy
    res = m.recall("addition", top_k_seeds=1)             # querying one sibling...
    names = {c.name for c in res.concepts}
    assert "subtraction" in names          # ...reaches the other via "math"
    assert any(c.name == "subtraction" and c.bridged for c in res.concepts)


def test_recall_byte_identical_without_hierarchy(tmp_path):
    m = _mem(tmp_path)
    m.remember("fact about addition", mentions=["addition"])
    res = m.recall("addition")
    assert all(c.bridged is False for c in res.concepts)   # no is_a edges -> no bridging


def test_direct_seed_not_bridged_even_if_reachable_via_is_a(tmp_path):
    """A node which is BOTH a direct seed AND reachable via is_a is reported bridged=False."""
    m = _mem(tmp_path)
    m.remember("proof about subtraction", mentions=["subtraction"])
    m.remember("fact about addition", mentions=["addition"])
    m.build_hierarchy(namer=lambda names: "math", cluster_threshold=0.8)

    # Query "addition" which is a direct seed
    res = m.recall("addition")

    # Find the "addition" concept in the results
    addition_concept = next((c for c in res.concepts if c.name == "addition"), None)
    assert addition_concept is not None, "addition should be in recall results"
    # It's a direct seed, so bridged must be False
    assert addition_concept.bridged is False, "direct seed should not be marked as bridged"
