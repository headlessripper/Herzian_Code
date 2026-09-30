from Memory_Drive.GraphMemory import GraphMemory


def test_recall_boosts_strength(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("Nate studies cognitive science", mentions=["nate", "cognitive science"])
    before = mem.storage.observations_with_meta()[0]
    mem.recall("cognitive science")
    mem.recall("cognitive science")
    after = mem.storage.observations_with_meta()[0]
    assert after.recall_count >= before.recall_count + 1
    assert after.strength >= before.strength


def test_find_similar_observation(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.remember("Nate loves cognitive science", mentions=["nate"])
    hit = mem.find_similar_observation("Nate loves cognitive science", threshold=0.9)
    assert hit is not None and "cognitive science" in hit[1]
    miss = mem.find_similar_observation("the weather in Lagos is hot today", threshold=0.9)
    assert miss is None


def test_edge_strength(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    mem.relate("greeting", "habit", "respond", weight_delta=2.0)
    mem.relate("greeting", "habit", "respond", weight_delta=1.0)
    assert mem.edge_strength("greeting", "respond", "habit") >= 3.0
    assert mem.edge_strength("nope", "respond", "habit") == 0.0
