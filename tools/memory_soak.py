"""Memory soak: does Alpha keep what it was told while it lives on?

    python -m tools.memory_soak [--days 60] [--facts 30] [--read-per-day 30]

No language model. A fresh graph memory is told `facts` personal facts on day 0,
each with an invented answer word. Then every simulated day it reads facts
(real sentences from library/ or a generator), chats about other things
(recalls that touch memory), and sleeps with the mind's own forgetting rules
(link decay, people-consolidation fade, pruning). On checkpoint days a copy of
the memory is asked each fact's question: kept = the memory still exists,
recalled = its answer word is in the top RECALL_TOP_K recalled memories.
"""
from __future__ import annotations

import argparse
import os
import random
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Core.config import setting  # noqa: E402

RECALL_TOP_K = setting("ALPHA_SOAK_RECALL_TOP_K", 5, "Recalled memories a soak probe looks at.")
CHECKPOINTS = (1, 7, 14, 30, 45, 60, 90)
DAY = 86400.0


def _facts(n: int, seed: int = 0):
    from Proof.claims import NAMES, OBJECTS, invent
    rng = random.Random(seed)
    taken: set[str] = set()
    out = []
    for i in range(n):
        who, obj, place = rng.choice(NAMES), rng.choice(OBJECTS), invent(rng, taken)
        out.append((f"My friend {who} keeps a {obj} at a little place called {place}.",
                    f"Where does my friend {who} keep the {obj}?", place, [who.lower(), obj.split()[-1], place.lower()]))
    return out


def _reading(rng: random.Random, n: int) -> list[str]:
    topics = ["rivers", "volcanoes", "bread", "trains", "bees", "glass", "music", "maps", "salt", "stars",
              "forests", "coins", "ships", "clocks", "paper", "bridges", "wolves", "rain", "copper", "silk"]
    verbs = ["shape", "change", "follow", "carry", "protect", "reveal", "connect", "measure"]
    return [f"Historians note that {rng.choice(topics)} often {rng.choice(verbs)} {rng.choice(topics)} "
            f"in ways that surprised early scholars, fact {rng.randrange(10**6)}." for _ in range(n)]


def probe(db: str, facts, embedder) -> dict:
    from Memory_Drive.GraphMemory.graph_memory import GraphMemory
    tmp = tempfile.mkdtemp(prefix="soak_probe_")
    try:
        copy = os.path.join(tmp, "m.sqlite")
        shutil.copy(db, copy)
        g = GraphMemory(copy, embedder=embedder)
        texts = {o.content for o in g.storage.all_observations()}
        kept = sum(1 for f in facts if f[0] in texts)
        hit = 0
        for _, q, ans, _ in facts:
            r = g.recall(q, reinforce=False)
            if any(ans.lower() in (o or "").lower() for o in r.observations[:RECALL_TOP_K]):
                hit += 1
        g.storage.conn.close()
        return {"kept": kept, "recalled": hit, "total": len(texts)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def soak(days: int = 60, n_facts: int = 30, read_per_day: int = 30, chats_per_day: int = 5,
         seed: int = 0, report=print) -> list[dict]:
    from Core import clock
    from Core.config import setting as _s  # noqa: F401
    from Memory_Drive.Episodic.forgetting import ForgettingCurve as Forgetting
    from Memory_Drive.GraphMemory.embeddings import get_default_embedder
    from Memory_Drive.GraphMemory.graph_memory import GraphMemory
    import Core.Alpha as A
    import Core.mind as M

    rng = random.Random(seed)
    emb = get_default_embedder()
    tmp = tempfile.mkdtemp(prefix="soak_")
    db = os.path.join(tmp, "m.sqlite")
    g = GraphMemory(db, embedder=emb)
    forgetting = Forgetting()
    facts = _facts(n_facts, seed)
    clock.reset()
    for text, _, _, mentions in facts:
        g.remember(text, mentions=mentions, source="lived", person="")
    rows = []
    try:
        for day in range(1, days + 1):
            clock.advance(DAY)
            for t in _reading(rng, read_per_day):
                words = [w for w in t.lower().split() if len(w) > 4][:3]
                g.remember(t, mentions=words, source="read")
            for _ in range(chats_per_day):
                g.recall(rng.choice(_reading(rng, 1)))
            # the night, with the mind's own settings
            g.decay(factor=M.CONSOLIDATE_DECAY, floor=M.CONSOLIDATE_FLOOR)
            for ep in g.storage.all_observations()[-A.REPLAY_EPISODES:]:
                g.recall(ep.content[:A.REPLAY_CUE_CHARS])
            g.storage.prune_conservative(clock.now(), forgetting.base_halflife, forgetting.retention_k,
                                         forgetting.min_age, forgetting.keep_recalls,
                                         capacity=forgetting.capacity)
            if day in CHECKPOINTS:
                r = probe(db, facts, emb) | {"day": day}
                rows.append(r)
                report(f"day {day:3d}: personal facts kept {r['kept']}/{n_facts}, "
                       f"recalled {r['recalled']}/{n_facts}  (memories held: {r['total']})")
    finally:
        g.storage.conn.close()
        clock.reset()
        shutil.rmtree(tmp, ignore_errors=True)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.memory_soak")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--facts", type=int, default=30)
    ap.add_argument("--read-per-day", type=int, default=30)
    a = ap.parse_args(argv)
    rows = soak(a.days, a.facts, a.read_per_day)
    return 0 if rows and rows[-1]["recalled"] >= 0.9 * a.facts else 1


if __name__ == "__main__":
    raise SystemExit(main())
