"""Predictive Coding: Alpha's plastic organ (torch, GPU-capable).

A hierarchical Rao-Ballard predictive-coding network that predicts the next
turn's representation from the current exchange, learning with LOCAL
error-driven updates (no cross-layer backprop): each weight uses only the error
at its own output and the activity at its own input. It implements the same
`PredictiveMemory` interface as the Phase 7.1 `FastWeightMemory`, so the mind
around it is unchanged. Runs on CUDA when available, CPU otherwise.

Phase 7.5 (v2) made it beat trivial guesses: centred inputs, residual
prediction on an adaptive anchor (a blend of "same as last time" and "an
average turn", fit online by least squares), a reply-aware cue, sleep replay
from a surprise-prioritised buffer, and a held-out guard that rolls a harmful
replay back.

Phase 7.6 (v3). v2 was nonlinear on paper but linear in practice: raw sentence
embeddings (per-dimension values ~0.05) times small initial weights kept every
tanh in its linear range, so the stack collapsed to one low-rank matrix, and
the lower layers barely learned. v3:

- **more context** in the net's input than the cue alone: a leaky history of
  earlier user turns (the cue only holds the last one), an optional context
  vector from the mind (drives, affect, the time since the last turn), and a
  one-hot topic from online clustering of the user's turns;
- **inputs the nonlinearity can use**: each input dimension is standardised by
  its running mean and variance, hidden layers start at Xavier scale, and
  every layer's update is normalised by its input power (NLMS), so the step is
  stable whatever the scale and the lower layers learn as fast as the top;
- **several possible answers**: the prediction is a gated mixture of three
  experts, the anchor alone, the net, and an episodic nearest-neighbour term
  ("what followed similar exchanges", from the replay buffer). Each topic
  keeps its own running error per expert, and the gate trusts the expert that
  has been right there lately;
- **precision weighting**: the organ learns each output dimension's error
  variance. Its inverse (the precision) weights the output error in the net's
  energy and in `surprise`, so dimensions that are pure noise neither drive
  the weights nor fake surprise.

`V2_PROFILE` switches all of that off (the Proving Ground compares the two).
`surprise` keeps its meaning for affect/salience/usefulness: the relative
(precision-weighted) error of the prediction, 0..1. `last_stats` /
`heldout_skill()` say whether the organ is learning (skill > 0 beats that
trivial baseline).
"""
from __future__ import annotations

import logging
import os
import shutil
import time

import numpy as np

log = logging.getLogger(__name__)

from Core.config import setting

VERSION = 3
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
OLD_SHARE = setting("ALPHA_PC_REPLAY_OLD_SHARE", 0.3,
                    "Share of each sleep batch drawn uniformly from all past experience, not by surprise.")
REPLAY_BATCH = setting("ALPHA_PC_REPLAY_BATCH", 16, "Transitions per replay step.")
REPLAY_ETA = setting("ALPHA_PC_REPLAY_ETA", 0.2, "Learning rate during sleep replay.")
REPLAY_BUDGET_S = setting("ALPHA_PC_REPLAY_BUDGET_S", 5.0, "Most seconds a sleep may spend replaying.")
REPLAY_MARGIN = setting("ALPHA_PC_REPLAY_ROLLBACK_MARGIN", 0.02,
                        "Held-out skill drop that rolls a replay back.")
REPLAY_PRIORITY_FLOOR = setting("ALPHA_PC_REPLAY_PRIORITY_FLOOR", 0.05,
                                "Added to each transition's surprise when sampling for replay.")

# ---- v3 (Phase 7.6) ----------------------------------------------------------
STANDARDIZE = setting("ALPHA_PC_STANDARDIZE", True,
                      "Scale each input dimension to unit variance so the tanh layers actually bend.")
STAT_RATE = setting("ALPHA_PC_STAT_RATE", 0.05,
                    "How fast the per-dimension input mean and variance move.")
VAR_FLOOR = setting("ALPHA_PC_VAR_FLOOR", 0.1,
                    "Smallest input variance, as a share of its prior (stops near-constant dims exploding).")
Z_CLIP = setting("ALPHA_PC_Z_CLIP", 5.0, "Standardised inputs are clipped to +-this.")
INIT_GAIN = setting("ALPHA_PC_INIT_GAIN", 1.0,
                    "Xavier gain for the hidden layers' initial weights (0 = the v2 tiny init).")
OUT_INIT = setting("ALPHA_PC_OUT_INIT_SCALE", 0.01,
                   "Output layer initial weight scale (x 1/sqrt(fan-in)): small, so an untrained organ "
                   "predicts the anchor.")
NORMALIZED = setting("ALPHA_PC_NORMALIZED_UPDATES", True,
                     "Divide each layer's update by its input power (NLMS), so every layer learns at the same pace.")
HISTORY_DECAY = setting("ALPHA_PC_HISTORY_DECAY", 0.6,
                        "Leaky history of earlier user turns fed to the net (0 = no history).")
CONTEXT_DIM = setting("ALPHA_PC_CONTEXT_DIM", 8,
                      "Context features the mind may pass (drives, affect, time gap); padded or cut to this.")
N_TOPICS = setting("ALPHA_PC_TOPICS", 8, "Topic clusters the organ keeps over user turns (0 = none).")
TOPIC_NEW_SIM = setting("ALPHA_PC_TOPIC_NEW_SIMILARITY", 0.5,
                        "A turn less similar than this to every topic starts a new one (while slots remain).")
TOPIC_RATE = setting("ALPHA_PC_TOPIC_RATE", 0.1, "How fast a topic centre moves toward its turns.")
MIXTURE = setting("ALPHA_PC_MIXTURE", True,
                  "Predict with a gated mixture of anchor, net and episodic experts (off = the net alone).")
KNN_K = setting("ALPHA_PC_KNN_K", 8, "Neighbours the episodic expert averages (0 = no episodic expert).")
KNN_TEMP = setting("ALPHA_PC_KNN_TEMPERATURE", 0.1,
                   "Softmax temperature over neighbour similarities (lower = trust the nearest more).")
GATE_RATE = setting("ALPHA_PC_GATE_RATE", 0.2, "How fast each expert's per-topic error estimate moves.")
GATE_SHARPNESS = setting("ALPHA_PC_GATE_SHARPNESS", 4.0,
                         "Gate weight ~ (1/error)^this: higher = commit harder to the best expert.")
PRECISION = setting("ALPHA_PC_PRECISION", True,
                    "Learn each output dimension's error variance and weight errors by its inverse.")
PRECISION_RATE = setting("ALPHA_PC_PRECISION_RATE", 0.05,
                         "How fast the per-dimension error variance moves.")
PRECISION_FLOOR = setting("ALPHA_PC_PRECISION_FLOOR", 0.1,
                          "Smallest error variance, as a share of the mean (caps any dimension's precision).")

