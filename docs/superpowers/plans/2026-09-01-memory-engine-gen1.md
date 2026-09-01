# Memory Engine Gen 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Alpha one `MemoryController.retrieve()` that ranks memories by a fusion of semantic similarity, graph activation, recency, and mood-congruence — replacing the graph-only, unindexed, feeling-blind recall of "Generation 0".

**Architecture:** A new `MemoryController` layered over the existing `GraphMemory` + `EpisodicMemory` + `ForgettingCurve` + `AffectiveState`. It pulls one aligned candidate pool (`Storage.observations_with_meta()`, extended to carry the embedding + a per-episode valence/arousal), computes four signals (batched-numpy cosine, an activation rank-map from the untouched `GraphMemory.recall`, `ForgettingCurve.retention`, and emotional congruence to current mood), min-max normalizes each, and fuses them with named weight constants. The `GlobalWorkspace` calls `retrieve()` when a controller is injected and falls back verbatim to the Phase-5 two-path recall when it is `None`.

**Tech Stack:** Python 3, SQLite (`GraphMemory/storage.py`), numpy, pytest. No new dependencies. Fully offline.

## Global Constraints

- No new third-party dependencies; numpy only (already used). No ANN library this phase.
- Every new dependency of `MemoryController` is optional and fails soft: a missing/raising signal contributes `0.0`, never raises out of `retrieve()`.
- Storage schema changes are additive and idempotent (the existing `_migrate` pattern). Existing databases must open unchanged; old rows read back with `valence`/`arousal` `= None` (neutral, no congruence signal).
- With the controller absent (`None`), `GlobalWorkspace` behavior must be byte-for-byte the Phase-5 two-path recall (no regression). The existing 199-test suite must stay green.
- `Alpha.py` and `test.py` MUST remain byte-identical after every task.
- Fusion weights are named module constants. Starting: `W_SEM=0.45, W_ACT=0.30, W_REC=0.15, W_EMO=0.10`. Documented conditional fallback (recall clinging to old context over recent-turn instructions): `W_ACT=0.20, W_REC=0.25` (SEM/EMO unchanged; still sums to 1.0).
- TDD: write the failing test first, watch it fail, implement minimally, watch it pass, commit. Run from the repo root `C:/Users/nateg/Documents/Alpha_Project`.

---

## File Structure

- **Modify** `GraphMemory/storage.py` — additive `valence`/`arousal` columns; `Observation` dataclass fields; `add_observation` params; `observations_with_meta` carries embedding + emotion; a `_has_emotion_cols` capability flag. (Task 1)
- **Modify** `GraphMemory/graph_memory.py` — `remember(...)` gains `valence`/`arousal` pass-through. (Task 2)
- **Modify** `Cognition/reconsolidation.py` — `encode(...)` gains `valence`/`arousal` pass-through on the fresh-insert path. (Task 2)
- **Modify** `Cognition/episodic.py` — `encode(...)` gains `valence`/`arousal` and threads them down. (Task 2)
- **Create** `Cognition/memory_engine.py` — `MemoryController`, `MemoryHit`, `emotional_congruence`, weight constants. (Task 3)
- **Modify** `Cognition/__init__.py` — export `MemoryController`, `MemoryHit`. (Task 3)
- **Modify** `Cognition/workspace.py` — `GlobalWorkspace.__init__` gains `controller=None`; `process` routes through it; `_reflect` passes affect valence/arousal to `episodic.encode`. (Task 4)
- **Modify** `Alpha.py` + `test.py` — Brain builds `MemoryController` and injects it into `GlobalWorkspace`. (Task 4)
- **Create** tests: `GraphMemory/tests/test_emotion_columns.py`, `Cognition/tests/test_encode_emotion.py`, `Cognition/tests/test_memory_engine.py`, `Cognition/tests/test_workspace_controller.py`.

---

## Task 1: Storage — additive emotion columns + emotion-aware meta

**Files:**
- Modify: `GraphMemory/storage.py`
- Test: `GraphMemory/tests/test_emotion_columns.py`

**Interfaces:**
- Consumes: existing `Storage(path)`, `Observation` dataclass, `_to_blob`/`_from_blob`.
- Produces:
  - `Observation` dataclass gains `valence: float | None = None`, `arousal: float | None = None`.
  - `Storage._has_emotion_cols: bool` set during construction.
  - `Storage.add_observation(content, embedding, entity_ids=None, valence=None, arousal=None) -> int`.
  - `Storage.observations_with_meta() -> list[Observation]` where each row carries `embedding`, `strength`, `last_accessed`, `recall_count`, `valence`, `arousal`.

- [ ] **Step 1: Write the failing test**

Create `GraphMemory/tests/test_emotion_columns.py`:

```python
import numpy as np
from GraphMemory.storage import Storage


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest GraphMemory/tests/test_emotion_columns.py -v`
Expected: FAIL — `add_observation()` has no `valence` kwarg / `_has_emotion_cols` missing / `Observation` has no `valence`.

