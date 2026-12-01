"""The typed knowledge graph: entities with ontology types, relations checked against the schema,
provenance and confidence on every row, transitive inference, and contradiction checks.

It sits beside GraphMemory (associative memory of what was lived, told and read) and shares its
vocabulary: an entity's name is the name GraphMemory knows it by. Code entities are filled in
deterministically (ontology/code.py), never by a model.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass

from .schema import RELATIONS, TYPES, ancestors, check, is_a, known

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, type TEXT NOT NULL, project TEXT NOT NULL DEFAULT '',
    attrs TEXT NOT NULL DEFAULT '{}', source TEXT NOT NULL DEFAULT 'inferred', confidence REAL NOT NULL DEFAULT 1.0,
    updated REAL NOT NULL, UNIQUE(name, project));
CREATE TABLE IF NOT EXISTS relations (
    src INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    rel TEXT NOT NULL,
    dst INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'inferred', confidence REAL NOT NULL DEFAULT 1.0, updated REAL NOT NULL,
    PRIMARY KEY (src, rel, dst));
CREATE INDEX IF NOT EXISTS idx_ent_type ON entities(type, project);
CREATE INDEX IF NOT EXISTS idx_ent_name ON entities(name);
CREATE INDEX IF NOT EXISTS idx_rel_dst ON relations(dst, rel);
"""


class OntologyError(ValueError):
    pass


@dataclass
class Ent:
    id: int
    name: str
    type: str
    project: str
    attrs: dict
    source: str
    confidence: float

    def short(self) -> str:
        return f"{self.name} [{self.type}]"


