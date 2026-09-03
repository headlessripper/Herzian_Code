# Phase 7.2 — Predictive-Coding World-Model on the GPU: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace Alpha's Phase 7.1 linear fast-weight organ with a hierarchical Rao–Ballard predictive-coding network on the GPU, behind the same `PredictiveMemory` seam, and route its learned surprise into the salience/encoding gate.

**Architecture:** A new torch module `Cognition/predictive_coding.py` implements `PredictiveCodingMemory` — a generative column (default `384→256→128→384`) with top-down predictions, iterative inference (E-step), and **local error-driven weight updates (M-step), no cross-layer backprop**. It honours the existing `predict`/`learn`/`save` contract (numpy in/out, surprise ∈ [0,1]), so `workspace.py`'s coupling is reused. `Alpha.py` prefers it over `FastWeightMemory` with a fail-soft chain. The learned surprise additionally gates `SalienceGate.assess`.

**Tech Stack:** Python 3.11, PyTorch (CUDA cu121), numpy. The existing MiniLM embedder supplies the 384-d vectors. The LLM stays on CPU.

## Global Constraints

- **Alpha is a synthetic mind, never an "AI assistant"/chatbot.** No assistant/chatbot branding in any code, comment, docstring, or printed string.
- **All Python commands run through the venv:** `.venv/Scripts/python.exe` (Windows). Never the global interpreter. Tests: `.venv/Scripts/python.exe -m pytest`.
- **Never `git add -A`/`git add .`.** The working tree carries the user's unrelated uncommitted changes (`UI_Assets/*`, `WebUI/static/app.{css,js}`, `WebUI/templates/index.html`). Stage only the exact files each step names.
- **`torch` is imported lazily** (inside `PredictiveCodingMemory.__init__`), like `LLMRunner/llm.py` imports `llama_cpp`. Importing the module must not require torch.
- **Fail-soft everywhere:** bad input never raises; `predict` returns zeros, `learn` returns `0.0`.
- **The predictor-None invariant is sacred:** with no predictor wired, `workspace._reflect` and `SalienceGate.assess` must be byte-identical to today. `assess`'s new `surprise` parameter defaults to `None`.
- **`FastWeightMemory` is retained** as the CPU fallback — do not delete or modify it.
- Surprise contract matches 7.1 exactly: `clamp(‖target − pred‖/‖target‖, 0, 1)`, `‖target‖==0 → 1.0`, untrained → high.

---

### Task 1: The predictive-coding organ + tests

**Files:**
- Create: `Cognition/predictive_coding.py`
- Test: `Cognition/tests/test_predictive_coding.py`

**Interfaces:**
- Consumes: `Cognition.plasticity.PredictiveMemory` (the `@runtime_checkable` Protocol — `predict(cue)->np.ndarray`, `learn(cue,target)->float`, `save()->None`).
- Produces: `class PredictiveCodingMemory` with `__init__(self, path=None, sizes=None, eta=0.2, gamma=0.2, infer_steps=20, device=None)`, plus `predict`/`learn`/`save`, and public attributes `.device` (str), `.sizes` (list[int]), `.W` (list; `W[1..L]` are torch tensors), `.b` (list; `b[1..L]` torch tensors). Later tasks rely on `PredictiveCodingMemory(path="alpha_pc_net.pt")` and `.device`.

This task is self-contained: it touches no other module and imports only the Protocol from `plasticity.py`. Tests run on CPU torch (already in the venv), so they pass before the cu121 upgrade in Task 3.

- [ ] **Step 1: Write the failing tests**

Create `Cognition/tests/test_predictive_coding.py`:

```python
import numpy as np
import pytest

torch = pytest.importorskip("torch")  # skip cleanly where torch is absent

from Cognition.plasticity import PredictiveMemory
from Cognition.predictive_coding import PredictiveCodingMemory


def _unit(seed, dim=384):
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-8)


def _organ(**kw):
    kw.setdefault("device", "cpu")     # deterministic, portable
    return PredictiveCodingMemory(**kw)


def test_conforms_to_protocol():
    assert isinstance(_organ(), PredictiveMemory)


def test_predict_returns_finite_same_dim_vector():
    m = _organ()
    out = m.predict(_unit(1))
    assert out.shape == (384,)
    assert np.all(np.isfinite(out))


def test_untrained_surprise_is_high():
    m = _organ()
    s = m.learn(_unit(1), _unit(2))
    assert 0.7 <= s <= 1.0


def test_repeated_pair_surprise_drops_substantially():
    m = _organ(eta=0.3)
    a, b = _unit(1), _unit(2)
    trail = [m.learn(a, b) for _ in range(25)]
    assert trail[0] > 0.7
    assert trail[-1] < trail[0] - 0.3   # clear learning
    assert trail[-1] < 0.5


def test_novel_cue_spikes_relative_to_settled():
    m = _organ(eta=0.3)
    a, b = _unit(1), _unit(2)
    settled = 1.0
    for _ in range(25):
        settled = m.learn(a, b)
    spike = m.learn(_unit(3), _unit(4))   # never-seen association
    assert spike > settled + 0.2


def test_surprise_always_bounded():
    m = _organ(eta=1.0)                    # aggressive, may overshoot
    a, b = _unit(5), _unit(6)
    for _ in range(30):
        s = m.learn(a, b)
        assert 0.0 <= s <= 1.0


def test_learning_moves_multiple_layers():
    m = _organ(eta=0.3)
    before = [w.clone() for w in m.W[1:]]
    for _ in range(5):
        m.learn(_unit(1), _unit(2))
    changed = sum(1 for w0, w1 in zip(before, m.W[1:])
                  if not torch.allclose(w0, w1))
    assert changed >= 2               # guards the zero-init dead-layer trap


def test_failsoft_bad_inputs_never_raise():
    m = _organ()
    good = _unit(1)
    assert m.learn(None, good) == 0.0
    assert m.learn(good, None) == 0.0
    assert m.learn(np.array([]), good) == 0.0
    assert m.learn(good, np.array([np.nan] * 384)) == 0.0
    assert m.learn(good, _unit(2, dim=8)) == 0.0      # size mismatch
    assert np.allclose(m.predict(None), 0.0)


def test_persistence_roundtrip(tmp_path):
    p = str(tmp_path / "pc.pt")
    m = _organ(path=p, eta=0.3)
    a, b = _unit(1), _unit(2)
    for _ in range(5):
        m.learn(a, b)
    m.save()
    cue = _unit(7)
    expected = m.predict(cue)
    m2 = _organ(path=p)
    assert np.allclose(m2.predict(cue), expected, atol=1e-5)


def test_missing_file_starts_blank_and_usable(tmp_path):
    m = _organ(path=str(tmp_path / "nope.pt"))
    assert m.W[1] is not None                 # freshly initialised, not None
    assert np.all(np.isfinite(m.predict(_unit(1))))


def test_corrupt_file_starts_blank(tmp_path):
    p = tmp_path / "bad.pt"
    p.write_bytes(b"not a torch file")
    m = _organ(path=str(p))                    # must not raise
    assert m.W[1] is not None


def test_device_reported():
    m = _organ()
    assert m.device in ("cpu", "cuda")
    if torch.cuda.is_available():
        cm = PredictiveCodingMemory()          # default device
        assert cm.W[1].is_cuda
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_predictive_coding.py -q`
Expected: FAIL / collection error — `Cognition.predictive_coding` does not exist yet.

- [ ] **Step 3: Implement `PredictiveCodingMemory`**

Create `Cognition/predictive_coding.py`:

```python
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
            data = t.load(self.path, map_location=self.device)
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_predictive_coding.py -q`
Expected: PASS (all tests). If `test_repeated_pair_surprise_drops_substantially` is marginal, that is a genuine failure to investigate — do not weaken the assertion; verify the inference/update math against §2.4 of the spec.

- [ ] **Step 5: Confirm the module imports without torch loaded eagerly**

