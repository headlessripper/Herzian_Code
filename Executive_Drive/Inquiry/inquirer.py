"""One lookup, start to finish: write a query, check it, search, read the best
article through the Grounder, and note what new questions it raises."""
from __future__ import annotations

import logging

from Core.config import setting
from Core.system_msg import msg
from Memory_Drive.Reading.reader import chunk

PASSAGES = setting("ALPHA_LOOKUP_PASSAGES", 3, "Passages of an article Alpha reads per lookup.")
MAX_DEPTH = setting("ALPHA_LOOKUP_MAX_DEPTH", 1, "How many follow-up questions deep a lookup may go.")
TOPIC_MIN_SIM = setting("ALPHA_LOOKUP_TOPIC_MIN_SIM", 0.25,
                        "Least an article's title must match the question to be read (else it is off topic).")
FOLLOW_MIN_SIM = setting("ALPHA_LOOKUP_FOLLOW_MIN_SIM", 0.35,
                         "Least a follow-up question must match the question it came from (no drifting).")
MAX_FOLLOWUPS = setting("ALPHA_LOOKUP_MAX_FOLLOWUPS", 2, "Follow-up questions one lookup may raise.")
CURRICULUM_DEPTH = setting("ALPHA_CURRICULUM_FOLLOW_DEPTH", 1,
                           "How many follow-up questions deep a curriculum topic may go.")
QUERY_MAX_TOKENS = setting("ALPHA_LOOKUP_QUERY_MAX_TOKENS", 200,
                           "Token budget for writing a search query or follow-up questions.")
SEARCH_RESULTS = 3

log = logging.getLogger("alpha.lookup")

_QUERY_SYSTEM = msg("inquiry/search_query")
_FOLLOW_SYSTEM = msg("inquiry/follow_up_questions")


def _clean_query(text, fallback):
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    if line.lower().startswith("query:"):
        line = line[6:].strip()
    line = line.strip("\"'` ").strip()
    return (line or fallback)[:80]


class Inquirer:
    def __init__(self, llm, searcher, grounder, policy, queue):
        self.llm = llm
        self.searcher = searcher
        self.grounder = grounder
        self.policy = policy
        self.queue = queue

    def _sim(self, a: str, b: str) -> float | None:
        """Cosine of two texts by the memory's embedder; None without one."""
        emb = getattr(getattr(self.grounder, "memory", None), "embedder", None)
        if emb is None:
            return None
        try:
            import numpy as np
            u, v = np.asarray(emb.embed(a), dtype=float), np.asarray(emb.embed(b), dtype=float)
            nu, nv = float(np.linalg.norm(u)), float(np.linalg.norm(v))
            return float(u @ v / (nu * nv)) if nu and nv else 0.0
        except Exception as e:
            log.error("lookup similarity failed: %s", e)
            return None

    def resolve(self, inq, private_terms=(), now=None, on_query=None) -> dict:
        out = {"status": "", "query": "", "title": "", "facts": [], "followups": []}
        if not self.policy.enabled:
            out["status"] = "off"
            return out
        if not self.policy.begin_lookup(now):
            out["status"] = "rate_limited"
            return out
        try:
            raw = self.llm.ask(f"Question: {inq.question}", system=_QUERY_SYSTEM,
                               max_tokens=QUERY_MAX_TOKENS, temperature=0.2)
        except Exception as e:
            log.error("writing a search query failed: %s", e)
            raw = ""
        query = out["query"] = _clean_query(raw, inq.subject)
        ok, why = self.policy.allow_query(query, private_terms)
        if not ok:
            self.queue.drop(inq.id, why)
            out["status"] = "private"
            return out
        if on_query is not None:
            on_query(query)
        try:
            results = self.searcher.search(query, SEARCH_RESULTS)
            if not results:
                self.queue.done(inq.id, "nothing found")
                out["status"] = "no_results"
                return out
            scored = [(self._sim(inq.question, r.title), r) for r in results]
            sim, item = max(scored, key=lambda t: -1.0 if t[0] is None else t[0]) \
                if any(s is not None for s, _ in scored) else (None, results[0])
            out["title"] = item.title
            if sim is not None and sim < TOPIC_MIN_SIM:      # "What is dream?" -> Libertarianism
                self.queue.done(inq.id, f"off topic: {item.title}")
                out["status"] = "off_topic"
                return out
            out["url"] = getattr(item, "url", "") or ""
            text = self.searcher.text(item)
        except Exception as e:
            log.error("lookup failed: %s", e)
            self.queue.retry(inq.id, now)
            out["status"] = "error"
            return out
        facts = []
        for passage in chunk(text)[:PASSAGES]:
            try:
                facts += self.grounder.ground(passage, f"Wikipedia: {item.title}").facts
            except Exception as e:
                log.error("grounding a looked-up passage failed: %s", e)
        out["facts"] = facts
        cap = CURRICULUM_DEPTH if inq.origin == "curriculum" else MAX_DEPTH
        if facts and inq.depth < cap:
            out["followups"] = self._follow_ups(inq, facts, now)
        self.queue.done(inq.id, f"learned {len(facts)} facts from {item.title}")
        out["status"] = "learned" if facts else "no_results"
        return out

    def _follow_ups(self, inq, facts, now):
        try:
            raw = self.llm.json("New facts:\n" + "\n".join(f"- {f}" for f in facts),
                                system=_FOLLOW_SYSTEM, max_tokens=QUERY_MAX_TOKENS)
        except Exception as e:
            log.error("proposing follow-ups failed: %s", e)
            return []
        qs = raw.get("questions") if isinstance(raw, dict) else None
        origin = "curriculum" if inq.origin == "curriculum" else "follow_up"   # keeps its depth cap
        added = []
        for q in (qs if isinstance(qs, list) else [])[:MAX_FOLLOWUPS]:
            if isinstance(q, str) and q.strip():
                q = " ".join(q.split())[:200]
                sim = self._sim(q, inq.question)
                if sim is not None and sim < FOLLOW_MIN_SIM:
                    continue                        # a follow-up must stay on the question
                if self.queue.add(q, q, origin, depth=inq.depth + 1, now=now) is not None:
                    added.append(q)
        return added