# ---- pretraining on borrowed dialogue (Phase 7.6b) ---------------------------
CORPUS = setting("ALPHA_PC_PRETRAIN_CORPUS", "data/pc_corpus.npz",
                 "Embedded dialogue corpus the predictive organ pretrains on (relative to the repo; "
                 "made by tools/pc_pretrain.py prepare).")
PRETRAIN_EPOCHS = setting("ALPHA_PC_PRETRAIN_EPOCHS", 3,
                          "Passes over the borrowed dialogue corpus before pretraining counts as done.")
PRETRAIN_BATCH = setting("ALPHA_PC_PRETRAIN_BATCH", 64, "Borrowed transitions per pretraining step.")
PRETRAIN_ETA = setting("ALPHA_PC_PRETRAIN_ETA", 0.2, "Learning rate while pretraining on borrowed dialogue.")
PRETRAIN_BUDGET_S = setting("ALPHA_PC_PRETRAIN_BUDGET_S", 30.0,
                            "Most seconds one sleep spends pretraining (it resumes next sleep until done).")
PRETRAIN_HELDOUT = setting("ALPHA_PC_PRETRAIN_HELDOUT_FRACTION", 0.05,
                           "Share of borrowed dialogues never trained on; they score the pretraining.")
PRETRAIN_MAX = setting("ALPHA_PC_PRETRAIN_MAX_TRANSITIONS", 400000,
                       "Most borrowed transitions held in memory while pretraining (whole dialogues, "
                       "evenly sampled).")
REHEARSE_MAX = setting("ALPHA_PC_REHEARSE_MAX_TRANSITIONS", 50000,
                       "Borrowed transitions kept once pretraining is done (replay rehearsal only).")
HIST_WINDOW = setting("ALPHA_PC_PRETRAIN_HISTORY_WINDOW", 8,
                      "Earlier turns summed into a borrowed transition's history (older ones are ~0).")
PRETRAIN_SHARE = setting("ALPHA_PC_PRETRAIN_SHARE", 0.5,
                         "Share of each sleep-replay batch drawn from borrowed dialogue while the "
                         "user's own history is small (rehearsal; it shrinks as own history grows).")
PRETRAIN_HANDOFF = setting("ALPHA_PC_PRETRAIN_HANDOFF", 500,
                           "Own transitions at which the borrowed share of replay has halved.")
PRETRAIN_STATS_UNTIL = setting("ALPHA_PC_PRETRAIN_STATS_UNTIL", 50,
                               "Below this many own turns, the corpus seeds the input scaling and mean turn.")
PRETRAIN_EVAL_ROWS = setting("ALPHA_PC_PRETRAIN_EVAL_ROWS", 400,
                             "Held-out borrowed transitions scored before/after a pretraining chunk.")

# Everything v3 adds, switched off: the Phase 7.5 organ, for comparisons.
V2_PROFILE = dict(standardize=False, init_gain=0.0, out_init=0.1, normalized=False,
                  history_decay=0.0, context_dim=0, n_topics=0, mixture=False, knn_k=0,
                  precision=False, eta=0.05, replay_eta=0.2)

EXPERTS = ("anchor", "net", "episodic")


def _skill(err, base):
    """1 - err/base: >0 beats the baseline, 0 ties it, <0 loses. None if the
    baseline is perfect (nothing to beat) or missing."""
    if base is None or base <= 1e-12:
        return None
    return 1.0 - err / base


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


