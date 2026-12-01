"""The Cognitive Data Fabric (spec §3.5): how a job's parts share state without prose.

Typed events go on an in-process bus; any part subscribes by kind. Numeric signals (risk, health,
surprise, verification) live in one table. Nothing here talks to the model: the model gets a short
structured note only when a signal crosses its threshold (`note_for`), and pulls the rest through
tools. No broker: direct calls in one process, which is the fast path.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Callable

from Core.config import setting

FABRIC_KEPT = setting("ALPHA_AC_FABRIC_KEPT", 500, "Recent typed events a job's fabric keeps for replay and readouts.")
NOTE_RISK = setting("ALPHA_AC_NOTE_RISK", 0.5, "Risk signal at or above which the model gets a one-line caution with its tool result.")


@dataclass
class Record:
    kind: str
    body: dict
    at: float = field(default_factory=time.time)


class Fabric:
    def __init__(self):
        self._subs: dict[str, list[Callable[[Record], Any]]] = defaultdict(list)
        self._lock = threading.RLock()
        self.log: deque[Record] = deque(maxlen=int(FABRIC_KEPT))
        self.signals: dict[str, float] = {}
        self.notes_sent: set[str] = set()

    def subscribe(self, kind: str, fn: Callable[[Record], Any]) -> None:
        """`kind` "*" receives everything."""
        with self._lock:
            self._subs[kind].append(fn)

    def publish(self, kind: str, **body) -> Record:
        r = Record(kind, body)
        with self._lock:
            self.log.append(r)
            subs = list(self._subs.get(kind, ())) + list(self._subs.get("*", ()))
        for fn in subs:
            try:
                fn(r)
            except Exception:                    # a failing subscriber never breaks the job
                pass
        return r

    def signal(self, name: str, value: float) -> None:
        with self._lock:
            self.signals[name] = float(value)

    def recent(self, kind: str | None = None, n: int = 20) -> list[Record]:
        with self._lock:
            items = [r for r in self.log if kind is None or r.kind == kind]
        return items[-n:]

    def note_for(self, key: str, text: str, level: float, threshold: float | None = None) -> str:
        """A one-line note for the model, once per key, only when `level` crosses the threshold."""
        th = float(NOTE_RISK if threshold is None else threshold)
        with self._lock:
            if level < th or key in self.notes_sent:
                return ""
            self.notes_sent.add(key)
        return f"\n\n[AlphaMind] {text}"
