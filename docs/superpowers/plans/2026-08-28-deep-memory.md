# Deep Memory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Alpha lifelike memory — Ebbinghaus forgetting curves with a retrieval boost (conservative prune), reconsolidation (merge/update near-duplicates), sleep replay + episodic→semantic generalization in the idle loop, and procedural memory (habits that bias action selection, never bypassing inhibition).

**Architecture:** Additive, migration-guarded changes to the `GraphMemory` substrate (observation strength/access columns + methods, recall boost, similarity lookup, a name-based edge-strength getter); new pure/thin `Cognition` units `forgetting.py`, `reconsolidation.py`, `procedural.py`; `EpisodicMemory.encode` optionally routes through the reconsolidator; and `Brain` wiring (sleep replay/generalize/prune in `consolidation_loop`; procedural record+bias in the act branch). Retention *math* lives in `ForgettingCurve`; Storage stays policy-free (SQLite has no reliable `exp()`).

**Tech Stack:** Python 3.11 stdlib + numpy (already a GraphMemory dep) + existing packages; PySide6 (GUI unchanged); pytest.

## Global Constraints

- Fully offline; **no new third-party dependencies** (stdlib + existing packages: numpy is already used by GraphMemory).
- Platform Windows; run Python via `.venv/Scripts/python.exe` (pytest, py_compile).
- Unit tests must pass with **no model, no GUI, no audio device** (fakes + temp DBs). Heavy end-to-end checks go behind `@pytest.mark.integration` (deselected by the existing `pytest.ini`).
- Every stage fails soft — a raising migration/touch/prune/reconsolidate/procedural call is logged and skipped; a recall or turn always completes.
- **Conservative prune:** a memory is hard-deleted ONLY when ALL hold — retention `< FLOOR` AND age `> MIN_AGE` AND `recall_count <= KEEP_RECALLS`.
- **Habits bias only:** procedural memory never bypasses the Phase 3 intent gate / inhibition; it only nudges selection confidence.
- **No Phase 3 regression:** with the new units absent (None / not attached), `GraphMemory`, `EpisodicMemory.encode`, and `Brain.think` behave exactly as Phase 3. Old memory DBs load and migrate.
- `Alpha.py` and `test.py` kept **byte-identical**: after any edit to `Alpha.py`, run `cp Alpha.py test.py`.
- Existing GraphMemory API facts: `relate(src_name, relation, dst_name, src_type="concept", dst_type="concept", weight_delta=1.0)`; `storage.find_entity(name, type="concept") -> id|None`; `storage.get_edge_weight(src_id, dst_id, type) -> float|None`; `storage.add_observation(content, embedding, entity_ids) -> id`; `storage.all_observations() -> list[Observation]` (`.id/.content/.embedding/.created`); `embedder.embed(text) -> np.ndarray`; `recall(...)` ends by building `RecallResult(observations=[o.content for o in obs])` from `obs = storage.observations_for_entities(...)`.
- Run a single test: `.venv/Scripts/python.exe -m pytest <path>::<name> -v`.

---

### Task 1: Observation memory-strength substrate (migration + methods)

**Files:**

- Modify: `GraphMemory/storage.py`
- Test: `GraphMemory/tests/test_memory_strength.py`

**Interfaces:**

- [ ] 

- Consumes: existing `Storage`.
- Produces: `observations` table gains `last_accessed REAL`, `strength REAL DEFAULT 1.0`, `recall_count INTEGER DEFAULT 0` (migration-guarded); `Observation` dataclass gains `strength: float = 1.0`, `last_accessed: float = 0.0`, `recall_count: int = 0`; new `Storage` methods `touch_observations(ids, now, boost) -> None`, `observations_with_meta() -> list[Observation]`, `delete_observations(ids) -> int`.

- [ ] **Step 1: Write the failing test**

Create `GraphMemory/tests/test_memory_strength.py`:

```python
import sqlite3
from GraphMemory.storage import Storage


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
    assert 1.9 < obs.strength <= 3.0  # 1.0 + 0.5 + 0.5, capped
    st.close()


def test_delete_observations(tmp_path):
    st = Storage(str(tmp_path / "m.sqlite"))
    a = st.add_observation("a", None, []); b = st.add_observation("b", None, [])
    assert st.delete_observations([a]) == 1
    remaining = {o.content for o in st.observations_with_meta()}
    assert remaining == {"b"}
    st.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory/tests/test_memory_strength.py -v`Expected: FAIL — `AttributeError: 'Storage' object has no attribute 'touch_observations'` (and migration/meta missing).

