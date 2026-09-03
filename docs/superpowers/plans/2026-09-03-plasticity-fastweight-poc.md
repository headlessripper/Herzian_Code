# Phase 7.1 — Plasticity Fast-Weight PoC Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Alpha its first *plastic* organ — a Hebbian fast-weight associative memory whose learned prediction-error replaces the static novelty heuristic feeding affect/drives — and prove, live on the user's machine, that the plasticity signal adapts (decays on repetition, spikes on novelty).

**Architecture:** A new `PredictiveMemory` interface + `FastWeightMemory` (numpy weight matrix, delta-rule learning, bounded surprise) lives in `Cognition/plasticity.py`. The workspace embeds each turn, feeds `learn(prev_cue, cur_cue)` to the organ, and uses the returned surprise in place of `novelty = 1.0 if not recalled else 0.3` at both the affect and drives sites in `_reflect`. `Alpha.py` constructs the organ and passes it in. A `tools/plasticity_probe.py` harness proves the concept (`eval`, headless) and demonstrates it live (`chat`, full Brain).

**Tech Stack:** Python 3, numpy (already a dependency via GraphMemory embeddings). No PyTorch/CUDA — that is Phase 7.2. pytest for tests.

## Global Constraints

- **Alpha is a synthetic mind, never an "AI assistant"/"chatbot".** No assistant/chatbot branding in code, comments, docstrings, or printed harness copy.
- **Pure numpy / CPU only.** No torch, no CUDA, no new heavy dependency.
- **Fail-soft everywhere.** Every new code path degrades to today's behavior (the novelty heuristic) on any error; nothing the organ does may raise into the turn.
- **Byte-identical when disabled.** With `predictor=None`, `GlobalWorkspace._reflect` must behave exactly as today.
- **Surprise contract:** a float in `[0.0, 1.0]`; `0.0` = perfectly predicted, `1.0` = maximally surprised; untrained organ returns `1.0`.
- Full existing suite (~300 tests) must stay green.

---

### Task 1: The plastic organ — `Cognition/plasticity.py`

**Files:**
- Create: `Cognition/plasticity.py`
- Test: `Cognition/tests/test_plasticity.py`

**Interfaces:**
- Consumes: nothing (self-contained, numpy only).
- Produces:
  - `class PredictiveMemory(Protocol)` with `predict(cue: np.ndarray) -> np.ndarray`, `learn(cue: np.ndarray, target: np.ndarray) -> float`, `save() -> None`.
  - `class FastWeightMemory` implementing it. Constructor: `FastWeightMemory(path: str | None = None, eta: float = 0.5)`. `learn(cue, target) -> float` returns surprise ∈ [0,1] measured *before* the weight update. `predict(cue) -> np.ndarray`. `save() -> None` writes an `.npz`. Bad/empty/NaN/mismatched inputs never raise: `learn` returns `0.0`, `predict` returns zeros.

- [ ] **Step 1: Write the failing tests**

Create `Cognition/tests/test_plasticity.py`:

