"""Predictive Coding — Alpha's Phase 7.2 plastic organ (torch, GPU-capable).

A hierarchical Rao-Ballard predictive-coding network that predicts the next
turn's representation from the current turn's, learning online with LOCAL
error-driven updates (no cross-layer backprop): each weight uses only the
error at its own output and the activity at its own input. It implements the
same `PredictiveMemory` interface as the Phase 7.1 `FastWeightMemory`, so the
mind around it is unchanged. Runs on CUDA when available, CPU otherwise.
"""
from __future__ import annotations

import logging
import os

import numpy as np

log = logging.getLogger(__name__)

_W_MAX = 50.0   # per-matrix Frobenius ceiling; trips only on runaway input


class PredictiveCodingMemory:
    """Hierarchical predictive-coding associative memory (torch)."""

    def __init__(self, path: str | None = None, sizes=None, eta: float = 0.2,
                 gamma: float = 0.2, infer_steps: int = 20,
                 device: str | None = None):
        import torch  # lazy: only needed when this organ is actually built
        self._torch = torch
        self.path = path
        self.sizes = list(sizes) if sizes else [384, 256, 128, 384]
        self.eta = float(eta)
        self.gamma = float(gamma)
        self.infer_steps = int(infer_steps)
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.W = None
        self.b = None
        self._init_weights()
        if path:
            self._load()
        log.info("PredictiveCodingMemory on %s (sizes=%s)", self.device, self.sizes)

    # ---- construction -----------------------------------------------------
    def _init_weights(self) -> None:
        t = self._torch
        s = self.sizes
        g = t.Generator(device="cpu").manual_seed(0)   # reproducible init
        self.W = [None]
        self.b = [None]
        for l in range(1, len(s)):
            scale = 0.1 / (s[l - 1] ** 0.5)
            w = (t.randn(s[l], s[l - 1], generator=g) * scale).to(self.device)
            self.W.append(w)
            self.b.append(t.zeros(s[l], device=self.device))

    # ---- input hygiene ----------------------------------------------------
    @staticmethod
    def _vec(x):
        if x is None:
            return None
        try:
            v = np.asarray(x, dtype=np.float32).ravel()
        except Exception:
            return None
        if v.size == 0 or not np.all(np.isfinite(v)):
            return None
        return v

    def _phi(self, x):
        return self._torch.tanh(x)

    def _dphi(self, x):
        th = self._torch.tanh(x)
        return 1.0 - th * th

    def _feedforward(self, x0):
        xs = [x0]
        for l in range(1, len(self.sizes)):
            xs.append(self.W[l] @ self._phi(xs[l - 1]) + self.b[l])
        return xs

    # ---- PredictiveMemory interface --------------------------------------
    def predict(self, cue):
        v = self._vec(cue)
        if v is None:
            return np.zeros(self.sizes[0], dtype=np.float32)
        if v.size != self.sizes[0]:
            return np.zeros(v.size, dtype=np.float32)
        t = self._torch
        with t.no_grad():
            x0 = t.from_numpy(v).to(self.device)
            xs = self._feedforward(x0)
            return xs[-1].detach().to("cpu").numpy().astype(np.float32)

    def learn(self, cue, target):
        c = self._vec(cue)
        tg = self._vec(target)
        if c is None or tg is None:
            return 0.0
        if c.size != self.sizes[0] or tg.size != self.sizes[-1]:
            return 0.0

        # surprise BEFORE any weight change: feedforward prediction vs target
        pred = self.predict(cue)
        tn = float(np.linalg.norm(tg))
        surprise = 1.0 if tn == 0.0 else max(0.0, min(1.0,
                        float(np.linalg.norm(tg - pred)) / tn))

        t = self._torch
        with t.no_grad():
            L = len(self.sizes) - 1
            x0 = t.from_numpy(c).to(self.device)
            xL = t.from_numpy(tg).to(self.device)
            xs = self._feedforward(x0)
            xs[L] = xL                        # clamp output to the target

            # ---- inference (settle hidden states) ----
            for _ in range(self.infer_steps):
                mu = [None] + [self.W[l] @ self._phi(xs[l - 1]) + self.b[l]
                               for l in range(1, L + 1)]
                eps = [None] + [xs[l] - mu[l] for l in range(1, L + 1)]
                for l in range(1, L):         # hidden only; x0 and xL clamped
                    top = self.W[l + 1].t() @ eps[l + 1]
                    grad = eps[l] - self._dphi(xs[l]) * top
                    xs[l] = xs[l] - self.gamma * grad

            # ---- local weight update (M-step) ----
            mu = [None] + [self.W[l] @ self._phi(xs[l - 1]) + self.b[l]
                           for l in range(1, L + 1)]
            eps = [None] + [xs[l] - mu[l] for l in range(1, L + 1)]
            W_bak = [None] + [self.W[l].clone() for l in range(1, L + 1)]
            b_bak = [None] + [self.b[l].clone() for l in range(1, L + 1)]
            for l in range(1, L + 1):
                self.W[l] = self.W[l] + self.eta * t.outer(eps[l], self._phi(xs[l - 1]))
                self.b[l] = self.b[l] + self.eta * eps[l]
                n = float(self.W[l].norm())
                if n > _W_MAX:
                    self.W[l] = self.W[l] * (_W_MAX / n)
            # NaN guard: roll back any non-finite update
            for l in range(1, L + 1):
                if not (t.isfinite(self.W[l]).all() and t.isfinite(self.b[l]).all()):
                    self.W[l] = W_bak[l]
                    self.b[l] = b_bak[l]
        return surprise

    # ---- persistence ------------------------------------------------------
    def save(self):
        if not self.path:
            return
        try:
            t = self._torch
            t.save({
                "sizes": self.sizes, "eta": self.eta, "gamma": self.gamma,
                "infer_steps": self.infer_steps,
                "W": [None if w is None else w.detach().to("cpu") for w in self.W],
                "b": [None if bb is None else bb.detach().to("cpu") for bb in self.b],
            }, self.path)
        except Exception as e:
            log.error("pc save failed: %s", e)

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            t = self._torch
            # weights_only=False: this is our own trusted checkpoint (a plain
            # dict of arrays + a "sizes" list), not untrusted input. Pinning it
            # explicitly silences the torch>=2.6 FutureWarning and keeps the
            # load behavior stable across future torch versions.
            data = t.load(self.path, map_location=self.device, weights_only=False)
            sizes = list(data["sizes"])
            if len(sizes) < 2 or sizes[0] != sizes[-1]:
                raise ValueError("bad sizes")
            W = [None if w is None else w.to(self.device) for w in data["W"]]
            b = [None if bb is None else bb.to(self.device) for bb in data["b"]]
            for l in range(1, len(sizes)):
                if tuple(W[l].shape) != (sizes[l], sizes[l - 1]):
                    raise ValueError("shape mismatch")
            self.sizes, self.W, self.b = sizes, W, b
            self.eta = float(data.get("eta", self.eta))
            self.gamma = float(data.get("gamma", self.gamma))
            self.infer_steps = int(data.get("infer_steps", self.infer_steps))
        except Exception as e:
            log.error("pc load failed (starting blank): %s", e)
            self._init_weights()
