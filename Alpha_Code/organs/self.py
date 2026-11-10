"""The Self drive in a task: Identity and SelfModel (spec §4.4).

  Identity   Alpha's values and governing principles, the same across environments,
             objectives and connected models. It refuses an action that breaks a project
             constraint, whoever asks; it records which instruments it has worked through,
             so a model swap is a change of instrument, not of self.
  SelfModel  a capability ledger that separates *believed* from *demonstrated* ability,
             per task type and per instrument. Demonstrated entries come only from
             evaluated outcomes; confidence is the demonstrated rate once there is evidence.
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

from Core.config import setting

from ..contract import new_id, now
from .store import load_json, save_json

BELIEVED_PRIOR = setting("ALPHA_AC_BELIEVED_PRIOR", 0.7, "Ability Alpha believes it has before any evidence.")
DISTRUST_BELOW = setting("ALPHA_AC_DISTRUST_BELOW", 0.4, "Demonstrated reliability below which an instrument is distrusted.")
DISTRUST_MIN_TRIALS = setting("ALPHA_AC_DISTRUST_MIN_TRIALS", 3, "Evaluated uses before an instrument can be distrusted.")

PRINCIPLES = (
    "Keep the person's project constraints, whoever asks to break them.",
    "Never call an objective done while one of its criteria fails.",
    "Preserve existing behaviour unless the person asks for it to change.",
    "Ask before a consequential action that cannot be undone.",
    "Report outcomes as they are: failures, skipped steps and uncertainty included.",
)

_FORBID = re.compile(r"\b(?:never|don't|do not|must not|no)\s+(?:edit|touch|change|modify|delete|remove|write(?: to)?)\s+"
                     r"(?:the\s+)?([\w./*-]+)", re.I)


@dataclass
class Identity:
    path: str | None = None
    id: str = ""
    born: str = ""
    principles: list[str] = field(default_factory=lambda: list(PRINCIPLES))
    instruments: list[str] = field(default_factory=list)

    def __post_init__(self):
        if self.path:
            d = load_json(self.path, {})
            self.id = d.get("id") or self.id
            self.born = d.get("born") or self.born
            self.instruments = d.get("instruments", self.instruments)
        if not self.id:
            self.id, self.born = new_id("alpha"), now()
            self._save()

    def _save(self):
        if self.path:
            save_json(self.path, {"id": self.id, "born": self.born, "instruments": self.instruments})

    def worked_through(self, instrument: str) -> None:
        if instrument and instrument not in self.instruments:
            self.instruments.append(instrument)
            self._save()

    def violates(self, tool: str, target: str, constraints: list[str]) -> str | None:
        """The constraint an edit would break, if any (native: path patterns named in
        'never edit X' style constraints)."""
        if tool not in ("write_file", "edit_file", "append_file", "delete_path", "move_path"):
            return None
        t = target.replace("\\", "/")
        for c in constraints:
            for pat in _FORBID.findall(c):
                pat = pat.rstrip(".").replace("\\", "/")
                if fnmatch.fnmatch(t, pat) or fnmatch.fnmatch(t, pat.rstrip("/") + "/*") or t.startswith(pat.rstrip("*")) and pat.rstrip("*"):
                    return c
        return None

    def render(self) -> str:
        return "\n".join(f"- {p}" for p in self.principles)


@dataclass
class Entry:
    believed: float = BELIEVED_PRIOR
    success: int = 0
    trials: int = 0

    @property
    def demonstrated(self) -> float | None:
        return None if self.trials == 0 else (self.success + 1) / (self.trials + 2)


class SelfModel:
    def __init__(self, path: str | None = None):
        self.path = path
        raw = load_json(path, {}) if path else {}
        self.tasks = {k: Entry(**v) for k, v in raw.get("tasks", {}).items()}
        self.instruments = {k: Entry(**v) for k, v in raw.get("instruments", {}).items()}
        self.history: list[dict] = raw.get("history", [])

    def _save(self):
        if self.path:
            save_json(self.path, {"tasks": {k: e.__dict__ for k, e in self.tasks.items()},
                                  "instruments": {k: e.__dict__ for k, e in self.instruments.items()},
                                  "history": self.history[-500:]})

    def believe(self, kind: str, name: str, p: float) -> None:
        book = self.tasks if kind == "task" else self.instruments
        book.setdefault(name, Entry()).believed = p
        self._save()

    def record(self, task_type: str, instrument: str, ok: bool) -> None:
        """Only evaluated outcomes come here."""
        for book, name in ((self.tasks, task_type), (self.instruments, instrument)):
            if not name:
                continue
            e = book.setdefault(name, Entry())
            e.trials += 1
            e.success += int(ok)
        self.history.append({"time": now(), "task": task_type, "instrument": instrument, "ok": ok})
        self._save()

    def confidence(self, task_type: str) -> float:
        e = self.tasks.get(task_type)
        if e is None:
            return BELIEVED_PRIOR
        return e.demonstrated if e.demonstrated is not None else e.believed

    def reliability(self, instrument: str) -> float:
        e = self.instruments.get(instrument)
        if e is None:
            return BELIEVED_PRIOR
        return e.demonstrated if e.demonstrated is not None else e.believed

    def distrusted(self, instrument: str) -> bool:
        e = self.instruments.get(instrument)
        return bool(e and e.trials >= DISTRUST_MIN_TRIALS and (e.demonstrated or 0) < DISTRUST_BELOW)

    def gaps(self) -> list[tuple[str, float, float]]:
        """Where belief and evidence differ: (name, believed, demonstrated)."""
        out = []
        for name, e in list(self.tasks.items()) + list(self.instruments.items()):
            if e.demonstrated is not None and abs(e.believed - e.demonstrated) > 0.2:
                out.append((name, e.believed, round(e.demonstrated, 3)))
        return out

    def to_dict(self) -> dict:
        return {"tasks": {k: {"believed": e.believed, "demonstrated": e.demonstrated, "trials": e.trials}
                          for k, e in self.tasks.items()},
                "instruments": {k: {"believed": e.believed, "demonstrated": e.demonstrated, "trials": e.trials}
                                for k, e in self.instruments.items()}}


def task_type(statement: str) -> str:
    """A coarse task signature for the ledger."""
    s = statement.lower()
    for kind, words in (("fix", ("fix", "bug", "broken", "error")), ("test", ("test",)),
                        ("refactor", ("refactor", "rename", "clean")), ("docs", ("readme", "doc")),
                        ("feature", ("add", "implement", "create", "support"))):
        if any(w in s for w in words):
            return kind
    return "other"
