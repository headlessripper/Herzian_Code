"""Open questions Alpha wants answered, persisted so they survive restarts.

Curiosity it kept to itself is due at once; a question it asked the user
waits for an answer and is cancelled when the user speaks; follow-ups raised
by what it learned queue behind the questions that raised them."""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass

from Core.config import setting
from Core import clock

SILENCE_S = setting("ALPHA_LOOKUP_SILENCE_S", 120,
                    "Seconds Alpha waits for an answer to its question before looking it up itself.")
RECENT_DAYS = setting("ALPHA_LOOKUP_RECENT_DAYS", 7, "Days before Alpha looks up the same subject again.")
MAX_TRIES = setting("ALPHA_LOOKUP_MAX_TRIES", 3, "Failed lookups of one question before Alpha gives up on it.")


@dataclass
class Inquiry:
    id: int
    subject: str
    question: str
    origin: str      # curiosity | unanswered | follow_up
    depth: int
    tries: int


class InquiryQueue:
    def __init__(self, path: str, enabled=lambda: True):
        self.enabled = enabled
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS inquiries (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "subject TEXT NOT NULL, question TEXT NOT NULL, origin TEXT NOT NULL, "
            "depth INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'open', "
            "not_before REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, "
            "updated REAL NOT NULL, note TEXT NOT NULL DEFAULT '')")
        self._db.commit()

    def _exec(self, sql, args=()):
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    def add(self, subject, question, origin, depth=0, delay_s=0, now=None):
        try:
            on = bool(self.enabled())
        except Exception:
            on = False
        subject = " ".join(str(subject or "").split())
        if not on or not subject:
            return None
        now = clock.now() if now is None else now
        with self._lock:
            dup = self._db.execute(
                "SELECT 1 FROM inquiries WHERE lower(subject)=lower(?) AND status!='dropped' "
                "AND created>?", (subject, now - RECENT_DAYS * 86400)).fetchone()
            if dup:
                return None
            cur = self._db.execute(
                "INSERT INTO inquiries (subject, question, origin, depth, not_before, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (subject, str(question or f"What is {subject}?"), origin, depth, now + delay_s, now, now))
            self._db.commit()
            return cur.lastrowid

    def curious(self, subject, question=None, awaiting=False, now=None):
        """The workspace's seam: Alpha wondered about `subject` (and asked the
        user, if `awaiting`)."""
        if awaiting:
            return self.add(subject, question, "unanswered", delay_s=SILENCE_S, now=now)
        return self.add(subject, question, "curiosity", now=now)

    def user_spoke(self, now=None):
        self._exec("UPDATE inquiries SET status='cancelled', note='the user answered', updated=? "
                   "WHERE status='open' AND origin='unanswered'", (clock.now() if now is None else now,))

    def next_due(self, now=None):
        now = clock.now() if now is None else now
        with self._lock:
            row = self._db.execute(
                "SELECT id, subject, question, origin, depth, tries FROM inquiries "
                "WHERE status='open' AND not_before<=? ORDER BY depth, not_before, id LIMIT 1",
                (now,)).fetchone()
        return Inquiry(*row) if row else None

    def _close(self, inquiry_id, status, note):
        self._exec("UPDATE inquiries SET status=?, note=?, updated=? WHERE id=?",
                   (status, note, clock.now(), inquiry_id))

    def done(self, inquiry_id, note=""):
        self._close(inquiry_id, "done", note)

    def drop(self, inquiry_id, note):
        self._close(inquiry_id, "dropped", note)

    def retry(self, inquiry_id, now=None):
        now = clock.now() if now is None else now
        with self._lock:
            row = self._db.execute("SELECT tries FROM inquiries WHERE id=?", (inquiry_id,)).fetchone()
        tries = (row[0] if row else 0) + 1
        if tries >= MAX_TRIES:
            self._exec("UPDATE inquiries SET tries=? WHERE id=?", (tries, inquiry_id))
            self.drop(inquiry_id, "gave up after repeated failures")
        else:
            self._exec("UPDATE inquiries SET tries=?, not_before=?, updated=? WHERE id=?",
                       (tries, now + 60 * 2 ** tries, now, inquiry_id))

    def rows(self, limit=50):
        with self._lock:
            cur = self._db.execute(
                "SELECT subject, question, origin, depth, status, tries, created, updated, note "
                "FROM inquiries ORDER BY updated DESC, id DESC LIMIT ?", (limit,))
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def close(self):
        with self._lock:
            self._db.close()
