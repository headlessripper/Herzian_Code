"""The reading ledger: what Alpha has read, how far, and what it gave up on.
Persisted so reading resumes across sleeps and restarts."""
from __future__ import annotations

import sqlite3
import threading
import time

from Core.config import setting
from Core import clock

MAX_FAILURES = setting("ALPHA_READ_MAX_FAILURES", 2, "Tries at grounding a passage before Alpha skips it.")
OPEN_TRIES = setting("ALPHA_READ_OPEN_TRIES", 3,
                     "Failed attempts to open a document (locked, half-copied) before Alpha skips it.")


class ReadingLedger:
    def __init__(self, path: str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, title TEXT, "
            "fingerprint TEXT, n_passages INTEGER, next_passage INTEGER NOT NULL DEFAULT 0, "
            "failures INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'reading', "
            "updated REAL NOT NULL DEFAULT 0)")
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(items)")}
        if "open_failures" not in cols:
            self._db.execute("ALTER TABLE items ADD COLUMN open_failures INTEGER NOT NULL DEFAULT 0")
        self._db.commit()

    def _one(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def _write(self, sql, args=()):
        with self._lock:
            self._db.execute(sql, args)
            self._db.commit()

    def sync(self, items):
        """Record the source's current items (new or changed ones start over)
        and return those still to read, least recently read first."""
        by_id = {i.id: i for i in items}
        with self._lock:
            known = dict(self._db.execute("SELECT id, fingerprint FROM items").fetchall())
            for i in items:
                if i.id not in known:
                    self._db.execute("INSERT INTO items (id, title, fingerprint) VALUES (?, ?, ?)",
                                     (i.id, i.title, i.fingerprint))
                elif known[i.id] != i.fingerprint:
                    self._db.execute(
                        "UPDATE items SET title=?, fingerprint=?, n_passages=NULL, next_passage=0, "
                        "failures=0, open_failures=0, status='reading', updated=0 WHERE id=?",
                        (i.title, i.fingerprint, i.id))
            self._db.commit()
            rows = self._db.execute(
                "SELECT id FROM items WHERE status='reading' ORDER BY updated, id").fetchall()
        return [by_id[r[0]] for r in rows if r[0] in by_id]

    def position(self, item_id):
        row = self._one("SELECT next_passage FROM items WHERE id=?", (item_id,))
        return row[0] if row else 0

    def status(self, item_id):
        row = self._one("SELECT status FROM items WHERE id=?", (item_id,))
        return row[0] if row else None

    def set_length(self, item_id, n):
        self._write("UPDATE items SET n_passages=? WHERE id=?", (n, item_id))
        if n <= self.position(item_id):
            self._write("UPDATE items SET status='done', updated=? WHERE id=?", (clock.now(), item_id))

    def _advance(self, item_id, index):
        self._write("UPDATE items SET next_passage=?, failures=0, updated=?, status=CASE "
                    "WHEN n_passages IS NOT NULL AND ? >= n_passages THEN 'done' ELSE status END "
                    "WHERE id=?", (index + 1, clock.now(), index + 1, item_id))

    def mark_done(self, item_id, index):
        self._advance(item_id, index)

    def mark_failed(self, item_id, index):
        row = self._one("SELECT failures FROM items WHERE id=?", (item_id,))
        failures = (row[0] if row else 0) + 1
        if failures >= MAX_FAILURES:
            self._advance(item_id, index)          # give up on this passage
        else:
            self._write("UPDATE items SET failures=?, updated=? WHERE id=?",
                        (failures, clock.now(), item_id))

    def mark_unreadable(self, item_id):
        """It could not be opened. Often temporary (still downloading, open in
        another program), so it goes to the back of the queue; only repeated
        failures skip it."""
        row = self._one("SELECT open_failures FROM items WHERE id=?", (item_id,))
        tries = (row[0] if row and row[0] is not None else 0) + 1
        status = "skipped" if tries >= OPEN_TRIES else "reading"
        self._write("UPDATE items SET open_failures=?, status=?, updated=? WHERE id=?",
                    (tries, status, clock.now(), item_id))

    def rows(self):
        with self._lock:
            cur = self._db.execute("SELECT id, title, n_passages, next_passage, status, updated "
                                   "FROM items ORDER BY updated DESC, id")
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def close(self):
        with self._lock:
            self._db.close()
