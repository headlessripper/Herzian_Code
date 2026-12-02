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

from Core.config import setting

from .schema import RELATIONS, TYPES, Relation, ancestors, check, common_ancestor, is_a, known

PROMOTE_AFTER = setting("HERZIAN_ONTO_PROMOTE_AFTER", 3, "Times an unknown type must be claimed before the ontology makes it a real type.")
REINFORCE = setting("HERZIAN_ONTO_REINFORCE", 0.25, "Share of the remaining doubt a repeated assertion removes from a relation's confidence.")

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
CREATE TABLE IF NOT EXISTS aliases (
    alias TEXT NOT NULL, project TEXT NOT NULL DEFAULT '',
    eid INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE, PRIMARY KEY (alias, project));
CREATE TABLE IF NOT EXISTS history (
    eid INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    type TEXT NOT NULL, attrs TEXT NOT NULL, source TEXT NOT NULL, confidence REAL NOT NULL, replaced REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_hist ON history(eid);
CREATE TABLE IF NOT EXISTS learned_types (
    name TEXT PRIMARY KEY, parent TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'learned', confidence REAL NOT NULL DEFAULT 0.6, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS learned_relations (
    name TEXT PRIMARY KEY, domain TEXT NOT NULL, range TEXT NOT NULL, transitive INTEGER NOT NULL DEFAULT 0,
    inverse TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'learned',
    uses INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS claims (
    claimed TEXT NOT NULL, eid INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE, PRIMARY KEY (claimed, eid));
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
        self.placer = None            # optional (type_name, candidates) -> parent: a model or embedder placing new types
        self._load_schema()

    # ---- the live schema: the seed plus what was learned ------------------------------------------
    def _load_schema(self) -> None:
        self.types: dict[str, tuple[str | None, str]] = dict(TYPES)
        self.relations: dict[str, Relation] = dict(RELATIONS)
        for name, parent, desc in self.conn.execute("SELECT name, parent, description FROM learned_types"):
            self.types.setdefault(name, (parent, desc))
        for name, dom, rng, tr, inv, desc in self.conn.execute(
                "SELECT name, domain, range, transitive, inverse, description FROM learned_relations"):
            self.relations.setdefault(name, Relation(name, dom, rng, transitive=bool(tr), inverse=inv, description=desc))

    def is_a(self, t: str, ancestor: str) -> bool:
        return is_a(t, ancestor, self.types)

    def define_type(self, name: str, parent: str = "Entity", description: str = "", source: str = "learned",
                    confidence: float = 0.6) -> None:
        """A new kind of thing. Entities that claimed it while it was unknown take it now."""
        with self._lock:
            if name in TYPES:
                return
            parent = parent if parent in self.types and parent != name else "Entity"
            self.conn.execute("INSERT OR REPLACE INTO learned_types(name, parent, description, source, confidence, created) "
                              "VALUES (?,?,?,?,?,?)", (name, parent, description, source, float(confidence), time.time()))
            self.types[name] = (parent, description)
            for (eid,) in self.conn.execute("SELECT eid FROM claims WHERE claimed=?", (name,)).fetchall():
                self.conn.execute("UPDATE entities SET type=?, confidence=MAX(confidence, ?) WHERE id=? AND type='Entity'",
                                  (name, float(confidence), eid))

    def define_relation(self, name: str, domain: str = "Entity", range: str = "Entity", transitive: bool = False,
                        inverse: str = "", description: str = "", source: str = "learned") -> None:
        with self._lock:
            if name in RELATIONS:
                return
            self.conn.execute("INSERT OR REPLACE INTO learned_relations(name, domain, range, transitive, inverse, description, "
                              "source, uses, created) VALUES (?,?,?,?,?,?,?,0,?)",
                              (name, domain, range, int(transitive), inverse, description, source, time.time()))
            self.relations[name] = Relation(name, domain, range, transitive=transitive, inverse=inverse, description=description)

    def _widen(self, rel: str, src_type: str, dst_type: str) -> None:
        """A learned relation's domain and range grow to cover how it is used (seed relations never change)."""
        r = self.relations[rel]
        dom = r.domain if self.is_a(src_type, r.domain) else common_ancestor(r.domain, src_type, self.types)
        rng = r.range if self.is_a(dst_type, r.range) else common_ancestor(r.range, dst_type, self.types)
        self.conn.execute("UPDATE learned_relations SET domain=?, range=?, uses=uses+1 WHERE name=?", (dom, rng, rel))
        if (dom, rng) != (r.domain, r.range):
            self.relations[rel] = Relation(rel, dom, rng, transitive=r.transitive, inverse=r.inverse, description=r.description)

    def learned(self) -> dict:
        """What the ontology has learned beyond its seed: types (with how many entities have them) and relations."""
        t = [{"name": n, "parent": p, "description": d, "source": s, "confidence": c,
              "entities": self.conn.execute("SELECT COUNT(*) FROM entities WHERE type=?", (n,)).fetchone()[0]}
             for n, p, d, s, c in self.conn.execute("SELECT name, parent, description, source, confidence FROM learned_types")]
        r = [{"name": n, "domain": dm, "range": rg, "uses": u, "source": s}
             for n, dm, rg, u, s in self.conn.execute("SELECT name, domain, range, uses, source FROM learned_relations")]
        pending = dict(self.conn.execute("SELECT claimed, COUNT(*) FROM claims c JOIN entities e ON e.id=c.eid "
                                         "WHERE e.type='Entity' GROUP BY claimed").fetchall())
        return {"types": t, "relations": r, "pending": pending}

    # ---- writing ---------------------------------------------------------------------------------
    def add(self, name: str, type: str, project: str = "", attrs: dict | None = None, source: str = "inferred",
            confidence: float = 1.0) -> int:
        """Add or update an entity. An unknown type is kept as Entity with low confidence (open world)."""
        claimed = ""
        if not known(type, self.types):
            claimed = type
            attrs = {**(attrs or {}), "claimed_type": type}
            type, confidence = "Entity", min(confidence, 0.3)
        with self._lock:
            now = time.time()
            old = self.conn.execute("SELECT id, type, attrs, source, confidence FROM entities WHERE name=? AND project=?",
                                    (name, project)).fetchone()
            if old is not None and (old[1] != type or json.loads(old[2] or "{}") != (attrs or {})):
                self.conn.execute("INSERT INTO history(eid, type, attrs, source, confidence, replaced) VALUES (?,?,?,?,?,?)",
                                  (old[0], old[1], old[2], old[3], old[4], now))          # versioning: what it was before
            self.conn.execute(
                "INSERT INTO entities(name, type, project, attrs, source, confidence, updated) VALUES (?,?,?,?,?,?,?) "
                "ON CONFLICT(name, project) DO UPDATE SET type=excluded.type, attrs=excluded.attrs, source=excluded.source, "
                "confidence=excluded.confidence, updated=excluded.updated",
                (name, type, project, json.dumps(attrs or {}), source, float(confidence), now))
            eid = self.conn.execute("SELECT id FROM entities WHERE name=? AND project=?", (name, project)).fetchone()[0]
            if claimed:
                self.conn.execute("INSERT OR IGNORE INTO claims(claimed, eid) VALUES (?,?)", (claimed, eid))
                n = self.conn.execute("SELECT COUNT(*) FROM claims WHERE claimed=?", (claimed,)).fetchone()[0]
                if n >= int(PROMOTE_AFTER):                 # the evidence repeats: it is a kind of thing, not a typo
                    from .learn import place
                    self.define_type(claimed, place(self, claimed), source="promoted", confidence=0.6)
            return eid

    def relate(self, src: str, rel: str, dst: str, project: str = "", source: str = "inferred",
               confidence: float = 1.0, strict: bool = True) -> None:
        """Assert src -rel-> dst; both must exist. A relation outside its domain/range is refused
        (strict) or kept at low confidence; one that would close a cycle in an acyclic relation is refused."""
        with self._lock:
            a, b = self.get(src, project), self.get(dst, project)
            if a is None or b is None:
                raise OntologyError(f"no entity {src if a is None else dst}")
            if rel not in self.relations:                   # open world: a new relation is learned, not refused
                self.define_relation(rel, a.type, b.type, description=f"learned from {src} {rel} {dst}")
            if rel not in RELATIONS:
                self._widen(rel, a.type, b.type)
            why = check(a.type, rel, b.type, self.types, self.relations)
            if why:
                if strict:
                    raise OntologyError(why)
                confidence = min(confidence, 0.3)
            r = self.relations.get(rel)
            if r is not None and r.acyclic and (a.id == b.id or a.id in self._reach(b.id, rel)):
                raise OntologyError(f"{src} {rel} {dst} would make a cycle")
            self.conn.execute(
                "INSERT INTO relations(src, rel, dst, source, confidence, updated) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(src, rel, dst) DO UPDATE SET source=excluded.source, "
                "confidence=MAX(excluded.confidence, relations.confidence + (1 - relations.confidence) * ?), "
                "updated=excluded.updated", (a.id, rel, b.id, source, float(confidence), time.time(), float(REINFORCE)))

    def alias(self, name: str, alias: str, project: str = "") -> None:
        """Another name for an entity (a nickname, an old path, a display name): resolve() finds it by either."""
        with self._lock:
            e = self.get(name, project)
            if e is None:
                raise OntologyError(f"no entity {name}")
            self.conn.execute("INSERT OR REPLACE INTO aliases(alias, project, eid) VALUES (?,?,?)", (alias.lower(), project, e.id))

    def merge(self, keep: str, drop: str, project: str = "") -> None:
        """Entity resolution: `drop` is `keep` under another name. Its relations move over and its name becomes an alias."""
        with self._lock:
            a, b = self.get(keep, project), self.get(drop, project)
            if a is None or b is None or a.id == b.id:
                return
            for col in ("src", "dst"):
                self.conn.execute(f"UPDATE OR IGNORE relations SET {col}=? WHERE {col}=?", (a.id, b.id))
            self.conn.execute("UPDATE OR IGNORE aliases SET eid=? WHERE eid=?", (a.id, b.id))
            self.conn.execute("DELETE FROM entities WHERE id=?", (b.id,))
            self.conn.execute("INSERT OR REPLACE INTO aliases(alias, project, eid) VALUES (?,?,?)", (drop.lower(), project, a.id))

    def resolve(self, text: str, project: str = "", type: str | None = None) -> Ent | None:
        """The one entity `text` names: exact name, an alias, the same path written another way, any case, or a
        unique tail match. None when nothing or more than one thing fits."""
        t = (text or "").strip()
        if not t:
            return None
        norm = t.replace("\\", "/")
        for cand in dict.fromkeys((t, norm, norm.lstrip("./"))):
            e = self.get(cand, project)
            if e is not None and (type is None or self.is_a(e.type, type)):
                return e
        row = self.conn.execute("SELECT eid FROM aliases WHERE alias=? AND project=?", (norm.lower(), project)).fetchone()
        if row:
            e = self.by_id(row[0])
            if e is not None and (type is None or self.is_a(e.type, type)):
                return e
        rows = [self._ent(r) for r in self.conn.execute(f"SELECT {self._COLS} FROM entities WHERE project=? AND lower(name)=?",
                                                         (project, norm.lower()))]
        rows = [e for e in rows if type is None or self.is_a(e.type, type)]
        if len(rows) == 1:
            return rows[0]
        tails = [e for e in self.find(norm, project, type, limit=50)
                 if e.name.lower().endswith(("/" + norm.lower(), "::" + norm.lower(), "." + norm.lower()))]
        return tails[0] if len(tails) == 1 else None

    def history(self, name: str, project: str = "") -> list[dict]:
        """Earlier versions of an entity, newest first."""
        e = self.get(name, project)
        if e is None:
            return []
        return [{"type": t, "attrs": json.loads(a or "{}"), "source": s, "confidence": c, "replaced": r}
                for t, a, s, c, r in self.conn.execute(
                    "SELECT type, attrs, source, confidence, replaced FROM history WHERE eid=? ORDER BY replaced DESC", (e.id,))]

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
            rows = [e for e in rows if self.is_a(e.type, type)]
        tail = lambda e: 0 if e.name == text or e.name.endswith(("::" + text, "." + text, "/" + text)) else 1
        return sorted(rows, key=lambda e: (tail(e), len(e.name)))[:limit]

    def of_type(self, type: str, project: str | None = None) -> list[Ent]:
        subs = [t for t in self.types if self.is_a(t, type)]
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
            why = check(at, rel, bt, self.types, self.relations)
            if why:
                out.append(f"{an} {rel} {bn}: {why}")
            r = self.relations.get(rel)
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
        lines = [f"{e.name}  is a {' < '.join(ancestors(e.type, self.types))}" + (f"  ({e.attrs['file']}:{e.attrs['line']})"
                                                                     if e.attrs.get("line") else "")]
        outs, ins = self.out(e), self.into(e)
        for rel, x in outs[:limit]:
            lines.append(f"  {rel} -> {x.name}")
        for rel, x in ins[:limit]:
            inv = self.relations[rel].inverse if rel in self.relations and self.relations[rel].inverse else f"<-{rel}"
            lines.append(f"  {inv} -> {x.name}")
        more = len(outs) + len(ins) - min(len(outs), limit) - min(len(ins), limit)
        if more > 0:
            lines.append(f"  (+{more} more)")
        return "\n".join(lines)

    def close(self) -> None:
        with self._lock:
            self.conn.commit()
            self.conn.close()
