"""RetrievalHead: a learned retriever (Phase 13).

A small predictive-coding network of its own that learns, from Alpha's own
experience, which memory turns out useful for a turn: on every turn whose
recall paid off, it learns to map the turn to the useful memory's embedding.
Its prediction is then one more query into memory (GraphMemory.recall_by_vector):
the memory itself stays in the graph; the network learns where to look. It is
trusted only once it has learned enough and its predictions have been close to
the memories that actually helped (a running cosine, `quality`)."""
from __future__ import annotations

import json
import logging
import os

import numpy as np

from Core.config import setting

log = logging.getLogger("alpha.retriever")

HIDDEN = setting("ALPHA_RETRIEVER_HIDDEN", 256, "Hidden units of the learned retriever.")
K = setting("ALPHA_RETRIEVER_K", 2, "Memories the learned retriever adds per turn.")
MIN_SIM = setting("ALPHA_RETRIEVER_MIN_SIM", 0.35, "Least similarity a memory needs to be fetched by the retriever.")
MIN_QUALITY = setting("ALPHA_RETRIEVER_MIN_QUALITY", 0.3,
                      "Running cosine (prediction vs the memory that helped) before the retriever is used.")
MIN_LESSONS = setting("ALPHA_RETRIEVER_MIN_LESSONS", 20, "Lessons before the learned retriever is used.")
QUALITY_RATE = setting("ALPHA_RETRIEVER_QUALITY_RATE", 0.1, "How fast the retriever's quality estimate moves.")


def _cos(a, b) -> float:
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return float(np.dot(a, b) / (na * nb)) if na > 0 and nb > 0 else 0.0


class RetrievalHead:
    def __init__(self, path: str | None = None, dim: int = 384, hidden: int = HIDDEN):
        from .predictive_coding import PredictiveCodingMemory
        self.path, self.dim = path, int(dim)
        self.net = PredictiveCodingMemory(path=path, sizes=[self.dim, int(hidden), self.dim], device="cpu",
                                          delta=False, center=False, history_decay=0.0, context_dim=0,
                                          n_topics=0, mixture=False, knn_k=0, precision=False, heldout_frac=0.0)
        self.lessons, self.quality = 0, 0.0
        meta = (path + ".json") if path else None
        if meta and os.path.exists(meta):
            try:
                with open(meta, encoding="utf-8") as f:
                    d = json.load(f)
                self.lessons, self.quality = int(d.get("lessons", 0)), float(d.get("quality", 0.0))
            except Exception as e:
                log.error("retriever meta unreadable: %s", e)

    @property
    def ready(self) -> bool:
        return self.lessons >= MIN_LESSONS and self.quality >= MIN_QUALITY

    def predict(self, turn_vec) -> np.ndarray | None:
        v = np.asarray(turn_vec, dtype=np.float32).ravel()
        if v.size != self.dim:
            return None
        return self.net.predict(v)

    def learn(self, turn_vec, memory_vec) -> float:
        """One lesson: this turn found this memory useful. Returns the cosine
        between what it predicted beforehand and that memory."""
        t = np.asarray(turn_vec, dtype=np.float32).ravel()
        m = np.asarray(memory_vec, dtype=np.float32).ravel()
        if t.size != self.dim or m.size != self.dim:
            return 0.0
        c = _cos(self.net.predict(t), m)
        self.quality += QUALITY_RATE * (c - self.quality)
        self.net.learn(t, m)
        self.lessons += 1
        self.save()
        return c

    def save(self) -> None:
        if not self.path:
            return
        try:
            self.net.save()
            tmp = self.path + ".json.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"lessons": self.lessons, "quality": self.quality}, f)
            os.replace(tmp, self.path + ".json")
        except Exception as e:
            log.error("retriever save failed: %s", e)
