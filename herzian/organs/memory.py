"""The Memory drive, working on projects and tasks.

  ProjectMemory  what Alpha knows about a project: constraints, decisions, conventions,
                 failures, investigations; each with provenance and a status (reliable,
                 outdated, contradicted, unverified, confirmed). A new fact that negates
                 or supersedes an old one marks the old one outdated or contradicted.
  EpisodeStore   whole task experiences: objective, actions, predictions, outcomes, why.
  ProceduralMemory reusable procedures: step sequences with an applicability condition,
                 scored by how often applying them worked; a procedure that failed where
                 it was applied is held back on similar-looking situations.
  WorkingMemory  the active task state: pinned constraints, the current plan step, recent
                 observations, rendered inside a fixed budget so constraints never fall out.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field

from Core.config import setting

from ..contract import new_id, now
from .store import default_embedder, load_json, ranked, save_json, similarity

RECALL_K = setting("HERZIAN_RECALL_K", 6, "Project memories recalled per cognitive moment.")
RECALL_MIN = setting("HERZIAN_RECALL_MIN", 0.25, "Similarity a project memory needs to be recalled.")
SAME_SUBJECT = setting("HERZIAN_SAME_SUBJECT", 0.8, "Similarity at which two facts are about the same thing.")
EPISODE_K = setting("HERZIAN_EPISODE_K", 2, "Past episodes recalled for a new objective.")
PROC_MATCH_MIN = setting("HERZIAN_PROC_MATCH_MIN", 0.45, "Similarity a procedure's situation needs to apply.")
PROC_MIN_SUCCESS = setting("HERZIAN_PROC_MIN_SUCCESS", 0.5, "Success rate below which a procedure is held back.")
WORKING_CHARS = setting("HERZIAN_WORKING_CHARS", 3000, "Characters of working memory shown to the cortex.")
WORKING_RECENT = setting("HERZIAN_WORKING_RECENT", 6, "Recent observations working memory keeps verbatim.")

KINDS = ("constraint", "decision", "failure", "procedure", "investigation", "fact")
STATUSES = ("reliable", "outdated", "contradicted", "unverified", "confirmed")
_NEG = re.compile(r"\b(not|never|no longer|don't|do not|stop|instead of|avoid)\b", re.I)


@dataclass
class Record:
    id: str
    kind: str
    text: str
    by: str                     # who said it: user | alpha | read | agent:<id>
    step: int
    status: str = "unverified"
    project: str = ""
    source: str = "told"        # lived | told | read | inferred
    pinned: bool = False
    born: str = field(default_factory=now)
    history: list[dict] = field(default_factory=list)
    supersedes: str | None = None


class ProjectMemory:
    def __init__(self, path: str, embedder=None):
        self.path = path
        self.embedder = embedder or default_embedder()
        self.records = [Record(**r) for r in load_json(path, [])]

    def _save(self):
        save_json(self.path, [asdict(r) for r in self.records])

    def add(self, kind: str, text: str, by: str = "user", step: int = 0, project: str = "",
            source: str = "told", status: str | None = None) -> Record:
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind}")
        text = text.strip()
        for r in self.records:                       # the same thing said again confirms it
            if r.project == project and r.text.lower() == text.lower() and r.status not in ("outdated", "contradicted"):
                if r.status == "unverified":
                    self._change(r, "confirmed", "said again")
                return r
        rec = Record(new_id("mem"), kind, text, by, step, status or ("reliable" if by == "user" else "unverified"),
                     project, source)
        for old in self.live(project):
            if old.kind != kind or old.id == rec.id:
                continue
            if similarity(self.embedder, old.text, text) >= SAME_SUBJECT and old.text.lower() != text.lower():
                # a newer statement about the same thing: the older one is outdated, or contradicted
                # when one of them negates the other
                flips = bool(_NEG.search(old.text)) != bool(_NEG.search(text))
                self._change(old, "contradicted" if flips else "outdated", f"superseded by {rec.id}")
                rec.supersedes = old.id
        self.records.append(rec)
        self._save()
        return rec

    def _change(self, r: Record, status: str, why: str) -> None:
        r.history.append({"when": now(), "text": f"{r.status} -> {status}: {why}"})
        r.status = status
        self._save()

    def set_status(self, rid: str, status: str, why: str = "") -> Record:
        r = self.get(rid)
        self._change(r, status, why or "set")
        return r

    def correct(self, rid: str, text: str) -> Record:
        r = self.get(rid)
        r.history.append({"when": now(), "text": f"corrected from: {r.text}"})
        r.text, r.status, r.by = text, "reliable", "user"
        self._save()
        return r

    def forget(self, rid: str) -> None:
        self.records = [r for r in self.records if r.id != rid]
        self._save()

    def get(self, rid: str) -> Record:
        for r in self.records:
            if r.id == rid:
                return r
        raise KeyError(rid)

    def live(self, project: str = "") -> list[Record]:
        return [r for r in self.records if (not project or r.project == project)
                and r.status not in ("outdated", "contradicted")]

    def constraints(self, project: str = "") -> list[Record]:
        return [r for r in self.live(project) if r.kind == "constraint"]

    def recall(self, query: str, project: str = "", k: int = RECALL_K) -> list[Record]:
        """Relevant live memories, with constraints for the project always included."""
        pool = [r for r in self.live(project) if r.kind != "constraint"]
        hits = [r for r, _ in ranked(self.embedder, query, pool, lambda r: r.text, RECALL_MIN, k)]
        return self.constraints(project) + hits


@dataclass
class Episode:
    id: str
    objective: str
    repo: str
    actions: list[dict]
    baseline: dict
    tests_seen: list[dict]
    discrepancy: list[str]
    outcome: str                 # clean | regressed | failed | done
    usage: dict
    time: str
    project: str = ""
    predictions: list[dict] = field(default_factory=list)
    why: str = ""


class EpisodeStore:
    def forget(self, eid: str) -> None:
        """Erase an episode for good."""
        before = len(self.episodes)
        self.episodes = [e for e in self.episodes if e.id != eid]
        if len(self.episodes) == before:
            raise KeyError(eid)
        save_json(self.path, [asdict(e) for e in self.episodes])

    def __init__(self, path: str, embedder=None):
        self.path = path
        self.embedder = embedder or default_embedder()
        self.episodes = [Episode(**e) for e in load_json(path, [])]

    def add(self, ep: Episode) -> None:
        self.episodes.append(ep)
        save_json(self.path, [asdict(e) for e in self.episodes])

    def render(self, ep: Episode) -> str:
        acts = "; ".join(f"{a.get('tool')}({a.get('target', '')})" for a in ep.actions[:12])
        broke = ", ".join(ep.discrepancy) or "nothing"
        return (f"Episode {ep.id} ({ep.time}): objective: {ep.objective}\nactions: {acts}\n"
                f"outcome: {ep.outcome}; tests that broke: {broke}" + (f"\nwhy: {ep.why}" if ep.why else ""))

    def similar(self, text: str, max_chars: int, k: int = EPISODE_K) -> str:
        hits = ranked(self.embedder, text, self.episodes, lambda e: e.objective + "\n" + e.repo, 0.0, k)
        return "\n\n".join(self.render(e) for e, _ in hits)[:max_chars]

    def recall(self, text: str, k: int = EPISODE_K) -> list[Episode]:
        return [e for e, _ in ranked(self.embedder, text, self.episodes, lambda e: e.objective + "\n" + e.repo, 0.0, k)]


@dataclass
class Procedure:
    id: str
    situation: str
    steps: list[str]
    applied: int = 0
    worked: int = 0
    failed_on: list[str] = field(default_factory=list)      # situations where it did not work
    source: str = ""                                         # episode or lesson it came from

    @property
    def success(self) -> float:
        return (self.worked + 1) / (self.applied + 2)       # Laplace: unknown starts at 0.5


class ProceduralMemory:
    def __init__(self, path: str, embedder=None):
        self.path = path
        self.embedder = embedder or default_embedder()
        self.procs = [Procedure(**p) for p in load_json(path, [])]

    def _save(self):
        save_json(self.path, [asdict(p) for p in self.procs])

    def learn(self, situation: str, steps: list[str], source: str = "") -> Procedure:
        for p in self.procs:
            if similarity(self.embedder, p.situation, situation) >= SAME_SUBJECT and p.steps == steps:
                return p
        p = Procedure(new_id("proc"), situation, steps, source=source)
        self.procs.append(p)
        self._save()
        return p

    def match(self, situation: str) -> list[Procedure]:
        """Procedures that apply here. One that failed on a look-alike situation, or whose
        record is poor, is held back: knowing when not to apply a procedure."""
        out = []
        for p, s in ranked(self.embedder, situation, self.procs, lambda p: p.situation, PROC_MATCH_MIN, 3):
            if p.success < PROC_MIN_SUCCESS:
                continue
            if any(similarity(self.embedder, f, situation) > s for f in p.failed_on):
                continue                                     # closer to where it failed than where it came from
            out.append(p)
        return out

    def record(self, pid: str, situation: str, worked: bool) -> None:
        for p in self.procs:
            if p.id == pid:
                p.applied += 1
                if worked:
                    p.worked += 1
                else:
                    p.failed_on.append(situation)
        self._save()


@dataclass
class WorkingMemory:
    """The active task state. Constraints are pinned: they are rendered first and never
    dropped, however much else competes for the budget."""
    objective: str = ""
    constraints: list[str] = field(default_factory=list)
    plan: list[str] = field(default_factory=list)
    step: int = 0
    observations: list[str] = field(default_factory=list)
    interrupted_by: list[str] = field(default_factory=list)   # competing objectives parked for later
    budget: int = WORKING_CHARS

    def observe(self, text: str) -> None:
        self.observations.append(text.strip())

    def park(self, objective: str) -> None:
        self.interrupted_by.append(objective)

    def render(self) -> str:
        head = [f"Objective: {self.objective}"]
        if self.constraints:
            head.append("Constraints you must keep:\n" + "\n".join(f"- {c}" for c in self.constraints))
        if self.plan:
            head.append("Plan: " + " | ".join(f"{'>' if i == self.step else ' '}{i + 1}. {s}"
                                               for i, s in enumerate(self.plan)))
        if self.interrupted_by:
            head.append("Parked for after this objective: " + "; ".join(self.interrupted_by))
        fixed = "\n".join(head)
        room = max(0, self.budget - len(fixed) - 20)
        recent = []
        for o in reversed(self.observations[-WORKING_RECENT:]):
            if len(o) + 1 > room:
                break
            recent.insert(0, o)
            room -= len(o) + 1
        return fixed + ("\nRecent:\n" + "\n".join(recent) if recent else "")


def project_of(root: str) -> str:
    return os.path.basename(os.path.abspath(root))