class PredictiveCodingMemory:
    """Hierarchical predictive-coding associative memory (torch)."""

    def __init__(self, path: str | None = None, sizes=None, eta: float = ETA,
                 gamma: float = GAMMA, infer_steps: int = INFER_STEPS,
                 device: str | None = None, delta: bool = DELTA, center: bool = CENTER,
                 heldout_frac: float = HELDOUT_FRAC, replay_capacity: int = REPLAY_CAPACITY,
                 replay_path: str | None = None, replay_eta: float = REPLAY_ETA,
                 standardize: bool = STANDARDIZE, init_gain: float = INIT_GAIN,
                 out_init: float = OUT_INIT, normalized: bool = NORMALIZED,
                 history_decay: float = HISTORY_DECAY, context_dim: int = CONTEXT_DIM,
                 n_topics: int = N_TOPICS, mixture: bool = MIXTURE, knn_k: int = KNN_K,
                 precision: bool = PRECISION, corpus_path: str | None = None):
        import torch  # lazy: only needed when this organ is actually built
        self._torch = torch
        self.path = path
        self.sizes = list(sizes) if sizes else [384, 256, 128, 384]
        self.eta = float(eta)
        self.eta_scale = 1.0            # raised while the world seems to have changed (volatility)
        self.last_topic = -1            # the topic of the last learned turn (-1: none)
        self.last_replay_old = 0        # old (uniformly drawn) transitions per replay step
        self.lessons = {"talk": 0, "reading": 0, "replay": 0}   # Phase 12-A: how much it has learned, and from what
        self.last_aside_surprise = None  # surprise of the last lesson learned aside (reading)
        self.replay_eta = float(replay_eta)
        self.gamma = float(gamma)
        self.infer_steps = int(infer_steps)
        self.delta = bool(delta)
        self.center = bool(center)
        self.heldout_frac = float(heldout_frac)
        self.replay_capacity = int(replay_capacity)
        self.standardize = bool(standardize)
        self.init_gain = float(init_gain)
        self.out_init = float(out_init)
        self.normalized = bool(normalized)
        self.history_decay = max(0.0, min(0.99, float(history_decay)))
        self.context_dim = max(0, int(context_dim))
        self.n_topics = max(0, int(n_topics))
        self.mixture = bool(mixture)
        self.knn_k = max(0, int(knn_k)) if self.mixture else 0
        self.precision = bool(precision)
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
        # v3 state
        self._hist = None                        # leaky history of earlier user turns
        self._protos = np.zeros((self.n_topics, self.out_dim), dtype=np.float32)
        self._n_protos = 0
        self._in_mu = None                       # per-dimension input mean / variance
        self._in_var = self._var_prior()
        self._out_var = np.full(self.out_dim, 1.0 / self.out_dim, dtype=np.float32)
        # per-topic running error of each expert (rows: topics, no topic, all);
        # NaN = no evidence yet
        self._gate_err = np.full((self.n_topics + 2, len(EXPERTS)), np.nan)
        self._buf_c: list[np.ndarray] = []       # FULL raw inputs (cue + history + context + topic)
        self._buf_t: list[np.ndarray] = []
        self._buf_s: list[float] = []
        self._buf_h: list[bool] = []
        self.corpus = None                       # borrowed dialogue (see load_corpus)
        self._pre_steps = 0                      # pretraining progress on that corpus
        self._pre_id = None
        self._pre_complete = False               # pretraining on _pre_id finished
        self._keys = None                        # episodic lookup cache
        self._keys_idx: list[int] = []
        self._keys_at = None
        self._init_weights()
        if path:
            self._load()
            self._load_replay()
        if corpus_path:
            self.load_corpus(corpus_path)
        log.info("PredictiveCodingMemory v%d on %s (sizes=%s, in=%d, delta=%s, std=%s, "
                 "hist=%s, ctx=%d, topics=%d, mixture=%s, knn=%d, precision=%s)",
                 VERSION, self.device, self.sizes, self.in_dim, self.delta, self.standardize,
                 self.history_decay, self.context_dim, self.n_topics, self.mixture,
                 self.knn_k, self.precision)

    # ---- construction -----------------------------------------------------
    @property
    def cue_dim(self) -> int:
        """Width of the cue the mind passes (this turn [+ Alpha's reply])."""
        return self.sizes[0]

    @property
    def out_dim(self) -> int:
        return self.sizes[-1]

    @property
    def hist_dim(self) -> int:
        return self.out_dim if self.history_decay > 0 else 0

    @property
    def in_dim(self) -> int:
        """Width of the net's input: cue + history + context + topic one-hot."""
        return self.cue_dim + self.hist_dim + self.context_dim + self.n_topics

    @property
    def layer_sizes(self) -> list[int]:
        return [self.in_dim] + self.sizes[1:]

    def _layout(self) -> dict:
        return {"in_dim": self.in_dim, "hist_dim": self.hist_dim,
                "context_dim": self.context_dim, "n_topics": self.n_topics}

    def _var_prior(self) -> np.ndarray:
        """Expected per-dimension variance: ~1/d for unit-norm embedding
        blocks, 0.25 for context features and topic flags."""
        emb = np.full(self.cue_dim + self.hist_dim, 1.0 / self.out_dim, dtype=np.float32)
        rest = np.full(self.context_dim + self.n_topics, 0.25, dtype=np.float32)
        return np.concatenate([emb, rest])

    def _init_weights(self) -> None:
        t = self._torch
        s = self.layer_sizes
        L = len(s) - 1
        g = t.Generator(device="cpu").manual_seed(0)   # reproducible init
        self.W = [None]
        self.b = [None]
        for l in range(1, L + 1):
            if l == L:
                scale = self.out_init / (s[l - 1] ** 0.5)
            elif self.init_gain > 0:
                scale = self.init_gain * (2.0 / (s[l - 1] + s[l])) ** 0.5
            else:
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
        if c.size not in (self.cue_dim, self.in_dim):
            return False
        if tg is not None and tg.size != self.out_dim:
            return False
        return not (self.delta and self.cue_dim < self.out_dim)

    def _phi(self, x):
        return self._torch.tanh(x)

    def _dphi(self, x):
        th = self._torch.tanh(x)
        return 1.0 - th * th

    # ---- the full input: cue + history + context + topic --------------------
    def _context_vec(self, context) -> np.ndarray:
        out = np.zeros(self.context_dim, dtype=np.float32)
        v = self._vec(context)
        if v is not None and self.context_dim:
            n = min(v.size, self.context_dim)
            out[:n] = v[:n]
        return out

    def _full(self, cue: np.ndarray, context=None) -> np.ndarray:
        """The raw input the net sees, built from a cue and the organ's state
        right now. A vector already full-width is passed through (replay)."""
        if cue.size == self.in_dim:
            return cue.astype(np.float32)
        parts = [cue]
        if self.hist_dim:
            parts.append(self._hist if self._hist is not None
                         else np.zeros(self.out_dim, dtype=np.float32))
        if self.context_dim:
            parts.append(self._context_vec(context))
        if self.n_topics:
            onehot = np.zeros(self.n_topics, dtype=np.float32)
            k = self._topic_of(cue[: self.out_dim])
            if k >= 0:
                onehot[k] = 1.0
            parts.append(onehot)
        return np.concatenate(parts).astype(np.float32)

    def _topic_of(self, u: np.ndarray) -> int:
        if self._n_protos == 0:
            return -1
        sims = self._protos[: self._n_protos] @ _unit(u)
        return int(np.argmax(sims))

    def _gate_key(self, x: np.ndarray) -> int:
        """Topic of a full input (its one-hot block); n_topics = no topic."""
        if not self.n_topics:
            return 0
        oh = x[self.in_dim - self.n_topics:]
        return int(np.argmax(oh)) if float(oh.max()) > 0.5 else self.n_topics

    def _track_topics(self, u: np.ndarray) -> None:
        """Online clustering of user turns: a new topic when nothing is close
        (while slots remain), else the nearest topic moves toward the turn."""
        if not self.n_topics:
            return
        uu = _unit(u)
        if self._n_protos:
            sims = self._protos[: self._n_protos] @ uu
            k = int(np.argmax(sims))
            if sims[k] >= TOPIC_NEW_SIM or self._n_protos >= self.n_topics:
                p = self._protos[k] + TOPIC_RATE * (uu - self._protos[k])
                self._protos[k] = _unit(p)
                return
        self._protos[self._n_protos] = uu
        self._n_protos += 1

    def _track_history(self, u: np.ndarray) -> None:
        if not self.hist_dim:
            return
        if self._hist is None:
            self._hist = u.astype(np.float32).copy()
        else:
            d = self.history_decay
            self._hist = (d * self._hist + (1.0 - d) * u).astype(np.float32)

    def _track_inputs(self, x: np.ndarray) -> None:
        """Running per-dimension mean and variance of the full input."""
        if not self.standardize:
            return
        if self._in_mu is None:
            self._in_mu = x.astype(np.float32).copy()
            return
        r = STAT_RATE
        d = x - self._in_mu
        self._in_mu = (self._in_mu + r * d).astype(np.float32)
        self._in_var = ((1.0 - r) * (self._in_var + r * d * d)).astype(np.float32)

    # ---- the coordinate change: raw vectors <-> the net's space ------------
    def _net_in(self, x: np.ndarray) -> np.ndarray:
        if self.standardize:
            mu = self._in_mu if self._in_mu is not None else 0.0
            prior = self._var_prior()
            var = np.maximum(self._in_var, VAR_FLOOR * prior)
            return np.clip((x - mu) / np.sqrt(var), -Z_CLIP, Z_CLIP).astype(np.float32)
        if self.center and self.ema_target is not None:
            # v2: centre each out_dim-wide block of the cue on the mean turn
            if self.cue_dim % self.out_dim == 0:
                x = x.copy()
                x[: self.cue_dim] -= np.tile(self.ema_target, self.cue_dim // self.out_dim)
        return x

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

    # ---- precision ----------------------------------------------------------
    def _pi(self) -> np.ndarray:
        """Per-dimension output precision, normalised to mean 1 (uniform when off)."""
        if not self.precision:
            return np.ones(self.out_dim, dtype=np.float32)
        v = np.maximum(self._out_var, PRECISION_FLOOR * float(self._out_var.mean()))
        p = 1.0 / v
        return (p / p.mean()).astype(np.float32)

    def _track_precision(self, err: np.ndarray) -> None:
        if self.precision:
            r = PRECISION_RATE
            self._out_var = ((1.0 - r) * self._out_var + r * err * err).astype(np.float32)

    def _wnorm(self, v: np.ndarray, pi=None) -> float:
        pi = self._pi() if pi is None else pi
        return float(np.sqrt(np.sum(pi * v * v)))

    # ---- batched core -------------------------------------------------------
    def _forward(self, X0):
        xs = [X0]
        for l in range(1, len(self.layer_sizes)):
            xs.append(self._phi(xs[l - 1]) @ self.W[l].t() + self.b[l])
        return xs

    def _step(self, X0, XL, eta: float) -> None:
        """One inference + local-update step on a batch (rows = transitions).
        With one row it is exactly the per-vector Rao-Ballard update; with B
        rows each weight moves by the batch-mean of the same local rule. The
        output error is precision-weighted; with `normalized` each layer's step
        is divided by its own input power (still local: NLMS)."""
        t = self._torch
        L = len(self.layer_sizes) - 1
        B = X0.shape[0]
        pi = t.from_numpy(self._pi()).to(self.device)
        xs = self._forward(X0)
        xs[L] = XL                                   # clamp output to the target
        # ---- inference (settle hidden states) ----
        for _ in range(self.infer_steps):
            mu = [None] + [self._phi(xs[l - 1]) @ self.W[l].t() + self.b[l]
                           for l in range(1, L + 1)]
            eps = [None] + [xs[l] - mu[l] for l in range(1, L + 1)]
            eps[L] = eps[L] * pi
            for l in range(1, L):                    # hidden only; x0 and xL clamped
                top = eps[l + 1] @ self.W[l + 1]
                grad = eps[l] - self._dphi(xs[l]) * top
                xs[l] = xs[l] - self.gamma * grad
        # ---- local weight update (M-step) ----
        mu = [None] + [self._phi(xs[l - 1]) @ self.W[l].t() + self.b[l]
                       for l in range(1, L + 1)]
        eps = [None] + [xs[l] - mu[l] for l in range(1, L + 1)]
        eps[L] = eps[L] * pi
        W_bak = [None] + [self.W[l].clone() for l in range(1, L + 1)]
        b_bak = [None] + [self.b[l].clone() for l in range(1, L + 1)]
        for l in range(1, L + 1):
            pre = self._phi(xs[l - 1])
            denom = 1.0
            if self.normalized:                      # bias = a weight on a constant 1
                denom = 1.0 + float((pre * pre).sum(dim=1).mean())
            self.W[l] = self.W[l] + eta * (eps[l].t() @ pre) / B / denom
            self.b[l] = self.b[l] + eta * eps[l].mean(dim=0) / denom
            n = float(self.W[l].norm())
            if n > _W_MAX:
                self.W[l] = self.W[l] * (_W_MAX / n)
        # NaN guard: roll back any non-finite update
        for l in range(1, L + 1):
            if not (t.isfinite(self.W[l]).all() and t.isfinite(self.b[l]).all()):
                self.W[l] = W_bak[l]
                self.b[l] = b_bak[l]

    def _rows(self, xs, targets):
        t = self._torch
        X0 = np.stack([self._net_in(x) for x in xs]).astype(np.float32)
        XL = np.stack([self._net_target(x, tg) for x, tg in zip(xs, targets)]).astype(np.float32)
        return (t.from_numpy(X0).to(self.device), t.from_numpy(XL).to(self.device))

    def _net_out(self, x: np.ndarray) -> np.ndarray:
        """The net's output for a full input, in net (residual) space."""
        t = self._torch
        with t.no_grad():
            x0 = t.from_numpy(self._net_in(x)).to(self.device)
            out = self._forward(x0.unsqueeze(0))[-1][0]
        return out.detach().to("cpu").numpy().astype(np.float32)

    # ---- the episodic expert --------------------------------------------------
    def _key(self, x: np.ndarray) -> np.ndarray:
        """Lookup key: each turn-sized block of the cue (and the history),
        centred on the mean turn and unit-normed, so cosine compares the
        exchanges block by block."""
        m = self.ema_target if self.ema_target is not None else 0.0
        starts = list(range(0, self.cue_dim - self.cue_dim % self.out_dim, self.out_dim))
        if self.hist_dim:
            starts.append(self.cue_dim)
        blocks = [_unit(x[i:i + self.out_dim] - m) for i in starts]
        return _unit(np.concatenate(blocks)) if blocks else x

    def _train_keys(self):
        """(keys, row indices) of the trainable (never held-out) transitions."""
        stamp = (len(self._buf_c), self.n_seen)
        if self._keys_at != stamp:
            idx = [i for i, h in enumerate(self._buf_h) if not h]
            keys = (np.stack([self._key(self._buf_c[i]) for i in idx])
                    if idx else np.zeros((0, 1), dtype=np.float32))
            self._keys, self._keys_idx, self._keys_at = keys, idx, stamp
        return self._keys, self._keys_idx

    def _episodic(self, x: np.ndarray):
        """What followed the most similar remembered exchanges (absolute
        next-turn vector), or None with nothing to recall."""
        if not self.knn_k:
            return None
        keys, idx = self._train_keys()
        if not idx:
            return None
        sims = keys @ self._key(x)
        k = min(self.knn_k, len(idx))
        top = np.argpartition(-sims, k - 1)[:k]
        w = np.exp((sims[top] - sims[top].max()) / max(KNN_TEMP, 1e-6))
        w /= w.sum()
        return np.sum([wi * self._buf_t[idx[j]] for wi, j in zip(w, top)], axis=0).astype(np.float32)

    # ---- the mixture ----------------------------------------------------------
    def _experts(self, x: np.ndarray) -> dict:
        """Each expert's prediction in net (residual) space; absent ones omitted."""
        out = {"net": self._net_out(x)}
        if self.mixture:
            out["anchor"] = np.zeros(self.out_dim, dtype=np.float32)
            ep = self._episodic(x)
            if ep is not None:
                out["episodic"] = self._net_target(x, ep)
        return out

    def gate_weights(self, x: np.ndarray, available=EXPERTS) -> dict:
        """Gate for this input's topic: weight ~ (1/recent error)^sharpness.
        A topic with no evidence for an expert yet borrows the all-topics
        estimate; with none at all, the experts share equally."""
        cols = [i for i, e in enumerate(EXPERTS) if e in available]
        row = self._gate_err[self._gate_key(x), cols]
        if np.isnan(row).any():
            row = self._gate_err[-1, cols]
        if np.isnan(row).any():
            return {EXPERTS[i]: 1.0 / len(cols) for i in cols}
        raw = (np.maximum(row, 1e-12).min() / np.maximum(row, 1e-12)) ** GATE_SHARPNESS
        raw /= raw.sum()
        return {EXPERTS[i]: float(w) for i, w in zip(cols, raw)}

    def _combine(self, x: np.ndarray, ex: dict):
        if not self.mixture:
            return ex["net"], {"net": 1.0}
        w = self.gate_weights(x, ex)
        return np.sum([w[e] * ex[e] for e in w], axis=0).astype(np.float32), w

    def _track_gate(self, x: np.ndarray, ex: dict, target_net: np.ndarray, pi, rows=None) -> None:
        if not self.mixture:
            return
        for r in (rows if rows is not None else (self._gate_key(x), -1)):
            row = self._gate_err[r]
            for i, e in enumerate(EXPERTS):
                if e in ex:
                    err = float(np.mean(pi * (target_net - ex[e]) ** 2))
                    row[i] = err if np.isnan(row[i]) else (1.0 - GATE_RATE) * row[i] + GATE_RATE * err

    # ---- PredictiveMemory interface --------------------------------------
    def _predict_full(self, x: np.ndarray, ex=None) -> np.ndarray:
        ex = self._experts(x) if ex is None else ex
        out, _ = self._combine(x, ex)
        return self._from_net(x, out).astype(np.float32)

    def predict(self, cue, context=None):
        v = self._vec(cue)
        if v is None or not self._shapes_ok(v):
            return np.zeros(self.out_dim, dtype=np.float32)
        return self._predict_full(self._full(v, context))

    def learn(self, cue, target, context=None):
        c = self._vec(cue)
        tg = self._vec(target)
        if c is None or tg is None or not self._shapes_ok(c, tg):
            return None                      # no lesson: not "predicted perfectly" (0.0)
        x = self._full(c, context)

        # surprise BEFORE any weight change: prediction vs target, raw space
        ex = self._experts(x)
        pred = self._predict_full(x, ex)
        pi = self._pi()
        tn = self._wnorm(tg, pi)
        surprise = 1.0 if tn == 0.0 else max(0.0, min(1.0, self._wnorm(tg - pred, pi) / tn))
        self._score_baselines(x, tg, pred, ex)

        heldout = self._is_heldout(self.n_seen)
        self.n_seen += 1
        target_net = self._net_target(x, tg)
        if not heldout:                              # held-out turns are never trained on
            with self._torch.no_grad():
                X0, XL = self._rows([x], [tg])
                self._step(X0, XL, self.eta * self.eta_scale)
            self.lessons["talk"] = self.lessons.get("talk", 0) + 1
            self._track_gate(x, ex, target_net, pi)
            self._track_precision(target_net - ex["net"])
            # the fitted trivial predictors (anchor blend, running mean, topic
            # clusters) also learn from the target, so a held-out target must not
            # reach them either, or heldout_skill() scores on data it has seen
            self._fit_anchor(c, tg)
            self._track_mean(tg)
            self._track_topics(tg)
        self._remember(x, tg, surprise, heldout)
        self._track_inputs(x)
        self._track_history(c[: self.out_dim])
        if self.n_topics:
            k = self._gate_key(x)
            self.last_topic = k if k < self.n_topics else -1
        return surprise

    def _aside_input(self, cue) -> np.ndarray | None:
        """The full input for a lesson outside conversation (a book passage):
        the cue in the turn slot, an empty reply slot, no history, a neutral
        context and no topic, so the gate keeps it in the 'no topic' row and
        the conversation's own state is not involved."""
        c = self._vec(cue)
        if c is None:
            return None
        if c.size == self.in_dim:
            return c
        if c.size == self.out_dim and self.cue_dim == 2 * self.out_dim:
            c = np.concatenate([c, np.zeros(self.out_dim, dtype=np.float32)])
        if c.size != self.cue_dim:
            return None
        parts = [c, np.zeros(self.hist_dim + self.context_dim + self.n_topics, dtype=np.float32)]
        return np.concatenate(parts).astype(np.float32)

    def learn_aside(self, cue, target, source: str = "reading") -> float:
        """One lesson outside conversation (Phase 12-A): predict, compare,
        learn, without moving the trackers that follow the conversation
        (history, topics, input statistics, the average turn, the anchor
        blend, precision) and without touching last_topic. Returns surprise."""
        tg = self._vec(target)
        x = self._aside_input(cue)
        if x is None or tg is None or tg.size != self.out_dim:
            return None
        ex = self._experts(x)
        pred = self._predict_full(x, ex)
        pi = self._pi()
        tn = self._wnorm(tg, pi)
        surprise = 1.0 if tn == 0.0 else max(0.0, min(1.0, self._wnorm(tg - pred, pi) / tn))
        target_net = self._net_target(x, tg)
        with self._torch.no_grad():
            X0, XL = self._rows([x], [tg])
            self._step(X0, XL, self.eta)
        self._track_gate(x, ex, target_net, pi, rows=(self._gate_key(x),))
        self.lessons[source] = self.lessons.get(source, 0) + 1
        self.last_aside_surprise = surprise
        return surprise

    def _extra_skill(self, pairs) -> float | None:
        """The net's skill on full-input pairs vs copy-last (1 - err/err_copy)."""
        e_net = e_copy = 0.0
        for x, tg in pairs:
            e_net += float(np.linalg.norm(tg - self._from_net(x, self._net_out(x))))
            e_copy += float(np.linalg.norm(tg - x[: tg.size]))
        return _skill(e_net, e_copy)

    def learn_batch(self, cues, targets, eta: float | None = None) -> int:
        """Train on many transitions at once (replay). Cues may be the mind's
        cue width (built with the current state) or full stored inputs.
        Returns rows used."""
        pairs = []
        for c, tg in zip(cues, targets):
            c, tg = self._vec(c), self._vec(tg)
            if c is not None and tg is not None and self._shapes_ok(c, tg):
                pairs.append((self._full(c), tg))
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

    def _score_baselines(self, x, target, pred, ex=None) -> None:
        """Prequential (predict-before-learn) comparison against two trivial
        predictors: copy-last ("the next turn looks like the last one") and the
        running mean ("an average turn"). Diagnostic only; never alters
        learning or the returned surprise."""
        try:
            last = x[: target.size]
            err_pc = float(np.linalg.norm(target - pred))
            err_copy = float(np.linalg.norm(target - last)) if last.size == target.size else None
            err_mean = (float(np.linalg.norm(target - self.ema_target))
                        if self.ema_target is not None else None)
            denom = float(np.linalg.norm(target) * np.linalg.norm(pred))
            self.last_stats = {
                "err_pc": err_pc, "err_copy": err_copy, "err_mean": err_mean,
                "skill_copy": _skill(err_pc, err_copy),
                "skill_mean": _skill(err_pc, err_mean),
                "cos_pc": float(np.dot(target, pred)) / denom if denom > 1e-12 else None,
            }
            if ex is not None and self.mixture:
                w = self.gate_weights(x, ex)
                for e in EXPERTS:
                    self.last_stats[f"w_{e}"] = float(w.get(e, 0.0))
                self.last_stats["topic"] = self._gate_key(x)
        except Exception as e:
            log.error("pc baseline scoring failed: %s", e)
            self.last_stats = None

    def heldout_skill(self) -> dict | None:
        """Skill on the held-out transitions (never trained on, and their
        targets never reach the anchor, running mean or topics): the whole
        organ (skill_*) and the net alone (net_*, what replay changes). None
        when fewer than 3 are held out yet."""
        idx = [i for i, h in enumerate(self._buf_h) if h]
        if len(idx) < 3:
            return None
        e_pc = e_net = e_copy = e_mean = 0.0
        for i in idx:
            x, tg = self._buf_c[i], self._buf_t[i]
            ex = self._experts(x)
            e_pc += float(np.linalg.norm(tg - self._predict_full(x, ex)))
            e_net += float(np.linalg.norm(tg - self._from_net(x, ex["net"])))
            e_copy += float(np.linalg.norm(tg - x[: tg.size]))
            if self.ema_target is not None:
                e_mean += float(np.linalg.norm(tg - self.ema_target))
        mean_base = e_mean if self.ema_target is not None else None
        return {"n": len(idx), "skill_copy": _skill(e_pc, e_copy),
                "skill_mean": _skill(e_pc, mean_base),
                "net_copy": _skill(e_net, e_copy), "net_mean": _skill(e_net, mean_base)}

    @staticmethod
    def _worst(sk: dict | None, prefix: str = "skill"):
        if not sk:
            return None
        vals = [v for k, v in sk.items() if k.startswith(prefix) and v is not None]
        return min(vals) if vals else None

    # ---- replay buffer + sleep ----------------------------------------------
    def _remember(self, x, tg, surprise, heldout) -> None:
        self._buf_c.append(x.astype(np.float32))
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
               eta: float | None = None, budget_s: float = REPLAY_BUDGET_S,
               margin: float = REPLAY_MARGIN, seed: int = 0, extra=None) -> dict:
        """Sleep: surprise-prioritised mini-batch replay of the training
        transitions, plus `extra` (cue, target) pairs of real experience
        replayed in sleep (Phase 12-A: consecutive turns and book passages,
        hippocampal sequence replay), time-boxed, rolled back if held-out skill
        drops by more than `margin` (the extra pairs' own held-out tenth judges
        when the live buffer has too few held out). Returns what happened."""
        eta = self.replay_eta if eta is None else float(eta)
        train = [i for i, h in enumerate(self._buf_h) if not h]
        pairs = []
        for c, t in extra or []:
            x, tg = self._aside_input(c), self._vec(t)
            if x is not None and tg is not None and tg.size == self.out_dim:
                pairs.append((x, tg))
        ex_ho = [p for i, p in enumerate(pairs) if self._is_heldout(i)]
        ex_tr = [p for i, p in enumerate(pairs) if not self._is_heldout(i)]
        has_corpus = self.corpus is not None and len(self.corpus["train"]) > 0
        stats = {"transitions": len(train), "heldout": len(self._buf_h) - len(train),
                 "extra": len(ex_tr), "extra_heldout": len(ex_ho),
                 "steps": 0, "rolled_back": False, "before": None, "after": None}
        if len(train) + len(ex_tr) < 2 and not has_corpus:
            return stats
        own_before = self.heldout_skill()
        judge_extra = own_before is None and len(ex_ho) >= 3
        stats["before"] = self._extra_skill(ex_ho) if judge_extra else self._worst(own_before, "net")
        W_bak = [None] + [w.clone() for w in self.W[1:]]
        b_bak = [None] + [bb.clone() for bb in self.b[1:]]
        rng = np.random.default_rng(seed + self.n_seen)
        pool_x = [self._buf_c[i] for i in train] + [x for x, _ in ex_tr]
        pool_t = [self._buf_t[i] for i in train] + [t for _, t in ex_tr]
        own_s = [self._buf_s[i] for i in train]
        fill = float(np.mean(own_s)) if own_s else 1.0
        p = np.asarray(own_s + [fill] * len(ex_tr), dtype=np.float64) + REPLAY_PRIORITY_FLOOR
        p = p / p.sum() if len(p) else p
        size = min(batch, len(pool_x)) if pool_x else 0
        steps = max(1, int(epochs * len(pool_x) / size)) if size else max(1, int(epochs))
        share = self.borrowed_share()
        n_b = (int(round(size * share / (1.0 - share))) if share < 1.0 else size) if size else \
            (batch if has_corpus else 0)
        stats["borrowed_per_step"] = n_b
        n_old = min(size, int(round(size * OLD_SHARE)))       # new with old: some of every batch uniform
        stats["old_per_step"] = self.last_replay_old = n_old
        t0 = time.perf_counter()
        for _ in range(steps):
            pick = list(rng.choice(len(pool_x), size=size - n_old, replace=len(pool_x) < size, p=p)) if size else []
            pick += list(rng.choice(len(pool_x), size=n_old)) if size else []
            cues = [pool_x[k] for k in pick]
            tgts = [pool_t[k] for k in pick]
            if n_b > 0:                              # rehearse borrowed dialogue
                rows = rng.choice(self.corpus["train"], size=n_b)
                cues += list(self._corpus_x(rows))
                tgts += list(self.corpus["E"][self.corpus["t"][rows]].astype(np.float32))
            self.lessons["replay"] = self.lessons.get("replay", 0) + self.learn_batch(cues, tgts, eta)
            stats["steps"] += 1
            if time.perf_counter() - t0 > budget_s:
                break
        stats["after"] = self._extra_skill(ex_ho) if judge_extra else self._worst(self.heldout_skill(), "net")
        if (stats["before"] is not None and stats["after"] is not None
                and stats["after"] < stats["before"] - margin):
            self.W, self.b = W_bak, b_bak
            stats["rolled_back"] = True
            stats["after"] = stats["before"]
        return stats

    # ---- borrowed dialogue: pretraining + rehearsal ---------------------------
    def load_corpus(self, path: str) -> bool:
        """Load a dialogue corpus written by `tools/pc_pretrain.py prepare`.
        Every dialogue is read in BOTH roles: speaker A as the user and B as
        Alpha ((A_i, B_i) -> A_i+1), then the other way round. History is
        rebuilt per dialogue (on demand); context and topic stay empty.
        Once pretraining on this corpus is complete, only a rehearsal-sized
        sample is kept in memory."""
        try:
            with np.load(path, allow_pickle=False) as z:
                E = z["E"]
                seq, off = z["seq"].astype(np.int64), z["offsets"].astype(np.int64)
                ident = str(z["ident"]) if "ident" in z.files else os.path.basename(path)
                model = str(z["model"]) if "model" in z.files else "?"
        except Exception as e:
            log.error("pc corpus load failed (%s): %s", path, e)
            return False
        if E.ndim != 2 or E.shape[1] != self.out_dim:
            log.error("pc corpus %s has width %s, organ predicts %d: ignored",
                      path, E.shape[1:], self.out_dim)
            return False
        if self.cue_dim not in (self.out_dim, 2 * self.out_dim):
            log.error("pc corpus: cue width %d is neither one nor two turns: ignored", self.cue_dim)
            return False
        if self._pre_id != ident:                # a new corpus starts over
            self._pre_id, self._pre_steps, self._pre_complete = ident, 0, False
        cap = REHEARSE_MAX if self._pre_complete else PRETRAIN_MAX
        n_dlg = len(off) - 1
        counts = np.maximum(0, (off[1:] - off[:-1]) - 2)          # transitions, both roles
        keep = np.arange(n_dlg)
        if counts.sum() > cap:                                    # whole dialogues, evenly
            keep = keep[np.arange(n_dlg) % int(np.ceil(counts.sum() / cap)) == 0]
        u, r, t, prev, first, held = [], [], [], [], [], []
        for j in keep:
            turns = seq[off[j]:off[j + 1]]
            ho = ((j * _GOLDEN) % 1.0) < PRETRAIN_HELDOUT
            for role in (0, 1):
                before = -1                      # the previous transition in this role
                for k in range(role, len(turns) - 2, 2):
                    prev.append(before)
                    first.append(before < 0)
                    before = len(u)
                    u.append(turns[k])
                    r.append(turns[k + 1])
                    t.append(turns[k + 2])
                    held.append(ho)
        if not u:
            log.error("pc corpus %s has no 3-turn dialogue: ignored", path)
            return False
        # keep only the utterances these transitions use
        u, r, t = np.asarray(u), np.asarray(r), np.asarray(t)
        used, inv = np.unique(np.concatenate([u, r, t]), return_inverse=True)
        n = len(u)
        held = np.asarray(held, dtype=bool)
        self.corpus = {
            "E": E[used].astype(np.float16), "u": inv[:n], "r": inv[n:2 * n], "t": inv[2 * n:],
            "prev": np.asarray(prev, dtype=np.int64), "first": np.asarray(first, dtype=bool),
            "train": np.flatnonzero(~held), "heldout": np.flatnonzero(held),
            "reply_aware": self.cue_dim == 2 * self.out_dim,
            "ident": ident, "model": model, "path": path,
        }
        log.info("pc corpus %s: %d transitions (%d held out) from %d dialogues, "
                 "%d utterances, model=%s%s", ident, n, int(held.sum()), len(keep), len(used),
                 model, " (rehearsal sample)" if self._pre_complete else "")
        return True

    def _corpus_hist(self, rows) -> np.ndarray:
        """The leaky history of each transition's earlier user turns, exactly
        as `learn` builds it (the first turn copied, later ones blended in),
        summed over the last HIST_WINDOW turns."""
        C = self.corpus
        d = self.history_decay
        h = np.zeros((len(rows), self.out_dim), dtype=np.float32)
        cur = C["prev"][rows]
        w = np.ones(len(rows), dtype=np.float32)
        for _ in range(int(HIST_WINDOW)):
            live = cur >= 0
            if not live.any():
                break
            c = cur[live]
            # a chain's first turn was copied in whole; later ones at (1 - d)
            wt = w[live] * np.where(C["first"][c], 1.0, 1.0 - d)
            h[live] += wt[:, None] * C["E"][C["u"][c]].astype(np.float32)
            w[live] *= d
            nxt = np.full(len(rows), -1, dtype=np.int64)
            nxt[live] = C["prev"][c]
            cur = nxt
        return h

    def _corpus_x(self, rows) -> np.ndarray:
        """Full net inputs for corpus transitions."""
        C = self.corpus
        rows = np.asarray(rows)
        parts = [C["E"][C["u"][rows]].astype(np.float32)]
        if C["reply_aware"]:
            parts.append(C["E"][C["r"][rows]].astype(np.float32))
        if self.hist_dim:
            parts.append(self._corpus_hist(rows))
        extra = self.context_dim + self.n_topics
        if extra:
            parts.append(np.zeros((len(rows), extra), dtype=np.float32))
        return np.concatenate(parts, axis=1)

    def _corpus_t(self, rows) -> np.ndarray:
        return self.corpus["E"][self.corpus["t"][rows]].astype(np.float32)

    @property
    def pretrain_target_steps(self) -> int:
        if self.corpus is None:
            return 0
        return max(1, int(PRETRAIN_EPOCHS * len(self.corpus["train"]) / PRETRAIN_BATCH))

    @property
    def pretrain_done(self) -> bool:
        return (self.corpus is None or self._pre_complete
                or self._pre_steps >= self.pretrain_target_steps)

    def borrowed_share(self) -> float:
        """Share of a replay batch drawn from borrowed dialogue: PRETRAIN_SHARE
        while own history is small, halved by PRETRAIN_HANDOFF own transitions."""
        if self.corpus is None or not len(self.corpus["train"]):
            return 0.0
        own = sum(1 for h in self._buf_h if not h)
        return min(0.95, float(PRETRAIN_SHARE) * PRETRAIN_HANDOFF / (PRETRAIN_HANDOFF + own))

    def corpus_skill(self, n: int = PRETRAIN_EVAL_ROWS) -> dict | None:
        """The net's skill on held-out borrowed transitions, vs copy-last and
        the corpus mean turn. None without a corpus."""
        if self.corpus is None or not len(self.corpus["heldout"]):
            return None
        C = self.corpus
        rows = C["heldout"][np.linspace(0, len(C["heldout"]) - 1,
                                        min(n, len(C["heldout"]))).astype(int)]
        X, T = self._corpus_x(rows), self._corpus_t(rows)
        mean = self._corpus_t(C["train"]).mean(0)
        e_net = e_copy = e_mean = 0.0
        for x, tg in zip(X, T):
            e_net += float(np.linalg.norm(tg - self._from_net(x, self._net_out(x))))
            e_copy += float(np.linalg.norm(tg - x[: self.out_dim]))
            e_mean += float(np.linalg.norm(tg - mean))
        return {"n": len(rows), "skill_copy": _skill(e_net, e_copy),
                "skill_mean": _skill(e_net, e_mean)}

    def _seed_from_corpus(self) -> None:
        """With little own history, the corpus sets the input scaling, the
        mean turn and the anchor blend, so the first own turns land in a
        calibrated space instead of one fit to a handful of turns."""
        if self.n_seen >= PRETRAIN_STATS_UNTIL:
            return
        C = self.corpus
        rows = C["train"][np.linspace(0, len(C["train"]) - 1,
                                      min(5000, len(C["train"]))).astype(int)]
        X, T = self._corpus_x(rows), self._corpus_t(rows)
        if self.standardize:
            self._in_mu = X.mean(0).astype(np.float32)
            self._in_var = np.maximum(X.var(0), VAR_FLOOR * self._var_prior()).astype(np.float32)
        m = T.mean(0).astype(np.float32)
        if self.ema_target is None:
            self.ema_target = m
        D = X[:, : self.out_dim] - m
        # the anchor's least-squares evidence, scaled to its forgetting window
        w = (1.0 - _ANCHOR_DECAY) * len(rows)
        self._a_num = float(np.sum((T - m) * D)) * w / len(rows)
        self._a_den = float(np.sum(D * D)) * w / len(rows)

    def pretrain(self, budget_s: float = PRETRAIN_BUDGET_S, batch: int = PRETRAIN_BATCH,
                 eta: float = PRETRAIN_ETA, margin: float = REPLAY_MARGIN, seed: int = 0) -> dict:
        """Train the net on borrowed dialogue, time-boxed; resumes where it
        stopped until PRETRAIN_EPOCHS passes are done. A chunk is rolled back
        if it lowers the net's skill on the user's OWN held-out turns by more
        than `margin`: other people's conversations must not crowd out theirs."""
        stats = {"corpus": self._pre_id, "steps": 0, "done": self.pretrain_done,
                 "progress": None, "corpus_before": None, "corpus_after": None,
                 "own_before": None, "own_after": None, "rolled_back": False}
        if self.corpus is None or self.pretrain_done:
            return stats
        if self._pre_steps == 0:
            self._seed_from_corpus()
        C = self.corpus
        stats["corpus_before"] = self._worst(self.corpus_skill())
        stats["own_before"] = self._worst(self.heldout_skill(), "net")
        W_bak = [None] + [w.clone() for w in self.W[1:]]
        b_bak = [None] + [bb.clone() for bb in self.b[1:]]
        rng = np.random.default_rng(seed + self._pre_steps)
        steps_before = self._pre_steps
        size = min(batch, len(C["train"]))
        t0 = time.perf_counter()
        while self._pre_steps < self.pretrain_target_steps:
            rows = rng.choice(C["train"], size=size, replace=False)
            self.learn_batch(list(self._corpus_x(rows)), list(self._corpus_t(rows)), eta)
            self._pre_steps += 1
            stats["steps"] += 1
            if time.perf_counter() - t0 > budget_s:
                break
        stats["own_after"] = self._worst(self.heldout_skill(), "net")
        if (stats["own_before"] is not None and stats["own_after"] is not None
                and stats["own_after"] < stats["own_before"] - margin):
            self.W, self.b = W_bak, b_bak
            stats["rolled_back"] = True
            self._pre_steps, stats["steps"] = steps_before, 0     # nothing kept, nothing counted
        stats["corpus_after"] = self._worst(self.corpus_skill())
        if self._pre_steps >= self.pretrain_target_steps:
            self._pre_complete = True
        stats["done"] = self.pretrain_done
        stats["progress"] = round(self._pre_steps / self.pretrain_target_steps, 3)
        return stats

    # ---- persistence ------------------------------------------------------
    def save(self, replay: bool = False):
        """Weights every call (small); the replay buffer only when asked (it is
        saved at sleep and shutdown, not on every turn)."""
        if not self.path:
            return
        try:
            t = self._torch
            tmp = self.path + ".tmp"
            t.save({
                "version": VERSION, "sizes": self.sizes, "layout": self._layout(),
                "eta": self.eta, "gamma": self.gamma, "infer_steps": self.infer_steps,
                "delta": self.delta, "center": self.center, "n_seen": self.n_seen,
                "anchor": (self._a_num, self._a_den),
                "W": [None if w is None else w.detach().to("cpu") for w in self.W],
                "b": [None if bb is None else bb.detach().to("cpu") for bb in self.b],
                "ema_target": self.ema_target, "replay_len": self.replay_len,
                "hist": self._hist, "protos": self._protos[: self._n_protos].copy(),
                "in_mu": self._in_mu, "in_var": self._in_var, "out_var": self._out_var,
                "gate_err": self._gate_err,
                "pretrain": {"corpus": self._pre_id, "steps": self._pre_steps,
                             "complete": self._pre_complete},
                "lessons": dict(self.lessons),
            }, tmp)
            os.replace(tmp, self.path)     # a crash mid-write leaves the old weights whole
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

    def _archive_old(self, version: int, why: str) -> None:
        """Keep an incompatible checkpoint aside instead of overwriting it."""
        try:
            base, ext = os.path.splitext(self.path)
            dst = f"{base}.v{version}{ext}"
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
            version = int(data.get("version", 1))
            if sizes != self.sizes or version < VERSION or data.get("layout") != self._layout():
                # an older (or differently shaped) organ: its weights encode
                # another input space, so they are archived, not reused
                self._archive_old(version, f"checkpoint v{version} sizes={sizes} "
                                           f"layout={data.get('layout')}")
                return
            W = [None if w is None else w.to(self.device) for w in data["W"]]
            b = [None if bb is None else bb.to(self.device) for bb in data["b"]]
            ls = self.layer_sizes
            for l in range(1, len(ls)):
                if tuple(W[l].shape) != (ls[l], ls[l - 1]):
                    raise ValueError("shape mismatch")
            self.W, self.b = W, b
            self.n_seen = int(data.get("n_seen", 0))
            self.lessons.update({k: int(v) for k, v in (data.get("lessons") or {}).items()})
            self._a_num, self._a_den = (float(x) for x in data.get("anchor", (0.0, 0.0)))
            arr = lambda k: (None if data.get(k) is None
                             else np.asarray(data[k], dtype=np.float32))
            self.ema_target = arr("ema_target")
            self._hist = arr("hist")
            protos = arr("protos")
            if protos is not None and protos.size and self.n_topics:
                n = min(len(protos), self.n_topics)
                self._protos[:n] = protos[:n]
                self._n_protos = n
            self._in_mu = arr("in_mu")
            if data.get("in_var") is not None:
                self._in_var = arr("in_var")
            if data.get("out_var") is not None:
                self._out_var = arr("out_var")
            if data.get("gate_err") is not None:
                self._gate_err = np.asarray(data["gate_err"], dtype=np.float64)
            pre = data.get("pretrain") or {}
            self._pre_id, self._pre_steps = pre.get("corpus"), int(pre.get("steps", 0))
            self._pre_complete = bool(pre.get("complete", False))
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
                if tgt.shape[1] != self.out_dim:
                    return
                if cue.shape[1] == self.cue_dim and self.in_dim > self.cue_dim:
                    # an older organ's buffer: no history/context/topic was kept
                    cue = np.pad(cue, ((0, 0), (0, self.in_dim - self.cue_dim)))
                if cue.shape[1] != self.in_dim:
                    return
                self._buf_c = list(cue)
                self._buf_t = list(tgt)
                self._buf_s = [float(s) for s in z["surprise"]]
                self._buf_h = [bool(h) for h in z["heldout"]]
        except Exception as e:
            log.error("pc replay load failed (empty buffer): %s", e)
