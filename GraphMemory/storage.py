"""
Durable SQLite storage for the knowledge graph.

Brain analogy: this is long-term memory on disk. It is the *source of truth*
for nodes (entities/concepts), edges (typed, weighted relations = synapses),
and observations (raw remembered statements). The fast in-memory graph used for
spreading activation is rebuilt from here at startup.

Design choices:
  * SQLite because a learning brain writes constantly (every recall strengthens
    edges, decay lowers them) — thousands of tiny transactional updates that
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


class Storage:
    """Thin transactional wrapper over the SQLite schema."""

    def __init__(self, path: str = "graph_memory.sqlite"):
        # check_same_thread=False so the memory can be shared across Alpha's
        # worker threads; callers are expected to serialize writes.
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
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

    # ---- entities ---------------------------------------------------------
    def upsert_entity(
        self, name: str, type: str = "concept", embedding: np.ndarray | None = None
    ) -> int:
        """Insert an entity or return the existing one, refreshing last_seen."""
        now = time.time()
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
        now = time.time()
        row = self.conn.execute(
            "SELECT id, weight FROM relations WHERE src=? AND dst=? AND type=?",
            (src, dst, type),
        ).fetchone()
        if row is not None:
            new_weight = float(row["weight"]) + weight_delta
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
    ) -> int:
        now = time.time()
        cur = self.conn.execute(
            "INSERT INTO observations(content, embedding, created) VALUES (?,?,?)",
            (content, _to_blob(embedding), now),
        )
        oid = int(cur.lastrowid)
        for eid in entity_ids or []:
            self.conn.execute(
                "INSERT OR IGNORE INTO mentions(observation_id, entity_id) VALUES (?,?)",
                (oid, eid),
            )
        self.conn.commit()
        return oid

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
        return [
            Observation(
                id=int(r["id"]),
                content=r["content"],
                embedding=_from_blob(r["embedding"]),
                created=float(r["created"]),
            )
            for r in rows
        ]

    def all_observations(self) -> list[Observation]:
        rows = self.conn.execute("SELECT * FROM observations").fetchall()
        return [
            Observation(
                id=int(r["id"]),
                content=r["content"],
                embedding=_from_blob(r["embedding"]),
                created=float(r["created"]),
            )
            for r in rows
        ]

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
        soft — durability maintenance must never break a turn."""
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception:
            pass
