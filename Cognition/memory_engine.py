"""MemoryController — Alpha's unified, hybrid memory retrieval (Gen 1).

Recall in Gen 0 asked only "what concepts does this cue touch?". Gen 1 asks the
fuller human question — what is *similar*, what is *linked*, what is *recent*, and
what *fits how I feel right now* — and answers it in one place by fusing four
signals over a single candidate pool:

  * semantic   — batched cosine of the cue against every episode's own embedding
  * activation — a rank score from the untouched GraphMemory.recall (associative)
  * recency    — ForgettingCurve.retention (fresh/strong memories rank higher)
  * congruence — closeness of the episode's felt (valence, arousal) to current mood

Each signal is min-max normalized across the candidates, then combined with named
weight constants. Every dependency is optional and fails soft: a missing or raising
signal simply contributes 0 and never breaks retrieval. This controller is the seam
the rest of the memory engine grows behind — typed-KG extraction and an ANN index
plug in here without the workspace ever changing.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

import numpy as np

log = logging.getLogger("alpha.memory")

# ---- fusion weights (named so tuning is a one-line change) -----------------
# Starting weights.
W_SEM = 0.45
W_ACT = 0.30
W_REC = 0.15
W_EMO = 0.10
# Conditional fallback — if recall clings to old conversational context instead of
# adapting to instructions in recent turns, swap to these (recency up, activation
# down; W_SEM/W_EMO unchanged; still sums to 1.0):
#     W_ACT = 0.20
#     W_REC = 0.25

# Max Euclidean distance over the affect space (valence in [-1,1], arousal in [0,1]).
_DIST_MAX = math.sqrt(2.0 ** 2 + 1.0 ** 2)  # sqrt(5)


@dataclass
class MemoryHit:
    text: str
    score: float          # fused, normalized blend
    semantic: float       # raw cosine(cue, obs.embedding)
    activation: float     # raw recall rank score
    recency: float        # raw retention
    congruence: float     # raw mood match (0 if no felt state / no affect)
    obs_id: int


def emotional_congruence(valence, arousal, affect) -> float:
    """1.0 when the episode's felt state equals current mood, decaying to 0 with
    distance. 0.0 when the episode has no felt state or there is no affect."""
    if affect is None or valence is None or arousal is None:
        return 0.0
    try:
        av = float(affect.valence)
        aa = float(affect.arousal)
    except Exception:
        return 0.0
    dist = math.sqrt((float(valence) - av) ** 2 + (float(arousal) - aa) ** 2)
    return max(0.0, 1.0 - dist / _DIST_MAX)


def _normalize(vals: list[float]) -> list[float]:
    """Min-max to [0,1]. A constant or empty signal contributes 0 uniformly."""
    if not vals:
        return []
    lo = min(vals)
    hi = max(vals)
    if hi - lo <= 1e-12:
        return [0.0] * len(vals)
    return [(v - lo) / (hi - lo) for v in vals]


class MemoryController:
    def __init__(self, memory=None, episodic=None, forgetting=None, affect=None):
        self.memory = memory
        self.episodic = episodic
        self.forgetting = forgetting
        self.affect = affect

    def retrieve(self, cue: str, k: int = 5, now: float | None = None) -> list[MemoryHit]:
        cue = (cue or "").strip()
        if self.memory is None or not cue:
            return []
        try:
            rows = self.memory.storage.observations_with_meta()
        except Exception as e:
            log.error("candidate pool failed: %s", e)
            return []
        if not rows:
            return []
        now = time.time() if now is None else now

        sem = self._semantic(cue, rows)
        act = self._activation(cue, rows)
        rec = self._recency(rows, now)
        cong = [emotional_congruence(r.valence, r.arousal, self.affect) for r in rows]

        nsem = _normalize(sem)
        nact = _normalize(act)
        nrec = _normalize(rec)
        ncong = _normalize(cong)

        hits: list[MemoryHit] = []
        for i, r in enumerate(rows):
            score = W_SEM * nsem[i] + W_ACT * nact[i] + W_REC * nrec[i] + W_EMO * ncong[i]
            hits.append(MemoryHit(
                text=r.content, score=score, semantic=sem[i], activation=act[i],
                recency=rec[i], congruence=cong[i], obs_id=r.id,
            ))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def retrieve_texts(self, cue: str, k: int = 5, now: float | None = None) -> list[str]:
        return [h.text for h in self.retrieve(cue, k=k, now=now)]

    # ---- signals ----------------------------------------------------------
    def _semantic(self, cue: str, rows) -> list[float]:
        """Batched cosine of the cue against every row's embedding (0 where absent)."""
        sem = [0.0] * len(rows)
        try:
            q = np.asarray(self.memory.embedder.embed(cue), dtype=np.float32)
        except Exception as e:
            log.error("cue embed failed: %s", e)
            return sem
        qn = float(np.linalg.norm(q))
        if qn == 0.0:
            return sem
        q = q / qn
        idx, mats = [], []
        for i, r in enumerate(rows):
            if r.embedding is not None:
                idx.append(i)
                mats.append(np.asarray(r.embedding, dtype=np.float32))
        if not idx:
            return sem
        try:
            M = np.vstack(mats)
            norms = np.linalg.norm(M, axis=1)
            norms[norms == 0.0] = 1.0
            dots = (M @ q) / norms
            for i, d in zip(idx, dots):
                sem[i] = float(d)
        except Exception as e:
            log.error("semantic batch failed: %s", e)
        return sem

    def _activation(self, cue: str, rows) -> list[float]:
        """Rank score from associative graph recall: 1/(1+rank), matched by content."""
        try:
            obs = self.memory.recall(cue, reinforce=False).observations
        except Exception as e:
            log.error("activation recall failed: %s", e)
            obs = []
        rank_map = {c: 1.0 / (1.0 + i) for i, c in enumerate(obs)}
        return [float(rank_map.get(r.content, 0.0)) for r in rows]

    def _recency(self, rows, now: float) -> list[float]:
        if self.forgetting is None:
            return [0.0] * len(rows)
        out = []
        for r in rows:
            try:
                out.append(float(self.forgetting.retention(r.strength, r.last_accessed, now)))
            except Exception:
                out.append(0.0)
        return out
