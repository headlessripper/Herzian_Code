"""Predictive Coding: Alpha's plastic organ (torch, GPU-capable).

A hierarchical Rao-Ballard predictive-coding network that predicts the next
turn's representation from the current exchange, learning with LOCAL
error-driven updates (no cross-layer backprop): each weight uses only the error
at its own output and the activity at its own input. It implements the same
`PredictiveMemory` interface as the Phase 7.1 `FastWeightMemory`, so the mind
around it is unchanged. Runs on CUDA when available, CPU otherwise.

Phase 7.5 repair (v2). The 7.2 organ took one online step per turn at a high
rate on raw embeddings, so it drifted toward "an average turn" and learned no
sequence (tools/pc_eval.py: it lost to the running-mean baseline). v2:

- **centred inputs**: the running mean turn is subtracted from the cue, so the
  shared component of every sentence embedding no longer dominates;
- **residual prediction on an adaptive anchor**: the net predicts what the
  best trivial guess gets wrong. The anchor is a blend of the last user turn
  ("same as last time") and the running mean turn ("an average turn"), with
  the blend fit online by least squares, since which one is better depends on
  the person: topics that persist favour the last turn, topics that jump
  favour the mean. So the organ's zero-output default already matches the
  better baseline, and any skill it earns is structure beyond both;
- **reply-aware cue** (when built with a 2x-wide input): the cue is the last
  user turn AND Alpha's reply to it, since that is what the next turn answers;
- **two timescales**: a gentle online step per turn, plus `replay()` during
  sleep: surprise-prioritised mini-batches from a transition buffer;
- **guarded sleep**: 10% of transitions are held out (never trained on);
  a replay that lowers held-out skill is rolled back.

`surprise` keeps its meaning for affect/salience/usefulness: the raw relative
error of the prediction, 0..1. `last_stats` / `heldout_skill()` say whether the
organ is learning (skill > 0 beats that trivial baseline).
"""
from __future__ import annotations

import logging
import os
import shutil
import time

import numpy as np

log = logging.getLogger(__name__)

from Core.config import setting

VERSION = 2
_GOLDEN = 0.6180339887498949
_W_MAX = setting("ALPHA_PC_W_MAX", 50.0, "Per-layer weight norm ceiling (only trips on runaway input).")
_EMA_RATE = setting("ALPHA_PC_MEAN_RATE", 0.1,
                    "How fast the running mean turn (centring point, 'average turn' baseline) moves.")
_ANCHOR_DECAY = setting("ALPHA_PC_ANCHOR_DECAY", 0.98,
                        "How fast the last-vs-average anchor blend forgets old evidence.")
ETA = setting("ALPHA_PC_ETA", 0.05, "Online learning rate: one gentle step per turn.")
GAMMA = setting("ALPHA_PC_INFERENCE_RATE", 0.2, "Step size while hidden layers settle.")
INFER_STEPS = setting("ALPHA_PC_INFERENCE_STEPS", 20, "Settling steps per learning step.")
DELTA = setting("ALPHA_PC_RESIDUAL", True,
                "Predict what the best trivial guess misses (v2) instead of the raw next turn (v1).")
CENTER = setting("ALPHA_PC_CENTER", True, "Subtract the running mean turn from the cue.")
HELDOUT_FRAC = setting("ALPHA_PC_HELDOUT_FRACTION", 0.1,
                       "Share of transitions never trained on; they judge whether sleep replay helped.")
REPLAY_CAPACITY = setting("ALPHA_PC_REPLAY_CAPACITY", 3000, "Transitions kept for sleep replay.")
REPLAY_EPOCHS = setting("ALPHA_PC_REPLAY_EPOCHS", 20, "Passes over the buffer per sleep.")
REPLAY_BATCH = setting("ALPHA_PC_REPLAY_BATCH", 16, "Transitions per replay step.")
REPLAY_ETA = setting("ALPHA_PC_REPLAY_ETA", 0.2, "Learning rate during sleep replay.")
REPLAY_BUDGET_S = setting("ALPHA_PC_REPLAY_BUDGET_S", 5.0, "Most seconds a sleep may spend replaying.")
REPLAY_MARGIN = setting("ALPHA_PC_REPLAY_ROLLBACK_MARGIN", 0.02,
                        "Held-out skill drop that rolls a replay back.")
REPLAY_PRIORITY_FLOOR = setting("ALPHA_PC_REPLAY_PRIORITY_FLOOR", 0.05,
                                "Added to each transition's surprise when sampling for replay.")


