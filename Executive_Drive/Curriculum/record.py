"""The growth record: every curriculum stage Alpha planned, what it learned, and
how it did on its quizzes. Lives in the (forked) mind's state."""
from __future__ import annotations

import json
import sqlite3
import threading
import time

from .quiz import QuizItem
from Core import clock


class CurriculumRecord:
    def __init__(self, path: str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(
            "CREATE TABLE IF NOT EXISTS stages (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, "
            "goal TEXT, topics_json TEXT, facts INTEGER, quiz_score REAL, retention REAL, "
            "status TEXT NOT NULL DEFAULT 'reading', started REAL, finished REAL);"
            "CREATE TABLE IF NOT EXISTS quiz (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "stage_id INTEGER NOT NULL, question TEXT, answer TEXT, fact TEXT);")
        self._db.commit()

    def _q(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _w(self, sql, args=()):
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    def start_stage(self, stage) -> int:
        return self._w("INSERT INTO stages (name, goal, topics_json, started) VALUES (?, ?, ?, ?)",
                       (stage.name, stage.goal, json.dumps(stage.topics), clock.now())).lastrowid

    def add_quiz(self, stage_id: int, items) -> None:
        with self._lock:
            self._db.executemany("INSERT INTO quiz (stage_id, question, answer, fact) VALUES (?, ?, ?, ?)",
                                 [(stage_id, i.question, i.answer, i.fact) for i in items])
            self._db.commit()

    def quiz_items(self, stage_id: int) -> list[QuizItem]:
        return [QuizItem(*r) for r in self._q(
            "SELECT question, answer, fact FROM quiz WHERE stage_id=? ORDER BY id", (stage_id,))]

    def finish_stage(self, stage_id, facts, quiz_score, retention, status) -> None:
        self._w("UPDATE stages SET facts=?, quiz_score=?, retention=?, status=?, finished=? WHERE id=?",
                (facts, quiz_score, retention, status, clock.now(), stage_id))

    def history(self) -> list[dict]:
        return [{"stage": n, "topics": json.loads(t or "[]"), "score": s} for n, t, s in self._q(
            "SELECT name, topics_json, quiz_score FROM stages WHERE finished IS NOT NULL ORDER BY id")]

    def covered_topics(self) -> list[str]:
        return [t for (tj,) in self._q("SELECT topics_json FROM stages ORDER BY id")
                for t in json.loads(tj or "[]")]

    def retention_sample(self, before_stage_id: int, n: int) -> list[QuizItem]:
        return [QuizItem(*r) for r in self._q(
            "SELECT question, answer, fact FROM quiz WHERE stage_id<? ORDER BY RANDOM() LIMIT ?",
            (before_stage_id, n))]

    def stages(self) -> list[dict]:
        with self._lock:
            cur = self._db.execute("SELECT id, name, goal, topics_json, facts, quiz_score, retention, "
                                   "status, started, finished FROM stages ORDER BY id")
            names = [d[0] for d in cur.description]
            rows = [dict(zip(names, r)) for r in cur.fetchall()]
        for r in rows:
            r["topics"] = json.loads(r.pop("topics_json") or "[]")
        return rows

    def close(self) -> None:
        with self._lock:
            self._db.close()
