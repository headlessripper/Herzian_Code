import sqlite3
from Memory_Drive.GraphMemory.storage import Storage


def _old_schema_db(path):
    # A pre-Phase-4 observations table (no strength/last_accessed/recall_count).
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL, embedding BLOB, created REAL NOT NULL
        );
        INSERT INTO observations(content, embedding, created) VALUES ('old memory', NULL, 100.0);
        """
    )
    conn.commit(); conn.close()


def test_migration_adds_columns_and_backfills(tmp_path):
    path = str(tmp_path / "m.sqlite")
    _old_schema_db(path)
    st = Storage(path)  # opening must migrate, not raise
    cols = {r[1] for r in st.conn.execute("PRAGMA table_info(observations)")}
    assert {"strength", "last_accessed", "recall_count"} <= cols
    row = st.conn.execute("SELECT strength, last_accessed, recall_count FROM observations").fetchone()
    assert row[0] == 1.0 and row[1] == 100.0 and row[2] == 0  # backfilled last_accessed=created
    st.close()


def test_touch_and_meta(tmp_path):
    st = Storage(str(tmp_path / "m.sqlite"))
    oid = st.add_observation("hello", None, [])
    st.touch_observations([oid], now=500.0, boost=0.5)
    st.touch_observations([oid], now=600.0, boost=0.5)
    obs = {o.id: o for o in st.observations_with_meta()}[oid]
    assert obs.recall_count == 2
    assert obs.last_accessed == 600.0
    # Diminishing returns: 1.0 -> 1.0 + 0.5*(3-1.0)/3 -> 4/3 + 0.5*(3-4/3)/3 = 29/18 ~= 1.611,
    # strictly below the 3.0 cap (never saturates).
    assert 1.5 < obs.strength < 1.7
    assert obs.strength < 3.0
    st.close()


def test_delete_observations(tmp_path):
    st = Storage(str(tmp_path / "m.sqlite"))
    a = st.add_observation("a", None, []); b = st.add_observation("b", None, [])
    assert st.delete_observations([a]) == 1
    remaining = {o.content for o in st.observations_with_meta()}
    assert remaining == {"b"}
    st.close()


def test_prune_conservative_matches_policy(tmp_path):
    st = Storage(str(tmp_path / "m.sqlite"))
    now = 1_000_000.0
    fresh = st.add_observation("fresh", None, [])          # last_accessed=created≈now-ish
    st.conn.execute("UPDATE observations SET last_accessed=? WHERE id=?", (now, fresh)); st.conn.commit()
    old = st.add_observation("old faded", None, [], source="read")
    st.conn.execute("UPDATE observations SET last_accessed=?, strength=1.0, recall_count=0 WHERE id=?",
                    (now - 100_000.0, old)); st.conn.commit()
    # base_halflife=100, retention_k=-ln(0.2)=1.609, min_age=1000, keep_recalls=1
    import math
    removed = st.prune_conservative(now, 100.0, -math.log(0.2), 1000.0, 1, capacity=1)
    remaining = {o.content for o in st.observations_with_meta()}
    assert "fresh" in remaining and "old faded" not in remaining and removed == 1
    st.close()
