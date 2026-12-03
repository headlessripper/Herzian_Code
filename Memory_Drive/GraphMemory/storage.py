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

            -- facts about the store itself (e.g. which embedder made its vectors)
            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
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
            if "stale" not in cols:                    # Phase 15-D: since changed
                self.conn.execute("ALTER TABLE observations ADD COLUMN stale INTEGER DEFAULT 0")
            if "consolidated" not in cols:             # Phase 15-D: when its lasting fact was taken
                self.conn.execute("ALTER TABLE observations ADD COLUMN consolidated REAL DEFAULT 0")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_observations_session ON observations(session)")
            self.conn.commit()
        except Exception:
            pass  # store still opens; strength features simply no-op if a column is absent
        try:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(observations)")}
            self._has_emotion_cols = "valence" in cols and "arousal" in cols
        except Exception:
            self._has_emotion_cols = False

    # ---- meta -------------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        r = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                          (key, value))
        self.conn.commit()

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

    def observation_id_by_content(self, content: str, **provenance) -> int | None:
        """The row holding this exact text; with provenance given (source, origin, person, session), only a row
        from the same place and person: the same words from someone else are a separate memory with their own
        provenance and access, never folded into another's."""
        sql, args = "SELECT * FROM observations WHERE content=?", [content]
        rows = self.conn.execute(sql + " ORDER BY id", args).fetchall()
        for r in rows:
            p = _provenance(r)
            if all(p.get(k, "") == (v or ("lived" if k == "source" else "")) for k, v in provenance.items()
                   if k in ("source", "origin", "person")):
                return int(r["id"])
        return None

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

    def observations_naming(self, word: str, sources: tuple[str, ...] = (), limit: int = 5) -> list[Observation]:
        """Memories whose text names `word` (a name, a place), newest first;
        sources: only these (empty: any). Exact names find what embeddings blur."""
        if not word:
            return []
        sql, args = "SELECT * FROM observations WHERE content LIKE ? ESCAPE '\\'", [
            "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"]
        if sources:
            sql += f" AND source IN ({','.join('?' for _ in sources)})"
            args += list(sources)
        rows = self.conn.execute(sql + " ORDER BY created DESC LIMIT ?", [*args, int(limit)]).fetchall()
        return [_obs(r) for r in rows]

    def all_observations(self) -> list[Observation]:
        rows = self.conn.execute("SELECT * FROM observations").fetchall()
        return [_obs(r) for r in rows]

    # ---- provenance (Phase 15-A) ------------------------------------------
    def meta_for(self, contents: list[str]) -> dict[str, dict]:
        """content -> {source, origin, person, session, created} (the oldest row), plus `people`: everyone the
        same words came from (a privacy check must consider all of them, not only the oldest)."""
        out: dict[str, dict] = {}
        for i in range(0, len(contents), 500):
            part = [c for c in contents[i:i + 500] if isinstance(c, str)]
            if not part:
                continue
            marks = ",".join("?" for _ in part)
            for r in self.conn.execute(f"SELECT * FROM observations WHERE content IN ({marks}) "
                                       f"ORDER BY created DESC", part):
                keys = r.keys()
                people = (out.get(r["content"]) or {}).get("people", set()) | ({r["person"]} if "person" in keys and r["person"] else set())
                out[r["content"]] = dict(_provenance(r), created=float(r["created"]), people=people,
                                         stale=bool(r["stale"]) if "stale" in keys and r["stale"] else False)
        for v in out.values():
            v["people"] = sorted(v["people"])
        return out

    def sources_of(self, ids: list[int]) -> dict[int, tuple[str, bool]]:
        """id -> (source, stale)."""
        out: dict[int, tuple[str, bool]] = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            marks = ",".join("?" for _ in part)
            for r in self.conn.execute(f"SELECT * FROM observations WHERE id IN ({marks})", part):
                keys = r.keys()
                out[int(r["id"])] = (_provenance(r)["source"], bool("stale" in keys and r["stale"]))
        return out

    # ---- consolidation (Phase 15-D) ----------------------------------------------------
    def mark_stale(self, person: str, words: list[str], keep: list[str] | None = None) -> int:
        """A person's lived (and worked-out) memories mentioning an old value
        that has since changed, except those that also carry the new value
        (the change itself: "quit the chemist, now a teacher")."""
        n = 0
        not_new = "".join(" AND content NOT LIKE ?" for _ in (keep or []))
        for w in words:
            cur = self.conn.execute("UPDATE observations SET stale=1 WHERE source IN ('lived', 'general') "
                                    f"AND person=? AND content LIKE ? AND stale=0{not_new}",
                                    (person or "", f"%{w}%", *[f"%{k}%" for k in keep or []]))
            n += cur.rowcount
        self.conn.commit()
        return n

    _GENERIC = frozenset("""user users shared said says told mentioned noted works work working worked lives live
    living lived person they their them have has with from that this about near very small today really
    being going doing makes made like likes still also just""".split())

    def distinctive(self, person: str, old: str, new: str, max_share: float = 0.25) -> list[str]:
        """Words that mark the old value (in it, not in the new one, not generic,
        and rare in this person's memories): what to look for to mark stale."""
        import re as _re
        words = {w for w in _re.findall(r"[A-Za-z][A-Za-z'-]{3,}", old or "")
                 if w.lower() not in (new or "").lower() and w.lower() not in self._GENERIC}
        total = self.conn.execute("SELECT COUNT(*) FROM observations WHERE person=? AND source IN ('lived', 'general')",
                                  (person or "",)).fetchone()[0] or 1
        out = []
        for w in sorted(words):
            n = self.conn.execute("SELECT COUNT(*) FROM observations WHERE person=? AND source IN ('lived', 'general') "
                                  "AND content LIKE ?", (person or "", f"%{w}%")).fetchone()[0]
            if n / total <= max_share or total < 8:
                out.append(w)
        return out

    def unconsolidated_lived(self, person: str, k: int) -> list[Observation]:
        rows = self.conn.execute("SELECT * FROM observations WHERE source='lived' AND person=? "
                                 "AND (consolidated IS NULL OR consolidated=0) ORDER BY created DESC LIMIT ?",
                                 (person or "", int(k))).fetchall()
        out = []
        for r in rows:
            o = _obs(r)
            o.recall_count = int(r["recall_count"] or 0) if "recall_count" in r.keys() else 0
            out.append(o)
        return out

    def mark_consolidated(self, ids: list[int], when: float, fade: float) -> None:
        """Its lasting fact is held: the episode stays, but fades faster (once)."""
        for oid in ids:
            self.conn.execute("UPDATE observations SET consolidated=?, strength=strength*? "
                              "WHERE id=? AND (consolidated IS NULL OR consolidated=0)", (when, fade, oid))
        self.conn.commit()

    def persons_with_lived(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT DISTINCT person FROM observations WHERE source='lived'")]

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

    def update_observation_content(self, oid: int, content: str, now: float, embedding=None) -> None:
        """Update an observation's content (and its vector, so recall finds the new
        words) and refresh its access/strength metadata."""
        self.conn.execute(
            "UPDATE observations SET content=?, last_accessed=?, "
            "strength=MIN(?, strength + 0.5), recall_count=recall_count+1 WHERE id=?",
            (content, now, self._STRENGTH_CAP, oid),
        )
        if embedding is not None:
            self.conn.execute("UPDATE observations SET embedding=? WHERE id=?", (_to_blob(embedding), oid))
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

    # What can be forgotten for good: facts taken from text (they can be read
    # again). What was lived (an episode, what someone said) and the lasting
    # facts drawn from it are never erased by age; they only grow harder to
    # reach (Bjork's storage vs retrieval strength), which ranking handles.
    PRUNABLE_SOURCES = ("read", "web", "dream")

    def prune_conservative(self, now, base_halflife, retention_k, min_age, keep_recalls,
                           capacity: int | None = None) -> int:
        """Forget faded, old, rarely recalled *learned* facts, and only while the
        store holds more than `capacity` memories (None: no budget, so nothing is
        forgotten). Weakest first, at most the excess. Lived memories and the
        lasting facts consolidated from them are never deleted here. One
        transaction; fails soft (returns 0)."""
        if capacity is None:
            return 0
        try:
            total = int(self.conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0])
            excess = total - int(capacity)
            if excess <= 0:
                return 0
            marks = ",".join("?" * len(self.PRUNABLE_SOURCES))
            cur = self.conn.execute(
                "DELETE FROM observations WHERE id IN ("
                " SELECT id FROM observations "
                f" WHERE COALESCE(source, 'lived') IN ({marks}) "
                "   AND (? - last_accessed) > (? * MAX(0.1, strength) * ?) "
                "   AND (? - last_accessed) > ? "
                "   AND recall_count <= ? "
                " ORDER BY (? - last_accessed) / MAX(0.1, strength) DESC LIMIT ?)",
                (*self.PRUNABLE_SOURCES, now, base_halflife, retention_k, now, min_age, keep_recalls,
                 now, excess),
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

    def forget_entity(self, entity_id: int) -> int:
        """Erase a concept for good: its links, and every memory that names it and nothing else (a memory that
        also names other concepts stays, without its mention of this one). Returns the memories erased."""
        c = self.conn
        only = [int(r[0]) for r in c.execute(
            "SELECT m.observation_id FROM mentions m WHERE m.entity_id=? AND NOT EXISTS ("
            "SELECT 1 FROM mentions o WHERE o.observation_id = m.observation_id AND o.entity_id != ?)",
            (entity_id, entity_id)).fetchall()]
        for oid in only:
            c.execute("DELETE FROM mentions WHERE observation_id=?", (oid,))
            c.execute("DELETE FROM observations WHERE id=?", (oid,))
        c.execute("DELETE FROM mentions WHERE entity_id=?", (entity_id,))
        c.execute("DELETE FROM relations WHERE src=? OR dst=?", (entity_id, entity_id))
        c.execute("DELETE FROM entities WHERE id=?", (entity_id,))
        c.commit()
        return len(only)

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
