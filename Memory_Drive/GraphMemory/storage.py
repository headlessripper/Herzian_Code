"""
Durable SQLite storage for the knowledge graph.

Brain analogy: this is long-term memory on disk. It is the *source of truth*
for nodes (entities/concepts), edges (typed, weighted relations = synapses),
and observations (raw remembered statements). The fast in-memory graph used for
spreading activation is rebuilt from here at startup.

Design choices:
  * SQLite because a learning brain writes constantly (every recall strengthens
    edges, decay lowers them) thousands of tiny transactional updates that
    flat files handle badly and databases handle for a living.
  * Embeddings are stored as raw float32 BLOBs alongside each row.
  * Edge weight = synaptic strength. It goes up with use (Hebbian) and down with
    decay (forgetting / pruning).
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass

import numpy as np

from Core.config import setting
from Core import clock

STRENGTH_CAP = setting("ALPHA_MEMORY_STRENGTH_CAP", 3.0,
                       "Strength ceiling for a memory, however often it is recalled.")
RECALL_BOOST = setting("ALPHA_GRAPH_RECALL_BOOST", 0.5, "Strength a memory gains each time it is recalled.")
MAX_WEIGHT = setting("ALPHA_GRAPH_MAX_WEIGHT", 5.0,
                     "Strongest a link can get (Hebbian growth saturates instead of running away).")


def _to_blob(vec: np.ndarray | None) -> bytes | None:
    if vec is None:
        return None
    return np.asarray(vec, dtype=np.float32).tobytes()


def _from_blob(blob: bytes | None) -> np.ndarray | None:
    if blob is None:
        return None
    return np.frombuffer(blob, dtype=np.float32).copy()


@dataclass
class Node:
    id: int
    name: str
    type: str
    embedding: np.ndarray | None
    created: float
    last_seen: float


@dataclass
class Edge:
    id: int
    src: int
    dst: int
    type: str
    weight: float
    created: float
    last_fired: float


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
    source: str = "lived"      # Phase 15-A: lived | read | web | dream | general | self
    origin: str = ""           # the book or article it came from
    person: str = ""           # who it was with (lived memories)
    session: str = ""          # which conversation


PROVENANCE = ("source", "origin", "person", "session")


def _provenance(r) -> dict:
    keys = r.keys()
    return {k: (r[k] if k in keys and r[k] is not None else ("lived" if k == "source" else ""))
            for k in PROVENANCE}


def _obs(r) -> "Observation":
    return Observation(id=int(r["id"]), content=r["content"], embedding=_from_blob(r["embedding"]),
                       created=float(r["created"]), **_provenance(r))


class Storage:
    """Thin transactional wrapper over the SQLite schema."""

    def __init__(self, path: str = "graph_memory.sqlite"):
        # check_same_thread=False so the memory can be shared across Alpha's
        # worker threads; callers are expected to serialize writes.
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self._has_emotion_cols = False
        self._setup()

    # ---- schema -----------------------------------------------------------
    def _setup(self) -> None:
        c = self.conn
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS entities (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                name      TEXT NOT NULL,
                type      TEXT NOT NULL DEFAULT 'concept',
                embedding BLOB,
                created   REAL NOT NULL,
                last_seen REAL NOT NULL,
                UNIQUE(name, type)
            );

            CREATE TABLE IF NOT EXISTS relations (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                src        INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
                dst        INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
                type       TEXT NOT NULL DEFAULT 'related_to',
                weight     REAL NOT NULL DEFAULT 1.0,
                created    REAL NOT NULL,
                last_fired REAL NOT NULL,
                UNIQUE(src, dst, type)
            );

            CREATE TABLE IF NOT EXISTS observations (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                content   TEXT NOT NULL,
                embedding BLOB,
                created   REAL NOT NULL
            );

            -- links an observation to the entities it mentions
            CREATE TABLE IF NOT EXISTS mentions (
                observation_id INTEGER NOT NULL REFERENCES observations(id) ON DELETE CASCADE,
                entity_id      INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
                PRIMARY KEY (observation_id, entity_id)
            );

            CREATE INDEX IF NOT EXISTS idx_relations_src ON relations(src);
            CREATE INDEX IF NOT EXISTS idx_relations_dst ON relations(dst);
            CREATE INDEX IF NOT EXISTS idx_mentions_entity ON mentions(entity_id);
            """
        )
        c.commit()
        self._migrate()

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
            if "valence" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN valence REAL")
            if "arousal" not in cols:
                self.conn.execute("ALTER TABLE observations ADD COLUMN arousal REAL")
            for col, default in (("source", "'lived'"), ("origin", "''"), ("person", "''"), ("session", "''")):
                if col not in cols:                    # Phase 15-A provenance
                    self.conn.execute(f"ALTER TABLE observations ADD COLUMN {col} TEXT DEFAULT {default}")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_observations_session ON observations(session)")
            self.conn.commit()
        except Exception:
            pass  # store still opens; strength features simply no-op if a column is absent
        try:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(observations)")}
            self._has_emotion_cols = "valence" in cols and "arousal" in cols
        except Exception:
            self._has_emotion_cols = False

    # ---- entities ---------------------------------------------------------
    def upsert_entity(
        self, name: str, type: str = "concept", embedding: np.ndarray | None = None
    ) -> int:
        """Insert an entity or return the existing one, refreshing last_seen."""
        now = clock.now()
        cur = self.conn.execute(
            "SELECT id FROM entities WHERE name=? AND type=?", (name, type)
        )
        row = cur.fetchone()
        if row is not None:
            eid = int(row["id"])
            if embedding is not None:
                self.conn.execute(
                    "UPDATE entities SET last_seen=?, embedding=? WHERE id=?",
                    (now, _to_blob(embedding), eid),
                )
            else:
                self.conn.execute(
                    "UPDATE entities SET last_seen=? WHERE id=?", (now, eid)
                )
            self.conn.commit()
            return eid
        cur = self.conn.execute(
            "INSERT INTO entities(name, type, embedding, created, last_seen) "
            "VALUES (?,?,?,?,?)",
            (name, type, _to_blob(embedding), now, now),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def find_entity(self, name: str, type: str = "concept") -> int | None:
        """Look up an entity id without creating one."""
        row = self.conn.execute(
            "SELECT id FROM entities WHERE name=? AND type=?", (name, type)
        ).fetchone()
        return int(row["id"]) if row else None

    def get_entity(self, entity_id: int) -> Node | None:
        row = self.conn.execute(
            "SELECT * FROM entities WHERE id=?", (entity_id,)
        ).fetchone()
        return self._row_to_node(row) if row else None

    def all_entities(self) -> list[Node]:
        rows = self.conn.execute("SELECT * FROM entities").fetchall()
        return [self._row_to_node(r) for r in rows]

    @staticmethod
    def _row_to_node(row: sqlite3.Row) -> Node:
        return Node(
            id=int(row["id"]),
            name=row["name"],
            type=row["type"],
            embedding=_from_blob(row["embedding"]),
            created=float(row["created"]),
            last_seen=float(row["last_seen"]),
        )

    # ---- relations (edges / synapses) ------------------------------------
    def upsert_edge(
        self, src: int, dst: int, type: str = "related_to", weight_delta: float = 1.0
    ) -> int:
        """Create an edge or strengthen it by weight_delta (Hebbian reinforcement)."""
        now = clock.now()
        row = self.conn.execute(
            "SELECT id, weight FROM relations WHERE src=? AND dst=? AND type=?",
            (src, dst, type),
        ).fetchone()
        if row is not None:
            new_weight = min(MAX_WEIGHT, float(row["weight"]) + weight_delta)
            self.conn.execute(
                "UPDATE relations SET weight=?, last_fired=? WHERE id=?",
                (new_weight, now, int(row["id"])),
            )
            self.conn.commit()
            return int(row["id"])
        cur = self.conn.execute(
            "INSERT INTO relations(src, dst, type, weight, created, last_fired) "
            "VALUES (?,?,?,?,?,?)",
            (src, dst, type, weight_delta, now, now),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def all_edges(self) -> list[Edge]:
        rows = self.conn.execute("SELECT * FROM relations").fetchall()
        return [
            Edge(
                id=int(r["id"]),
                src=int(r["src"]),
                dst=int(r["dst"]),
                type=r["type"],
                weight=float(r["weight"]),
                created=float(r["created"]),
                last_fired=float(r["last_fired"]),
            )
            for r in rows
        ]

    def get_edge_weight(self, src: int, dst: int, type: str) -> float | None:
        row = self.conn.execute(
            "SELECT weight FROM relations WHERE src=? AND dst=? AND type=?",
            (src, dst, type),
        ).fetchone()
        return float(row["weight"]) if row else None

    def set_edge_weight(self, edge_id: int, weight: float) -> None:
        self.conn.execute(
            "UPDATE relations SET weight=? WHERE id=?", (weight, edge_id)
        )
        self.conn.commit()

    def scale_edge(
        self, src: int, dst: int, type: str, factor: float, floor: float = 0.0
    ) -> None:
        """Multiply a single edge's weight (for targeted extinction). Prunes it
        if the result drops below `floor`."""
        row = self.conn.execute(
            "SELECT id, weight FROM relations WHERE src=? AND dst=? AND type=?",
            (src, dst, type),
        ).fetchone()
        if row is None:
            return
        new_w = float(row["weight"]) * factor
        if new_w < floor:
            self.conn.execute("DELETE FROM relations WHERE id=?", (int(row["id"]),))
        else:
            self.conn.execute(
                "UPDATE relations SET weight=? WHERE id=?", (new_w, int(row["id"]))
            )
        self.conn.commit()

    def decay_edges(self, factor: float, floor: float) -> int:
        """Multiply every edge weight by `factor` (0<factor<1). Delete edges that
        fall below `floor` (synaptic pruning). Returns count of pruned edges."""
        self.conn.execute("UPDATE relations SET weight = weight * ?", (factor,))
        cur = self.conn.execute("DELETE FROM relations WHERE weight < ?", (floor,))
        self.conn.commit()
        return cur.rowcount

    # ---- observations (raw memories) -------------------------------------
    def add_observation(
        self,
        content: str,
        embedding: np.ndarray | None,
        entity_ids: list[int] | None = None,
        valence: float | None = None,
        arousal: float | None = None,
        source: str = "lived",
        origin: str = "",
        person: str = "",
        session: str = "",
    ) -> int:
        now = clock.now()
        if self._has_emotion_cols:
            cur = self.conn.execute(
                "INSERT INTO observations(content, embedding, created, last_accessed, strength, recall_count, "
                "valence, arousal, source, origin, person, session) VALUES (?,?,?,?,1.0,0,?,?,?,?,?,?)",
                (content, _to_blob(embedding), now, now, valence, arousal,
                 source or "lived", origin or "", person or "", session or ""),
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

    def created_for(self, contents: list[str]) -> dict[str, float]:
        """When each of these memories was first stored (content -> created)."""
        out: dict[str, float] = {}
        for i in range(0, len(contents), 500):
            part = contents[i:i + 500]
            marks = ",".join("?" for _ in part)
            for r in self.conn.execute(f"SELECT content, MIN(created) AS c FROM observations "
                                       f"WHERE content IN ({marks}) GROUP BY content", part):
                out[r["content"]] = float(r["c"])
        return out

    def mentions_of(self, observation_ids: list[int]) -> dict[int, list[int]]:
        """observation id -> the concept ids it mentions."""
        out: dict[int, list[int]] = {}
        for i in range(0, len(observation_ids), 500):
            part = observation_ids[i:i + 500]
            marks = ",".join("?" for _ in part)
            for r in self.conn.execute(f"SELECT observation_id, entity_id FROM mentions "
                                       f"WHERE observation_id IN ({marks})", part):
                out.setdefault(int(r[0]), []).append(int(r[1]))
        return out

    def observation_id_by_content(self, content: str) -> int | None:
        row = self.conn.execute("SELECT id FROM observations WHERE content=? LIMIT 1", (content,)).fetchone()
        return int(row["id"]) if row is not None else None

    def link_mentions(self, observation_id: int, entity_ids: list[int]) -> None:
        for eid in entity_ids or []:
            self.conn.execute("INSERT OR IGNORE INTO mentions(observation_id, entity_id) VALUES (?,?)",
                              (observation_id, eid))
        self.conn.commit()

    def observations_for_entities(self, entity_ids: list[int]) -> list[Observation]:
        if not entity_ids:
            return []
        placeholders = ",".join("?" for _ in entity_ids)
        rows = self.conn.execute(
            f"""
            SELECT DISTINCT o.* FROM observations o
            JOIN mentions m ON m.observation_id = o.id
            WHERE m.entity_id IN ({placeholders})
            ORDER BY o.created DESC
            """,
            entity_ids,
        ).fetchall()
        return [_obs(r) for r in rows]

    def all_observations(self) -> list[Observation]:
        rows = self.conn.execute("SELECT * FROM observations").fetchall()
        return [_obs(r) for r in rows]

    # ---- provenance (Phase 15-A) ------------------------------------------
    def meta_for(self, contents: list[str]) -> dict[str, dict]:
        """content -> {source, origin, person, session, created} (the oldest row)."""
        out: dict[str, dict] = {}
        for i in range(0, len(contents), 500):
            part = [c for c in contents[i:i + 500] if isinstance(c, str)]
            if not part:
                continue
            marks = ",".join("?" for _ in part)
            for r in self.conn.execute(f"SELECT * FROM observations WHERE content IN ({marks}) "
                                       f"ORDER BY created DESC", part):
                out[r["content"]] = dict(_provenance(r), created=float(r["created"]))
        return out

    def sources_of(self, ids: list[int]) -> dict[int, str]:
        out: dict[int, str] = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            marks = ",".join("?" for _ in part)
            for r in self.conn.execute(f"SELECT * FROM observations WHERE id IN ({marks})", part):
                out[int(r["id"])] = _provenance(r)["source"]
        return out

    def counts_by_source(self) -> dict[str, int]:
        try:
            return {r[0] or "lived": int(r[1]) for r in
                    self.conn.execute("SELECT source, COUNT(*) FROM observations GROUP BY source")}
        except sqlite3.Error:
            return {}

    def last_session(self, person: str = "") -> tuple[str, float] | None:
        """(session, when) of the newest lived memory, optionally with one person."""
        sql = "SELECT session, created FROM observations WHERE source='lived' AND session!=''"
        args: tuple = ()
        if person:
            sql, args = sql + " AND person=?", (person,)
        r = self.conn.execute(sql + " ORDER BY created DESC LIMIT 1", args).fetchone()
        return (r["session"], float(r["created"])) if r else None

    def previous_session(self, current: str, k: int, person: str = "") -> list[Observation]:
        """The newest k lived memories of the most recent conversation before `current`."""
        sql = ("SELECT session, MAX(created) AS t FROM observations WHERE source='lived' "
               "AND session!='' AND session!=?")
        args: list = [current or ""]
        if person:
            sql += " AND person=?"
            args.append(person)
        r = self.conn.execute(sql + " GROUP BY session ORDER BY t DESC LIMIT 1", args).fetchone()
        if not r:
            return []
        rows = self.conn.execute("SELECT * FROM observations WHERE session=? AND source='lived' "
                                 "ORDER BY created DESC LIMIT ?", (r["session"], int(k))).fetchall()
        return [_obs(x) for x in rows]

    def set_provenance(self, oid: int, *, content: str | None = None, embedding=None, **fields) -> None:
        sets, args = [], []
        if content is not None:
            sets.append("content=?"); args.append(content)
        if embedding is not None:
            sets.append("embedding=?"); args.append(_to_blob(embedding))
        for k, v in fields.items():
            if k in PROVENANCE:
                sets.append(f"{k}=?"); args.append(v)
        if sets:
            self.conn.execute(f"UPDATE observations SET {', '.join(sets)} WHERE id=?", (*args, oid))

    _STRENGTH_CAP = STRENGTH_CAP

    def touch_observations(self, ids: list[int], now: float, boost: float = RECALL_BOOST) -> None:
        """Retrieval boost with diminishing returns: strengthen recalled observations toward the
        cap by a step that shrinks as strength rises, so no memory saturates into a permanent hub."""
        cap = self._STRENGTH_CAP
        for oid in ids or []:
            self.conn.execute(
                "UPDATE observations SET last_accessed=?, recall_count=recall_count+1, "
                "strength = strength + ? * (? - strength) / ? WHERE id=?",
                (now, boost, cap, cap, oid),
            )
        self.conn.commit()

    def update_observation_content(self, oid: int, content: str, now: float) -> None:
        """Update an observation's content and refresh its access/strength metadata."""
        self.conn.execute(
            "UPDATE observations SET content=?, last_accessed=?, "
            "strength=MIN(?, strength + 0.5), recall_count=recall_count+1 WHERE id=?",
            (content, now, self._STRENGTH_CAP, oid),
        )
        self.conn.commit()

    def observations_with_meta(self) -> list[Observation]:
        if self._has_emotion_cols:
            rows = self.conn.execute("SELECT * FROM observations").fetchall()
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
                    **_provenance(r),
                )
            )
        return out

    def delete_observations(self, ids: list[int]) -> int:
        n = 0
        for oid in ids or []:
            cur = self.conn.execute("DELETE FROM observations WHERE id=?", (oid,))
            n += cur.rowcount
        self.conn.commit()
        return n

    def prune_conservative(self, now, base_halflife, retention_k, min_age, keep_recalls) -> int:
        """Atomically delete only memories that are faded AND old AND rarely recalled.
        The retention<floor test is written in closed form (age > halflife*strength*k,
        k=-ln(floor)) so the decision and the delete are one transaction - no snapshot
        race with a concurrent recall/reinforce. Fails soft (returns 0)."""
        try:
            cur = self.conn.execute(
                "DELETE FROM observations "
                "WHERE (? - last_accessed) > (? * MAX(0.1, strength) * ?) "
                "  AND (? - last_accessed) > ? "
                "  AND recall_count <= ?",
                (now, base_halflife, retention_k, now, min_age, keep_recalls),
            )
            self.conn.commit()
            return cur.rowcount
        except Exception:
            return 0

    def add_mentions(self, obs_id: int, entity_ids: list[int]) -> None:
        for eid in entity_ids or []:
            self.conn.execute(
                "INSERT OR IGNORE INTO mentions(observation_id, entity_id) VALUES (?,?)",
                (obs_id, eid),
            )
        self.conn.commit()

    def all_mentions(self) -> list[tuple[int, int]]:
        return [(int(r["observation_id"]), int(r["entity_id"]))
                for r in self.conn.execute(
                    "SELECT observation_id, entity_id FROM mentions")]

    def concepts_with_embeddings(self) -> list[tuple[int, str, np.ndarray]]:
        rows = self.conn.execute(
            "SELECT id, name, embedding FROM entities "
            "WHERE type='concept' AND embedding IS NOT NULL"
        ).fetchall()
        out = []
        for r in rows:
            emb = _from_blob(r["embedding"])
            if emb is not None:
                out.append((int(r["id"]), r["name"], emb))
        return out

    def merge_entities(self, canonical_id: int, dup_id: int) -> None:
        """Fold dup_id into canonical_id: redirect its relations (summing colliding
        weights, keeping the later last_fired) and mentions, then delete dup_id.
        No-op if ids are equal or either entity is missing."""
        if canonical_id == dup_id:
            return
        c = self.conn
        if c.execute("SELECT 1 FROM entities WHERE id=?", (canonical_id,)).fetchone() is None:
            return
        if c.execute("SELECT 1 FROM entities WHERE id=?", (dup_id,)).fetchone() is None:
            return
        # Redirect relations one endpoint at a time, folding weight on UNIQUE collision.
        for col, _ in (("src", "dst"), ("dst", "src")):
            rows = c.execute(
                f"SELECT id, src, dst, type, weight, last_fired FROM relations WHERE {col}=?",
                (dup_id,)).fetchall()
            for r in rows:
                new_src = canonical_id if col == "src" else r["src"]
                new_dst = canonical_id if col == "dst" else r["dst"]
                if new_src == new_dst:                      # would be a self-loop -> drop
                    c.execute("DELETE FROM relations WHERE id=?", (r["id"],))
                    continue
                existing = c.execute(
                    "SELECT id, weight, last_fired FROM relations WHERE src=? AND dst=? AND type=?",
                    (new_src, new_dst, r["type"])).fetchone()
                if existing is None:
                    c.execute("UPDATE relations SET src=?, dst=? WHERE id=?",
                              (new_src, new_dst, r["id"]))
                else:
                    c.execute(
                        "UPDATE relations SET weight=?, last_fired=? WHERE id=?",
                        (float(existing["weight"]) + float(r["weight"]),
                         max(float(existing["last_fired"]), float(r["last_fired"])),
                         int(existing["id"])))
                    c.execute("DELETE FROM relations WHERE id=?", (r["id"],))
        # Repoint mentions, dropping rows that would duplicate an existing pair.
        c.execute("UPDATE OR IGNORE mentions SET entity_id=? WHERE entity_id=?",
                  (canonical_id, dup_id))
        c.execute("DELETE FROM mentions WHERE entity_id=?", (dup_id,))
        c.execute("DELETE FROM entities WHERE id=?", (dup_id,))
        c.commit()

    # ---- housekeeping -----------------------------------------------------
    def counts(self) -> dict[str, int]:
        def n(table: str) -> int:
            return int(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        return {
            "entities": n("entities"),
            "relations": n("relations"),
            "observations": n("observations"),
        }

    def close(self) -> None:
        self.conn.close()

    def checkpoint(self) -> None:
        """Fold the WAL into the main database file so writes survive an abrupt
        process kill and the file is complete when inspected externally. Fails
        soft durability maintenance must never break a turn."""
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception:
            pass