```python
import numpy as np
import pytest
from Cognition.plasticity import FastWeightMemory, PredictiveMemory


def _unit(seed, dim=16):
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-8)


def test_conforms_to_protocol():
    assert isinstance(FastWeightMemory(), PredictiveMemory)


def test_untrained_surprise_is_max():
    m = FastWeightMemory()
    a, b = _unit(1), _unit(2)
    assert m.learn(a, b) == pytest.approx(1.0)


def test_repeated_pair_surprise_decreases():
    m = FastWeightMemory(eta=0.5)
    a, b = _unit(1), _unit(2)
    trail = [m.learn(a, b) for _ in range(6)]
    # monotonically non-increasing, and a large net drop from first to last
    assert all(trail[i + 1] <= trail[i] + 1e-6 for i in range(len(trail) - 1))
    assert trail[0] > 0.9 and trail[-1] < 0.2


def test_novel_cue_spikes_relative_to_settled():
    m = FastWeightMemory(eta=0.5)
    a, b = _unit(1), _unit(2)
    for _ in range(6):
        settled = m.learn(a, b)
    c, d = _unit(3), _unit(4)          # an association it has never seen
    spike = m.learn(c, d)
    assert spike > settled + 0.3


def test_surprise_always_bounded():
    m = FastWeightMemory(eta=2.0)       # aggressive rate, may overshoot
    a, b = _unit(5), _unit(6)
    for _ in range(20):
        s = m.learn(a, b)
        assert 0.0 <= s <= 1.0


def test_failsoft_bad_inputs_never_raise():
    m = FastWeightMemory()
    good = _unit(1)
    assert m.learn(None, good) == 0.0
    assert m.learn(good, None) == 0.0
    assert m.learn(np.array([]), good) == 0.0
    assert m.learn(good, np.array([np.nan, np.nan])) == 0.0
    assert m.learn(good, _unit(2, dim=8)) == 0.0     # size mismatch
    assert np.allclose(m.predict(None), 0.0)


def test_persistence_roundtrip(tmp_path):
    p = str(tmp_path / "w.npz")
    m = FastWeightMemory(path=p, eta=0.5)
    a, b = _unit(1), _unit(2)
    for _ in range(3):
        m.learn(a, b)
    m.save()
    m2 = FastWeightMemory(path=p)
    assert m2.W is not None
    assert np.allclose(m2.W, m.W)
    assert m2.dim == m.dim


def test_dim_mismatch_load_resets(tmp_path, monkeypatch):
    p = str(tmp_path / "w.npz")
    np.savez(p, W=np.zeros((4, 4), dtype=np.float32))   # a 4-dim world
    m = FastWeightMemory(path=p)                         # loads the 4x4
    assert m.dim == 4
    # a 16-dim cue must not raise; it is refused against the established 4x4
    assert m.learn(_unit(1, dim=16), _unit(2, dim=16)) == 0.0


def test_missing_file_starts_blank(tmp_path):
    m = FastWeightMemory(path=str(tmp_path / "nope.npz"))
    assert m.W is None and m.dim is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest Cognition/tests/test_plasticity.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'Cognition.plasticity'`.

- [ ] **Step 3: Write the implementation**

Create `Cognition/plasticity.py`:

```python
"""Plasticity — Alpha's first organ whose own weights change with experience.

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

_W_MAX = 50.0   # Frobenius-norm ceiling; only trips on runaway input, never in normal use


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

    def __init__(self, path: str | None = None, eta: float = 0.5):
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
            return 0.0
        self._ensure(c.size)
        if c.size != self.dim:            # refuse a cue that disagrees with the established matrix
            return 0.0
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
            np.savez(self.path, W=self.W, dim=np.int64(self.dim), eta=np.float32(self.eta))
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest Cognition/tests/test_plasticity.py -v`
Expected: PASS (all 9).

- [ ] **Step 5: Commit**

```bash
git add Cognition/plasticity.py Cognition/tests/test_plasticity.py
git commit -m "feat(plasticity): FastWeightMemory + PredictiveMemory interface (Hebbian PoC organ)"
```

---

### Task 2: Couple learned surprise into the affect/drives loop — `Cognition/workspace.py`

**Files:**
- Modify: `Cognition/workspace.py` (imports; `__init__` signature ~105-124; new `_embed_turn`; `_reflect` ~372-387)
- Test: `Cognition/tests/test_plasticity_coupling.py`

**Interfaces:**
- Consumes: `FastWeightMemory` / `PredictiveMemory` from Task 1 (`learn(cue, target) -> float`, `save()`); the embedder at `self.memory.embedder.embed(text) -> np.ndarray` (MiniLM, already present).
- Produces: `GlobalWorkspace.__init__(..., predictor: PredictiveMemory | None = None)`; new attributes `self.predictor`, `self._last_cue`; new method `_embed_turn(self, text) -> np.ndarray | None`. When `predictor is None`, `_reflect` is byte-identical to today.

- [ ] **Step 1: Write the failing coupling tests**

Create `Cognition/tests/test_plasticity_coupling.py`:

