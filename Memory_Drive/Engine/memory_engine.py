"""MemoryController Alpha's unified, hybrid memory retrieval (Gen 1).

Recall in Gen 0 asked only "what concepts does this cue touch?". Gen 1 asks the
fuller human question what is *similar*, what is *linked*, what is *recent*, and
what *fits how I feel right now* and answers it in one place by fusing four
signals over a single candidate pool:

  * semantic   batched cosine of the cue against every episode's own embedding
  * activation a rank score from the untouched GraphMemory.recall (associative)
  * recency    ForgettingCurve.retention (fresh/strong memories rank higher)
  * congruence closeness of the episode's felt (valence, arousal) to current mood

Each signal is in the [0,1] range. They are combined directly with named weight
constants (raw weighting, not normalized). Every dependency is optional and fails
soft: a missing or raising signal simply contributes 0 and never breaks retrieval.
This controller is the seam the rest of the memory engine grows behind typed-KG
extraction and an ANN index plug in here without the workspace ever changing.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass

import numpy as np

from Memory_Drive.Episodic.forgetting import ForgettingCurve
from Core.config import setting
from Core import clock

log = logging.getLogger("alpha.memory")

# ---- fusion weights (named so tuning is a one-line change) -----------------
# Tuned: recall clung to old conversational context instead of adapting to recent
# turns, so recency is weighted up and activation down (W_SEM/W_EMO unchanged;
# still sums to 1.0).
W_SEM = setting("ALPHA_RECALL_W_SEMANTIC", 0.45, "Recall score weight: semantic similarity to the cue.")
W_ACT = setting("ALPHA_RECALL_W_ACTIVATION", 0.20, "Recall score weight: graph activation.")
W_REC = setting("ALPHA_RECALL_W_RECENCY", 0.25, "Recall score weight: recency.")
W_EMO = setting("ALPHA_RECALL_W_EMOTION", 0.10, "Recall score weight: mood congruence.")

# Minimum semantic similarity for a memory to count as on-topic. No longer applied
# as a hard exclusion in `retrieve` (Phase 7.3): concept-spread recall
# (GraphMemory.recall via Cognition.workspace._recall_concepts) is the single
# conversational retrieval path now, and it gates on an adaptive activation
# threshold instead. Left defined fusion weights below still apply, and any
# other caller of `retrieve` may still consult this constant.
SEM_FLOOR = setting("ALPHA_RECALL_SEMANTIC_FLOOR", 0.30,
                    "Minimum semantic similarity for a memory to count as on-topic.")
RETRIEVE_K = setting("ALPHA_RECALL_K", 5, "Memories the memory engine returns per cue.")

# Max Euclidean distance over the affect space (valence in [-1,1], arousal in [0,1]).
_DIST_MAX = math.sqrt(2.0 ** 2 + 1.0 ** 2)  # sqrt(5)


@dataclass
class MemoryHit:
    text: str
    score: float          # fused raw-weighted blend (sum of W_*·signal)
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


def rerank_by_recency_emotion(recall_result, affect, memory=None, base: dict | None = None,
                              weight: float = 1.0) -> list[str]:
    """Order a GraphMemory RecallResult's observations by recency + emotional
    congruence the parts of the old fusion worth keeping now that concept-spread
    recall (GraphMemory.recall) is the single conversational retrieval path.

    `RecallResult.observations` is a plain list[str] with no timestamp/valence
    attached, so when `memory` is given its storage is consulted (matching each
    observation back to its row by content, the same trick `_activation` already
    uses) for real recency (ForgettingCurve.retention) and mood congruence.
    Fails soft to the input order: no `memory`, an empty result, or any lookup
    error all just return the observations as GraphMemory ranked them.

    `base` (Phase 14): each observation's match to the cue. When given, it
    leads and recency + mood congruence only nudge it (times `weight`)."""
    obs = list(getattr(recall_result, "observations", None) or [])
    if not obs or memory is None:
        return obs
    try:
        rows = memory.storage.observations_with_meta()
        meta = {r.content: r for r in rows}
        forgetting = ForgettingCurve()
        now = clock.now()

        def _score(text: str) -> float:
            r = meta.get(text)
            if r is None:
                return base.get(text, 0.0) if base is not None else 0.0
            rec = forgetting.retention(r.strength, r.last_accessed, now)
            cong = emotional_congruence(r.valence, r.arousal, affect)
            if base is not None:
                return base.get(text, 0.0) + weight * (rec + cong)
            return rec + cong

        return sorted(obs, key=_score, reverse=True)
    except Exception as e:
        log.error("recency/emotion re-rank failed: %s", e)
        return obs


class MemoryController:
    def __init__(self, memory=None, episodic=None, forgetting=None, affect=None):
        self.memory = memory
        self.episodic = episodic
        self.forgetting = forgetting
        self.affect = affect

    def retrieve(self, cue: str, k: int = RETRIEVE_K, now: float | None = None) -> list[MemoryHit]:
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
        now = clock.now() if now is None else now

        sem = self._semantic(cue, rows)
        act = self._activation(cue, rows)
        rec = self._recency(rows, now)
        cong = [emotional_congruence(r.valence, r.arousal, self.affect) for r in rows]

        hits: list[MemoryHit] = []
        for i, r in enumerate(rows):
            # No SEM_FLOOR hard exclusion here (Phase 7.3 retirement): every row is
            # scored and ranked, off-topic rows simply fall to the bottom on their
            # low semantic weight rather than being dropped outright.
            score = W_SEM * sem[i] + W_ACT * act[i] + W_REC * rec[i] + W_EMO * cong[i]
            hits.append(MemoryHit(
                text=r.content, score=score, semantic=sem[i], activation=act[i],
                recency=rec[i], congruence=cong[i], obs_id=r.id,
            ))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def retrieve_texts(self, cue: str, k: int = RETRIEVE_K, now: float | None = None) -> list[str]:
        return [h.text for h in self.retrieve(cue, k=k, now=now)]

    # ---- signals ----------------------------------------------------------
    def _semantic(self, cue: str, rows) -> list[float]:
        """Batched cosine of the cue against every row's embedding (0 where absent).
        Clamped to [0, 1] to match the range of other signals."""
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
        try:
            idx, mats = [], []
            for i, r in enumerate(rows):
                if r.embedding is not None:
                    idx.append(i)
                    mats.append(np.asarray(r.embedding, dtype=np.float32))
            if not idx:
                return sem
            M = np.vstack(mats)
            norms = np.linalg.norm(M, axis=1)
            norms[norms == 0.0] = 1.0
            dots = (M @ q) / norms
            for i, d in zip(idx, dots):
                sem[i] = max(0.0, float(d))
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
