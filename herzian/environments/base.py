"""The environment adapter interface (spec P2, universality): Herzian works in more than code. An environment
is a thing the agent changes (a code repository, a Blender scene, later a CAD model or a spreadsheet) behind
one interface:

    available()        is the program or service there at all
    tools()            the instruments it adds to a job (ordinary Tools, gated by the permission gate)
    observe()          a short text of its current state, for the model's context
    begin(label)       a Transaction: everything after it can be committed or rolled back as one
    verify()           after a change: is the environment still sound (the file opens, the scene loads)

Every change goes through a transaction. A change whose result fails verification is rolled back by itself,
so a bad script never leaves a broken scene behind; the agent can also roll back the last change on purpose.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field


@dataclass
class Transaction:
    id: str
    env: str
    label: str
    started: float
    state: str = "open"                 # open | committed | rolled back
    snapshot: str = ""                  # where the state before it is kept
    detail: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class TransactionLog:
    """Every transaction an environment ran, newest last, kept on disk so a restart can still roll back."""

    def __init__(self, path: str | None):
        self.path = path
        self.items: list[Transaction] = []
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.items = [Transaction(**d) for d in json.load(f)]
            except (OSError, ValueError, TypeError):
                self.items = []

    def add(self, t: Transaction) -> Transaction:
        self.items.append(t)
        self.save()
        return t

    def last(self, state: str = "committed") -> Transaction | None:
        return next((t for t in reversed(self.items) if t.state == state), None)

    def save(self) -> None:
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump([t.to_dict() for t in self.items[-200:]], f, indent=1)
        os.replace(tmp, self.path)


class Environment:
    name = "?"
    description = ""

    def available(self) -> bool:
        return True

    def tools(self) -> list:
        return []

    def observe(self) -> str:
        return ""

    def verify(self) -> tuple[bool, str]:
        return True, ""

    def begin(self, label: str) -> Transaction:
        raise NotImplementedError

    def commit(self, t: Transaction) -> None:
        raise NotImplementedError

    def rollback(self, t: Transaction) -> None:
        raise NotImplementedError

    def describe(self) -> dict:
        return {"name": self.name, "description": self.description, "available": self.available()}


class FileSnapshotEnvironment(Environment):
    """An environment whose whole state lives in files (a .blend, a .FCStd, a .xlsx): a transaction copies the
    files before the change; rollback puts the copies back; commit keeps them for one level of undo."""

    def __init__(self, files: list[str], store: str):
        self.files = files
        self.store = store
        self.log = TransactionLog(os.path.join(store, "transactions.json"))

    def begin(self, label: str) -> Transaction:
        tid = uuid.uuid4().hex[:10]
        snap = os.path.join(self.store, tid)
        os.makedirs(snap, exist_ok=True)
        kept = {}
        for i, p in enumerate(self.files):
            if os.path.isfile(p):
                dst = os.path.join(snap, f"{i}_{os.path.basename(p)}")
                shutil.copy2(p, dst)
                kept[p] = dst
            else:
                kept[p] = ""                 # did not exist: rollback removes it
        return self.log.add(Transaction(tid, self.name, label, time.time(), "open", snap, {"files": kept}))

    def commit(self, t: Transaction) -> None:
        t.state = "committed"
        self.log.save()
        for old in self.log.items[:-int(self.keep_undo)]:      # snapshots beyond the undo depth are dropped
            if old.state != "open" and old.snapshot and os.path.isdir(old.snapshot):
                shutil.rmtree(old.snapshot, ignore_errors=True)
                old.snapshot = ""
        self.log.save()

    keep_undo = 5

    def rollback(self, t: Transaction) -> None:
        for p, copy in (t.detail.get("files") or {}).items():
            if copy and os.path.isfile(copy):
                shutil.copy2(copy, p)
            elif not copy and os.path.isfile(p):
                os.remove(p)
        t.state = "rolled back"
        self.log.save()

    def run(self, label: str, change) -> tuple[bool, str]:
        """change() inside a transaction; a change that raises, or leaves the environment failing verify(),
        is rolled back. Returns (kept, report)."""
        t = self.begin(label)
        try:
            report = change()
        except Exception as e:
            self.rollback(t)
            return False, f"error: {e} (rolled back: the files are as they were)"
        ok, why = self.verify()
        if not ok:
            self.rollback(t)
            return False, f"{report}\nerror: the change left it broken ({why}); rolled back, the files are as they were"
        self.commit(t)
        return True, report

    def undo(self) -> str:
        t = self.log.last("committed")
        if t is None or not t.snapshot:
            return "nothing to undo"
        self.rollback(t)
        return f"rolled back: {t.label}"
