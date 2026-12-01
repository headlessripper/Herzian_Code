"""Alpha's own mind inside Herzian Code: one cognitive pathway for every job.

Core.mind.AlphaMind (GraphMemory, CognitiveLoop, WorldModel, ValueSystem, GoalTree, Affect) is the
mind; the coding harness is how it acts. Each job is one cycle of that loop:

  perceive  recall: what the objective brings to mind (spreading activation over GraphMemory)
            goes into the harness's guidance, so the model works from Alpha's own memory;
  act       the harness runs the objective (tools, tests, permissions);
  reflect   the outcome goes back through AlphaMind.think: prediction error trains the world
            model, moves value and the affect (valence from reward error, arousal from surprise),
            and the episode is stored as a lived memory linked to its project and the tools used.

What the person types is stored as told memory. Sleep (at alpha.sleepAt) decays unused links,
merges duplicate concepts and checkpoints the store. The mind loads in the background so the
app boots fast; until it is ready every call is a quiet no-op."""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import deque

from Core.config import setting

log = logging.getLogger("alpha.code.engine")

RECALL_CONCEPTS = setting("ALPHA_AC_ENGINE_RECALL_CONCEPTS", 8, "Concepts from Alpha's graph memory a job's guidance names.")
RECALL_MEMORIES = setting("ALPHA_AC_ENGINE_RECALL_MEMORIES", 5, "Memories from Alpha's graph memory a job's guidance quotes.")
RECALL_MIN_SIM = setting("ALPHA_AC_ENGINE_RECALL_MIN_SIM", 0.2, "Least match to the objective for a graph memory to be quoted.")
GRAPH_CONCEPTS = setting("ALPHA_AC_ENGINE_GRAPH_CONCEPTS", 400, "Most concepts of the graph memory the memory canvas draws.")
CYCLES_KEPT = setting("ALPHA_AC_ENGINE_CYCLES_KEPT", 30, "Recent cognitive cycles the mind readout keeps.")
SLEEP_DECAY = setting("ALPHA_AC_ENGINE_SLEEP_DECAY", 0.97, "Per-sleep link decay of the graph memory.")
INNER_BLEND = setting("ALPHA_AC_ENGINE_INNER_BLEND", 0.5, "How far a job's in-task feeling moves Alpha's own affect when the job ends (0 none, 1 all the way).")
SLEEP_FLOOR = setting("ALPHA_AC_ENGINE_SLEEP_FLOOR", 0.05, "Link weight below which sleep prunes a link.")

OUTCOME = {"done": "assisted", "review": "review_pending", "failed": "code_task_failed", "idle": "paused"}
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{2,}")
_STOP = frozenset("the and for with that this from into make add fix use when then have has are was were not but all any "
                  "its it's should would could please test tests code file files".split())


