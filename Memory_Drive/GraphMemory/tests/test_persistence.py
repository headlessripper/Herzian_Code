import sqlite3

from Memory_Drive.GraphMemory import GraphMemory


def test_memory_survives_checkpoint_and_reopen(tmp_path):
    path = str(tmp_path / "m.sqlite")
    mem = GraphMemory(path)
    mem.remember("Nate studies cognitive science", mentions=["nate", "cognitive science"])
    mem.checkpoint()
    mem.close()

    # A fresh connection to the SAME file must see the schema and the row —
    # i.e. the WAL was folded into the main database file.
    conn = sqlite3.connect(path)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"entities", "relations", "observations", "mentions"} <= tables
    count = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    assert count >= 1
    conn.close()


def test_a_new_model_of_the_same_width_re_embeds_every_memory(tmp_path):
    import numpy as np
    from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
    from Memory_Drive.GraphMemory.graph_memory import GraphMemory

    class Other(HashingEmbedder):              # same width, another space
        model_name = "other"

        def embed(self, text):
            return -super().embed(text)

    path = str(tmp_path / "m.sqlite")
    m = GraphMemory(path, embedder=HashingEmbedder(dim=32))
    m.remember("the kettle is in the left cupboard")
    assert m.storage.get_meta("embedder") == "HashingEmbedder::32"
    m.close()
    m = GraphMemory(path, embedder=HashingEmbedder(dim=32))          # same model: nothing to do
    assert m._reconcile_embedding_space() == 0
    m.close()
    m = GraphMemory(path, embedder=Other(dim=32))
    assert m.storage.get_meta("embedder") == "Other:other:32"
    row = m.storage.conn.execute("SELECT content, embedding FROM observations").fetchone()
    assert np.allclose(np.frombuffer(row[1], dtype=np.float32), Other(dim=32).embed(row[0]))
    m.close()


def test_the_same_words_from_another_person_keep_their_own_provenance(tmp_path):
    from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
    from Memory_Drive.GraphMemory.graph_memory import GraphMemory
    m = GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=32))
    a = m.remember("my code is 4471", person="ana", source="told")
    assert m.remember("my code is 4471", person="ana", source="told") == a       # same person again: one row
    b = m.remember("my code is 4471", person="ben", source="told")
    assert b != a
    meta = m.storage.meta_for(["my code is 4471"])["my code is 4471"]
    assert meta["person"] == "ana" and meta["people"] == ["ana", "ben"]
    m.close()