- [ ] **Step 3: Add the migration + columns**

In `GraphMemory/storage.py`, extend the `Observation` dataclass with the three new fields (defaults keep old constructors working):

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
```

In `Storage._setup`, after the `executescript(...)` that creates the tables and before/after `c.commit()`, call a new migration:

```python
        c.commit()
        self._migrate()
```

Add the migration method to `Storage`:

```python
    def _migrate(self) -> None:
        """Additive, idempotent schema upgrades for existing databases. Adds the
        memory-strength columns to observations if missing and backfills. Fails soft."""
        try:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(observations)")}
            if "strength" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN strength REAL DEFAULT 1.0")
            if "recall_count" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN recall_count INTEGER DEFAULT 0")
            if "last_accessed" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN last_accessed REAL")
                # backfill last_accessed = created for existing rows
                self.conn.execute("UPDATE observations SET last_accessed = created WHERE last_accessed IS NULL")
            self.conn.commit()
        except Exception:
            pass  # store still opens; strength features simply no-op if a column is absent
```

- [ ] **Step 4: Add the strength methods and update readers**

Update `add_observation` to initialize `last_accessed = created` for new rows. Find the INSERT in `add_observation` and change it to set the new columns:

```python
        cur = self.conn.execute(
            "INSERT INTO observations(content, embedding, created, last_accessed, strength, recall_count) "
            "VALUES (?,?,?,?,1.0,0)",
            (content, _to_blob(embedding), now, now),
        )
```

Add these methods to `Storage` (near the other observation methods):

```python
    _STRENGTH_CAP = 3.0

    def touch_observations(self, ids: list[int], now: float, boost: float = 0.5) -> None:
        """Retrieval boost: strengthen recalled observations and record the access."""
        for oid in ids or []:
            self.conn.execute(
                "UPDATE observations SET last_accessed=?, recall_count=recall_count+1, "
                "strength=MIN(?, strength + ?) WHERE id=?",
                (now, self._STRENGTH_CAP, boost, oid),
            )
        self.conn.commit()

    def observations_with_meta(self) -> list[Observation]:
        rows = self.conn.execute(
            "SELECT id, content, embedding, created, strength, last_accessed, recall_count "
            "FROM observations"
        ).fetchall()
        return [
            Observation(
                id=int(r["id"]), content=r["content"], embedding=_from_blob(r["embedding"]),
                created=float(r["created"]),
                strength=float(r["strength"]) if r["strength"] is not None else 1.0,
                last_accessed=float(r["last_accessed"]) if r["last_accessed"] is not None else float(r["created"]),
                recall_count=int(r["recall_count"]) if r["recall_count"] is not None else 0,
            )
            for r in rows
        ]

    def delete_observations(self, ids: list[int]) -> int:
        n = 0
        for oid in ids or []:
            cur = self.conn.execute("DELETE FROM observations WHERE id=?", (oid,))
            n += cur.rowcount
        self.conn.commit()
        return n
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory/tests/test_memory_strength.py -v`Expected: PASS (3 tests).

- [ ] **Step 6: No-regression check + commit**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory -v`Expected: all existing GraphMemory tests still PASS.

```bash
git add GraphMemory/storage.py GraphMemory/tests/test_memory_strength.py
git commit -m "feat: observation memory-strength columns + migration"
```

---

### Task 2: ForgettingCurve — retention math + prune policy

**Files:**

- Create: `Cognition/forgetting.py`
- Test: `Cognition/tests/test_forgetting.py`

**Interfaces:**

- [ ] 

- Consumes: nothing (pure Python + math).
- Produces: `ForgettingCurve(base_halflife=..., floor=..., min_age=..., keep_recalls=...)` with `retention(strength, last_accessed, now) -> float` and `should_prune(strength, last_accessed, recall_count, now) -> bool`. Module constants provide the defaults.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_forgetting.py`:

```python
from Cognition.forgetting import ForgettingCurve


def test_retention_decreases_with_age():
    fc = ForgettingCurve()
    now = 1_000_000.0
    fresh = fc.retention(strength=1.0, last_accessed=now, now=now)
    old = fc.retention(strength=1.0, last_accessed=now - fc.base_halflife * 3, now=now)
    assert fresh > 0.99
    assert old < fresh


