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
