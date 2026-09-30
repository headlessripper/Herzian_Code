import numpy as np
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


def test_string_plural_duplicates_merge(tmp_path):
    m = _mem(tmp_path)
    m.add_concept("car")
    m.add_concept("cars")
    merged = m.merge_duplicate_concepts()
    assert merged >= 1
    names = {n.name for n in m.storage.all_entities()}
    assert not ("car" in names and "cars" in names)   # collapsed to one


def test_no_false_merge_of_distinct_concepts(tmp_path):
    m = _mem(tmp_path)
    m.add_concept("car")
    m.add_concept("philosophy")
    before = len(m.storage.all_entities())
    m.merge_duplicate_concepts()
    assert len(m.storage.all_entities()) == before   # nothing merged


def test_merge_is_bounded(tmp_path):
    m = _mem(tmp_path)
    for i in range(6):
        m.add_concept(f"dog{i}"); m.add_concept(f"dog{i}s")   # 6 plural pairs
    merged = m.merge_duplicate_concepts(max_merges=2)
    assert merged == 2


def test_partial_merge_on_exception_resyncs_graph(tmp_path):
    """Verify that if a merge raises mid-pass, we still resync the graph and return
    the count of what succeeded (not 0)."""
    m = _mem(tmp_path)

    # Create 2 string-duplicate pairs (will trigger 2 merges)
    nid_apple = m.add_concept("apple")
    nid_apples = m.add_concept("apples")
    nid_banana = m.add_concept("banana")
    nid_bananas = m.add_concept("bananas")

    # Track merge calls
    real_merge = m.storage.merge_entities
    call_count = [0]
    applied_merges = []

    def mock_merge_entities(keep, drop):
        call_count[0] += 1
        applied_merges.append((keep, drop))
        if call_count[0] == 1:
            # First merge succeeds
            real_merge(keep, drop)
        elif call_count[0] == 2:
            # Second merge fails
            raise RuntimeError("simulated merge failure on second call")
        else:
            real_merge(keep, drop)

    # Monkeypatch
    m.storage.merge_entities = mock_merge_entities

    # Get count before merges
    before_count = len(m.storage.all_entities())

    # Call merge_duplicate_concepts() - should NOT propagate exception
    result = m.merge_duplicate_concepts()

    # (a) No exception propagated - test reaches here
    # (b) Return value should be >= 1 (first merge succeeded)
    assert result >= 1, f"Expected >= 1 merges returned, got {result}"
    assert call_count[0] >= 1, "At least one merge should have been attempted"

    # (c) The first merge should have been applied to storage
    after_count = len(m.storage.all_entities())
    assert after_count < before_count, \
        f"Entity count should decrease after merge: {before_count} -> {after_count}"

    # (d) Verify graph was resynced by checking that dropped node is gone from both storage and graph
    # The first merged pair should be gone from storage
    storage_entity_ids = {e.id for e in m.storage.all_entities()}

    # Get the keep and drop from the first merge
    keep_id, drop_id = applied_merges[0]

    # drop_id should NOT be in storage anymore
    assert drop_id not in storage_entity_ids, \
        f"Dropped entity {drop_id} should not exist in storage after merge"

    # drop_id should NOT be in the graph either
    assert drop_id not in m.graph.nodes(), \
        f"Dropped entity {drop_id} should not exist in graph after resync"