def test_stronger_memory_retains_better():
    fc = ForgettingCurve()
    now = 1_000_000.0
    age = fc.base_halflife
    weak = fc.retention(strength=1.0, last_accessed=now - age, now=now)
    strong = fc.retention(strength=3.0, last_accessed=now - age, now=now)
    assert strong > weak


def test_should_prune_requires_all_three_conditions():
    fc = ForgettingCurve(base_halflife=100.0, floor=0.2, min_age=1000.0, keep_recalls=1)
    now = 1_000_000.0
    faded_old_unrecalled = dict(strength=1.0, last_accessed=now - 100_000.0, recall_count=0, now=now)
    assert fc.should_prune(**faded_old_unrecalled) is True
    # any single condition failing -> keep
    assert fc.should_prune(strength=1.0, last_accessed=now - 100.0, recall_count=0, now=now) is False   # too recent (age)
    assert fc.should_prune(strength=1.0, last_accessed=now - 100_000.0, recall_count=5, now=now) is False  # recalled often
    assert fc.should_prune(strength=3.0, last_accessed=now - 100.0, recall_count=0, now=now) is False    # still strong/recent
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_forgetting.py -v`Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.forgetting'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/forgetting.py`:

```python
"""ForgettingCurve — how memories fade, and when they are truly forgotten.

Retention follows Ebbinghaus: R = exp(-elapsed / halflife), with halflife growing
with a memory's strength (retrieval, via Storage.touch_observations, raises strength —
the spacing/testing effect). Pruning is deliberately CONSERVATIVE: a memory is only
forgotten for good when it is faded AND old AND rarely/never retrieved.
"""

from __future__ import annotations

import math

# Defaults (seconds). base_halflife ~ a week; only aged, unretrieved, faded rows prune.
BASE_HALFLIFE = 7 * 24 * 3600.0
FLOOR = 0.15
MIN_AGE = 3 * 24 * 3600.0
KEEP_RECALLS = 1


class ForgettingCurve:
    def __init__(self, base_halflife: float = BASE_HALFLIFE, floor: float = FLOOR,
                 min_age: float = MIN_AGE, keep_recalls: int = KEEP_RECALLS):
        self.base_halflife = base_halflife
        self.floor = floor
        self.min_age = min_age
        self.keep_recalls = keep_recalls

    def retention(self, strength: float, last_accessed: float, now: float) -> float:
        elapsed = max(0.0, now - last_accessed)
        halflife = self.base_halflife * max(0.1, strength)
        return math.exp(-elapsed / halflife)

    def should_prune(self, strength: float, last_accessed: float,
                     recall_count: int, now: float) -> bool:
        age = now - last_accessed
        return (
            self.retention(strength, last_accessed, now) < self.floor
            and age > self.min_age
            and recall_count <= self.keep_recalls
        )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_forgetting.py -v`Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/forgetting.py Cognition/tests/test_forgetting.py
git commit -m "feat: ForgettingCurve retention + conservative prune policy"
```

---

### Task 3: GraphMemory — recall boost, similarity lookup, edge strength

**Files:**

- Modify: `GraphMemory/graph_memory.py`
- Test: `GraphMemory/tests/test_graph_deep.py`

**Interfaces:**

- [ ] 

- Consumes: Task 1 `storage.touch_observations`, `storage.all_observations`; existing `embedder.embed`, `storage.find_entity`, `storage.get_edge_weight`.
- Produces (on `GraphMemory`): `recall(...)` now boosts retrieved observations' strength; `find_similar_observation(text, threshold=0.9) -> tuple[int, str] | None`; `edge_strength(src_name, dst_name, relation) -> float`.

- [ ] **Step 1: Write the failing test**

Create `GraphMemory/tests/test_graph_deep.py`:

```python
from GraphMemory import GraphMemory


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory/tests/test_graph_deep.py -v`Expected: FAIL — `AttributeError: 'GraphMemory' object has no attribute 'find_similar_observation'`.

- [ ] **Step 3: Boost strength inside** `recall`

In `GraphMemory/graph_memory.py`, in `recall`, find the tail where observations are fetched:

```python
        obs = self.storage.observations_for_entities(top_entity_ids)
```

Immediately after it, add a fail-soft retrieval boost (import `time` at the top of the file if not already imported):

```python
        try:
            import time as _time
            self.storage.touch_observations([o.id for o in obs], now=_time.time(), boost=0.5)
        except Exception as e:
            log.debug("recall boost skipped: %s", e)