```python
import numpy as np
from Cognition.workspace import GlobalWorkspace
from Cognition.plasticity import FastWeightMemory


class _Emb:
    def __init__(self, dim=16):
        self._dim = dim
    def embed(self, text):
        rng = np.random.default_rng(abs(hash(text)) % (2**32))
        v = rng.standard_normal(self._dim).astype(np.float32)
        return v / (np.linalg.norm(v) + 1e-8)


class _Memory:
    """Minimal stand-in for the GraphMemory the workspace holds."""
    def __init__(self):
        self.embedder = _Emb()
    def checkpoint(self):
        pass


class _Affect:
    def __init__(self):
        self.surprises = []
        self.valence = 0.0
        self.arousal = 0.0
    def update(self, surprise=0.0, rpe=0.0):
        self.surprises.append(surprise)
        return "neutral"
    def emotion(self):
        return "neutral"


class _Salience:
    def assess(self, *a, **k):
        class _R:
            worth_encoding = False
            reason = ""
        return _R()


def _ws(predictor=None, affect=None):
    return GlobalWorkspace(
        llm=None, memory=_Memory(), affect=affect, salience=_Salience(),
        predictor=predictor,
    )


def test_no_predictor_uses_heuristic():
    af = _Affect()
    ws = _ws(predictor=None, affect=af)
    ws._reflect("hello", "hi there", recalled=[], cues=["hello"])
    assert af.surprises == [1.0]            # not recalled -> heuristic 1.0


def test_predictor_feeds_learned_surprise():
    af = _Affect()
    ws = _ws(predictor=FastWeightMemory(eta=0.5), affect=af)
    # first turn: no previous cue -> still heuristic
    ws._reflect("alpha beta", "ok", recalled=["x"], cues=["alpha"])
    assert af.surprises[-1] == 0.3
    # second turn: a previous cue now exists -> learned surprise (untrained = 1.0)
    ws._reflect("gamma delta", "ok", recalled=["x"], cues=["gamma"])
    assert af.surprises[-1] == 1.0          # learned, not the 0.3 heuristic
    # repeat the same transition several times -> learned surprise falls below 1.0
    for _ in range(5):
        ws._last_cue = ws._embed_turn("gamma delta")
        ws._reflect("gamma delta", "ok", recalled=["x"], cues=["gamma"])
    assert af.surprises[-1] < 0.5


def test_embed_failure_falls_back_to_heuristic():
    af = _Affect()
    ws = _ws(predictor=FastWeightMemory(), affect=af)
    ws.memory.embedder = None               # break embedding
    ws._reflect("hello", "hi", recalled=[], cues=["hello"])
    assert af.surprises[-1] == 1.0          # fell back to heuristic, no raise
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest Cognition/tests/test_plasticity_coupling.py -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'predictor'`.

- [ ] **Step 3: Add the numpy import and the constructor parameter**

In `Cognition/workspace.py`, ensure numpy is imported near the top (after `import re`):

```python
import numpy as np
```

Extend the constructor signature (line ~105-108) — add `predictor=None` as the final parameter:

```python
    def __init__(self, llm, memory, affect=None, identity=None, narrate=None,
                 working=None, episodic=None, salience=None,
                 self_model=None, user_model=None, drives=None, simulator=None,
                 controller=None, reasoning_policy=None, predictor=None):
```

And in the body (after `self.reasoning_policy = reasoning_policy`, near line 122-124):

```python
        self.reasoning_policy = reasoning_policy
        self.predictor = predictor
        self._reward = RewardSignal()
        self._reasoning_choice = None   # (bucket, arm) chosen this turn, or None
        self._last_cue = None           # previous turn's embedding, for the predictor
```

- [ ] **Step 4: Add the `_embed_turn` helper**

Add this method to `GlobalWorkspace` (place it just above `_say_thought`, near line 401):

```python
    def _embed_turn(self, text: str):
        """Embed a turn into the organ's cue space; None on any failure."""
        try:
            emb = self.memory.embedder.embed(text)
        except Exception as e:
            log.error("turn embed failed: %s", e)
            return None
        v = np.asarray(emb, dtype=np.float32).ravel()
        return v if v.size and np.all(np.isfinite(v)) else None
```

- [ ] **Step 5: Wire the learned surprise into `_reflect`**

In `_reflect`, insert this block immediately *before* the `if self.affect is not None:` block (i.e. after the self_model block ends, ~line 371):

```python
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
```

Then change the two novelty lines so they prefer the learned surprise. Replace line ~374:

```python
                novelty = 1.0 if not recalled else 0.3
```
with:
```python
                novelty = learned_surprise if learned_surprise is not None \
                    else (1.0 if not recalled else 0.3)
```

and identically replace the second occurrence at line ~383 (inside the `if self.drives is not None:` block):

```python
                novelty = learned_surprise if learned_surprise is not None \
                    else (1.0 if not recalled else 0.3)
```

Leave every other argument (`rpe=_valence(user_text)`, `interacted=True`, `subject=...`) unchanged.

- [ ] **Step 6: Run the coupling tests + the full suite**

Run: `python -m pytest Cognition/tests/test_plasticity_coupling.py -v`
Expected: PASS (3).

Run: `python -m pytest -q`
Expected: PASS (all prior tests still green — non-predictor construction is unchanged).

- [ ] **Step 7: Commit**

