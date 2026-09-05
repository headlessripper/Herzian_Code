import numpy as np
from GraphMemory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder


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
