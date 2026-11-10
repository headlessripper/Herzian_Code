"""The step journal: append-only, written before every action runs.

Each action moves planned -> started -> done | failed. After a kill or crash, Alpha
rebuilds what happened from the journal: which actions finished, which are still
pending, and which were started but never confirmed (status 'unknown'). An unknown
action that is not idempotent is never repeated blindly: the process checks the
environment first (continuity, not just persistence)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .contract import now

STATUSES = ("planned", "started", "done", "failed", "unknown")


@dataclass
class Entry:
    seq: int
    action_id: str
    kind: str
    status: str
    detail: dict = field(default_factory=dict)
    time: str = field(default_factory=now)


class Journal:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.entries: list[Entry] = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:          # a torn last line from a crash
                        continue
                    self.entries.append(Entry(**d))

    @property
    def seq(self) -> int:
        return self.entries[-1].seq if self.entries else 0

    def write(self, action_id: str, kind: str, status: str, **detail) -> Entry:
        if status not in STATUSES:
            raise ValueError(f"bad status {status}")
        e = Entry(self.seq + 1, action_id, kind, status, detail)
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(e.__dict__) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self.entries.append(e)
        return e

    def state(self) -> dict[str, Entry]:
        """The latest entry of every action."""
        last: dict[str, Entry] = {}
        for e in self.entries:
            last[e.action_id] = e
        return last

    def unfinished(self) -> list[Entry]:
        """Actions started (or planned) but never confirmed done or failed."""
        return [e for e in self.state().values() if e.status in ("planned", "started", "unknown")]

    def done(self) -> list[Entry]:
        return [e for e in self.state().values() if e.status == "done"]

    def notes(self, kind: str) -> list[Entry]:
        return [e for e in self.entries if e.kind == kind]