class Ontology:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        self._lock = threading.RLock()

    # ---- writing ---------------------------------------------------------------------------------
    def add(self, name: str, type: str, project: str = "", attrs: dict | None = None, source: str = "inferred",
            confidence: float = 1.0) -> int:
        """Add or update an entity. An unknown type is kept as Entity with low confidence (open world)."""
        if not known(type):
            attrs = {**(attrs or {}), "claimed_type": type}
            type, confidence = "Entity", min(confidence, 0.3)
        with self._lock:
            now = time.time()
            self.conn.execute(
                "INSERT INTO entities(name, type, project, attrs, source, confidence, updated) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(name, project) DO UPDATE SET type=excluded.type, attrs=excluded.attrs, source=excluded.source, "
                "confidence=excluded.confidence, updated=excluded.updated",
                (name, type, project, json.dumps(attrs or {}), source, float(confidence), now))
            return self.conn.execute("SELECT id FROM entities WHERE name=? AND project=?", (name, project)).fetchone()[0]

    def relate(self, src: str, rel: str, dst: str, project: str = "", source: str = "inferred",
               confidence: float = 1.0, strict: bool = True) -> None:
        """Assert src -rel-> dst; both must exist. A relation outside its domain/range is refused
        (strict) or kept at low confidence; one that would close a cycle in an acyclic relation is refused."""
        with self._lock:
            a, b = self.get(src, project), self.get(dst, project)
            if a is None or b is None:
                raise OntologyError(f"no entity {src if a is None else dst}")
            why = check(a.type, rel, b.type)
            if why:
                if strict:
                    raise OntologyError(why)
                confidence = min(confidence, 0.3)
            r = RELATIONS.get(rel)
            if r is not None and r.acyclic and (a.id == b.id or a.id in self._reach(b.id, rel)):
                raise OntologyError(f"{src} {rel} {dst} would make a cycle")
            self.conn.execute(
                "INSERT INTO relations(src, rel, dst, source, confidence, updated) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(src, rel, dst) DO UPDATE SET source=excluded.source, confidence=excluded.confidence, "
                "updated=excluded.updated", (a.id, rel, b.id, source, float(confidence), time.time()))

    def remove(self, name: str, project: str = "") -> None:
        with self._lock:
            self.conn.execute("DELETE FROM entities WHERE name=? AND project=?", (name, project))

    def remove_where(self, project: str, attr: str, value: str) -> int:
        """Delete every entity of a project whose attrs[attr] == value (e.g. all symbols of one file)."""
        with self._lock:
            cur = self.conn.execute("DELETE FROM entities WHERE project=? AND json_extract(attrs, ?) = ?",
                                    (project, f"$.{attr}", value))
            return cur.rowcount

    def commit(self) -> None:
        with self._lock:
            self.conn.commit()

    # ---- reading ---------------------------------------------------------------------------------
    def _ent(self, row) -> Ent:
        return Ent(row[0], row[1], row[2], row[3], json.loads(row[4] or "{}"), row[5], row[6])

    _COLS = "id, name, type, project, attrs, source, confidence"

    def get(self, name: str, project: str = "") -> Ent | None:
        row = self.conn.execute(f"SELECT {self._COLS} FROM entities WHERE name=? AND project=?", (name, project)).fetchone()
        return self._ent(row) if row else None

    def by_id(self, eid: int) -> Ent | None:
        row = self.conn.execute(f"SELECT {self._COLS} FROM entities WHERE id=?", (eid,)).fetchone()
        return self._ent(row) if row else None

    def find(self, text: str, project: str | None = None, type: str | None = None, limit: int = 20) -> list[Ent]:
        """Entities whose name ends with, or contains, `text` (exact-tail matches first); `type` matches subtypes."""
        q, args = f"SELECT {self._COLS} FROM entities WHERE name LIKE ?", [f"%{text}%"]
        if project is not None:
            q += " AND project = ?"
            args.append(project)
        rows = [self._ent(r) for r in self.conn.execute(q + " LIMIT 500", args)]
        if type:
            rows = [e for e in rows if is_a(e.type, type)]
        tail = lambda e: 0 if e.name == text or e.name.endswith(("::" + text, "." + text, "/" + text)) else 1
        return sorted(rows, key=lambda e: (tail(e), len(e.name)))[:limit]

    def of_type(self, type: str, project: str | None = None) -> list[Ent]:
        subs = [t for t in TYPES if is_a(t, type)]
        q = f"SELECT {self._COLS} FROM entities WHERE type IN ({','.join('?' * len(subs))})"
        args: list = list(subs)
        if project is not None:
            q += " AND project = ?"
            args.append(project)
        return [self._ent(r) for r in self.conn.execute(q, args)]

    def out(self, e: Ent, rel: str | None = None) -> list[tuple[str, Ent]]:
        q, args = "SELECT rel, dst FROM relations WHERE src=?", [e.id]
        if rel:
            q += " AND rel=?"
            args.append(rel)
        return [(r, self.by_id(d)) for r, d in self.conn.execute(q, args)]

    def into(self, e: Ent, rel: str | None = None) -> list[tuple[str, Ent]]:
        q, args = "SELECT rel, src FROM relations WHERE dst=?", [e.id]
        if rel:
            q += " AND rel=?"
            args.append(rel)
        return [(r, self.by_id(s)) for r, s in self.conn.execute(q, args)]

    def _reach(self, start: int, rel: str, reverse: bool = False, limit: int = 5000) -> set[int]:
        col_from, col_to = ("dst", "src") if reverse else ("src", "dst")
        seen, todo = set(), deque([start])
        while todo and len(seen) < limit:
            n = todo.popleft()
            for (m,) in self.conn.execute(f"SELECT {col_to} FROM relations WHERE {col_from}=? AND rel=?", (n, rel)):
                if m not in seen:
                    seen.add(m)
                    todo.append(m)
        return seen

    def closure(self, e: Ent, rel: str, reverse: bool = False) -> list[Ent]:
        """Everything reachable by `rel` (or, reversed, everything that reaches `e`): transitive inference."""
        return [x for x in (self.by_id(i) for i in self._reach(e.id, rel, reverse)) if x is not None]

    def contradictions(self, project: str | None = None) -> list[str]:
        """Rows that break the schema: relations outside domain/range, cycles in acyclic relations."""
        out = []
        q = ("SELECT a.name, a.type, r.rel, b.name, b.type, a.id FROM relations r JOIN entities a ON a.id=r.src "
             "JOIN entities b ON b.id=r.dst" + (" WHERE a.project=?" if project is not None else ""))
        for an, at, rel, bn, bt, aid in self.conn.execute(q, (project,) if project is not None else ()):
            why = check(at, rel, bt)
            if why:
                out.append(f"{an} {rel} {bn}: {why}")
            r = RELATIONS.get(rel)
            if r is not None and r.acyclic and aid in self._reach(aid, rel):
                out.append(f"{an} is in a {rel} cycle")
        return sorted(set(out))

    def stats(self, project: str | None = None) -> dict:
        w, a = ("WHERE project=?", (project,)) if project is not None else ("", ())
        n = self.conn.execute(f"SELECT COUNT(*) FROM entities {w}", a).fetchone()[0]
        by = dict(self.conn.execute(f"SELECT type, COUNT(*) FROM entities {w} GROUP BY type", a).fetchall())
        r = self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
        return {"entities": n, "relations": r, "by_type": by}

    def describe(self, e: Ent, limit: int = 12) -> str:
        """A compact text card for the model: type chain, location, and its strongest relations both ways."""
        lines = [f"{e.name}  is a {' < '.join(ancestors(e.type))}" + (f"  ({e.attrs['file']}:{e.attrs['line']})"
                                                                     if e.attrs.get("line") else "")]
        outs, ins = self.out(e), self.into(e)
        for rel, x in outs[:limit]:
            lines.append(f"  {rel} -> {x.name}")
        for rel, x in ins[:limit]:
            inv = RELATIONS[rel].inverse if rel in RELATIONS and RELATIONS[rel].inverse else f"<-{rel}"
            lines.append(f"  {inv} -> {x.name}")
        more = len(outs) + len(ins) - min(len(outs), limit) - min(len(ins), limit)
        if more > 0:
            lines.append(f"  (+{more} more)")
        return "\n".join(lines)

    def close(self) -> None:
        with self._lock:
            self.conn.commit()
            self.conn.close()