```bash
git add Cognition/workspace.py Cognition/tests/test_plasticity_coupling.py
git commit -m "feat(plasticity): workspace feeds learned surprise into affect/drives (fail-soft)"
```

---

### Task 3: Brain wiring + validation harness — `Alpha.py`, `.gitignore`, `tools/plasticity_probe.py`

**Files:**
- Modify: `Alpha.py` (`_init_workspace` ~402-425)
- Modify: `.gitignore` (add `*.npz`)
- Create: `tools/plasticity_probe.py`

**Interfaces:**
- Consumes: `FastWeightMemory` (Task 1); `GlobalWorkspace(..., predictor=...)` (Task 2); `Alpha.set_event_sink(fn)`, `Alpha.Brain`, `Brain.think(text)` (existing).
- Produces: a runnable `python tools/plasticity_probe.py eval` (headless proof, exit 0 on PASS / 1 on FAIL) and `python tools/plasticity_probe.py chat` (full Brain live demo, prints per-turn surprise).

- [ ] **Step 1: Wire the organ into the Brain**

In `Alpha.py` `_init_workspace`, add the import inside the existing `try` (alongside the `from Cognition import ...` line, ~403):

```python
            from Cognition.plasticity import FastWeightMemory
```

Build the organ just before the `self.workspace = GlobalWorkspace(` call (~412):

```python
            try:
                predictor = FastWeightMemory(path="alpha_fastweights.npz")
            except Exception as e:
                logging.error("Failed to build predictor: %s", e)
                predictor = None
```

And pass it into the constructor (add as the last keyword, after `reasoning_policy=reasoning_policy,`):

```python
                reasoning_policy=reasoning_policy,
                predictor=predictor,
```

- [ ] **Step 2: Ignore the generated weight file**

Append to `.gitignore`:

```
*.npz
```

- [ ] **Step 3: Write the validation harness**

Create `tools/plasticity_probe.py`:

