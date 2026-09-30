import numpy as np
from Memory_Drive.GraphMemory.storage import Storage


def _store(tmp_path):
    return Storage(str(tmp_path / "m.sqlite"))


def test_merge_redirects_edges_and_sums_colliding_weights(tmp_path):
    s = _store(tmp_path)
    car = s.upsert_entity("car", "concept")
    cars = s.upsert_entity("cars", "concept")
    road = s.upsert_entity("road", "concept")
    # both car and cars relate to road via the same relation -> collision on merge
    s.upsert_edge(car, road, "co_occurs", 1.0)
    s.upsert_edge(cars, road, "co_occurs", 2.0)
    s.merge_entities(car, cars)
    # cars is gone, its edge folded into car->road (1.0 + 2.0)
    assert s.get_entity(cars) is None
    assert s.get_edge_weight(car, road, "co_occurs") == 3.0
    # no dangling edges reference the deleted node
    assert all(e.src != cars and e.dst != cars for e in s.all_edges())


def test_merge_repoints_mentions_without_duplicates(tmp_path):
    s = _store(tmp_path)
    car = s.upsert_entity("car", "concept")
    cars = s.upsert_entity("cars", "concept")
    oid = s.add_observation("I drove the car", embedding=None, entity_ids=[cars])
    s.merge_entities(car, cars)
    ids = [e for (o, e) in s.all_mentions() if o == oid]
    assert car in ids and cars not in ids


def test_merge_is_noop_on_same_or_missing(tmp_path):
    s = _store(tmp_path)
    car = s.upsert_entity("car", "concept")
    s.merge_entities(car, car)          # same id
    s.merge_entities(car, 999999)       # missing dup
    assert s.get_entity(car) is not None


def test_concepts_with_embeddings_filters_typed_and_embedded(tmp_path):
    s = _store(tmp_path)
    s.upsert_entity("car", "concept", embedding=np.ones(4, dtype=np.float32))
    s.upsert_entity("noemb", "concept")                      # no embedding -> excluded
    s.upsert_entity("acat", "category", embedding=np.ones(4, dtype=np.float32))  # not concept
    rows = s.concepts_with_embeddings()
    names = {name for _, name, _ in rows}
    assert names == {"car"}


def test_merge_drops_self_loop_on_collision(tmp_path):
    """Verify that a would-be self-loop is dropped during merge."""
    s = _store(tmp_path)
    canonical = s.upsert_entity("concept_a", "concept")
    dup = s.upsert_entity("concept_b", "concept")
    other = s.upsert_entity("concept_c", "concept")

    # Create edge dup -> canonical; after merge this would become canonical -> canonical
    s.upsert_edge(dup, canonical, "relates", 1.0)
    # Create a normal edge to verify it's preserved
    s.upsert_edge(dup, other, "relates", 2.0)

    s.merge_entities(canonical, dup)

    # Verify dup is gone
    assert s.get_entity(dup) is None
    # Verify the self-loop was dropped (no edge where src == dst == canonical)
    all_edges = s.all_edges()
    for e in all_edges:
        assert not (e.src == canonical and e.dst == canonical)
    # Verify the normal edge was redirected
    assert s.get_edge_weight(canonical, other, "relates") == 2.0


def test_merge_retains_latest_last_fired_on_collision(tmp_path):
    """Verify that colliding edges keep the later last_fired timestamp."""
    import time
    s = _store(tmp_path)
    canonical = s.upsert_entity("concept_a", "concept")
    dup = s.upsert_entity("concept_b", "concept")
    road = s.upsert_entity("road", "concept")

    # Create two edges with same relation type but different last_fired
    s.upsert_edge(canonical, road, "co_occurs", 1.0)
    s.upsert_edge(dup, road, "co_occurs", 2.0)

    # Manually set different last_fired times to make test deterministic
    # Get the edge ids first
    edges = s.all_edges()
    canonical_edge = None
    dup_edge = None
    for e in edges:
        if e.src == canonical and e.dst == road and e.type == "co_occurs":
            canonical_edge = e
        elif e.src == dup and e.dst == road and e.type == "co_occurs":
            dup_edge = e

    assert canonical_edge is not None
    assert dup_edge is not None

    # Set distinct last_fired values
    earlier_time = 1000.0
    later_time = 2000.0
    s.conn.execute("UPDATE relations SET last_fired=? WHERE id=?", (earlier_time, canonical_edge.id))
    s.conn.execute("UPDATE relations SET last_fired=? WHERE id=?", (later_time, dup_edge.id))
    s.conn.commit()

    # Merge
    s.merge_entities(canonical, dup)

    # Verify the folded edge has the later last_fired
    result = s.conn.execute(
        "SELECT last_fired FROM relations WHERE src=? AND dst=? AND type=?",
        (canonical, road, "co_occurs")
    ).fetchone()

    assert result is not None
    assert float(result["last_fired"]) == later_time


def test_merge_is_noop_with_missing_canonical(tmp_path):
    """Verify that merging into a non-existent canonical is a no-op."""
    s = _store(tmp_path)
    real_dup = s.upsert_entity("concept_b", "concept")

    # Attempt to merge into non-existent canonical
    s.merge_entities(999999, real_dup)

    # Verify the real entity is still there
    assert s.get_entity(real_dup) is not None
