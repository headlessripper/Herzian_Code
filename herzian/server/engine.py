"""AlphaMind's long-term memory inside Herzian Code: one graph memory for every job and conversation.

  perceive  recall: what a message or objective brings to mind (spreading activation over GraphMemory)
            goes into the model's guidance, or comes back through the recall tool;
  reflect   each job's outcome is stored as a lived memory linked to its project and the tools used;
            what the person says is stored as told memory.

Sleep (at alpha.sleepAt) decays unused links, merges duplicate concepts and checkpoints the store.
The memory loads in the background so the app boots fast; until it is ready every call is a quiet
no-op. (The legacy AlphaMind loop with affect, goals and value learning was retired in P1: the
connected LLM is the authority; this keeps the memory it works from.)"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import deque

from Core.config import setting

log = logging.getLogger("alpha.code.engine")

RECALL_CONCEPTS = setting("HERZIAN_ENGINE_RECALL_CONCEPTS", 8, "Concepts from Alpha's graph memory a job's guidance names.")
RECALL_MEMORIES = setting("HERZIAN_ENGINE_RECALL_MEMORIES", 5, "Memories from Alpha's graph memory a job's guidance quotes.")
RECALL_MIN_SIM = setting("HERZIAN_ENGINE_RECALL_MIN_SIM", 0.2, "Least match to the objective for a graph memory to be quoted.")
GRAPH_CONCEPTS = setting("HERZIAN_ENGINE_GRAPH_CONCEPTS", 400, "Most concepts of the graph memory the memory canvas draws.")
CYCLES_KEPT = setting("HERZIAN_ENGINE_CYCLES_KEPT", 30, "Recent job reflections the mind readout keeps.")
SLEEP_DECAY = setting("HERZIAN_ENGINE_SLEEP_DECAY", 0.97, "Per-sleep link decay of the graph memory.")
SLEEP_FLOOR = setting("HERZIAN_ENGINE_SLEEP_FLOOR", 0.05, "Link weight below which sleep prunes a link.")

OUTCOME = {"done": "assisted", "review": "review_pending", "failed": "code_task_failed", "idle": "paused"}
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{2,}")
_STOP = frozenset("the and for with that this from into make add fix use when then have has are was were not but all any "
                  "its it's should would could please test tests code file files".split())


def mentions_of(text: str, extra: list[str] | None = None, k: int = 8) -> list[str]:
    """The concepts a text is about, without a model: names, paths and identifiers it mentions."""
    seen: list[str] = []
    for w in [*(extra or []), *_WORD.findall(text or "")]:
        w = w.strip(".-")
        if len(w) < 3 or w.lower() in _STOP or w.lower() in (s.lower() for s in seen):
            continue
        seen.append(w)
        if len(seen) >= k:
            break
    return seen


class Engine:
    def __init__(self, home: str, embedder=None):
        self.path = os.path.join(home, "mind", "graph_memory.sqlite")
        self.embedder = embedder
        self.mind = None                            # the GraphMemory, once loaded
        self.error = ""
        self.ready = threading.Event()
        self._lock = threading.RLock()
        self._outcome = "assisted"
        self.cycles: deque[dict] = deque(maxlen=CYCLES_KEPT)
        self._index = None                          # (observation count, ids, texts, persons, unit matrix, rows)
        self.last_sleep: dict | None = None

    # ---- life ---------------------------------------------------------------------------------
    def start(self) -> "Engine":
        threading.Thread(target=self._build, name="alpha-mind", daemon=True).start()
        return self

    def _build(self) -> None:
        try:
            from Memory_Drive.GraphMemory import GraphMemory
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            gm = GraphMemory(self.path, embedder=self.embedder)
            with self._lock:
                self.mind = gm
        except Exception as e:                      # Herzian Code still works without it; the readout says why
            self.error = f"{type(e).__name__}: {e}"
            log.exception("Alpha's mind did not load")
        finally:
            self.ready.set()

    def close(self) -> None:
        with self._lock:
            if self.mind is not None:
                try:
                    self.mind.checkpoint()
                    self.mind.close()
                except Exception:
                    pass
                self.mind = None

    # ---- perceive -----------------------------------------------------------------------------
    def recall(self, text: str, person: str | None = None) -> dict:
        """What the cue brings to mind: concepts and the memories nearest it. With a person (Whose memory:
        Per account), only memories that person lived or told are quoted."""
        with self._lock:
            if self.mind is None:
                return {"concepts": [], "memories": []}
            r = self.mind.recall(text, min_sim=RECALL_MIN_SIM)
            mems = r.observations
            if person is not None:
                mine = {row[0] for row in self.mind.storage.conn.execute(
                    "SELECT content FROM observations WHERE COALESCE(person, '') = ?", (person,))}
                mems = [m for m in mems if m in mine]
            return {"concepts": [c.name for c in r.concepts[:RECALL_CONCEPTS]], "memories": mems[:RECALL_MEMORIES]}

    def _rows(self):
        """Every memory with its embedding as one unit matrix, rebuilt only when the store changed (fast recall)."""
        import numpy as np
        st = self.mind.storage
        n = st.conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM observations").fetchone()
        key = (int(n[0]), int(n[1]))
        if self._index is not None and self._index[0] == key:
            return self._index
        rows = [r for r in st.observations_with_meta() if r.embedding is not None]
        persons = {int(r[0]): (r[1] or "") for r in st.conn.execute("SELECT id, COALESCE(person, '') FROM observations")} \
            if "person" in [c[1] for c in st.conn.execute("PRAGMA table_info(observations)")] else {}
        if rows:
            M = np.vstack([np.asarray(r.embedding, dtype=np.float32) for r in rows])
            nrm = np.linalg.norm(M, axis=1)
            nrm[nrm == 0] = 1.0
            M = M / nrm[:, None]
        else:
            M = np.zeros((0, 1), dtype=np.float32)
        self._index = (key, rows, persons, M)
        return self._index

    def hybrid(self, text: str, person: str | None = None, k: int | None = None) -> list[tuple[str, float]]:
        """Alpha's fused recall (Memory_Drive's MemoryController weights): what is similar, what is linked, what is
        recent, over one cached matrix. [(memory, score)], best first; only memories at least RECALL_MIN_SIM alike."""
        import numpy as np
        with self._lock:
            if self.mind is None or not (text or "").strip():
                return []
            try:
                from Memory_Drive.Engine.memory_engine import W_ACT, W_REC, W_SEM
                from Memory_Drive.Episodic.forgetting import ForgettingCurve
                _, rows, persons, M = self._rows()
                if not rows:
                    return []
                q = np.asarray(self.mind.embedder.embed(text), dtype=np.float32)
                qn = float(np.linalg.norm(q)) or 1.0
                if M.shape[1] != q.shape[0]:
                    return []
                sem = np.clip(M @ (q / qn), 0.0, 1.0)
                act_rank = {c: 1.0 / (1.0 + i) for i, c in enumerate(self.mind.recall(text, reinforce=False).observations)}
                fc, now = ForgettingCurve(), time.time()
                out = []
                for i, r in enumerate(rows):
                    if sem[i] < float(RECALL_MIN_SIM):
                        continue
                    if person is not None and persons.get(int(r.id), "") != person:
                        continue
                    try:
                        rec = float(fc.retention(r.strength, r.last_accessed, now))
                    except Exception:
                        rec = 0.0
                    out.append((r.content, float(W_SEM) * float(sem[i]) + float(W_ACT) * act_rank.get(r.content, 0.0)
                                + float(W_REC) * rec))
                out.sort(key=lambda x: -x[1])
                return out[:int(k or RECALL_MEMORIES * 2)]
            except Exception as e:
                log.warning("hybrid recall failed, graph recall only: %s", e)
                return []

    def guidance(self, objective: str, project: str, person: str | None = None) -> str:
        r = self.recall(f"{project} {objective}", person)
        if not r["concepts"] and not r["memories"]:
            return ""
        lines = ["What this brings to mind from your own memory (lived, told or read; check before relying on it):"]
        if r["concepts"]:
            lines.append("Related: " + ", ".join(r["concepts"]))
        lines += [f"- {m}" for m in r["memories"]]
        return "\n".join(lines)

    def headline(self, objective: str, project: str, person: str | None = None) -> str:
        """Pull, not push: one line naming what memory holds on this, so the model can call recall."""
        r = self.recall(f"{project} {objective}", person)
        if not r["concepts"] and not r["memories"]:
            return ""
        about = ", ".join(r["concepts"][:6]) or "this"
        return (f"Memory holds {len(r['memories'])} related item(s) about {about}. "
                "Call recall with a query to read them before relying on them.")

    # ---- reflect ------------------------------------------------------------------------------
    def experience(self, objective: str, project: str, status: str, detail: str = "", tools: list[str] | None = None,
                   person: str = "", session: str = "", inner=None) -> dict | None:
        """One job's reflection: the episode becomes a lived memory, linked to its project and tools."""
        with self._lock:
            if self.mind is None:
                return None
            outcome = OUTCOME.get(status, status or "unhandled")
            text = f"Job in {project}: {objective.strip()[:300]} -> {status}{f' ({detail})' if detail else ''}"
            try:
                self.mind.remember(text, mentions=mentions_of(objective, [project, *(tools or [])[:4]]),
                                   source="lived", origin=project, person=person, session=session)
            except Exception as e:
                log.warning("episode not stored: %s", e)
            rec = {"at": time.time(), "objective": objective[:160], "action": "code_task", "outcome": outcome,
                   "surprise": 0.0, "rpe": 0.0, "feeling": ""}
            self.cycles.appendleft(rec)
            return rec

    def told(self, text: str, project: str, person: str = "", session: str = "") -> None:
        """What the person said, kept as told memory with where it was said."""
        with self._lock:
            if self.mind is None or not text.strip():
                return
            try:
                self.mind.remember(text.strip()[:1000], mentions=mentions_of(text, [project]), source="told",
                                          origin=project, person=person, session=session)
            except Exception as e:
                log.warning("told memory not stored: %s", e)

    # ---- sleep --------------------------------------------------------------------------------
    def sleep(self) -> dict:
        """Overnight: unused links fade (and the faded ones go), duplicates merge, the store is flushed."""
        with self._lock:
            if self.mind is None:
                return {"slept": False, "why": self.error or "mind not loaded"}
            before = self.mind.stats()
            pruned = self.mind.decay(factor=SLEEP_DECAY, floor=SLEEP_FLOOR)
            try:
                merged = self.mind.merge_duplicate_concepts()
            except Exception:
                merged = 0
            try:
                self.mind.checkpoint()
            except Exception:
                pass
            after = self.mind.stats()
            self.last_sleep = {"at": time.time(), "slept": True, "pruned": int(pruned), "merged": int(merged),
                               "before": before, "after": after}
            return self.last_sleep

    # ---- readouts -----------------------------------------------------------------------------
    def mood(self) -> tuple[float, float] | None:
        """Retired with the affect (P1): jobs start neutral."""
        return None

    def name(self, valence: float, arousal: float) -> str:
        return ""

    def state(self) -> dict:
        with self._lock:
            m = self.mind
            if m is None:
                return {"ready": self.ready.is_set() and not self.error, "loading": not self.ready.is_set(), "error": self.error,
                        "cycles": [], "lastSleep": self.last_sleep}
            st = m.stats()
            return {"ready": True, "loading": False, "error": "", "feeling": "", "valence": None, "arousal": None, "mood": None,
                    "concepts": st.get("entities", 0), "links": st.get("relations", 0), "memories": st.get("observations", 0),
                    "bySource": m.storage.counts_by_source(), "avgSurprise": None, "goal": None, "nextAction": None,
                    "cycles": list(self.cycles), "lastSleep": self.last_sleep}

    def why(self, entity_id: int) -> list[dict]:
        """The memories that name a concept, each with where it came from."""
        with self._lock:
            if self.mind is None:
                return []
            st = self.mind.storage
            rows = st.conn.execute(
                "SELECT o.content, o.created, COALESCE(o.source, 'lived'), COALESCE(o.origin, '') FROM observations o "
                "JOIN mentions m ON m.observation_id = o.id WHERE m.entity_id = ? ORDER BY o.created DESC LIMIT 8",
                (entity_id,)).fetchall()
            src = {"lived": "lived", "told": "told", "read": "read", "web": "read"}
            return [{"text": r[0], "source": src.get(r[2], "inferred"), "where": r[3] or "Alpha's memory",
                     "when": time.strftime("%Y-%m-%d", time.localtime(r[1]))} for r in rows]

    def forget(self, entity_id: int) -> int:
        """Erase a concept of the graph memory for good (the Memory canvas's Forget)."""
        with self._lock:
            if self.mind is None:
                raise KeyError(entity_id)
            return self.mind.forget_concept(int(entity_id))

    def graph(self, limit: int = GRAPH_CONCEPTS) -> tuple[list[dict], list[dict]]:
        """The strongest concepts of the graph memory and the links between them, for the memory canvas."""
        with self._lock:
            if self.mind is None:
                return [], []
            g = self.mind.graph
            deg = sorted(g.nodes, key=lambda n: -g.degree(n, weight="weight"))[:limit]
            keep = set(deg)
            top = max((g.degree(n, weight="weight") for n in deg), default=1.0) or 1.0
            nodes = [{"id": f"g:{n}", "label": str(g.nodes[n].get("name", n)), "kind": "person" if g.nodes[n].get("type") == "person" else "fact",
                      "source": "lived", "strength": round(min(1.0, 0.25 + 0.75 * g.degree(n, weight="weight") / top), 3),
                      "stale": False, "born": "", "project": None} for n in deg]
            edges, seen = [], set()
            for a, b, _k in g.edges(keys=True):
                if a in keep and b in keep and a != b and (a, b) not in seen and (b, a) not in seen:
                    seen.add((a, b))
                    edges.append({"a": f"g:{a}", "b": f"g:{b}"})
            return nodes, edges
