"""Plasticity Alpha's first organ whose own weights change with experience.

`FastWeightMemory` is a Hebbian fast-weight associative memory (numpy/CPU): a
single weight matrix maps a cue vector to a predicted next vector, learned
online with the delta rule, reporting how surprised it was. It is the Phase 7.1
proof-of-concept behind the `PredictiveMemory` interface that the Phase 7.2
Predictive-Coding network will implement in its place.
"""
from __future__ import annotations

import logging
import os
from typing import Protocol, runtime_checkable

import numpy as np

log = logging.getLogger(__name__)

from Core.config import setting

_W_MAX = setting("ALPHA_FASTWEIGHT_W_MAX", 50.0,
                 "Fast-weight matrix norm ceiling (only trips on runaway input).")
ETA = setting("ALPHA_FASTWEIGHT_ETA", 0.5, "Learning rate of the fallback fast-weight organ.")


@runtime_checkable
class PredictiveMemory(Protocol):
    """A plastic organ that predicts the next representation and learns online.

    Phase 7.2's Predictive-Coding network implements this same interface, so the
    mind around it never changes when the organ is swapped underneath.
    """

    def predict(self, cue: np.ndarray) -> np.ndarray: ...
    def learn(self, cue: np.ndarray, target: np.ndarray) -> float: ...
    def save(self) -> None: ...


class FastWeightMemory:
    """Hebbian fast-weight associative memory (delta rule, numpy/CPU)."""

    def __init__(self, path: str | None = None, eta: float = ETA):
        self.path = path
        self.eta = float(eta)
        self.W: np.ndarray | None = None
        self.dim: int | None = None
        if path:
            self._load()

    # ---- input hygiene ----------------------------------------------------
    @staticmethod
    def _vec(x) -> np.ndarray | None:
        if x is None:
            return None
        try:
            v = np.asarray(x, dtype=np.float32).ravel()
        except Exception:
            return None
        if v.size == 0 or not np.all(np.isfinite(v)):
            return None
        return v

    def _ensure(self, dim: int) -> None:
        if self.W is None:
            self.W = np.zeros((dim, dim), dtype=np.float32)
            self.dim = dim

    @staticmethod
    def _surprise(pred: np.ndarray, target: np.ndarray) -> float:
        tn = float(np.linalg.norm(target))
        if tn == 0.0:
            return 1.0
        err = float(np.linalg.norm(target - pred))
        return max(0.0, min(1.0, err / tn))

    # ---- PredictiveMemory interface --------------------------------------
    def predict(self, cue: np.ndarray) -> np.ndarray:
        v = self._vec(cue)
        if v is None:
            return np.zeros(self.dim or 0, dtype=np.float32)
        if self.W is None or v.size != self.dim:
            return np.zeros(v.size, dtype=np.float32)
        return self.W @ v

    def learn(self, cue: np.ndarray, target: np.ndarray) -> float:
        c = self._vec(cue)
        t = self._vec(target)
        if c is None or t is None or c.size != t.size:
            return None
        self._ensure(c.size)
        if c.size != self.dim:            # refuse a cue that disagrees with the established matrix
            return None
        pred = self.W @ c
        surprise = self._surprise(pred, t)
        self.W += self.eta * np.outer(t - pred, c)
        norm = float(np.linalg.norm(self.W))
        if norm > _W_MAX:
            self.W *= (_W_MAX / norm)
        return surprise

    # ---- persistence ------------------------------------------------------
    def save(self) -> None:
        if not self.path or self.W is None:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "wb") as f:
                np.savez(f, W=self.W, dim=np.int64(self.dim), eta=np.float32(self.eta))
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("fastweights save failed: %s", e)

    def _load(self) -> None:
        try:
            if not os.path.exists(self.path):
                return
            data = np.load(self.path, allow_pickle=False)
            W = np.asarray(data["W"], dtype=np.float32)
            if W.ndim == 2 and W.shape[0] == W.shape[1] and W.shape[0] > 0:
                self.W = W
                self.dim = int(W.shape[0])
                if "eta" in data:
                    self.eta = float(data["eta"])
        except Exception as e:
            log.error("fastweights load failed (starting blank): %s", e)
            self.W = None
            self.dim = None
