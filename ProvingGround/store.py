"""Results store: every run and every check outcome, traceable to code and cortex.

    runs(run_id, started, finished, git_commit, git_dirty, model_id, tier,
         trials, configs, notes, fork)
    results(run_id, scenario, check_name, config, trial, outcome, value,
            latency_ms, detail_json)
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time

from .checks import ERROR, FAIL, PASS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, "ProvingGround", "results.sqlite")

_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS runs (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT,
        started REAL NOT NULL, finished REAL,
        git_commit TEXT, git_dirty INTEGER, model_id TEXT,
        tier TEXT, trials INTEGER, configs TEXT, notes TEXT, fork TEXT)""",
    """CREATE TABLE IF NOT EXISTS results (
        run_id INTEGER NOT NULL REFERENCES runs(run_id),
        scenario TEXT NOT NULL, check_name TEXT NOT NULL, config TEXT NOT NULL,
        trial INTEGER NOT NULL, outcome TEXT NOT NULL, value REAL,
        latency_ms REAL, detail_json TEXT)""",
    "CREATE INDEX IF NOT EXISTS results_run ON results(run_id)",
]


def git_state(root: str = ROOT) -> tuple[str, bool]:
    """(commit, dirty); ('unknown', True) when git is unavailable."""
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                                capture_output=True, text=True, timeout=10).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=root,
                                    capture_output=True, text=True, timeout=30).stdout.strip())
        return (commit or "unknown"), dirty
    except Exception:
        return "unknown", True


class ResultStore:
    def __init__(self, path: str = DEFAULT_PATH):
        self.path = path
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        for stmt in _SCHEMA:
            self.conn.execute(stmt)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(runs)")}
        if "fork" not in cols:                       # stores from before forks
            self.conn.execute("ALTER TABLE runs ADD COLUMN fork TEXT")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ---- writing ----------------------------------------------------------
    def start_run(self, tier: str, trials: int, configs: list[str],
                  model_id: str = "unknown", notes: str = "",
                  git: tuple[str, bool] | None = None, fork: str | None = None) -> int:
        commit, dirty = git if git is not None else git_state()
        cur = self.conn.execute(
            "INSERT INTO runs(started, git_commit, git_dirty, model_id, tier, trials,"
            " configs, notes, fork) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (time.time(), commit, int(dirty), model_id, tier, int(trials),
             json.dumps(list(configs)), notes, fork))
        self.conn.commit()
        return int(cur.lastrowid)

    def set_model(self, run_id: int, model_id: str) -> None:
        self.conn.execute("UPDATE runs SET model_id=? WHERE run_id=?", (model_id, run_id))
        self.conn.commit()

    def add_result(self, run_id: int, scenario: str, check_name: str, config: str,
                   trial: int, outcome: str, value=None, latency_ms: float = 0.0,
                   detail: dict | None = None) -> None:
        try:
            v = float(value) if value is not None and not isinstance(value, bool) else None
        except (TypeError, ValueError):
            v = None
        self.conn.execute(
            "INSERT INTO results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, scenario, check_name, config, int(trial), outcome, v,
             float(latency_ms or 0.0), json.dumps(detail or {}, default=str)))
        self.conn.commit()

    def finish_run(self, run_id: int) -> None:
        self.conn.execute("UPDATE runs SET finished=? WHERE run_id=?", (time.time(), run_id))
        self.conn.commit()

    # ---- reading ----------------------------------------------------------
    def run(self, run_id: int) -> dict | None:
        row = self.conn.execute(
            "SELECT run_id, started, finished, git_commit, git_dirty, model_id, tier,"
            " trials, configs, notes, fork FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None:
            return None
        keys = ("run_id", "started", "finished", "git_commit", "git_dirty",
                "model_id", "tier", "trials", "configs", "notes", "fork")
        d = dict(zip(keys, row))
        d["configs"] = json.loads(d["configs"] or "[]")
        d["git_dirty"] = bool(d["git_dirty"])
        return d

    def runs(self, limit: int = 50) -> list[dict]:
        ids = [r[0] for r in self.conn.execute(
            "SELECT run_id FROM runs ORDER BY run_id DESC LIMIT ?", (limit,))]
        return [self.run(i) for i in ids]

    def latest_run(self) -> int | None:
        row = self.conn.execute(
            "SELECT run_id FROM runs WHERE finished IS NOT NULL ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        return int(row[0]) if row else None

    def previous_run(self, run_id: int) -> int | None:
        """The last finished run before `run_id` on the same tier, cortex and
        starting state (blank or the same fork), so a model swap, a different
        battery or a trained fork is never read as a regression."""
        me = self.run(run_id)
        if me is None:
            return None
        row = self.conn.execute(
            "SELECT run_id FROM runs WHERE run_id < ? AND finished IS NOT NULL"
            " AND tier = ? AND model_id = ? AND fork IS ? ORDER BY run_id DESC LIMIT 1",
            (run_id, me["tier"], me["model_id"], me["fork"])).fetchone()
        return int(row[0]) if row else None

    def results(self, run_id: int) -> list[dict]:
        keys = ("scenario", "check_name", "config", "trial", "outcome", "value",
                "latency_ms", "detail")
        out = []
        for row in self.conn.execute(
                "SELECT scenario, check_name, config, trial, outcome, value, latency_ms,"
                " detail_json FROM results WHERE run_id=? ORDER BY rowid", (run_id,)):
            d = dict(zip(keys, row))
            try:
                d["detail"] = json.loads(d["detail"] or "{}")
            except Exception:
                d["detail"] = {}
            out.append(d)
        return out

    def rates(self, run_id: int) -> dict[tuple[str, str, str], dict]:
        """{(scenario, check, config): {rate, n, errors}} over pass/fail/error
        outcomes; skips are excluded, and a key with only skips is absent."""
        agg: dict[tuple[str, str, str], dict] = {}
        for r in self.results(run_id):
            if r["outcome"] not in (PASS, FAIL, ERROR):
                continue
            k = (r["scenario"], r["check_name"], r["config"])
            a = agg.setdefault(k, {"passed": 0, "n": 0, "errors": 0})
            a["n"] += 1
            a["passed"] += r["outcome"] == PASS
            a["errors"] += r["outcome"] == ERROR
        return {k: {"rate": a["passed"] / a["n"], "n": a["n"], "errors": a["errors"]}
                for k, a in agg.items()}