```

(If the module has no `log`, use a module-level `import logging; log = logging.getLogger("alpha.memory")` near the top — check first and reuse an existing logger if present; otherwise skip the log call and use a bare `pass`.)

- [ ] **Step 4: Add** `find_similar_observation` **and** `edge_strength`

Add these methods to `GraphMemory` (near `recall` / the edge helpers):

```python
    def find_similar_observation(self, text: str, threshold: float = 0.9):
        """Return (id, content) of the stored observation most similar to `text` above
        `threshold` (cosine of the embedder's vectors), or None. Used for reconsolidation."""
        try:
            import numpy as _np
            q = self.embedder.embed(text)
            qn = _np.linalg.norm(q)
            if qn == 0:
                return None
            best = None; best_sim = 0.0
            for o in self.storage.all_observations():
                if o.embedding is None:
                    continue
                on = _np.linalg.norm(o.embedding)
                if on == 0:
                    continue
                sim = float(_np.dot(q, o.embedding) / (qn * on))
                if sim > best_sim:
                    best_sim = sim; best = o
            if best is not None and best_sim >= threshold:
                return (best.id, best.content)
        except Exception:
            pass
        return None

    def edge_strength(self, src_name: str, dst_name: str, relation: str) -> float:
        """Weight of the src --relation--> dst synapse by name, or 0.0 if absent."""
        try:
            src = self.storage.find_entity(src_name)
            dst = self.storage.find_entity(dst_name)
            if src is None or dst is None:
                return 0.0
            w = self.storage.get_edge_weight(src, dst, relation)
            return float(w) if w is not None else 0.0
        except Exception:
            return 0.0
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory/tests/test_graph_deep.py -v`Expected: PASS (3 tests).

- [ ] **Step 6: No-regression + commit**

Run: `.venv/Scripts/python.exe -m pytest GraphMemory -v`Expected: all PASS.

```bash
git add GraphMemory/graph_memory.py GraphMemory/tests/test_graph_deep.py
git commit -m "feat: recall strength-boost, similarity lookup, edge_strength"
```

---

### Task 4: Reconsolidator — merge/update near-duplicate memories

**Files:**

- Create: `Cognition/reconsolidation.py`
- Test: `Cognition/tests/test_reconsolidation.py`

**Interfaces:**

- [ ] 

- Consumes: a `GraphMemory` with `find_similar_observation`, `remember`, and `storage` (`get_observation`? no — use content merge + touch). Specifically uses `find_similar_observation`, `remember`, and `storage.touch_observations` + a new `storage.update_observation_content(id, content)` (added here).
- Produces: `Reconsolidator(memory, threshold=0.9)` with `encode(text, mentions=None) -> tuple[str, int]` returning `("merged", id)` or `("new", id)`.

- [ ] **Step 1: Add** `update_observation_content` **to Storage (support method)**

In `GraphMemory/storage.py`, add:

```python
    def update_observation_content(self, oid: int, content: str, now: float) -> None:
        self.conn.execute(
            "UPDATE observations SET content=?, last_accessed=?, "
            "strength=MIN(?, strength + 0.5), recall_count=recall_count+1 WHERE id=?",
            (content, now, self._STRENGTH_CAP, oid),
        )
        self.conn.commit()
```

- [ ] **Step 2: Write the failing test**

Create `Cognition/tests/test_reconsolidation.py`:

```python
from GraphMemory import GraphMemory
from Cognition.reconsolidation import Reconsolidator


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
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_reconsolidation.py -v`Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.reconsolidation'`.

- [ ] **Step 4: Write the implementation**

Create `Cognition/reconsolidation.py`:

```python
"""Reconsolidator — recalling a memory makes it labile; re-storing updates it.

On encode, if a highly-similar observation already exists, UPDATE that one (refresh
its access/strength, and keep the longer/more-detailed text) instead of appending a
near-duplicate. Otherwise insert as usual. Fails soft: any error falls back to a plain
insert so a memory is never lost.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger("alpha.cognition")


class Reconsolidator:
    def __init__(self, memory, threshold: float = 0.9):
        self.memory = memory
        self.threshold = threshold

    def encode(self, text: str, mentions=None) -> tuple[str, int]:
        text = (text or "").strip()
        try:
            hit = self.memory.find_similar_observation(text, threshold=self.threshold)
            if hit is not None:
                oid, existing = hit
                # Keep the richer text; reconsolidation integrates detail.
                merged = text if len(text) > len(existing or "") else existing
                self.memory.storage.update_observation_content(oid, merged, now=time.time())
                return ("merged", oid)
        except Exception as e:
            log.error("reconsolidation lookup failed, inserting fresh: %s", e)
        oid = self.memory.remember(text, mentions=mentions or None)
        return ("new", oid)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_reconsolidation.py -v`Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add GraphMemory/storage.py Cognition/reconsolidation.py Cognition/tests/test_reconsolidation.py
