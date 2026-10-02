"""Per-turn telemetry: the mind's internal signals, logged so progress can be
measured instead of felt.

One SQLite table, `events(id, ts, kind, fields_json)`. `record()` is a no-op
until `configure()` names a file, so tests and bare workspaces never write
anywhere; the Brain configures it to `state/telemetry.sqlite` (or the sandbox's
state dir under the Proving Ground). Fail-soft: telemetry never breaks a turn.
"""
from __future__ import annotations

import json
import os
import logging
import sqlite3
import threading
import time
from Core import clock

log = logging.getLogger(__name__)

_lock = threading.Lock()
_path: str | None = None
_conn: sqlite3.Connection | None = None

_SCHEMA = """CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    fields_json TEXT NOT NULL)"""


def _open(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute(_SCHEMA)
    conn.execute("CREATE INDEX IF NOT EXISTS events_kind_ts ON events(kind, ts)")
    conn.commit()
    return conn


def configure(path: str | None) -> None:
    """Point telemetry at `path` (None switches it off). Reconfiguring closes the
    previous file, so a sandbox mind never writes into the live one."""
    global _path, _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        _conn, _path = None, None
        if not path:
            return
        try:
            _conn = _open(path)
            _path = path
        except Exception as e:
            log.error("telemetry configure failed (%s): %s", path, e)


def configured_path() -> str | None:
    return _path


def _clean(v):
    """JSON-safe: numpy scalars/arrays and other oddities become plain values."""
    try:
        import numpy as np
        if isinstance(v, np.generic):
            return v.item()
        if isinstance(v, np.ndarray):
            return v.tolist()
    except Exception:
        pass
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return str(v)


def record(kind: str, **fields) -> None:
    """Append one event. Silent no-op when unconfigured; never raises."""
    if _conn is None:
        return
    try:
        payload = json.dumps(_clean(fields))
        with _lock:
            if _conn is None:
                return
            _conn.execute("INSERT INTO events(ts, kind, fields_json) VALUES (?, ?, ?)",
                          (clock.now(), str(kind), payload))
            _conn.commit()
    except Exception as e:
        log.error("telemetry record failed: %s", e)


def read(kind: str | None = None, since: float | None = None,
         path: str | None = None) -> list[dict]:
    """Events oldest-first as dicts `{id, ts, kind, **fields}`. Reads `path`
    (any telemetry file, e.g. a fork's) or the configured one. [] on failure."""
    target = path or _path
    if not target or not os.path.exists(target):
        return []                      # never create a file just by reading
    sql = "SELECT id, ts, kind, fields_json FROM events"
    where, args = [], []
    if kind is not None:
        where.append("kind = ?")
        args.append(kind)
    if since is not None:
        where.append("ts >= ?")
        args.append(since)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"
    try:
        conn = sqlite3.connect(target)
        try:
            rows = conn.execute(sql, args).fetchall()
        finally:
            conn.close()
    except Exception as e:
        log.error("telemetry read failed: %s", e)
        return []
    out = []
    for rid, ts, k, fj in rows:
        try:
            fields = json.loads(fj)
        except Exception:
            fields = {}
        out.append({"id": rid, "ts": ts, "kind": k, **fields})
    return out
