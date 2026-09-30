import numpy as np
from Memory_Drive.GraphMemory.storage import Storage


def _emb(seed: int, dim: int = 8) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / (np.linalg.norm(v) or 1.0)


def test_migration_adds_emotion_columns_idempotently(tmp_path):
    p = str(tmp_path / "m.sqlite")
    s1 = Storage(p)
    assert s1._has_emotion_cols is True
    cols = {r[1] for r in s1.conn.execute("PRAGMA table_info(observations)")}
    assert {"valence", "arousal"} <= cols
    s1.close()
    # Re-opening the same DB must not error and must still report the columns.
    s2 = Storage(p)
    assert s2._has_emotion_cols is True
    s2.close()


def test_add_observation_roundtrips_emotion(tmp_path):
    s = Storage(str(tmp_path / "m.sqlite"))
    oid = s.add_observation("felt good", _emb(1), None, valence=0.6, arousal=0.4)
    row = next(o for o in s.observations_with_meta() if o.id == oid)
    assert abs(row.valence - 0.6) < 1e-6
    assert abs(row.arousal - 0.4) < 1e-6
    assert row.embedding is not None and row.embedding.shape == (8,)
    s.close()


def test_add_observation_without_emotion_is_null(tmp_path):
    s = Storage(str(tmp_path / "m.sqlite"))
    oid = s.add_observation("neutral", _emb(2), None)
    row = next(o for o in s.observations_with_meta() if o.id == oid)
    assert row.valence is None
    assert row.arousal is None
    s.close()