Run: `.venv/Scripts/python.exe -c "import Cognition.predictive_coding as m; print('module import OK, no torch needed'); print(hasattr(m, 'PredictiveCodingMemory'))"`
Expected: prints OK and `True` (import must not fail even though torch isn't touched until construction).

- [ ] **Step 6: Commit**

```bash
git add Cognition/predictive_coding.py Cognition/tests/test_predictive_coding.py
git commit -m "feat(plasticity): PredictiveCodingMemory — hierarchical Rao-Ballard PC organ (torch)"
```

---

### Task 2: Couple the learned surprise into salience + wire the organ into the Brain

**Files:**
- Modify: `Cognition/salience.py` (add optional `surprise` param to `assess`)
- Modify: `Cognition/workspace.py:344-411` (`_reflect`: move predictor block above salience, pass `surprise=`)
- Modify: `Alpha.py:404,413-417` (`_init_workspace`: PC → FastWeight → None preference chain)
- Modify: `.gitignore` (add `*.pt`)
- Test: `Cognition/tests/test_salience.py` (extend), `Cognition/tests/test_workspace_plasticity_coupling.py` (new)

**Interfaces:**
- Consumes: `PredictiveCodingMemory(path=...)` and `.device` from Task 1; the existing `PredictiveMemory` seam.
- Produces: `SalienceGate.assess(user_text, recalled, feeling=None, surprise=None)`; a `_reflect` that computes `learned_surprise` before salience and passes it in.

**Preserve the predictor-None invariant** (Global Constraints): every change must be inert when no predictor is wired and when `assess` is called without `surprise`.

- [ ] **Step 1: Write the failing salience tests**

Append to `Cognition/tests/test_salience.py`:

```python
def test_no_surprise_arg_is_unchanged_recall_path():
    g = SalienceGate()
    # nothing recalled, no surprise arg -> the old "novel (nothing recalled)" path
    s = g.assess("tell me about quantum tunnelling", recalled=[], feeling="calm")
    assert s.worth_encoding and s.reason == "novel (nothing recalled)"
    # familiar with recall, no surprise arg -> not encoded
    s2 = g.assess("how are you doing today", recalled=["greeting"], feeling="calm")
    assert not s2.worth_encoding


def test_high_surprise_encodes_with_surprising_reason():
    g = SalienceGate()
    s = g.assess("some ordinary sentence here", recalled=["x"], feeling="calm", surprise=0.8)
    assert s.worth_encoding
    assert s.reason == "surprising (0.80)"


def test_low_surprise_does_not_encode():
    g = SalienceGate()
    s = g.assess("some ordinary sentence here", recalled=[], feeling="calm", surprise=0.1)
    assert not s.worth_encoding
    assert s.reason == "unsurprising (0.10)"


def test_explicit_cue_wins_over_low_surprise():
    g = SalienceGate()
    s = g.assess("my name is Nate", recalled=[], feeling="calm", surprise=0.05)
    assert s.worth_encoding and s.reason.startswith("explicit cue")


def test_high_arousal_wins_over_low_surprise():
    g = SalienceGate()
    s = g.assess("the launch window slipped once more", recalled=["launch"],
                 feeling="distressed", surprise=0.05)
    assert s.worth_encoding and s.reason.startswith("high arousal")
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_salience.py -q`
Expected: the new tests FAIL (`assess` has no `surprise` kwarg).

- [ ] **Step 3: Add the `surprise` branch to `SalienceGate`**

In `Cognition/salience.py`, add the constant after `_HIGH_AROUSAL`:

```python
_SURPRISE_ENCODE = 0.5   # learned prediction-error at/above this is worth encoding
```

Replace the `assess` method with:

```python
    def assess(self, user_text: str, recalled, feeling: str | None = None,
               surprise: float | None = None) -> Salience:
        text = (user_text or "").strip().lower()
        if len(text.split()) < self.min_words:
            return Salience(False, "too short", 0.0)

        for cue in _MEMORY_CUES:
            if cue in text:
                return Salience(True, f"explicit cue: {cue}", 0.6)

        if feeling and feeling.lower() in _HIGH_AROUSAL:
            return Salience(True, f"high arousal: {feeling}", 1.0)

        if surprise is not None:                       # learned plastic signal
            if surprise >= _SURPRISE_ENCODE:
                return Salience(True, f"surprising ({surprise:.2f})",
                                min(max(surprise, 0.0), 1.0))
            return Salience(False, f"unsurprising ({surprise:.2f})", 0.1)

        recalled_count = len(recalled) if recalled else 0   # 7.1 fallback
        if recalled_count == 0:
            return Salience(True, "novel (nothing recalled)", 0.3)

        return Salience(False, "familiar small-talk", 0.1)
```

- [ ] **Step 4: Run salience tests to verify pass**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_salience.py -q`
Expected: PASS (old + new).

- [ ] **Step 5: Write the failing coupling test**

Create `Cognition/tests/test_workspace_plasticity_coupling.py`:

```python
"""The learned surprise must gate salience/encoding through _reflect, and the
whole coupling must stay inert when no predictor is wired."""
from Cognition.workspace import GlobalWorkspace


class _StubPredictor:
    """A PredictiveMemory stub returning a fixed surprise."""
    def __init__(self, surprise):
        self._s = surprise
        self.saved = 0
    def predict(self, cue):
        return cue
    def learn(self, cue, target):
        return self._s
    def save(self):
        self.saved += 1


class _RecordingSalience:
    def __init__(self):
        self.calls = []
    def assess(self, user_text, recalled, feeling=None, surprise=None):
        self.calls.append(surprise)
        from Cognition.salience import SalienceGate
        return SalienceGate().assess(user_text, recalled, feeling, surprise=surprise)


def _ws(predictor=None, salience=None):
    # Construct with only the pieces _reflect's plastic path needs; everything
    # else stays None so the other _reflect blocks no-op.
    ws = GlobalWorkspace.__new__(GlobalWorkspace)
    ws.salience = salience or _RecordingSalience()
    ws.predictor = predictor
    ws._last_cue = None
    ws.affect = None
    ws.drives = None
    ws.user_model = None
    ws.self_model = None
    ws.reasoning_policy = None
    ws._reasoning_choice = None
    ws.episodic = None
    ws.memory = None
    ws.narrate = lambda *a, **k: None
    # _embed_turn returns a deterministic non-None vector so learn() is reached
    import numpy as np
    ws._embed_turn = lambda text: np.ones(4, dtype=np.float32)
    return ws


def test_learned_surprise_reaches_salience_from_second_turn():
    sal = _RecordingSalience()
    ws = _ws(predictor=_StubPredictor(0.9), salience=sal)
    ws._reflect("first turn here", "reply", recalled=[], cues=[])   # sets _last_cue
    ws._reflect("second turn here", "reply", recalled=[], cues=[])  # learns -> surprise
    assert sal.calls[0] is None      # turn 1: no prior cue, heuristic path
    assert sal.calls[1] == 0.9       # turn 2: learned surprise flows in


def test_no_predictor_passes_none_surprise():
    sal = _RecordingSalience()
    ws = _ws(predictor=None, salience=sal)
    ws._reflect("a turn of words", "reply", recalled=[], cues=[])
    assert sal.calls == [None]       # inert: heuristic path preserved
```

- [ ] **Step 6: Run to verify it fails**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace_plasticity_coupling.py -q`
Expected: FAIL — `_reflect` currently calls `salience.assess` without `surprise=` and computes the predictor block *after* salience.

- [ ] **Step 7: Reorder `_reflect` and pass surprise into salience**

In `Cognition/workspace.py`, `_reflect` (currently lines 344–411). Replace the block from `feeling = self._feeling()` down through the end of the `drives` block with the version below — the **only** logical changes are: (1) the predictor block moves to the top, (2) `assess(...)` gains `surprise=learned_surprise`. The affect/drives blocks are unchanged in content and still reference `learned_surprise`.

```python
        feeling = self._feeling()

        # Plastic organ first: predict prev->now, learn, surface the surprise.
        # Runs before salience so the learned signal can gate encoding.
        learned_surprise = None
        if self.predictor is not None:
            try:
                cue = self._embed_turn(user_text)
                if cue is not None:
                    if self._last_cue is not None:
                        learned_surprise = self.predictor.learn(self._last_cue, cue)
                        self._say_thought(f"surprise {learned_surprise:.2f}")
                    self._last_cue = cue
                    try:
                        self.predictor.save()
                    except Exception:
                        pass
            except Exception as e:
                log.error("predictor step failed: %s", e)
                learned_surprise = None

        try:
            sal = self.salience.assess(user_text, recalled, feeling,
                                       surprise=learned_surprise)
        except Exception as e:
            log.error("salience failed: %s", e)
            sal = None
        if sal is not None and sal.worth_encoding and reply != _FAILED_REPLY:
            try:
                val = getattr(self.affect, "valence", None) if self.affect is not None else None
                aro = getattr(self.affect, "arousal", None) if self.affect is not None else None
                self.episodic.encode(user_text, reply, feeling, mentions=cues,
                                     valence=val, arousal=aro,
                                     gist=self._gist(user_text, reply, feeling))
                self.memory.checkpoint()
                self._say_thought(f"remembering this ({sal.reason})")
            except Exception as e:
                log.error("encode failed: %s", e)

        if self.user_model is not None:
            try:
                self.user_model.note(user_text)
            except Exception as e:
                log.error("user model note failed: %s", e)
        if self.self_model is not None:
            try:
                self.self_model.record(self.self_model.assess(recalled, feeling))
            except Exception as e:
                log.error("self model record failed: %s", e)

        if self.affect is not None:
            try:
                novelty = learned_surprise if learned_surprise is not None \
                    else (1.0 if not recalled else 0.3)
                new_feeling = self.affect.update(surprise=novelty,
                                                 rpe=_valence(user_text))
                self.narrate("feeling", new_feeling)
            except Exception as e:
                log.error("affect update failed: %s", e)

        if self.drives is not None:
            try:
                novelty = learned_surprise if learned_surprise is not None \
                    else (1.0 if not recalled else 0.3)
                subject = cues[0] if cues else ""
                self.drives.observe(novelty, interacted=True, subject=subject)
            except Exception as e:
                log.error("drives observe failed: %s", e)
```

Leave the `reasoning_policy` block that follows (currently line 412+) exactly as-is. Confirm the old predictor block (old lines 376–391) is now gone from its former position (it moved up) — it must appear only once.

- [ ] **Step 8: Run the coupling test + the existing workspace suite**

Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_workspace_plasticity_coupling.py Cognition/tests/ -q -k "workspace or salience or plasticity or reflect or drives"`
Expected: PASS. Investigate any regression before proceeding.

- [ ] **Step 9: Wire the preference chain into `Alpha.py`**

In `Alpha.py`, `_init_workspace`. Keep the existing import at line 404 (`from Cognition.plasticity import FastWeightMemory`). Replace the current predictor try/except (lines 413–417):

```python
            try:
                predictor = FastWeightMemory(path="alpha_fastweights.npz")
            except Exception as e:
                logging.error("Failed to build predictor: %s", e)
                predictor = None
```

with the fail-soft preference chain:

```python
            try:
                from Cognition.predictive_coding import PredictiveCodingMemory
                predictor = PredictiveCodingMemory(path="alpha_pc_net.pt")
            except Exception as e:
                logging.error("PredictiveCoding unavailable (%s); using FastWeightMemory", e)
                try:
                    predictor = FastWeightMemory(path="alpha_fastweights.npz")
                except Exception as e2:
                    logging.error("Failed to build predictor: %s", e2)
                    predictor = None
```

- [ ] **Step 10: Add `*.pt` to `.gitignore`**

In `.gitignore`, add a line `*.pt` next to the existing `*.npz` line (the PC weight file is generated cognitive state).

- [ ] **Step 11: Verify the Brain boots with the PC organ and full suite is green**

Run: `.venv/Scripts/python.exe -c "import Alpha; b = Alpha.Brain(); ws = b.workspace; print('predictor:', type(ws.predictor).__name__, '| device:', getattr(ws.predictor, 'device', 'n/a'))"`
Expected: prints `predictor: PredictiveCodingMemory | device: cpu` (or `cuda` after Task 3). If it prints `FastWeightMemory`, the fallback fired — read the logged reason and fix before continuing.

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: the full suite passes at the same level as before (~328 passed; the pre-existing `LLMRunner/tests/test_llm_live.py` live-LLM item may be deselected/skipped as it is today — that is not a regression).

- [ ] **Step 12: Commit**

```bash
git add Cognition/salience.py Cognition/workspace.py Alpha.py .gitignore Cognition/tests/test_salience.py Cognition/tests/test_workspace_plasticity_coupling.py
git commit -m "feat(plasticity): prefer PC organ + gate salience/encoding on learned surprise"
```

---

### Task 3: GPU environment + validation harness

**Files:**
- Modify: the `.venv` (install cu121 torch); create/refresh `requirements.txt`
- Modify: `tools/plasticity_probe.py` (`eval`: PC organ, device assertion, PC-vs-FastWeight head-to-head; update module docstring to 7.2)

**Interfaces:**
- Consumes: `PredictiveCodingMemory` (Task 1), the wired Brain (Task 2), the existing `GraphMemory.embeddings.get_default_embedder` and `FastWeightMemory`.
- Produces: `python tools/plasticity_probe.py eval` (headless proof + head-to-head + GPU assertion) and `chat` (unchanged in shape). This task ends with the controller (me) running both live from a fresh state.

- [ ] **Step 1: Install the CUDA build of torch into the venv**

Run: `.venv/Scripts/python.exe -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cu121`
(Only `torch` — not torchvision/torchaudio.) If the resolver cannot find a cu121 wheel for the current torch version, pin to the newest cu121 version that still imports alongside the installed `transformers` (e.g. `torch==2.5.1`), and record the exact version used.

- [ ] **Step 2: Verify CUDA is live**

Run: `.venv/Scripts/python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'no-cuda')"`
Expected: prints a `+cu121` version, `True`, and `NVIDIA GeForce RTX 4060 ...`. If `False`, stop and report — do not proceed to validation on CPU silently.