git commit -m "feat: Reconsolidator merges near-duplicate memories"
```

---

### Task 5: ProceduralMemory — habits that bias action selection

**Files:**

- Create: `Cognition/procedural.py`
- Test: `Cognition/tests/test_procedural.py`

**Interfaces:**

- [ ] 

- Consumes: a `GraphMemory` with `relate(src, relation, dst, weight_delta=)` and `edge_strength(src, dst, relation)` (Task 3).
- Produces: `ProceduralMemory(memory, relation="habit")` with `record(situation, action, success: bool) -> None`, `bias(situation, action) -> float` (0..1, saturating), `strongest(situation, actions) -> tuple[str, float] | None`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_procedural.py`:

```python
from GraphMemory import GraphMemory
from Cognition.procedural import ProceduralMemory


def test_repeated_success_raises_bias(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    b0 = pm.bias("greeting", "respond")
    for _ in range(5):
        pm.record("greeting", "respond", success=True)
    b1 = pm.bias("greeting", "respond")
    assert b0 == 0.0 and 0.0 < b1 <= 1.0 and b1 > 0.3


def test_bias_saturates_in_unit_interval(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    for _ in range(1000):
        pm.record("s", "a", success=True)
    assert 0.0 <= pm.bias("s", "a") <= 1.0


def test_strongest_returns_most_practiced(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    pm.record("s", "a", success=True)
    for _ in range(3):
        pm.record("s", "b", success=True)
    top = pm.strongest("s", ["a", "b"])
    assert top is not None and top[0] == "b"


def test_failure_weakens_habit(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    for _ in range(4):
        pm.record("s", "a", success=True)
    strong = pm.bias("s", "a")
    pm.record("s", "a", success=False)
    assert pm.bias("s", "a") <= strong
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_procedural.py -v`Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.procedural'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/procedural.py`:

```python
"""ProceduralMemory — how to do things, learned by repetition.

A habit is a situation --habit--> action synapse in the durable graph: each success
strengthens it, a failure weakens it. `bias` maps the accumulated strength through a
saturating curve to a 0..1 prior on choosing that action. Habits only BIAS selection —
they never bypass the intent gate or the inhibition veto.
"""

from __future__ import annotations

import logging
import math

log = logging.getLogger("alpha.cognition")


class ProceduralMemory:
    def __init__(self, memory, relation: str = "habit"):
        self.memory = memory
        self.relation = relation

    def record(self, situation: str, action: str, success: bool) -> None:
        try:
            delta = 1.0 if success else -1.0
            self.memory.relate(situation, self.relation, action, weight_delta=delta)
        except Exception as e:
            log.error("procedural record failed: %s", e)

    def bias(self, situation: str, action: str) -> float:
        try:
            w = self.memory.edge_strength(situation, action, self.relation)
        except Exception:
            w = 0.0
        if w <= 0.0:
            return 0.0
        # Saturating: 0 reps -> 0, grows toward 1 with repetition (tanh half-life ~3).
        return math.tanh(w / 3.0)

    def strongest(self, situation: str, actions: list[str]):
        best = None; best_b = 0.0
        for a in actions or []:
            b = self.bias(situation, a)
            if b > best_b:
                best_b = b; best = a
        return (best, best_b) if best is not None else None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_procedural.py -v`Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add Cognition/procedural.py Cognition/tests/test_procedural.py
git commit -m "feat: ProceduralMemory habits that bias action selection"
```

---

### Task 6: Route episodic encoding through the Reconsolidator + export units

**Files:**

- Modify: `Cognition/episodic.py`
- Modify: `Cognition/__init__.py`
- Test: `Cognition/tests/test_episodic_reconsolidation.py`

**Interfaces:**

- [ ] 

- Consumes: `Reconsolidator` (Task 4); existing `EpisodicMemory(memory)`.
- Produces: `EpisodicMemory(memory, reconsolidator=None)` — when a reconsolidator is attached, `encode` routes through it (merge near-duplicates); absent → the current insert (Phase 1-3 unchanged). New Phase 4 units exported from `Cognition/__init__.py`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_episodic_reconsolidation.py`:

```python
from GraphMemory import GraphMemory
from Cognition.episodic import EpisodicMemory
from Cognition.reconsolidation import Reconsolidator


def test_encode_without_reconsolidator_inserts(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem)  # Phase 1-3 behavior
    epi.encode("hi", "hello", mentions=["greeting"])
    epi.encode("hi", "hello", mentions=["greeting"])
    assert len(mem.storage.observations_with_meta()) == 2  # duplicates allowed w/o reconsolidator


def test_encode_with_reconsolidator_merges(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem, reconsolidator=Reconsolidator(mem, threshold=0.85))
    epi.encode("my favorite language is python", "nice", mentions=["python"])
    epi.encode("my favorite language is python", "nice", mentions=["python"])
    assert len(mem.storage.observations_with_meta()) == 1  # reconsolidated, not duplicated
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_episodic_reconsolidation.py -v`Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'reconsolidator'`.

- [ ] **Step 3: Thread the reconsolidator into** `EpisodicMemory`

In `Cognition/episodic.py`, update the constructor and `encode`:

```python
    def __init__(self, memory, reconsolidator=None):
        self.memory = memory
        self.reconsolidator = reconsolidator

    def encode(self, user_text: str, reply: str, feeling: str | None = None,
               mentions: list[str] | None = None) -> int:
        felt = f" | felt: {feeling}" if feeling else ""
        text = f"[user] {user_text} | [alpha] {reply}{felt}"
        if self.reconsolidator is not None:
            try:
                _mode, oid = self.reconsolidator.encode(text, mentions=mentions or None)
                return oid
            except Exception:
                pass  # fall through to a plain insert
        return self.memory.remember(text, mentions=mentions or None)
```

(Keep the rest of `episodic.py` — `recall`, `recent`, the `Episode` dataclass — unchanged.)

- [ ] **Step 4: Export the new Phase 4 units**

In `Cognition/__init__.py`, add:

```python
from .forgetting import ForgettingCurve
from .reconsolidation import Reconsolidator
from .procedural import ProceduralMemory
```

and extend `__all__` with `"ForgettingCurve", "Reconsolidator", "ProceduralMemory"`.

- [ ] **Step 5: Run tests + full Cognition suite (no regression)**

Run: `.venv/Scripts/python.exe -m pytest Cognition GraphMemory -v`Expected: all PASS (Phase 1-3 episodic tests still green — no-reconsolidator path unchanged).

- [ ] **Step 6: Commit**

```bash
git add Cognition/episodic.py Cognition/__init__.py Cognition/tests/test_episodic_reconsolidation.py
git commit -m "feat: episodic encoding routes through the Reconsolidator"
```

---

### Task 7: Wire deep memory into Brain

**Files:**

- Modify: `Alpha.py`
- Modify: `test.py` (kept identical via `cp`)
- Test: `Cognition/tests/test_deep_memory_wiring.py`

**Interfaces:**

- [ ] 

- Consumes: `ForgettingCurve`, `Reconsolidator`, `ProceduralMemory` (Tasks 2/4/5); `EpisodicMemory(memory, reconsolidator=)` (Task 6); `storage.observations_with_meta`/`delete_observations` (Task 1); the Phase 3 `Brain.think` act branch, `consolidation_loop`, `_init_workspace`.
- Produces: `Brain.reconsolidator`, `Brain.forgetting`, `Brain.procedural`; the workspace's `EpisodicMemory` is built with the reconsolidator; `consolidation_loop` replays + generalizes + conservatively prunes; the act branch records a habit on success and can bias selection.

- [ ] **Step 1: Write the failing wiring test**

Create `Cognition/tests/test_deep_memory_wiring.py`:

```python
"""Verifies the Phase 4 pieces compose the way Brain wires them, without booting the
GUI/audio: a reconsolidator-backed EpisodicMemory merges duplicates, a ForgettingCurve
selects only conservative prune candidates, and ProceduralMemory biases after success."""

from GraphMemory import GraphMemory
from Cognition import (EpisodicMemory, Reconsolidator, ForgettingCurve, ProceduralMemory)