- [ ] **Step 3: Write minimal implementation**

In `GraphMemory/storage.py`, add the two fields to the `Observation` dataclass:

```python
@dataclass
class Observation:
    id: int
    content: str
    embedding: np.ndarray | None
    created: float
    strength: float = 1.0
    last_accessed: float = 0.0
    recall_count: int = 0
    valence: float | None = None
    arousal: float | None = None
```

In `Storage.__init__`, set the flag default BEFORE `_setup()` runs:

```python
    def __init__(self, path: str = "graph_memory.sqlite"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self._has_emotion_cols = False
        self._setup()
```

Extend `_migrate` to add the columns and record the capability flag (fail soft):

```python
    def _migrate(self) -> None:
        try:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(observations)")}
            if "strength" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN strength REAL DEFAULT 1.0")
            if "recall_count" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN recall_count INTEGER DEFAULT 0")
            if "last_accessed" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN last_accessed REAL")
                self.conn.execute("UPDATE observations SET last_accessed = created WHERE last_accessed IS NULL")
            if "valence" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN valence REAL")
            if "arousal" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN arousal REAL")
            self.conn.commit()
        except Exception:
            pass
        try:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(observations)")}
            self._has_emotion_cols = "valence" in cols and "arousal" in cols
        except Exception:
            self._has_emotion_cols = False
```

Replace `add_observation` with the emotion-aware version (branches on the capability flag so it still works if the migration ever failed):

```python
    def add_observation(
        self,
        content: str,
        embedding: np.ndarray | None,
        entity_ids: list[int] | None = None,
        valence: float | None = None,
        arousal: float | None = None,
    ) -> int:
        now = time.time()
        if self._has_emotion_cols:
            cur = self.conn.execute(
                "INSERT INTO observations(content, embedding, created, last_accessed, strength, recall_count, valence, arousal) "
                "VALUES (?,?,?,?,1.0,0,?,?)",
                (content, _to_blob(embedding), now, now, valence, arousal),
            )
        else:
            cur = self.conn.execute(
                "INSERT INTO observations(content, embedding, created, last_accessed, strength, recall_count) "
                "VALUES (?,?,?,?,1.0,0)",
                (content, _to_blob(embedding), now, now),
            )
        oid = int(cur.lastrowid)
        for eid in entity_ids or []:
            self.conn.execute(
                "INSERT OR IGNORE INTO mentions(observation_id, entity_id) VALUES (?,?)",
                (oid, eid),
            )
        self.conn.commit()
        return oid
```

Replace `observations_with_meta` so it carries the embedding and emotion:

```python
    def observations_with_meta(self) -> list[Observation]:
        if self._has_emotion_cols:
            rows = self.conn.execute(
                "SELECT id, content, embedding, created, strength, last_accessed, recall_count, valence, arousal "
                "FROM observations"
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id, content, embedding, created, strength, last_accessed, recall_count "
                "FROM observations"
            ).fetchall()
        out: list[Observation] = []
        for r in rows:
            keys = r.keys()
            out.append(
                Observation(
                    id=int(r["id"]), content=r["content"], embedding=_from_blob(r["embedding"]),
                    created=float(r["created"]),
                    strength=float(r["strength"]) if r["strength"] is not None else 1.0,
                    last_accessed=float(r["last_accessed"]) if r["last_accessed"] is not None else float(r["created"]),
                    recall_count=int(r["recall_count"]) if r["recall_count"] is not None else 0,
                    valence=(float(r["valence"]) if ("valence" in keys and r["valence"] is not None) else None),
                    arousal=(float(r["arousal"]) if ("arousal" in keys and r["arousal"] is not None) else None),
                )
            )
        return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest GraphMemory/tests/test_emotion_columns.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Run the existing storage/memory suite for no regression**

Run: `python -m pytest GraphMemory/tests -q`
Expected: PASS (all existing tests still green — the changes are additive).

- [ ] **Step 6: Commit**

```bash
git add GraphMemory/storage.py GraphMemory/tests/test_emotion_columns.py
git commit -m "feat(storage): additive valence/arousal columns; emotion-aware observations_with_meta"
```

---

## Task 2: Encode path — thread felt state through to storage

**Files:**
- Modify: `GraphMemory/graph_memory.py` (`remember`)
- Modify: `Cognition/reconsolidation.py` (`encode`)
- Modify: `Cognition/episodic.py` (`encode`)
- Test: `Cognition/tests/test_encode_emotion.py`

**Interfaces:**
- Consumes: `Storage.add_observation(..., valence, arousal)` (Task 1).
- Produces:
  - `GraphMemory.remember(text, mentions=None, mention_type="concept", valence=None, arousal=None) -> int`.
  - `Reconsolidator.encode(text, mentions=None, valence=None, arousal=None) -> tuple[str, int]`.
  - `EpisodicMemory.encode(user_text, reply, feeling=None, mentions=None, valence=None, arousal=None) -> int`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_encode_emotion.py`:

```python
from GraphMemory.graph_memory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder
from Cognition.episodic import EpisodicMemory
from Cognition.reconsolidation import Reconsolidator


def _mem(tmp_path):
    return GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))


def _obs(mem, oid):
    return next(o for o in mem.storage.observations_with_meta() if o.id == oid)


def test_graphmemory_remember_stores_emotion(tmp_path):
    mem = _mem(tmp_path)
    oid = mem.remember("a happy note about cats", mentions=["cats"], valence=0.7, arousal=0.5)
    o = _obs(mem, oid)
    assert abs(o.valence - 0.7) < 1e-6 and abs(o.arousal - 0.5) < 1e-6
    mem.close()


def test_reconsolidator_fresh_insert_stores_emotion(tmp_path):
    mem = _mem(tmp_path)
    rc = Reconsolidator(mem)
    mode, oid = rc.encode("totally novel statement about quasars", valence=-0.4, arousal=0.8)
    assert mode == "new"
    o = _obs(mem, oid)
    assert abs(o.valence - (-0.4)) < 1e-6 and abs(o.arousal - 0.8) < 1e-6
    mem.close()


def test_reconsolidator_merge_is_failsoft(tmp_path):
    mem = _mem(tmp_path)
    rc = Reconsolidator(mem, threshold=0.5)
    rc.encode("the weather is nice today", valence=0.2, arousal=0.2)
    mode, oid = rc.encode("the weather is nice today", valence=0.9, arousal=0.9)
    assert mode == "merged"  # near-duplicate updated, not duplicated; must not raise
    mem.close()


def test_episodic_encode_threads_emotion(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    oid = epi.encode("hi", "hello there", feeling="content",
                     mentions=["greeting"], valence=0.3, arousal=0.2)
    o = _obs(mem, oid)
    assert abs(o.valence - 0.3) < 1e-6 and abs(o.arousal - 0.2) < 1e-6
    mem.close()


def test_episodic_encode_without_emotion_is_null(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    oid = epi.encode("hi", "hello", feeling=None, mentions=["greeting"])
    o = _obs(mem, oid)
    assert o.valence is None and o.arousal is None
    mem.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Cognition/tests/test_encode_emotion.py -v`
Expected: FAIL — `remember()`/`encode()` have no `valence` kwarg.

- [ ] **Step 3: Write minimal implementation**

In `GraphMemory/graph_memory.py`, extend `remember` to accept and pass the felt state:

```python
    def remember(
        self,
        text: str,
        mentions: list[str] | None = None,
        mention_type: str = "concept",
        valence: float | None = None,
        arousal: float | None = None,
    ) -> int:
        entity_ids: list[int] = []
        names = mentions if mentions is not None else self._extract(text)
        for name in names:
            entity_ids.append(self.add_concept(name, mention_type))
        self._reinforce_group(entity_ids, relation="co_occurs", weight_delta=1.0)
        emb = self.embedder.embed(text)
        return self.storage.add_observation(text, emb, entity_ids, valence=valence, arousal=arousal)
```

