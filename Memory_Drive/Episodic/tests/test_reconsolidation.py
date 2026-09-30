from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Episodic.reconsolidation import Reconsolidator


def test_novel_memory_inserts(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    rc = Reconsolidator(mem, threshold=0.9)
    mode, oid = rc.encode("Nate lives in Lagos", mentions=["nate", "lagos"])
    assert mode == "new"
    assert len(mem.storage.observations_with_meta()) == 1


def test_near_duplicate_merges_not_duplicates(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    rc = Reconsolidator(mem, threshold=0.85)
    rc.encode("Nate loves cognitive science", mentions=["nate"])
    mode, oid = rc.encode("Nate loves cognitive science", mentions=["nate"])
    assert mode == "merged"
    assert len(mem.storage.observations_with_meta()) == 1  # no duplicate row


def test_encode_fails_soft_to_insert(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    # break find_similar to force the fallback path
    mem.find_similar_observation = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    rc = Reconsolidator(mem, threshold=0.9)
    mode, oid = rc.encode("something new", mentions=["thing"])
    assert mode == "new" and len(mem.storage.observations_with_meta()) == 1


def test_merge_links_new_mentions(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    rc = Reconsolidator(mem, threshold=0.85)
    rc.encode("Nate loves cognitive science", mentions=["nate"])
    rc.encode("Nate loves cognitive science", mentions=["neuroscience"])  # merges, new mention
    # the new concept is now linked to the (single, merged) observation
    eid = mem.storage.find_entity("neuroscience")
    assert eid is not None
    linked = mem.storage.observations_for_entities([eid])
    assert len(linked) == 1
    assert len(mem.storage.observations_with_meta()) == 1  # still merged, not duplicated