def coding_goal_tree():
    from Executive_Drive.WorldModel.goals import GoalNode, GoalTree
    root = GoalNode("Be a mind that grows by doing real work well", level="abstract")
    serve = root.add(GoalNode("Finish what the person asked", level="subgoal"))
    serve.add(GoalNode("Leave the tests green and the change reviewed", level="action", priority=1.0, target_state="assisted"))
    return GoalTree(root)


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
        self.mind = None
        self.error = ""
        self.ready = threading.Event()
        self._lock = threading.RLock()
        self._outcome = "assisted"
        self.cycles: deque[dict] = deque(maxlen=CYCLES_KEPT)
        self.last_sleep: dict | None = None

    # ---- life ---------------------------------------------------------------------------------
    def start(self) -> "Engine":
        threading.Thread(target=self._build, name="alpha-mind", daemon=True).start()
        return self

    def _build(self) -> None:
        try:
            from Core.mind import AlphaMind
            from Memory_Drive.GraphMemory import GraphMemory
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            gm = GraphMemory(self.path, embedder=self.embedder)
            m = AlphaMind(memory=gm, goal_tree=coding_goal_tree())
            # The loop's actions are what Herzian Code does. The harness has already acted when a cycle
            # reflects, so each handler reports the outcome that happened.
            # Jobs and conversation route to their own action, so the world model learns per kind of work.
            m.register("code_task", lambda cmd: self._outcome, patterns=[r"^job:"])
            m.register("answer", lambda cmd: self._outcome, patterns=[r"^chat:"])
            m.register("fallback", lambda cmd: self._outcome)
            m.build()
            with self._lock:
                self.mind = m
        except Exception as e:                      # Herzian Code still works without it; the readout says why
            self.error = f"{type(e).__name__}: {e}"
            log.exception("Alpha's mind did not load")
        finally:
            self.ready.set()

    def close(self) -> None:
        with self._lock:
            if self.mind is not None:
                try:
                    self.mind.memory.checkpoint()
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
            r = self.mind.memory.recall(text, min_sim=RECALL_MIN_SIM)
            mems = r.observations
            if person is not None:
                mine = {row[0] for row in self.mind.memory.storage.conn.execute(
                    "SELECT content FROM observations WHERE COALESCE(person, '') = ?", (person,))}
                mems = [m for m in mems if m in mine]
            return {"concepts": [c.name for c in r.concepts[:RECALL_CONCEPTS]], "memories": mems[:RECALL_MEMORIES]}

    def guidance(self, objective: str, project: str, person: str | None = None) -> str:
        r = self.recall(f"{project} {objective}", person)
        if not r["concepts"] and not r["memories"]:
            return ""
        lines = ["What this brings to mind from your own memory (lived, told or read; check before relying on it):"]
        if r["concepts"]:
            lines.append("Related: " + ", ".join(r["concepts"]))
        lines += [f"- {m}" for m in r["memories"]]
        return "\n".join(lines)

    # ---- reflect ------------------------------------------------------------------------------
    def experience(self, objective: str, project: str, status: str, detail: str = "", tools: list[str] | None = None,
                   person: str = "", session: str = "", inner: tuple[float, float] | None = None) -> dict | None:
        """One job's reflection: the episode becomes a lived memory and the cycle trains the mind.
        `inner` is how the job felt as it went (the harness's valence and arousal); it moves Alpha's
        one affect before the cycle's own prediction errors do, so there is a single feeling."""
        with self._lock:
            if self.mind is None:
                return None
            aff = self.mind.affect
            if inner is not None and aff is not None:
                aff.shift(INNER_BLEND * (float(inner[0]) - aff.valence), INNER_BLEND * (float(inner[1]) - aff.arousal))
            outcome = OUTCOME.get(status, status or "unhandled")
            text = f"Job in {project}: {objective.strip()[:300]} -> {status}{f' ({detail})' if detail else ''}"
            try:
                self.mind.memory.remember(text, mentions=mentions_of(objective, [project, *(tools or [])[:4]]),
                                          source="lived", origin=project, person=person, session=session)
            except Exception as e:
                log.warning("episode not stored: %s", e)
            return self._cycle("code_task", objective, outcome)

    def told(self, text: str, project: str, person: str = "", session: str = "") -> None:
        """What the person said, kept as told memory with where it was said."""
        with self._lock:
            if self.mind is None or not text.strip():
                return
            try:
                self.mind.memory.remember(text.strip()[:1000], mentions=mentions_of(text, [project]), source="told",
                                          origin=project, person=person, session=session)
            except Exception as e:
                log.warning("told memory not stored: %s", e)

    def _cycle(self, action: str, command: str, outcome: str) -> dict:
        self._outcome = outcome
        c = self.mind.think(("job: " if action == "code_task" else "chat: ") + command)
        rpe = float(getattr(self.mind.loop.reflector, "last_rpe", 0.0) or 0.0)
        rec = {"at": time.time(), "objective": command[:160], "action": c.decision.action, "outcome": c.result.outcome,
               "surprise": round(float(c.error.magnitude), 3), "rpe": round(rpe, 3), "feeling": self.mind.feeling()}
        if self.mind.affect is not None:
            rec["valence"], rec["arousal"] = round(self.mind.affect.valence, 3), round(self.mind.affect.arousal, 3)
        self.cycles.appendleft(rec)
        return rec

    # ---- sleep --------------------------------------------------------------------------------
    def sleep(self) -> dict:
        """Overnight: unused links fade (and the faded ones go), duplicates merge, the store is flushed."""
        with self._lock:
            if self.mind is None:
                return {"slept": False, "why": self.error or "mind not loaded"}
            before = self.mind.memory.stats()
            pruned = self.mind.consolidate(decay=SLEEP_DECAY, floor=SLEEP_FLOOR)
            try:
                merged = self.mind.memory.merge_duplicate_concepts()
            except Exception:
                merged = 0
            try:
                self.mind.memory.checkpoint()
            except Exception:
                pass
            after = self.mind.memory.stats()
            self.last_sleep = {"at": time.time(), "slept": True, "pruned": int(pruned), "merged": int(merged),
                               "before": before, "after": after}
            return self.last_sleep

    # ---- readouts -----------------------------------------------------------------------------
    def mood(self) -> tuple[float, float] | None:
        """Alpha's feeling now, for a job to start from: (valence, arousal); None before the mind loads."""
        with self._lock:
            a = self.mind.affect if self.mind is not None else None
            return (float(a.valence), float(a.arousal)) if a is not None else None

    def name(self, valence: float, arousal: float) -> str:
        """The word Alpha's affect gives a feeling."""
        from dataclasses import replace
        from Emotion_Drive.Affect.affect import AffectiveState
        with self._lock:
            base = self.mind.affect if self.mind is not None and self.mind.affect is not None else AffectiveState()
            return replace(base, valence=float(valence), arousal=float(arousal)).emotion()

    def state(self) -> dict:
        with self._lock:
            m = self.mind
            if m is None:
                return {"ready": self.ready.is_set() and not self.error, "loading": not self.ready.is_set(), "error": self.error,
                        "cycles": [], "lastSleep": self.last_sleep}
            aff = m.affect.as_dict() if m.affect is not None else {}
            goal = m.goal_tree.active_goal()
            try:
                nxt = m.plan_next()
                plan = getattr(nxt, "action", None)
            except Exception:
                plan = None
            st = m.memory.stats()
            return {"ready": True, "loading": False, "error": "", "feeling": m.feeling(),
                    "valence": aff.get("valence"), "arousal": aff.get("arousal"), "mood": aff.get("mood"),
                    "concepts": st.get("entities", 0), "links": st.get("relations", 0), "memories": st.get("observations", 0),
                    "bySource": m.memory.storage.counts_by_source(),
                    "avgSurprise": round(m.loop.average_error(20), 3) if m.loop else None,
                    "goal": goal.description if goal else None, "nextAction": plan,
                    "cycles": list(self.cycles), "lastSleep": self.last_sleep}

    def why(self, entity_id: int) -> list[dict]:
        """The memories that name a concept, each with where it came from."""
        with self._lock:
            if self.mind is None:
                return []
            st = self.mind.memory.storage
            rows = st.conn.execute(
                "SELECT o.content, o.created, COALESCE(o.source, 'lived'), COALESCE(o.origin, '') FROM observations o "
                "JOIN mentions m ON m.observation_id = o.id WHERE m.entity_id = ? ORDER BY o.created DESC LIMIT 8",
                (entity_id,)).fetchall()
            src = {"lived": "lived", "told": "told", "read": "read", "web": "read"}
            return [{"text": r[0], "source": src.get(r[2], "inferred"), "where": r[3] or "Alpha's memory",
                     "when": time.strftime("%Y-%m-%d", time.localtime(r[1]))} for r in rows]

    def graph(self, limit: int = GRAPH_CONCEPTS) -> tuple[list[dict], list[dict]]:
        """The strongest concepts of the graph memory and the links between them, for the memory canvas."""
        with self._lock:
            if self.mind is None:
                return [], []
            g = self.mind.memory.graph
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