In `Cognition/reconsolidation.py`, extend `encode`; only the fresh-insert path carries emotion (the merge path deliberately leaves the existing episode's felt state untouched):

```python
    def encode(self, text: str, mentions=None, valence=None, arousal=None) -> tuple[str, int]:
        text = (text or "").strip()
        try:
            hit = self.memory.find_similar_observation(text, threshold=self.threshold)
            if hit is not None:
                oid, existing = hit
                merged = text if len(text) > len(existing or "") else existing
                self.memory.storage.update_observation_content(oid, merged, now=time.time())
                try:
                    if mentions:
                        ids = [self.memory.add_concept(m) for m in mentions]
                        self.memory.storage.add_mentions(oid, ids)
                except Exception:
                    pass
                return ("merged", oid)
        except Exception as e:
            log.error("reconsolidation lookup failed, inserting fresh: %s", e)
        oid = self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal)
        return ("new", oid)
```

In `Cognition/episodic.py`, extend `encode` to thread the felt state down either path:

```python
    def encode(self, user_text: str, reply: str, feeling: str | None = None,
               mentions: list[str] | None = None,
               valence: float | None = None, arousal: float | None = None) -> int:
        felt = f" | felt: {feeling}" if feeling else ""
        text = f"[user] {user_text} | [alpha] {reply}{felt}"
        if self.reconsolidator is not None:
            try:
                _mode, oid = self.reconsolidator.encode(
                    text, mentions=mentions or None, valence=valence, arousal=arousal)
                return oid
            except Exception:
                pass  # fall through to a plain insert
        return self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest Cognition/tests/test_encode_emotion.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Run the encode-related suites for no regression**

Run: `python -m pytest Cognition/tests/test_episodic.py Cognition/tests/test_reconsolidation.py Cognition/tests/test_episodic_reconsolidation.py GraphMemory/tests/test_graph_memory.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add GraphMemory/graph_memory.py Cognition/reconsolidation.py Cognition/episodic.py Cognition/tests/test_encode_emotion.py
git commit -m "feat(encode): thread valence/arousal through remember/reconsolidator/episodic (fail-soft)"
```

---

## Task 3: MemoryController — hybrid retrieval + fusion

**Files:**
- Create: `Cognition/memory_engine.py`
- Modify: `Cognition/__init__.py`
- Test: `Cognition/tests/test_memory_engine.py`

**Interfaces:**
- Consumes: `Storage.observations_with_meta()` returning `Observation` rows with `embedding`/`strength`/`last_accessed`/`valence`/`arousal` (Task 1); `GraphMemory.recall(cue, reinforce=False).observations` (`list[str]`, unchanged); `GraphMemory.embedder.embed(text) -> np.ndarray`; `ForgettingCurve.retention(strength, last_accessed, now) -> float`; an `AffectiveState`-like object exposing `.valence` and `.arousal`.
- Produces:
  - `MemoryHit(text, score, semantic, activation, recency, congruence, obs_id)` dataclass.
  - `MemoryController(memory=None, episodic=None, forgetting=None, affect=None)`.
  - `MemoryController.retrieve(cue, k=5, now=None) -> list[MemoryHit]`.
  - `MemoryController.retrieve_texts(cue, k=5, now=None) -> list[str]`.
  - Module constants `W_SEM, W_ACT, W_REC, W_EMO`; helper `emotional_congruence(valence, arousal, affect) -> float`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_memory_engine.py`. The tests inject controlled fakes so each signal is isolated:

```python
import numpy as np
from GraphMemory.storage import Observation
from Cognition.memory_engine import (
    MemoryController, MemoryHit, emotional_congruence, W_SEM, W_ACT, W_REC, W_EMO,
)


class FakeEmbedder:
    """Maps known cue text to a fixed unit vector."""
    def __init__(self, vec):
        self._vec = np.asarray(vec, dtype=np.float32)
    def embed(self, text):
        return self._vec


class FakeStorage:
    def __init__(self, rows):
        self._rows = rows
    def observations_with_meta(self):
        return list(self._rows)


class FakeMemory:
    def __init__(self, rows, cue_vec, recall_obs):
        self.storage = FakeStorage(rows)
        self.embedder = FakeEmbedder(cue_vec)
        self._recall_obs = recall_obs
    def recall(self, cue, reinforce=False):
        class R: pass
        r = R(); r.observations = list(self._recall_obs); return r


class FakeAffect:
    def __init__(self, valence, arousal):
        self.valence = valence
        self.arousal = arousal


def _row(oid, content, emb, strength=1.0, last_accessed=1000.0, valence=None, arousal=None):
    return Observation(id=oid, content=content, embedding=np.asarray(emb, dtype=np.float32),
                       created=1000.0, strength=strength, last_accessed=last_accessed,
                       recall_count=0, valence=valence, arousal=arousal)


class FakeForget:
    """retention = strength (so tests can set recency directly via strength)."""
    def retention(self, strength, last_accessed, now):
        return float(strength)


def test_semantic_dominates_when_other_signals_equal():
    cue = [1.0, 0.0]
    rows = [
        _row(1, "aligned", [1.0, 0.0]),      # cosine 1
        _row(2, "orthogonal", [0.0, 1.0]),   # cosine 0
    ]
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert [h.obs_id for h in hits] == [1, 2]
    assert hits[0].semantic > hits[1].semantic


def test_congruent_outranks_incongruent_at_equal_semantic():
    cue = [1.0, 0.0]
    rows = [
        _row(1, "same-sim happy", [1.0, 0.0], valence=0.8, arousal=0.6),
        _row(2, "same-sim sad", [1.0, 0.0], valence=-0.8, arousal=0.2),
    ]
    # current mood is happy/aroused -> row 1 is congruent
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=FakeAffect(0.8, 0.6))
    hits = mc.retrieve("q", k=2)
    assert hits[0].obs_id == 1
    assert hits[0].congruence > hits[1].congruence


def test_fresh_strong_outranks_stale_weak_at_equal_semantic():
    cue = [1.0, 0.0]
    rows = [
        _row(1, "fresh", [1.0, 0.0], strength=1.0),   # retention 1.0
        _row(2, "stale", [1.0, 0.0], strength=0.1),   # retention 0.1
    ]
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert hits[0].obs_id == 1
    assert hits[0].recency > hits[1].recency


def test_activation_from_recall_rank_map():
    cue = [0.0, 1.0]  # orthogonal to both rows -> semantic 0 for both
    rows = [
        _row(1, "linked", [1.0, 0.0]),
        _row(2, "unlinked", [1.0, 0.0]),
    ]
    # recall surfaces "linked" first -> higher activation
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=["linked"]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert hits[0].obs_id == 1
    assert hits[0].activation > hits[1].activation


def test_empty_store_returns_empty():
    mc = MemoryController(memory=FakeMemory([], [1.0, 0.0], recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    assert mc.retrieve("q") == []
    assert mc.retrieve_texts("q") == []


def test_missing_affect_and_forgetting_still_ranks():
    cue = [1.0, 0.0]
    rows = [_row(1, "a", [1.0, 0.0]), _row(2, "b", [0.0, 1.0])]
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=None, affect=None)
    hits = mc.retrieve("q", k=2)
    assert [h.obs_id for h in hits] == [1, 2]  # ranked by semantic alone


def test_raising_embedder_is_failsoft():
    cue = [1.0, 0.0]
    rows = [_row(1, "a", [1.0, 0.0]), _row(2, "b", [1.0, 0.0])]
    mem = FakeMemory(rows, cue, recall_obs=["b"])
    def boom(text): raise RuntimeError("embed failed")
    mem.embedder.embed = boom  # semantic collapses to 0; activation still ranks
    mc = MemoryController(memory=mem, forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert hits[0].obs_id == 2  # "b" was recall-activated


def test_congruence_helper_bounds_and_nulls():
    assert emotional_congruence(None, None, FakeAffect(0.0, 0.1)) == 0.0
    assert emotional_congruence(0.0, 0.1, None) == 0.0
    exact = emotional_congruence(0.5, 0.5, FakeAffect(0.5, 0.5))
    assert abs(exact - 1.0) < 1e-6
    far = emotional_congruence(1.0, 1.0, FakeAffect(-1.0, 0.0))
    assert 0.0 <= far < exact


def test_retrieve_texts_matches_retrieve_order():
    cue = [1.0, 0.0]
    rows = [_row(1, "first", [1.0, 0.0]), _row(2, "second", [0.5, 0.5])]
    mc = MemoryController(memory=FakeMemory(rows, cue, recall_obs=[]),
                          forgetting=FakeForget(), affect=None)
    hits = mc.retrieve("q", k=2)
    assert mc.retrieve_texts("q", k=2) == [h.text for h in hits]


def test_weights_are_the_locked_starting_values():
    assert (W_SEM, W_ACT, W_REC, W_EMO) == (0.45, 0.30, 0.15, 0.10)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Cognition/tests/test_memory_engine.py -v`
Expected: FAIL — `Cognition.memory_engine` does not exist.

- [ ] **Step 3: Write minimal implementation**

Create `Cognition/memory_engine.py`:

```python
"""MemoryController — Alpha's unified, hybrid memory retrieval (Gen 1).

Recall in Gen 0 asked only "what concepts does this cue touch?". Gen 1 asks the
fuller human question — what is *similar*, what is *linked*, what is *recent*, and
what *fits how I feel right now* — and answers it in one place by fusing four
signals over a single candidate pool:

  * semantic   — batched cosine of the cue against every episode's own embedding
  * activation — a rank score from the untouched GraphMemory.recall (associative)
  * recency    — ForgettingCurve.retention (fresh/strong memories rank higher)
  * congruence — closeness of the episode's felt (valence, arousal) to current mood

Each signal is min-max normalized across the candidates, then combined with named
weight constants. Every dependency is optional and fails soft: a missing or raising
signal simply contributes 0 and never breaks retrieval. This controller is the seam
the rest of the memory engine grows behind — typed-KG extraction and an ANN index
plug in here without the workspace ever changing.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

import numpy as np

log = logging.getLogger("alpha.memory")

# ---- fusion weights (named so tuning is a one-line change) -----------------
# Starting weights.
W_SEM = 0.45
W_ACT = 0.30
W_REC = 0.15
W_EMO = 0.10
# Conditional fallback — if recall clings to old conversational context instead of
# adapting to instructions in recent turns, swap to these (recency up, activation
# down; W_SEM/W_EMO unchanged; still sums to 1.0):
#     W_ACT = 0.20
#     W_REC = 0.25

# Max Euclidean distance over the affect space (valence in [-1,1], arousal in [0,1]).
_DIST_MAX = math.sqrt(2.0 ** 2 + 1.0 ** 2)  # sqrt(5)


@dataclass
class MemoryHit:
    text: str
    score: float          # fused, normalized blend
    semantic: float       # raw cosine(cue, obs.embedding)
    activation: float     # raw recall rank score
    recency: float        # raw retention
    congruence: float     # raw mood match (0 if no felt state / no affect)
    obs_id: int


def emotional_congruence(valence, arousal, affect) -> float:
    """1.0 when the episode's felt state equals current mood, decaying to 0 with
    distance. 0.0 when the episode has no felt state or there is no affect."""
    if affect is None or valence is None or arousal is None:
        return 0.0
    try:
        av = float(affect.valence)
        aa = float(affect.arousal)
    except Exception:
        return 0.0
    dist = math.sqrt((float(valence) - av) ** 2 + (float(arousal) - aa) ** 2)
    return max(0.0, 1.0 - dist / _DIST_MAX)


def _normalize(vals: list[float]) -> list[float]:
    """Min-max to [0,1]. A constant or empty signal contributes 0 uniformly."""
    if not vals:
        return []
    lo = min(vals)
    hi = max(vals)
    if hi - lo <= 1e-12:
        return [0.0] * len(vals)
    return [(v - lo) / (hi - lo) for v in vals]


class MemoryController:
    def __init__(self, memory=None, episodic=None, forgetting=None, affect=None):
        self.memory = memory
        self.episodic = episodic
        self.forgetting = forgetting
        self.affect = affect

    def retrieve(self, cue: str, k: int = 5, now: float | None = None) -> list[MemoryHit]:
        cue = (cue or "").strip()
        if self.memory is None or not cue:
            return []
        try:
            rows = self.memory.storage.observations_with_meta()
        except Exception as e:
            log.error("candidate pool failed: %s", e)
            return []
        if not rows:
            return []
        now = time.time() if now is None else now

        sem = self._semantic(cue, rows)
        act = self._activation(cue, rows)
        rec = self._recency(rows, now)
        cong = [emotional_congruence(r.valence, r.arousal, self.affect) for r in rows]

        nsem = _normalize(sem)
        nact = _normalize(act)
        nrec = _normalize(rec)
        ncong = _normalize(cong)

        hits: list[MemoryHit] = []
        for i, r in enumerate(rows):
            score = W_SEM * nsem[i] + W_ACT * nact[i] + W_REC * nrec[i] + W_EMO * ncong[i]
            hits.append(MemoryHit(
                text=r.content, score=score, semantic=sem[i], activation=act[i],
                recency=rec[i], congruence=cong[i], obs_id=r.id,
            ))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def retrieve_texts(self, cue: str, k: int = 5, now: float | None = None) -> list[str]:
        return [h.text for h in self.retrieve(cue, k=k, now=now)]

    # ---- signals ----------------------------------------------------------
    def _semantic(self, cue: str, rows) -> list[float]:
        """Batched cosine of the cue against every row's embedding (0 where absent)."""
        sem = [0.0] * len(rows)
        try:
            q = np.asarray(self.memory.embedder.embed(cue), dtype=np.float32)
        except Exception as e:
            log.error("cue embed failed: %s", e)
            return sem
        qn = float(np.linalg.norm(q))
        if qn == 0.0:
            return sem
        q = q / qn
        idx, mats = [], []
        for i, r in enumerate(rows):
            if r.embedding is not None:
                idx.append(i)
                mats.append(np.asarray(r.embedding, dtype=np.float32))
        if not idx:
            return sem
        try:
            M = np.vstack(mats)
            norms = np.linalg.norm(M, axis=1)
            norms[norms == 0.0] = 1.0
            dots = (M @ q) / norms
            for i, d in zip(idx, dots):
                sem[i] = float(d)
        except Exception as e:
            log.error("semantic batch failed: %s", e)
        return sem

    def _activation(self, cue: str, rows) -> list[float]:
        """Rank score from associative graph recall: 1/(1+rank), matched by content."""
        try:
            obs = self.memory.recall(cue, reinforce=False).observations
        except Exception as e:
            log.error("activation recall failed: %s", e)
            obs = []
        rank_map = {c: 1.0 / (1.0 + i) for i, c in enumerate(obs)}
        return [float(rank_map.get(r.content, 0.0)) for r in rows]

    def _recency(self, rows, now: float) -> list[float]:
        if self.forgetting is None:
            return [0.0] * len(rows)
        out = []
        for r in rows:
            try:
                out.append(float(self.forgetting.retention(r.strength, r.last_accessed, now)))
            except Exception:
                out.append(0.0)
        return out
```

In `Cognition/__init__.py`, add the import and exports:

```python
from .memory_engine import MemoryController, MemoryHit
```

and add `"MemoryController", "MemoryHit",` to `__all__`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest Cognition/tests/test_memory_engine.py -v`
Expected: PASS (10 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/memory_engine.py Cognition/__init__.py Cognition/tests/test_memory_engine.py
git commit -m "feat(memory): MemoryController hybrid retrieval (semantic+activation+recency+congruence)"
```

---

## Task 4: Wire the controller into the workspace and Brain

**Files:**
- Modify: `Cognition/workspace.py` (`GlobalWorkspace.__init__`, `process`, `_reflect`)
- Modify: `Alpha.py` (Brain builds + injects the controller)
- Modify: `test.py` (kept byte-identical to `Alpha.py`)
- Test: `Cognition/tests/test_workspace_controller.py`

**Interfaces:**
- Consumes: `MemoryController(memory, episodic, forgetting, affect)` and `retrieve_texts(cue, k)` (Task 3); `EpisodicMemory.encode(..., valence, arousal)` (Task 2).
- Produces: `GlobalWorkspace(..., controller=None)`; `process` routes through `controller.retrieve_texts` when present, else the verbatim Phase-5 two-path recall; `_reflect` passes current affect's `valence`/`arousal` to `episodic.encode`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_workspace_controller.py`:

```python
from GraphMemory.graph_memory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder
from Cognition.workspace import GlobalWorkspace
from Cognition.episodic import EpisodicMemory


class FakeLLM:
    def __init__(self):
        self.last_prompt = None
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        self.last_prompt = prompt
        return "ok"


class FakeController:
    def __init__(self, texts):
        self.texts = texts
        self.called_with = None
    def retrieve_texts(self, cue, k=5, now=None):
        self.called_with = cue
        return list(self.texts)


class FakeAffect:
    valence = 0.5
    arousal = 0.4
    def emotion(self):
        return "pleased"
    def update(self, surprise, rpe):
        return "pleased"


class _Sal:
    worth_encoding = True
    reason = "test-forced"


class FakeSalience:
    """Forces encoding so the test is about the emotion pass-through, not heuristics."""
    def assess(self, user_text, recalled, feeling):
        return _Sal()


def test_process_uses_controller_when_present(tmp_path):
    mem = GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))
    llm = FakeLLM()
    ctrl = FakeController(["MEM-FROM-CONTROLLER"])
    ws = GlobalWorkspace(llm=llm, memory=mem, controller=ctrl)
    ws.process("hello there")
    assert ctrl.called_with == "hello there"
    assert "MEM-FROM-CONTROLLER" in (llm.last_prompt or "")
    mem.close()


def test_process_falls_back_to_old_path_when_controller_none(tmp_path):
    mem = GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))
    mem.remember("the sky is blue today", mentions=["sky"])
    llm = FakeLLM()
    ws = GlobalWorkspace(llm=llm, memory=mem, controller=None)
    ws.process("tell me about the sky")
    # old two-path recall surfaced the stored memory into the prompt
    assert "sky is blue" in (llm.last_prompt or "")
    mem.close()


def test_reflect_passes_affect_emotion_to_encode(tmp_path):
    mem = GraphMemory(path=str(tmp_path / "g.sqlite"), embedder=HashingEmbedder(dim=64))
    epi = EpisodicMemory(mem)
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem, affect=FakeAffect(),
                         episodic=epi, salience=FakeSalience())
    ws._reflect("remember my cat is named Zed", "noted", ["cat", "Zed"], ["cat", "Zed"])
    rows = [o for o in mem.storage.observations_with_meta() if o.valence is not None]
    assert rows, "an episode should have been encoded with a felt state"
    assert abs(rows[0].valence - 0.5) < 1e-6 and abs(rows[0].arousal - 0.4) < 1e-6
    mem.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Cognition/tests/test_workspace_controller.py -v`
Expected: FAIL — `GlobalWorkspace.__init__` has no `controller` kwarg.

- [ ] **Step 3: Write minimal implementation (workspace)**

In `Cognition/workspace.py`, add `controller=None` to `__init__` and store it:

```python
    def __init__(self, llm, memory, affect=None, identity=None, narrate=None,
                 working=None, episodic=None, salience=None,
                 self_model=None, user_model=None, drives=None, simulator=None,
                 controller=None):
        self.llm = llm
        self.memory = memory
        self.affect = affect
        self.identity = identity
        self.narrate = narrate or (lambda kind, text: None)
        self.working = working or WorkingMemory()
        self.episodic = episodic or EpisodicMemory(memory)
        self.salience = salience or SalienceGate()
        self.self_model = self_model
        self.user_model = user_model
        self.drives = drives
        self.simulator = simulator
        self.controller = controller
```

In `process`, replace the two-call recall block (currently lines ~80-82) with controller routing that falls back to the exact old path on absence OR error:

```python
        cues = _keywords(user_text)
        if self.controller is not None:
            try:
                recalled = self.controller.retrieve_texts(user_text, k=5)
            except Exception as e:
                log.error("controller retrieve failed, using fallback: %s", e)
                recalled = self._recall_semantic(user_text) + [e2.text for e2 in self._recall_episodes(user_text)]
        else:
            recalled = self._recall_semantic(user_text) + [e2.text for e2 in self._recall_episodes(user_text)]
        # Dedupe while preserving order
        deduped = []
        for r in recalled:
            if r not in deduped:
                deduped.append(r)
        recalled = deduped
```

(Keep `_recall_semantic` and `_recall_episodes` methods in place — they are the fallback.)

In `_reflect`, pass the current affect's felt numbers into `encode`:

```python
        if sal is not None and sal.worth_encoding and reply != _FAILED_REPLY:
            try:
                val = getattr(self.affect, "valence", None) if self.affect is not None else None
                aro = getattr(self.affect, "arousal", None) if self.affect is not None else None
                self.episodic.encode(user_text, reply, feeling, mentions=cues, valence=val, arousal=aro)
                self.memory.checkpoint()
                self._say_thought(f"remembering this ({sal.reason})")
            except Exception as e:
                log.error("encode failed: %s", e)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest Cognition/tests/test_workspace_controller.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Wire the controller into Brain (Alpha.py)**

In `Alpha.py`, inside the `GlobalWorkspace` builder (the `try` block at ~line 865-879), build the controller from pieces the Brain already holds (`self.mind.memory`, `self.forgetting`, `self.mind.affect`) and pass it in:

```python
        try:
            from Cognition import GlobalWorkspace, EpisodicMemory, MemoryController
            episodic = EpisodicMemory(self.mind.memory, reconsolidator=self.reconsolidator)
            controller = MemoryController(
                memory=self.mind.memory,
                episodic=episodic,
                forgetting=self.forgetting,
                affect=self.mind.affect,
            )
            self.workspace = GlobalWorkspace(
                llm=LazyLLM(),
                memory=self.mind.memory,
                affect=self.mind.affect,
                identity=self.identity,
                narrate=lambda kind, text: _ui(kind, text),
                self_model=self.self_model,
                user_model=self.user_model,
                drives=self.drives,
                simulator=self.simulator,
                episodic=episodic,
                controller=controller,
            )
            logging.info("GlobalWorkspace online (MemoryController Gen 1).")
        except Exception as e:
            logging.error(f"Failed to build GlobalWorkspace: {e}")
            self.workspace = None
```

- [ ] **Step 6: Keep test.py byte-identical to Alpha.py**

Run:
```bash
cp Alpha.py test.py
git diff --stat Alpha.py test.py
```
Then confirm they are identical (no output = identical):
```bash
diff Alpha.py test.py && echo "IDENTICAL"
```
Expected: prints `IDENTICAL`.

- [ ] **Step 7: Syntax-check both entry points (no GUI/model load)**

Run:
```bash
python -c "import ast; ast.parse(open('Alpha.py',encoding='utf-8').read()); ast.parse(open('test.py',encoding='utf-8').read()); print('AST OK')"
```
Expected: `AST OK`.

- [ ] **Step 8: Full suite — no regression**

Run: `python -m pytest -q`
Expected: PASS — all prior tests plus the new ones (workspace routing, encode emotion, controller fusion, storage columns).

- [ ] **Step 9: Commit**

```bash
git add Cognition/workspace.py Alpha.py test.py Cognition/tests/test_workspace_controller.py
git commit -m "feat(workspace): route recall through MemoryController; Brain builds+injects it; pass felt state to encode"
```

---

## Optional integration test (opt-in, heavy)

Only if the local model + real embedder are present. Marked `@pytest.mark.integration` so the default suite skips it.

**Files:**
- Test: `Cognition/tests/test_memory_engine_integration.py`

- [ ] **Step 1: Write the test**

```python
import pytest

pytestmark = pytest.mark.integration


def test_retrieve_orders_on_topic_recent_over_offtopic_old(tmp_path):
    from GraphMemory.graph_memory import GraphMemory
    from Cognition.memory_engine import MemoryController
    from Cognition.forgetting import ForgettingCurve
    from Affect.affect import AffectiveState

    mem = GraphMemory(path=str(tmp_path / "g.sqlite"))  # real default embedder
    mem.remember("we discussed the memory engine architecture", mentions=["memory", "engine"], valence=0.2, arousal=0.3)
    mem.remember("the cat sat on the mat years ago", mentions=["cat", "mat"], valence=0.0, arousal=0.1)
    mc = MemoryController(memory=mem, forgetting=ForgettingCurve(), affect=AffectiveState())
    hits = mc.retrieve("tell me about the memory engine", k=2)
    assert hits and "memory engine" in hits[0].text
    mem.close()
```

- [ ] **Step 2: Run (opt-in)**

Run: `python -m pytest Cognition/tests/test_memory_engine_integration.py -m integration -v`
Expected: PASS (requires the real embedder model present).

- [ ] **Step 3: Commit**

```bash
git add Cognition/tests/test_memory_engine_integration.py
git commit -m "test(memory): opt-in integration - end-to-end hybrid retrieval ordering"
```

---

## Self-Review (completed while writing)

- **Spec coverage:** Storage columns + meta (Task 1); encode pass-through incl. reconsolidator/episodic (Task 2); MemoryController with all four signals, batched semantic, activation rank-map, recency, mood-congruence, named weights + documented conditional fallback, `retrieve`/`retrieve_texts`, fail-soft (Task 3); one-call workspace routing with verbatim Phase-5 fallback, felt-state at encode, Brain wiring, byte-identical `test.py`, no-regression suite (Task 4); opt-in integration test. All spec sections map to a task.
- **Placeholder scan:** none — every code and test step is concrete.
- **Type consistency:** `add_observation(..., valence, arousal)`, `remember(..., valence, arousal)`, `Reconsolidator.encode(..., valence, arousal)`, `EpisodicMemory.encode(..., valence, arousal)`, `MemoryController.retrieve/retrieve_texts`, `MemoryHit` fields, and `GlobalWorkspace(..., controller=)` names match across tasks and the spec.
```