def _skill(err, base):
    """1 - err/base: >0 beats the baseline, 0 ties it, <0 loses. None if the
    baseline is perfect (nothing to beat) or missing."""
    if base is None or base <= 1e-12:
        return None
    return 1.0 - err / base


class PredictiveCodingMemory:
    """Hierarchical predictive-coding associative memory (torch)."""

    def __init__(self, path: str | None = None, sizes=None, eta: float = ETA,
                 gamma: float = GAMMA, infer_steps: int = INFER_STEPS,
                 device: str | None = None, delta: bool = DELTA, center: bool = CENTER,
                 heldout_frac: float = HELDOUT_FRAC, replay_capacity: int = REPLAY_CAPACITY,
                 replay_path: str | None = None):
        import torch  # lazy: only needed when this organ is actually built
        self._torch = torch
        self.path = path
        self.sizes = list(sizes) if sizes else [384, 256, 128, 384]
        self.eta = float(eta)
        self.gamma = float(gamma)
        self.infer_steps = int(infer_steps)
        self.delta = bool(delta)
        self.center = bool(center)
        self.heldout_frac = float(heldout_frac)
        self.replay_capacity = int(replay_capacity)
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.replay_path = replay_path or (
            os.path.splitext(path)[0] + "_replay.npz" if path else None)
        self.W = None
        self.b = None
        # the running mean target turn: the centring point AND the
        # "an average turn" baseline the organ has to beat
        self.ema_target = None
        self.last_stats = None
        self.n_seen = 0
        # least-squares evidence for the anchor blend a*last + (1-a)*mean
        self._a_num = 0.0
        self._a_den = 0.0
        self._buf_c: list[np.ndarray] = []
        self._buf_t: list[np.ndarray] = []
        self._buf_s: list[float] = []
        self._buf_h: list[bool] = []
        self._init_weights()
        if path:
            self._load()
            self._load_replay()
        log.info("PredictiveCodingMemory v%d on %s (sizes=%s, delta=%s, center=%s)",
                 VERSION, self.device, self.sizes, self.delta, self.center)

    # ---- construction -----------------------------------------------------
    @property
    def cue_dim(self) -> int:
        return self.sizes[0]

    @property
    def out_dim(self) -> int:
        return self.sizes[-1]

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

    def _shapes_ok(self, c, tg=None) -> bool:
        if c.size != self.cue_dim:
            return False
        if tg is not None and tg.size != self.out_dim:
            return False
        return not (self.delta and self.cue_dim < self.out_dim)

    def _phi(self, x):
        return self._torch.tanh(x)

    def _dphi(self, x):
        th = self._torch.tanh(x)
        return 1.0 - th * th

    # ---- the coordinate change: raw vectors <-> the net's space ------------
    def _net_in(self, c: np.ndarray) -> np.ndarray:
        """Centre each out_dim-wide block of the cue on the running mean turn."""
        if self.center and self.ema_target is not None and c.size % self.out_dim == 0:
            return c - np.tile(self.ema_target, c.size // self.out_dim)
        return c

    @property
    def anchor_weight(self) -> float:
        """a in anchor = a*last + (1-a)*mean; 1.0 until a mean exists."""
        if self.ema_target is None:
            return 1.0
        if self._a_den <= 1e-9:
            return 0.5
        return float(min(1.0, max(0.0, self._a_num / self._a_den)))

    def _anchor(self, c: np.ndarray) -> np.ndarray:
        last = c[: self.out_dim]
        if self.ema_target is None:
            return last
        a = self.anchor_weight
        return a * last + (1.0 - a) * self.ema_target

    def _fit_anchor(self, c: np.ndarray, tg: np.ndarray) -> None:
        """Online least squares for a: minimise |t - m - a(last - m)|^2."""
        if self.ema_target is None:
            return
        d = c[: self.out_dim] - self.ema_target
        self._a_num = _ANCHOR_DECAY * self._a_num + float(np.dot(tg - self.ema_target, d))
        self._a_den = _ANCHOR_DECAY * self._a_den + float(np.dot(d, d))

    def _net_target(self, c: np.ndarray, tg: np.ndarray) -> np.ndarray:
        if self.delta:
            return tg - self._anchor(c)              # what the best trivial guess misses
        if self.center and self.ema_target is not None:
            return tg - self.ema_target
        return tg

    def _from_net(self, c: np.ndarray, out: np.ndarray) -> np.ndarray:
        if self.delta:
            return self._anchor(c) + out
        if self.center and self.ema_target is not None:
            return out + self.ema_target
        return out

    # ---- batched core -------------------------------------------------------
    def _forward(self, X0):
        xs = [X0]
        for l in range(1, len(self.sizes)):
            xs.append(self._phi(xs[l - 1]) @ self.W[l].t() + self.b[l])
        return xs

    def _step(self, X0, XL, eta: float) -> None:
        """One inference + local-update step on a batch (rows = transitions).
        With one row it is exactly the per-vector Rao-Ballard update; with B
        rows each weight moves by the batch-mean of the same local rule."""
        t = self._torch
        L = len(self.sizes) - 1
        B = X0.shape[0]
        xs = self._forward(X0)
        xs[L] = XL                                   # clamp output to the target
        # ---- inference (settle hidden states) ----
        for _ in range(self.infer_steps):
            mu = [None] + [self._phi(xs[l - 1]) @ self.W[l].t() + self.b[l]
                           for l in range(1, L + 1)]
            eps = [None] + [xs[l] - mu[l] for l in range(1, L + 1)]
            for l in range(1, L):                    # hidden only; x0 and xL clamped
                top = eps[l + 1] @ self.W[l + 1]
                grad = eps[l] - self._dphi(xs[l]) * top
                xs[l] = xs[l] - self.gamma * grad
        # ---- local weight update (M-step) ----
        mu = [None] + [self._phi(xs[l - 1]) @ self.W[l].t() + self.b[l]
                       for l in range(1, L + 1)]
        eps = [None] + [xs[l] - mu[l] for l in range(1, L + 1)]
        W_bak = [None] + [self.W[l].clone() for l in range(1, L + 1)]
        b_bak = [None] + [self.b[l].clone() for l in range(1, L + 1)]
        for l in range(1, L + 1):
            self.W[l] = self.W[l] + eta * (eps[l].t() @ self._phi(xs[l - 1])) / B
            self.b[l] = self.b[l] + eta * eps[l].mean(dim=0)
            n = float(self.W[l].norm())
            if n > _W_MAX:
                self.W[l] = self.W[l] * (_W_MAX / n)
        # NaN guard: roll back any non-finite update
        for l in range(1, L + 1):
            if not (t.isfinite(self.W[l]).all() and t.isfinite(self.b[l]).all()):
                self.W[l] = W_bak[l]
                self.b[l] = b_bak[l]

    def _rows(self, cues, targets):
        t = self._torch
        X0 = np.stack([self._net_in(c) for c in cues]).astype(np.float32)
        XL = np.stack([self._net_target(c, tg) for c, tg in zip(cues, targets)]).astype(np.float32)
        return (t.from_numpy(X0).to(self.device), t.from_numpy(XL).to(self.device))

    # ---- PredictiveMemory interface --------------------------------------
    def predict(self, cue):
        v = self._vec(cue)
        if v is None:
            return np.zeros(self.out_dim, dtype=np.float32)
        if not self._shapes_ok(v):
            return np.zeros(self.out_dim, dtype=np.float32)
        t = self._torch
        with t.no_grad():
            x0 = t.from_numpy(self._net_in(v).astype(np.float32)).to(self.device)
            out = self._forward(x0.unsqueeze(0))[-1][0]
            out = out.detach().to("cpu").numpy().astype(np.float32)
        return self._from_net(v, out).astype(np.float32)

    def learn(self, cue, target):
        c = self._vec(cue)
        tg = self._vec(target)
        if c is None or tg is None or not self._shapes_ok(c, tg):
            return 0.0

        # surprise BEFORE any weight change: prediction vs target, raw space
        pred = self.predict(c)
        tn = float(np.linalg.norm(tg))
        surprise = 1.0 if tn == 0.0 else max(0.0, min(1.0,
                        float(np.linalg.norm(tg - pred)) / tn))
        self._score_baselines(c, tg, pred)

        heldout = self._is_heldout(self.n_seen)
        self.n_seen += 1
        self._remember(c, tg, surprise, heldout)
        if not heldout:                              # held-out turns are never trained on
            with self._torch.no_grad():
                X0, XL = self._rows([c], [tg])
                self._step(X0, XL, self.eta)
        self._fit_anchor(c, tg)
        self._track_mean(tg)
        return surprise

    def learn_batch(self, cues, targets, eta: float | None = None) -> int:
        """Train on many transitions at once (replay). Returns rows used."""
        pairs = []
        for c, tg in zip(cues, targets):
            c, tg = self._vec(c), self._vec(tg)
            if c is not None and tg is not None and self._shapes_ok(c, tg):
                pairs.append((c, tg))
        if not pairs:
            return 0
        with self._torch.no_grad():
            X0, XL = self._rows([p[0] for p in pairs], [p[1] for p in pairs])
            self._step(X0, XL, self.eta if eta is None else float(eta))
        return len(pairs)

    # ---- baselines + held-out evaluation ----------------------------------
    def _is_heldout(self, i: int) -> bool:
        """Deterministic, evenly spread ~heldout_frac of transitions."""
        return self.heldout_frac > 0 and ((i * _GOLDEN) % 1.0) < self.heldout_frac

    def _track_mean(self, target) -> None:
        if self.ema_target is None or self.ema_target.size != target.size:
            self.ema_target = target.astype(np.float32).copy()
        else:
            self.ema_target = ((1.0 - _EMA_RATE) * self.ema_target
                               + _EMA_RATE * target).astype(np.float32)

    def _score_baselines(self, cue, target, pred) -> None:
        """Prequential (predict-before-learn) comparison against two trivial
        predictors: copy-last ("the next turn looks like the last one") and the
        running mean ("an average turn"). Diagnostic only; never alters
        learning or the returned surprise."""
        try:
            last = cue[: target.size]
            err_pc = float(np.linalg.norm(target - pred))
            err_copy = float(np.linalg.norm(target - last)) if last.size == target.size else None
            err_mean = (float(np.linalg.norm(target - self.ema_target))
                        if self.ema_target is not None else None)
            self.last_stats = {
                "err_pc": err_pc, "err_copy": err_copy, "err_mean": err_mean,
                "skill_copy": _skill(err_pc, err_copy),
                "skill_mean": _skill(err_pc, err_mean),
            }
        except Exception as e:
            log.error("pc baseline scoring failed: %s", e)
            self.last_stats = None

    def heldout_skill(self) -> dict | None:
        """Skill on the held-out transitions (never trained on). None when
        fewer than 3 are held out yet."""
        idx = [i for i, h in enumerate(self._buf_h) if h]
        if len(idx) < 3:
            return None
        e_pc = e_copy = e_mean = 0.0
        for i in idx:
            c, tg = self._buf_c[i], self._buf_t[i]
            e_pc += float(np.linalg.norm(tg - self.predict(c)))
            e_copy += float(np.linalg.norm(tg - c[: tg.size]))
            if self.ema_target is not None:
                e_mean += float(np.linalg.norm(tg - self.ema_target))
        return {"n": len(idx), "skill_copy": _skill(e_pc, e_copy),
                "skill_mean": _skill(e_pc, e_mean if self.ema_target is not None else None)}

    @staticmethod
    def _worst(sk: dict | None):
        if not sk:
            return None
        vals = [v for k, v in sk.items() if k.startswith("skill") and v is not None]
        return min(vals) if vals else None

    # ---- replay buffer + sleep ----------------------------------------------
    def _remember(self, c, tg, surprise, heldout) -> None:
        self._buf_c.append(c.astype(np.float32))
        self._buf_t.append(tg.astype(np.float32))
        self._buf_s.append(float(surprise))
        self._buf_h.append(bool(heldout))
        over = len(self._buf_c) - self.replay_capacity
        if over > 0:
            del self._buf_c[:over], self._buf_t[:over], self._buf_s[:over], self._buf_h[:over]

    @property
    def replay_len(self) -> int:
        return len(self._buf_c)

    def replay(self, epochs: int = REPLAY_EPOCHS, batch: int = REPLAY_BATCH,
               eta: float = REPLAY_ETA, budget_s: float = REPLAY_BUDGET_S,
               margin: float = REPLAY_MARGIN, seed: int = 0) -> dict:
        """Sleep: surprise-prioritised mini-batch replay of the training
        transitions, time-boxed, rolled back if held-out skill drops by more
        than `margin`. Returns what happened."""
        train = [i for i, h in enumerate(self._buf_h) if not h]
        stats = {"transitions": len(train), "heldout": len(self._buf_h) - len(train),
                 "steps": 0, "rolled_back": False, "before": None, "after": None}
        if len(train) < 2:
            return stats
        before = self.heldout_skill()
        stats["before"] = self._worst(before)
        W_bak = [None] + [w.clone() for w in self.W[1:]]
        b_bak = [None] + [bb.clone() for bb in self.b[1:]]
        rng = np.random.default_rng(seed + self.n_seen)
        p = np.asarray([self._buf_s[i] for i in train], dtype=np.float64) + REPLAY_PRIORITY_FLOOR
        p /= p.sum()
        size = min(batch, len(train))
        steps = max(1, int(epochs * len(train) / size))
        t0 = time.perf_counter()
        for _ in range(steps):
            pick = rng.choice(len(train), size=size, replace=len(train) < size, p=p)
            idx = [train[k] for k in pick]
            self.learn_batch([self._buf_c[i] for i in idx], [self._buf_t[i] for i in idx], eta)
            stats["steps"] += 1
            if time.perf_counter() - t0 > budget_s:
                break
        after = self.heldout_skill()
        stats["after"] = self._worst(after)
        if (stats["before"] is not None and stats["after"] is not None
                and stats["after"] < stats["before"] - margin):
            self.W, self.b = W_bak, b_bak
            stats["rolled_back"] = True
            stats["after"] = stats["before"]
        return stats

    # ---- persistence ------------------------------------------------------
    def save(self, replay: bool = False):
        """Weights every call (small); the replay buffer only when asked (it is
        saved at sleep and shutdown, not on every turn)."""
        if not self.path:
            return
        try:
            t = self._torch
            t.save({
                "version": VERSION, "sizes": self.sizes, "eta": self.eta,
                "gamma": self.gamma, "infer_steps": self.infer_steps,
                "delta": self.delta, "center": self.center, "n_seen": self.n_seen,
                "anchor": (self._a_num, self._a_den),
                "W": [None if w is None else w.detach().to("cpu") for w in self.W],
                "b": [None if bb is None else bb.detach().to("cpu") for bb in self.b],
                "ema_target": self.ema_target, "replay_len": self.replay_len,
            }, self.path)
        except Exception as e:
            log.error("pc save failed: %s", e)
        if replay:
            self.save_replay()

    def save_replay(self) -> None:
        if not self.replay_path or not self._buf_c:
            return
        try:
            tmp = self.replay_path + ".tmp.npz"
            np.savez(tmp, cue=np.stack(self._buf_c).astype(np.float16),
                     target=np.stack(self._buf_t).astype(np.float16),
                     surprise=np.asarray(self._buf_s, dtype=np.float32),
                     heldout=np.asarray(self._buf_h, dtype=bool))
            os.replace(tmp, self.replay_path)
        except Exception as e:
            log.error("pc replay save failed: %s", e)

    def _archive_old(self, why: str) -> None:
        """Keep an incompatible checkpoint aside instead of overwriting it."""
        try:
            base, ext = os.path.splitext(self.path)
            dst = f"{base}.v1{ext}"
            if not os.path.exists(dst):
                shutil.copy2(self.path, dst)
                log.warning("pc checkpoint archived to %s (%s); starting fresh", dst, why)
        except Exception as e:
            log.error("pc archive failed: %s", e)

    def _load(self):
        if not os.path.exists(self.path):
            return
        try:
            t = self._torch
            # weights_only=False: this is our own trusted checkpoint (a plain
            # dict of arrays + a "sizes" list), not untrusted input.
            data = t.load(self.path, map_location=self.device, weights_only=False)
            sizes = list(data["sizes"])
            if sizes != self.sizes or int(data.get("version", 1)) < VERSION:
                # a v1 (or differently shaped) organ: its weights encode the old
                # raw-space mapping, so they are archived, not reused
                self._archive_old(f"checkpoint v{data.get('version', 1)} sizes={sizes}")
                return
            W = [None if w is None else w.to(self.device) for w in data["W"]]
            b = [None if bb is None else bb.to(self.device) for bb in data["b"]]
            for l in range(1, len(sizes)):
                if tuple(W[l].shape) != (sizes[l], sizes[l - 1]):
                    raise ValueError("shape mismatch")
            self.W, self.b = W, b
            self.n_seen = int(data.get("n_seen", 0))
            self._a_num, self._a_den = (float(x) for x in data.get("anchor", (0.0, 0.0)))
            ema = data.get("ema_target")
            self.ema_target = (np.asarray(ema, dtype=np.float32)
                               if ema is not None else None)
            # hyper-parameters come from configuration, not the checkpoint
        except Exception as e:
            log.error("pc load failed (starting blank): %s", e)
            self._init_weights()

    def _load_replay(self):
        if not self.replay_path or not os.path.exists(self.replay_path):
            return
        try:
            with np.load(self.replay_path, allow_pickle=False) as z:
                cue, tgt = z["cue"].astype(np.float32), z["target"].astype(np.float32)
                if cue.shape[1] != self.cue_dim or tgt.shape[1] != self.out_dim:
                    return
                self._buf_c = list(cue)
                self._buf_t = list(tgt)
                self._buf_s = [float(s) for s in z["surprise"]]
                self._buf_h = [bool(h) for h in z["heldout"]]
        except Exception as e:
            log.error("pc replay load failed (empty buffer): %s", e)
