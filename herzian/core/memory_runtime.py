"""Alpha Memory Runtime: one memory for every job, every chat turn and every agent.

Herzian had three memories that did not meet: Alpha's GraphMemory (lived, told and read memories, associative,
in server/engine.py), the project memory (decisions, constraints, facts: organs/memory.py), and the episode,
procedure and lesson stores. A job saw a one-line headline from the first and 1,200 characters of the second.

Here one `recall` asks all of them and fuses the answers into one ranked list, each with its provenance (where it
came from, lived/told/read/inferred, how sure), so the model can judge it:

  graph      Alpha's GraphMemory through its MemoryController (semantic + associative activation + recency)
  project    decisions, constraints and facts about this project (constraints always first)
  episodes   past jobs like this one: what was done and how it ended
  procedures sequences of steps that worked before
  lessons    rules learned from mistakes (governed by Plasticity)

and writes go to the right place: what a job learns about the project to project memory, the job's progress (each
compaction's note, L2) to the graph as a lived memory of the project, so a later job, a rollover or another session
can rebuild the task from memory (`reconstruct`). Every part is optional and fails soft.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from Core.config import setting

RECALL_HITS = setting("HERZIAN_MEMORY_RECALL_HITS", 12, "Memories one recall returns, from every store together.")
RECALL_CHARS = setting("HERZIAN_MEMORY_RECALL_CHARS", 6000, "Characters of recalled memory one recall hands the model.")
GUIDE_CHARS = setting("HERZIAN_MEMORY_GUIDE_CHARS", 2400, "Characters of memory a job starts with (constraints and the best few hits).")
W_GRAPH = setting("HERZIAN_MEMORY_W_GRAPH", 1.0, "Weight of Alpha's graph memory in a fused recall.")
W_PROJECT = setting("HERZIAN_MEMORY_W_PROJECT", 1.1, "Weight of project memory in a fused recall.")
W_EPISODE = setting("HERZIAN_MEMORY_W_EPISODE", 0.8, "Weight of past episodes in a fused recall.")
W_PROCEDURE = setting("HERZIAN_MEMORY_W_PROCEDURE", 0.9, "Weight of procedures in a fused recall.")
W_LESSON = setting("HERZIAN_MEMORY_W_LESSON", 1.2, "Weight of lessons in a fused recall.")
TASK_NOTES = setting("HERZIAN_MEMORY_TASK_NOTES", True, "Keep each compaction's progress note as a lived memory of the project (task reconstruction).")


@dataclass
class Hit:
    text: str
    store: str            # graph | project | episode | procedure | lesson
    score: float
    source: str = ""      # lived | told | read | inferred
    status: str = ""      # verified | unverified | ...

    def render(self) -> str:
        tag = self.store + (f", {self.source}" if self.source else "") + (f", {self.status}" if self.status else "")
        return f"- [{tag}] {self.text}"


class MemoryRuntime:
    def __init__(self, mind=None, engine=None, project: str = "", person: str | None = None, user: str = ""):
        self.mind, self.engine, self.project, self.person, self.user = mind, engine, project, person, user
        self.stats = {"recalls": 0, "hits": 0, "writes": 0, "ms": 0.0}

    # ---- reading ---------------------------------------------------------------------------------
    def _graph(self, q: str) -> list[Hit]:
        e = self.engine
        if e is None or getattr(e, "mind", None) is None:
            return []
        out = []
        try:
            hits = e.hybrid(q, self.person) if hasattr(e, "hybrid") else []
            for text, score in hits:
                out.append(Hit(text, "graph", float(score) * float(W_GRAPH), "lived"))
            if not out:
                r = e.recall(q, self.person)
                n = max(1, len(r.get("memories", [])))
                out = [Hit(m, "graph", (1.0 - i / (n + 1)) * 0.6 * float(W_GRAPH)) for i, m in enumerate(r.get("memories", []))]
        except Exception:
            return []
        return out

    def _project(self, q: str) -> list[Hit]:
        m = self.mind
        if m is None or getattr(m, "project", None) is None:
            return []
        try:
            recs = m.project.recall(q, self.project)
        except Exception:
            return []
        out = []
        n = max(1, len(recs))
        for i, r in enumerate(recs):
            first = r.kind == "constraint"
            out.append(Hit(f"({r.kind}) {r.text}", "project", (2.0 if first else (1.0 - i / (n + 1))) * float(W_PROJECT),
                           getattr(r, "source", ""), getattr(r, "status", "")))
        return out

    def _episodes(self, q: str) -> list[Hit]:
        m = self.mind
        if m is None or getattr(m, "episodes", None) is None:
            return []
        try:
            eps = m.episodes.recall(q, 3)
        except Exception:
            return []
        return [Hit(f"past job: {e.objective[:200]} -> {e.outcome}" + (f" ({e.why[:120]})" if e.why else ""), "episode",
                    (0.7 - 0.1 * i) * float(W_EPISODE), "lived") for i, e in enumerate(eps)]

    def _procedures(self, q: str) -> list[Hit]:
        m = self.mind
        if m is None or getattr(m, "procedures", None) is None:
            return []
        try:
            ps = m.procedures.match(q)
        except Exception:
            return []
        return [Hit(f"procedure that worked ({p.worked}/{p.applied}): {p.situation[:100]}: " + " -> ".join(p.steps[:10]),
                    "procedure", (0.6 + 0.3 * p.success) * float(W_PROCEDURE), "lived") for p in ps[:3]]

    def _lessons(self, q: str) -> list[Hit]:
        m = self.mind
        if m is None or getattr(m, "lessons", None) is None:
            return []
        try:
            ls = m.lessons.match(q, user=self.user)
        except Exception:
            return []
        return [Hit(f"lesson: when {l.content.get('situation', '')}: {l.content.get('rule', '')}", "lesson",
                    0.9 * float(W_LESSON), "lived", getattr(l, "status", "")) for l in ls[:3]]

    def recall(self, query: str, k: int | None = None) -> list[Hit]:
        t0 = time.monotonic()
        q = (query or "").strip()
        if not q:
            return []
        hits: list[Hit] = []
        for part in (self._project, self._lessons, self._graph, self._procedures, self._episodes):
            hits += part(q)
        seen, out = set(), []
        for h in sorted(hits, key=lambda h: -h.score):
            key = " ".join(h.text.lower().split())[:160]
            if key in seen:
                continue
            seen.add(key)
            out.append(h)
        out = out[:int(k or RECALL_HITS)]
        self.stats["recalls"] += 1
        self.stats["hits"] += len(out)
        self.stats["ms"] = round(self.stats["ms"] + (time.monotonic() - t0) * 1000, 1)
        return out

    def render(self, hits: list[Hit], chars: int | None = None) -> str:
        if not hits:
            return ""
        lines, n, cap = [], 0, int(chars or RECALL_CHARS)
        for h in hits:
            r = h.render()
            if n + len(r) > cap:
                break
            lines.append(r)
            n += len(r)
        return ("What your memory holds on this (lived = you did it, told = the person said it, read = from a document; "
                "check unverified items before relying on them):\n" + "\n".join(lines))

    def answer(self, query: str) -> str:
        """The recall tool: everything Herzian remembers about the query, ranked, with provenance."""
        return self.render(self.recall(query)) or "(nothing relevant)"

    def guide(self, objective: str) -> str:
        """What a job starts with: the project's constraints and the best few memories, within GUIDE_CHARS."""
        return self.render(self.recall(objective, 8), int(GUIDE_CHARS))

    # ---- writing ---------------------------------------------------------------------------------
    def task_note(self, objective: str, note: str, session: str = "") -> None:
        """A compaction's progress note (L2) kept as a lived memory of the project: a later job can rebuild from it."""
        e = self.engine
        if not TASK_NOTES or e is None or getattr(e, "mind", None) is None or not note.strip():
            return
        try:
            e.mind.remember(f"Progress on '{objective.strip()[:160]}' in {self.project}: {note.strip()[:1200]}",
                            source="lived", origin=self.project, person=self.person or "", session=session)
            self.stats["writes"] += 1
        except Exception:
            pass

    def learn(self, kind: str, text: str, by: str = "alpha", step: int = 0, source: str = "inferred") -> str:
        """A decision, constraint or fact about the project."""
        m = self.mind
        if m is None or getattr(m, "project", None) is None:
            return "noted"
        r = m.project.add(kind, text, by, step, self.project, source)
        self.stats["writes"] += 1
        return f"recorded {r.id}"

    def reconstruct(self, objective: str) -> str:
        """Memory-backed task reconstruction: what was already done on this objective (past progress notes and
        episodes), for a job that resumes after a rollover, a crash or in a new session."""
        hits = [h for h in self.recall(f"Progress on {objective}", 10) if h.store in ("graph", "episode")
                and ("Progress on" in h.text or h.store == "episode")]
        return self.render(hits[:6], 2500)

    def state(self) -> dict:
        return dict(self.stats)