- [ ] **Step 3: Confirm the organ lands on the GPU and Task 1 tests still pass on CUDA torch**

Run: `.venv/Scripts/python.exe -c "from Cognition.predictive_coding import PredictiveCodingMemory as P; m=P(); print('device', m.device, '| W1 on cuda:', m.W[1].is_cuda)"`
Expected: `device cuda | W1 on cuda: True`.
Run: `.venv/Scripts/python.exe -m pytest Cognition/tests/test_predictive_coding.py -q`
Expected: PASS (now exercises the CUDA path, including `test_device_reported`).

- [ ] **Step 4: Freeze the environment**

Run: `.venv/Scripts/python.exe -m pip freeze > requirements.txt`
Then confirm the torch line shows the cu121 build.

- [ ] **Step 5: Update the `eval` harness — device assertion + head-to-head**

In `tools/plasticity_probe.py`: update the module docstring's "Phase 7.1" to "Phase 7.2" and its wording to mention the predictive-coding organ. Replace `run_eval` with:

```python
def run_eval() -> int:
    import numpy as np
    from GraphMemory.embeddings import get_default_embedder
    from Cognition.plasticity import FastWeightMemory
    from Cognition.predictive_coding import PredictiveCodingMemory

    emb = get_default_embedder()
    pc = PredictiveCodingMemory()          # GPU when available
    fw = FastWeightMemory(eta=0.5)         # the 7.1 organ, for comparison

    print(f"\n  predictive-coding organ on: {pc.device}")
    try:
        import torch
        if torch.cuda.is_available():
            assert pc.W[1].is_cuda, "PC weights not on CUDA despite availability"
            print("  CUDA assertion: PASS (weights on GPU)")
        else:
            print("  CUDA not available - PC running on CPU (assertion skipped)")
    except Exception as e:
        print(f"  CUDA check note: {e}")

    a, b = "hello there, good to see you", "how are you feeling today"
    novel = "quantum chromodynamics governs the confinement of quarks"
    turns = [a, b] * 6 + [novel] + [a, b]

    def drive(organ):
        last, trail = None, []
        for tx in turns:
            cue = np.asarray(emb.embed(tx), dtype=np.float32).ravel()
            if last is not None:
                trail.append((tx, organ.learn(last, cue)))
            last = cue
        return trail

    pc_trail = drive(pc)
    fw_trail = drive(fw)

    print("\n  surprise trajectory (PC vs FastWeight):")
    print(f"    {'#':>2}  {'PC':>6}  {'FW':>6}  turn")
    for i, ((tx, ps), (_, fs)) in enumerate(zip(pc_trail, fw_trail)):
        tag = "  <-- NOVEL" if tx == novel else ""
        print(f"    {i:2d}  {ps:6.3f}  {fs:6.3f}  {tx[:34]:34}{tag}")
    print("\n  static heuristic would have emitted a flat 1.0 / 0.3 here.\n")

    def verdict(trail, label):
        early = np.mean([s for _, s in trail[:2]])
        settled = np.mean([s for t, s in trail if t in (a, b)][-3:])
        spike = max(s for t, s in trail if t == novel)
        learned = settled < early - 0.15
        spiked = spike > settled + 0.2
        print(f"  [{label}] early~{early:.3f} settled~{settled:.3f} spike~{spike:.3f} "
              f"| learning {'PASS' if learned else 'FAIL'} | novelty {'PASS' if spiked else 'FAIL'}")
        return learned and spiked

    pc_ok = verdict(pc_trail, "PC")
    verdict(fw_trail, "FW")
    print(f"\n  VERDICT: {'PASS - GPU predictive-coding organ adapts' if pc_ok else 'FAIL'}\n")
    return 0 if pc_ok else 1
```