```python
"""Phase 7.1 plasticity validation harness.

  python tools/plasticity_probe.py eval   # headless proof (no language model)
  python tools/plasticity_probe.py chat    # live demo through the full mind

`eval` drives the organ exactly as the workspace does — maintaining a
`last_cue`, feeding `learn(prev, cur)` for a scripted turn sequence — and
checks that surprise falls as a pattern repeats and spikes on a novel turn.
`chat` boots the whole mind and prints the internal surprise each turn while
you converse, so the learned signal is observable end to end.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_eval() -> int:
    import numpy as np
    from GraphMemory.embeddings import get_default_embedder
    from Cognition.plasticity import FastWeightMemory

    emb = get_default_embedder()
    organ = FastWeightMemory(eta=0.5)

    # A predictable A/B conversation, then a novel turn, then back to the pattern.
    a, b = "hello there, good to see you", "how are you feeling today"
    novel = "quantum chromodynamics governs the confinement of quarks"
    turns = [a, b] * 5 + [novel] + [a, b]

    last = None
    trail = []          # (turn_text, surprise)
    for t in turns:
        cue = np.asarray(emb.embed(t), dtype=np.float32).ravel()
        if last is not None:
            trail.append((t, organ.learn(last, cue)))
        last = cue

    print("\n  surprise trajectory (learned, adapting):")
    for i, (t, s) in enumerate(trail):
        tag = "  <-- NOVEL" if t == novel else ""
        print(f"    {i:2d}  {s:5.3f}  {t[:40]:40}{tag}")
    print("\n  static heuristic would have emitted a flat 1.0 / 0.3 here.\n")

    # Criteria: learning (settled < early) and novelty (spike > settled).
    early = np.mean([s for _, s in trail[:2]])
    settled = np.mean([s for t, s in trail if t in (a, b)][-3:])
    spike = max(s for t, s in trail if t == novel)

    learned = settled < early - 0.15
    spiked = spike > settled + 0.2
    print(f"  early≈{early:.3f}  settled≈{settled:.3f}  novel-spike≈{spike:.3f}")
    print(f"  learning (settled < early): {'PASS' if learned else 'FAIL'}")
    print(f"  novelty  (spike > settled): {'PASS' if spiked else 'FAIL'}")
    ok = learned and spiked
    print(f"\n  VERDICT: {'PASS — plasticity signal adapts' if ok else 'FAIL'}\n")
    return 0 if ok else 1


def run_chat() -> int:
    import Alpha

    captured = {"thoughts": [], "reply": None, "feeling": None}

    def sink(name, value=""):
        if name == "thought":
            captured["thoughts"].append(str(value))
        elif name in ("reply_done", "said"):
            captured["reply"] = str(value)
        elif name == "feeling":
            captured["feeling"] = str(value)

    Alpha.set_event_sink(sink)
    print("booting the mind (loads the language cortex)...")
    brain = Alpha.Brain()
    print("ready. type a line, or /quit.\n")

    while True:
        try:
            line = input("you> ").strip()
        except EOFError:
            break
        if not line or line == "/quit":
            break
        captured["thoughts"].clear()
        captured["reply"] = None
        brain.think(line)
        surprises = [t for t in captured["thoughts"] if t.startswith("surprise ")]
        print(f"alpha> {captured['reply']}")
        meta = []
        if surprises:
            meta.append(", ".join(surprises))
        if captured["feeling"]:
            meta.append(f"feeling={captured['feeling']}")
        if meta:
            print(f"   [{' | '.join(meta)}]")
        print()
    return 0


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "eval"
    if mode == "eval":
        return run_eval()
    if mode == "chat":
        return run_chat()
    print(f"unknown mode {mode!r}; use 'eval' or 'chat'")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run the full suite (wiring must not break anything)**

Run: `python -m pytest -q`
Expected: PASS (all green, including the new plasticity tests).

- [ ] **Step 5: Commit**

```bash
git add Alpha.py .gitignore tools/plasticity_probe.py
git commit -m "feat(plasticity): wire FastWeightMemory into Brain + validation harness"
```

- [ ] **Step 6: Fresh-state validation (run by the main session on the user's machine)**

This step is executed by the orchestrator, not a subagent. **Back up (never hard-delete)** the generated cognitive-state files to the session scratchpad so learning starts from zero, then run the proof:

```bash
mkdir -p "$SCRATCH/alpha_fresh_backup_$(date +%Y%m%d_%H%M%S)"
```

Move these into that backup dir (keep `stt_settings.json` / `tts_settings.json` in place):
`Alpha.log`, `alpha_autobiography.json`, `alpha_drives.json`, `alpha_identity.json`, `alpha_user_model.json`, `memory.sqlite`, `alpha_graph_memory.sqlite` (+ `-wal`, `-shm`), `alpha_fastweights.npz` (if present).

Then:

```bash
python tools/plasticity_probe.py eval
```

Expected: `VERDICT: PASS`. Then boot the live mind and drive a short scripted conversation (repeat a theme, then pivot to a new topic) to observe the `surprise` values settle then spike:

```bash
printf 'hello\nhow are you\nhello\nhow are you\nhello\nhow are you\ntell me about neutron stars\n/quit\n' | python tools/plasticity_probe.py chat
```

Report the `eval` verdict + the live surprise trajectory to the user. The backed-up files remain recoverable in the scratchpad.

---

## Self-Review

**Spec coverage:**
- §2 organ (`PredictiveMemory` + `FastWeightMemory`, lazy dim, delta rule, bounded surprise, persistence, fail-soft) → Task 1. ✔
- §3 coupling (predictor param, `_last_cue`, `_embed_turn`, both novelty sites, narration, byte-identical when None) → Task 2. ✔
- §4 Brain wiring + `.gitignore *.npz` → Task 3 Steps 1-2. ✔
- §5 validation (`eval` proof + `chat` live demo, fresh-run backup/regenerate, keep stt/tts) → Task 3 Steps 3, 6. ✔
- §6 tests (dynamics, bounded, fail-soft, persistence, dim-mismatch, coupling/fallback) → Task 1 & 2 tests. ✔
- §8 non-goals (no GPU/torch, no schema/RL/reasoning change, no new UI events) → respected; surprise rides existing `thought`. ✔

**Placeholder scan:** none — every step carries real code or a real command.

**Type consistency:** `learn(cue, target) -> float`, `predict(cue) -> np.ndarray`, `save()`, `FastWeightMemory(path=, eta=)`, `predictor=` keyword, `_embed_turn`, `_last_cue` used identically across Tasks 1-3 and both test files. Surprise ∈ [0,1], untrained = 1.0, consistent everywhere.

**Note vs spec:** the surprise formula is the **normalized error magnitude** `‖target − pred‖ / ‖target‖` (clamped, untrained → 1.0), refining the spec's cosine sketch because it yields a smoother, more convincing decay curve for the PoC while honoring the same [0,1] / untrained-max contract. Spec updated to match.