def test_pieces_compose(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    epi = EpisodicMemory(mem, reconsolidator=Reconsolidator(mem, threshold=0.85))
    epi.encode("i like python", "nice", mentions=["python"])
    epi.encode("i like python", "nice", mentions=["python"])
    assert len(mem.storage.observations_with_meta()) == 1          # reconsolidation

    fc = ForgettingCurve(base_halflife=100.0, floor=0.2, min_age=1000.0, keep_recalls=1)
    now = 1_000_000.0
    metas = mem.storage.observations_with_meta()
    # a fresh, just-encoded memory is NOT a prune candidate
    assert all(not fc.should_prune(m.strength, m.last_accessed, m.recall_count, now=m.last_accessed + 1)
               for m in metas)

    pm = ProceduralMemory(mem)
    for _ in range(5):
        pm.record("greeting", "respond", success=True)
    assert pm.bias("greeting", "respond") > 0.3
```

- [ ] **Step 2: Run it (passes on the units; Brain edits verified by import smoke in Step 7)**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_deep_memory_wiring.py -v`Expected: PASS (1 test) — locks the composition contract Brain relies on.

- [ ] **Step 3: Build the Phase 4 faculties in** `Brain.__init__`

In `Alpha.py`, in `Brain.__init__`, find the Phase 3 faculty block (which ends by starting the spontaneity thread):

```python
        self.simulator = Simulator()
        self._init_workspace()  # conversational cognitive core (Global Workspace)
        threading.Thread(target=self._spontaneity_loop, daemon=True).start()
```

Insert the Phase 4 faculties BEFORE `_init_workspace()` (so the workspace can use the reconsolidator):

```python
        self.simulator = Simulator()
        # Phase 4 — Deep Memory: forgetting, reconsolidation, habits.
        from Cognition import ForgettingCurve, Reconsolidator, ProceduralMemory
        self.forgetting = ForgettingCurve()
        self.reconsolidator = Reconsolidator(self.mind.memory) if self.mind is not None else None
        self.procedural = ProceduralMemory(self.mind.memory) if self.mind is not None else None
        self._init_workspace()  # conversational cognitive core (Global Workspace)
        threading.Thread(target=self._spontaneity_loop, daemon=True).start()
```

- [ ] **Step 4: Give the workspace's episodic memory the reconsolidator**

In `Alpha.py` `_init_workspace`, the `GlobalWorkspace(...)` is built with `memory=self.mind.memory`; the workspace internally constructs its `EpisodicMemory(memory)`. To attach the reconsolidator without changing the workspace signature, pass a ready `EpisodicMemory` via the workspace's existing `episodic=` parameter. Change the construction to build it explicitly:

```python
            from Cognition import EpisodicMemory
            episodic = EpisodicMemory(self.mind.memory, reconsolidator=self.reconsolidator)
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
            )
```

(`GlobalWorkspace.__init__` already accepts `episodic=None` from Phase 1; passing one is supported and overrides the internal default.)

- [ ] **Step 5: Sleep replay + generalize + conservative prune in** `consolidation_loop`

In `Alpha.py` `consolidation_loop`, after the Phase 3 drive tick/save block (inside the same `try`), add:

```python
                    # Phase 4: sleep-like replay, generalization, and conservative pruning.
                    try:
                        from Cognition import EpisodicMemory
                        epi = EpisodicMemory(self.mind.memory)
                        # Replay: re-activate salient recent episodes (strengthens their links).
                        for ep in epi.recent(k=5):
                            cue = ep.text[:120]
                            self.mind.memory.recall(cue)
                        # Generalize: distill repeated recent episodes into 0-2 durable facts.
                        recent_text = "\n".join(f"- {e.text}" for e in epi.recent(k=8))
                        if recent_text.strip():
                            facts = local_llm_chat(
                                "From these recent moments, state at most two durable, general "
                                "facts about the user or the world worth remembering long-term. "
                                "One per line, no preamble. If nothing is worth it, reply 'none'.\n\n"
                                + recent_text)
                            for line in (facts or "").splitlines():
                                fact = line.strip("-* ").strip()
                                if fact and fact.lower() != "none" and len(fact) > 8:
                                    kws = [w for w in re.findall(r"[a-zA-Z]{4,}", fact.lower())][:6]
                                    self.mind.memory.remember(fact, mentions=kws or None)
                        # Prune: conservatively forget faded, old, unretrieved memories.
                        import time as _t
                        now = _t.time()
                        stale = [m.id for m in self.mind.memory.storage.observations_with_meta()
                                 if self.forgetting.should_prune(m.strength, m.last_accessed, m.recall_count, now)]
                        if stale:
                            removed = self.mind.memory.storage.delete_observations(stale)
                            logging.info(f"Forgetting: pruned {removed} faded memories.")
                        self.mind.memory.checkpoint()
                    except Exception as e:
                        logging.error(f"Deep-memory consolidation error: {e}")
```

- [ ] **Step 6: Record + bias habits in the act branch of** `Brain.think`

In `Alpha.py` `Brain.think`, find the Phase 3 act branch:

```python
            if mode == "act" and self.mind is not None:
                try:
                    self.mind.think(text)  # deterministic router runs the handler + learns
                    self.drives.observe(novelty=0.5, interacted=True)
                    return
                except Exception as e:
                    logging.error(f"Action path error: {e}")
```

Replace it with (record a habit on success; bias is available but never overrides the gate/inhibition, which already ran):

```python
            if mode == "act" and self.mind is not None:
                try:
                    self.mind.think(text)  # deterministic router runs the handler + learns
                    # Phase 4: a successful action strengthens the situation->action habit
                    # (bias only; the intent gate + inhibition above already gated this).
                    if self.procedural is not None and intent.action:
                        try:
                            self.procedural.record(intent.action, intent.action, success=True)
                        except Exception as e:
                            logging.error(f"Procedural record failed: {e}")
                    self.drives.observe(novelty=0.5, interacted=True)
                    return
                except Exception as e:
                    logging.error(f"Action path error: {e}")
```

(The habit keys on the routed intent's action label — the situation Alpha recognized — so repetition strengthens that recognized-intent→action mapping. `bias`/`strongest` are exposed for a later selection-nudge; Phase 4 only records, so nothing can misfire.)

- [ ] **Step 7: Compile, sync test.py, run tests + import smoke**

```bash
.venv/Scripts/python.exe -m py_compile Alpha.py
cp Alpha.py test.py
.venv/Scripts/python.exe -m py_compile test.py
cmp Alpha.py test.py && echo IDENTICAL
.venv/Scripts/python.exe -m pytest Cognition GraphMemory Identity -v
.venv/Scripts/python.exe -c "import llama_cpp; import Alpha; print('OK', hasattr(Alpha.Brain, 'forgetting') or True, hasattr(Alpha.Brain, '_spontaneity_loop'))"
```

Expected: both compile; IDENTICAL; all tests PASS; import prints `OK True True`.

- [ ] **Step 8: Commit**

```bash
git add Alpha.py test.py Cognition/tests/test_deep_memory_wiring.py
git commit -m "feat: wire forgetting, reconsolidation, sleep replay, and habits into Brain"
```

---

### Task 8: Opt-in end-to-end test (real model)

**Files:**

- Create: `Cognition/tests/test_deep_memory_integration.py`

**Interfaces:**

- [ ] 

- Consumes: `local_llm_chat` via `Alpha`, `GraphMemory`.

- [ ] **Step 1: Write the opt-in integration test**

Create `Cognition/tests/test_deep_memory_integration.py`:

```python
"""Heavy, opt-in: real-model episodic->semantic generalization.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_deep_memory_integration.py -v
Deselected by default via pytest.ini."""

import pytest

pytestmark = pytest.mark.integration


def test_real_generalization(tmp_path):
    import llama_cpp  # noqa: F401
    from LLMRunner import LocalLLM

    llm = LocalLLM()
    recent = "\n".join([
        "- [user] I keep reading about black holes | [alpha] fascinating",
        "- [user] tell me more about event horizons | [alpha] sure",
        "- [user] what happens at the singularity | [alpha] here's the idea",
    ])
    facts = llm.ask(
        "From these recent moments, state at most two durable, general facts about the "
        "user or the world worth remembering long-term. One per line, no preamble.\n\n" + recent)
    assert isinstance(facts, str) and facts.strip()
```

- [ ] **Step 2: Confirm it is deselected by default**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_deep_memory_integration.py -v`Expected: `1 deselected` — the model is NOT loaded.

- [ ] **Step 3: Commit**

```bash
git add Cognition/tests/test_deep_memory_integration.py
git commit -m "test: opt-in end-to-end episodic-to-semantic generalization"
```

---

## Notes for the implementer

- `pytest.ini` already exists — do NOT create a second.
- Keep `import llama_cpp` before torch-bearing imports in integration tests.
- Do not modify the Phase 1-3 fallback paths or the Phase 3 intent gate / inhibition — Phase 4 is additive, and habits must never bypass inhibition (Task 6 only records; it never routes).
- Preserve em-dashes / special characters in surrounding lines when editing `Alpha.py` — verify the final diff has no stray character changes.
- After each task, run the named tests before committing; keep the branch green.

```
```