Leave `run_chat` and `main` as they are (chat already boots `Alpha.Brain()`, which now builds the PC organ).

- [ ] **Step 6: Run the eval harness (redirect the embedder's progress bar)**

Run: `.venv/Scripts/python.exe tools/plasticity_probe.py eval 2>/dev/null`
Expected: the CUDA assertion prints PASS; the PC column decays as the pattern repeats and spikes on the NOVEL row; final `VERDICT: PASS`. If the PC `learning` criterion is marginal (slow convergence), raising the organ's default `eta` (e.g. 0.2 → 0.3) in `Cognition/predictive_coding.py` is the sanctioned tuning knob — re-run Task 1 tests after any such change.

- [ ] **Step 7: Commit**

```bash
git add tools/plasticity_probe.py requirements.txt
git commit -m "feat(plasticity): GPU env (cu121 torch) + eval harness device assertion & PC/FW head-to-head"
```

- [ ] **Step 8: Controller-run live validation from a fresh cognitive state**

This step is performed by the controller (me), not a subagent. Per the standing requirement:
1. Back up the generated cognitive-state files to a timestamped folder in the session scratchpad (reversible — never hard-deleted): `alpha_autobiography.json`, `alpha_drives.json`, `alpha_identity.json`, `alpha_user_model.json`, `memory.sqlite`, `alpha_fastweights.npz`, `alpha_pc_net.pt`, `alpha_graph_memory.sqlite` (+ `-wal`, `-shm`). Preserve `stt_settings.json` / `tts_settings.json`.
2. Run `eval` from the fresh state and capture the trajectory + verdict.
3. Run a short `chat` — repeat a theme to watch PC surprise settle, then pivot topics to watch it spike — capturing reply + `{surprise, feeling}` per turn.
4. Report the head-to-head, the trajectories, and the PASS/FAIL verdict to the user.

---

## Notes for the executor

- Model selection: Task 1 is transcription-plus-testing of provided code with subtle numerics — a standard/mid model. Task 2 is multi-file integration touching `_reflect` ordering — standard model. Task 3 is env + harness — standard model; the live validation (Step 8) is the controller's.
- The pre-existing `LLMRunner/tests/test_llm_live.py::test_extractor_populates_graph` live-LLM test is a known unrelated item; its status is unchanged by this work and is not a regression.
- Every commit stages only its named files. Confirm `git status --short` still shows the user's `UI_Assets/*` and `WebUI/*` changes untouched after each commit.
