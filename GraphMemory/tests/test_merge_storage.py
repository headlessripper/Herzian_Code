import numpy as np
from GraphMemory.storage import Storage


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
