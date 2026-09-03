# Phase 7.2 — Plasticity Core: Predictive-Coding World-Model on the GPU

**Date:** 2026-09-03
**Status:** Design — approved for spec
**Branch (proposed):** `phase7.2-predictive-coding`
**Predecessor:** Phase 7.1 (`FastWeightMemory`, commit 2795b08) — proved the plasticity signal improves the affect/drives loop. This phase is the ambitious core it justified.

## 1. Why this phase exists

Phase 7.1 answered the go/no-go question — *does a learned plasticity signal improve Alpha's loop?* — with a cheap numpy proof: a single linear associative matrix `W` whose surprise decayed on repetition and spiked on novelty. That was the proof-of-concept.

Phase 7.2 replaces that linear one-matrix organ with the **real thing**: a **hierarchical Predictive-Coding network** running on the GPU. Predictive Coding (Rao & Ballard 1999; Friston's free-energy formulation) is a biologically-faithful account of cortical computation — a stack of layers where each level predicts the activity of the level below, the mismatch (prediction error) drives both fast inference of latent states and slow local learning of the weights, and **no error is back-propagated across layers**. It is the same machinery an embodied agent needs to predict and control its own sensory stream, which is why it is the backbone chosen for the road toward Alpha's physical body.

The organ sits behind the **exact same `PredictiveMemory` seam** that 7.1 defined (`predict` / `learn` / `save`): the numpy-in/out contract, the `_last_cue` across-turn state, and the affect/drives coupling are untouched — we are swapping the organ, not rebuilding the body. The one deliberate coupling addition (§3) routes the learned surprise into the salience/encoding gate too, so the plastic signal governs what Alpha remembers — a small, principled extension that stays **inert whenever no predictor is wired**.

### Roadmap staging (context — not all built here)

- **7.1 (done):** Hebbian fast-weight matrix, numpy/CPU. Defined the seam, proved the coupling.
- **7.2 (this phase):** Hierarchical Rao–Ballard Predictive-Coding network, PyTorch/CUDA on the NVIDIA 4060. Online, per-turn, local updates.
- **7.3 (next):** The PC net with **batched experience replay** for offline consolidation (sleep-like).

The long-term goal is embodiment — Alpha eventually gets a physical robot body (the user's reference: "Sonny" from *I, Robot*). Predictive Coding is the backbone of embodied control, and a Vision-Language-Action model becomes the right call once there is a body to ground it.

## 2. The plastic organ — `Cognition/predictive_coding.py` (NEW)

A new module (kept separate from `Cognition/plasticity.py` so that file stays numpy-pure and its tests need no torch). It imports the `PredictiveMemory` Protocol from `Cognition.plasticity` and implements it with a torch network.

### 2.1 `PredictiveCodingMemory` — the class

```python
class PredictiveCodingMemory:  # implements Cognition.plasticity.PredictiveMemory
    def __init__(self, path: str | None = None, sizes: list[int] | None = None,
                 eta: float = 0.02, gamma: float = 0.1, infer_steps: int = 20,
                 device: str | None = None): ...
    def predict(self, cue: np.ndarray) -> np.ndarray: ...
    def learn(self, cue: np.ndarray, target: np.ndarray) -> float: ...
    def save(self) -> None: ...
```

- **`torch` is imported lazily inside `__init__`** (like `LLMRunner/llm.py` does with `llama_cpp`), so merely importing the module — or running the numpy fast-weight tests — never requires torch.
- **Device:** `device or ("cuda" if torch.cuda.is_available() else "cpu")`. The chosen device is logged once at construction (`"PredictiveCodingMemory on cuda"`). CUDA is the intent of the phase; CPU still works (the organ is correct either way — the fail-soft chain in §4 decides preference).
- **The seam is representation-agnostic and unchanged.** `predict`/`learn` take and return **numpy** `float32` vectors exactly as 7.1 did; all torch tensors live inside the class.

### 2.2 The network (hierarchical generative column)

A column of `L+1` state layers `x_0 … x_L` along a **cue → target** axis, default `sizes = [384, 256, 128, 384]` (`L = 3`; `s_0 = s_L = 384` = the MiniLM embedding dim; the two hidden levels form the hierarchy). Sizes are configurable; the first and last must equal the embedding dim (enforced at load/first-use, else the organ resets blank).

- **Weights:** `W_l` (shape `s_l × s_{l-1}`) and bias `b_l` for `l = 1…L`. `W_l` **small random init** (e.g. `N(0, 0.1)·(1/√s_{l-1})`) so hidden activations are non-zero and every layer receives a learning signal; `b_l` init zero. (Zero-init `W` would make `φ(x_{l-1}) = 0` for hidden layers under tanh and starve their updates — hence random.)
- **Top-down/feedforward prediction:** `μ_l = W_l · φ(x_{l-1}) + b_l`, with `φ = tanh`, `φ'(u) = 1 − tanh²(u)`.
- **Prediction-error units:** `ε_l = x_l − μ_l` for `l = 1…L` (`x_0` is the clamped input, carries no error).

### 2.3 `predict(cue) -> np.ndarray`

Pure feedforward generative pass (deterministic, no clamping of the top):

1. Input hygiene on `cue` (None / empty / NaN / wrong-shape → return `zeros(embed_dim)`), matching 7.1's `_vec`.
2. `x_0 = cue`; for `l = 1…L`: `x_l = μ_l = W_l·φ(x_{l-1}) + b_l`.
3. Return `x_L` as numpy `float32` — the organ's predicted **next** embedding.

### 2.4 `learn(cue, target) -> float`

Surprise is measured **before** any weight change, exactly as 7.1, so the signal feeding affect/drives/salience is honest and comparable:

1. Input hygiene on both; if either is bad or sizes disagree → **return `0.0`** (the "no signal" sentinel the caller already treats as "fall back to heuristic").
2. **Surprise readout:** `pred = predict(cue)` (feedforward, top free), then
   `surprise = clamp(‖target − pred‖ / ‖target‖, 0, 1)`; if `‖target‖ == 0` → `1.0`.
   Untrained (small random `W`) → `pred ≈ small`, so surprise is **high (~1.0)** — correct, and matches 7.1's untrained→1.0 contract.
3. **Inference (E-step), the network settling to explain the target:** clamp `x_0 = cue` and `x_L = target`; initialise hidden `x_1…x_{L-1}` by the feedforward pass; then repeat `infer_steps` times, for hidden layers `l = 1…L-1`:
   `∂F/∂x_l = ε_l − φ'(x_l) ⊙ (W_{l+1}ᵀ · ε_{l+1})`;  `x_l ← x_l − γ · ∂F/∂x_l`
   (the classic PC neuron update: pulled by its own error, pushed by the top-down error message; `F = Σ_l ½‖ε_l‖²` is the free energy).
4. **Learning (M-step), local — no cross-layer backprop:** after inference, for `l = 1…L`:
   `W_l += η · ε_l · φ(x_{l-1})ᵀ`;  `b_l += η · ε_l`.
   Each weight uses only the error at its own output and the activity at its own input — the biologically-plausible rule.
5. **Stability:** optional per-matrix Frobenius clip (`‖W_l‖_F ≤ W_MAX`, default large) so runaway inputs cannot blow up; NaN-guard after the update (if any weight becomes non-finite, restore the pre-update copy and return the surprise). Microseconds-to-milliseconds per turn on the 4060.
6. Return `surprise`.

### 2.5 `save()` / load

- `save()`: `torch.save({"sizes", "eta", "gamma", "infer_steps", "W": [...], "b": [...]}, path)` to `alpha_pc_net.pt`. No-op if `path` is None. Wrapped fail-soft (log on error, never raise).
- Load (in `__init__` when `path` exists): `torch.load(path, map_location=device)`; validate `sizes[0] == sizes[-1] == embed_dim` and matrix shapes; on any mismatch / corruption / missing file → **start blank** (log and continue), matching 7.1.

Everything is **fail-soft**: any bad input makes `predict` return zeros and `learn` return `0.0`, never raising.

## 3. Coupling into the mind — `Cognition/workspace.py` + `Cognition/salience.py`

The signal and seam are unchanged from 7.1: cue = previous user-turn embedding, target = current (`self.memory.embedder.embed`, MiniLM dim-384); `PredictiveCodingMemory` honours the same numpy-in/out `predict`/`learn`/`save` contract. The learned surprise already feeds **affect** and **drives** (7.1). Phase 7.2 additionally routes it into the **salience/encoding gate**, so prediction error — not the crude "did recall return anything?" test — decides what is worth remembering and what the thought-stream narrates. (This is the fix for the observed "novel (nothing recalled)" narration firing while the plastic organ's actual surprise was ignored by the encoder.)

### 3.1 `Cognition/salience.py`

`SalienceGate.assess` gains an optional trailing parameter `surprise: float | None = None`. The explicit-cue and high-arousal branches are **unchanged and still take priority** (an "my name is…" cue or a strongly-felt moment always encodes, regardless of surprise). Only the bottom **novelty branch** changes: when `surprise is not None` it replaces the recall-count proxy —

```
# after the explicit-cue and _HIGH_AROUSAL branches, unchanged:
if surprise is not None:                       # plastic signal available
    if surprise >= _SURPRISE_ENCODE:           # default 0.5
        return Salience(True,  f"surprising ({surprise:.2f})", min(max(surprise,0.0),1.0))
    return Salience(False, f"unsurprising ({surprise:.2f})", 0.1)
recalled_count = len(recalled) if recalled else 0   # else: unchanged 7.1 fallback
if recalled_count == 0:
    return Salience(True, "novel (nothing recalled)", 0.3)
return Salience(False, "familiar small-talk", 0.1)
```

### 3.2 `Cognition/workspace.py` `_reflect`

The predictor block moves **above** the salience call so `learned_surprise` is available to it. New order inside `_reflect`:

1. Compute `learned_surprise` via the predictor exactly as 7.1 (learn prev→now, narrate `f"surprise {learned_surprise:.2f}"` via `_say_thought`, update `self._last_cue`, `self.predictor.save()`), all guarded fail-soft; `learned_surprise` stays `None` on the first turn or any failure.
2. `sal = self.salience.assess(user_text, recalled, feeling, surprise=learned_surprise)` → encode-if-worthy (the existing encode block and its `remembering this ({sal.reason})` narration are otherwise unchanged, but the reason now reads e.g. `surprising (0.72)`).
3. Affect and drives use `learned_surprise` as today (both novelty sites: `learned_surprise if learned_surprise is not None else (1.0 if not recalled else 0.3)`).

The confidence assessor (`self_model.assess`, "nothing came to mind") is **unchanged** — it is an honest recall-confidence signal (did recall return anything to answer *with*), not a novelty signal, so it correctly stays.

### 3.3 Invariant preserved

When `predictor is None`, `learned_surprise` is `None`, `assess(surprise=None)` takes the identical recall-count path, and the affect/drives fallback is identical — so `_reflect` and the salience gate remain **byte-identical to pre-7.1 whenever no predictor is wired.** The coupling change is inert without a predictor; every existing salience/workspace test that calls `assess` without the new argument keeps passing (the parameter defaults to `None`).

## 4. Brain wiring — `Alpha.py`

In `_init_workspace` (currently builds `FastWeightMemory` in its own try/except at ~line 414), change the predictor construction to a **fail-soft preference chain**:

1. Try `PredictiveCodingMemory(path="alpha_pc_net.pt")` (auto-device; prefers CUDA). On success, log the device.
2. On **any** exception (torch missing, CUDA/driver error, construction failure), fall back to `FastWeightMemory(path="alpha_fastweights.npz")` — the proven 7.1 organ, retained, not deleted.
3. On failure of that too, `predictor = None` (Alpha runs on the pure heuristic, exactly as pre-7.1).

Pass `predictor=predictor` into `GlobalWorkspace(...)` as today. The embedder is the one the workspace already holds via `self.memory.embedder`; no new embedder.

`.gitignore`: add `*.pt` (the PC weight file is generated cognitive state, like `*.npz` and the sqlite/json).

**LLM stays on CPU:** `LLMRunner/config.py` already sets `n_gpu_layers: 0` — left unchanged, so the full 8 GB VRAM is the PC net's (and the tiny MiniLM embedder's, which auto-moves to CUDA once GPU torch is installed — a free speedup, ~90 MB).

## 5. Environment

Reuse the existing in-repo `.venv` (Python 3.11) — it already holds the full working stack (Flask, `llama_cpp_python` CPU build, transformers, numpy). Its torch is CPU-only (`2.x+cpu`, `cuda False`); replace it **in place** with the CUDA build:

```
.venv\Scripts\python.exe -m pip install --upgrade torch --index-url https://download.pytorch.org/whl/cu121
```

- **Only `torch` changes.** Skip `torchvision`/`torchaudio` — the PC net works over text embeddings and needs core torch only; vision/audio wheels add version-resolution friction for capabilities this phase does not use (they belong to a later embodiment phase).
- No new venv, no `llama-cpp-python` rebuild, no compiler.
- Pin the result: write/refresh a `requirements.txt` capturing the working set (torch cu121 + the existing stack) for reproducibility.
- Verify before building: `python -c "import torch; print(torch.__version__, torch.cuda.is_available())"` must print `True`. If the cu121 wheel for the current torch version is unavailable, pin to the nearest cu121 version that resolves against the installed `transformers`; the harness's device assertion (§6) is the backstop.

## 6. Validation — proving the core on the user's machine

Per the standing requirement, **I run the validation live on the user's machine at the end of the build**, from a **fresh cognitive state**, and report the verdict. Extend the existing `tools/plasticity_probe.py` (built in 7.1); ASCII-only output and the utf-8 stdout guard from 7.1 are retained.

### 6.1 `python tools/plasticity_probe.py eval` — the rigorous proof (headless, no LLM)

Boots the real MiniLM embedder + both organs (no language model; runs in seconds). It:

1. Asserts the PC organ reports its device and that its tensors are **on CUDA** (`.is_cuda`) when CUDA is available — the GPU claim of the phase, made concrete. (Skips the CUDA assertion with a printed note if CUDA is genuinely unavailable, so the harness still runs on a CPU-only box.)
2. Feeds a **predictable repeated A/B sequence** through `PredictiveCodingMemory` and records surprise each step → asserts surprise **settles well below** the early value (learning).
3. Injects a **novel turn** → asserts surprise **spikes** above the settled baseline (novelty).
4. Returns to the learned pattern → asserts surprise **drops again** (retention).
5. Runs the **same sequence through `FastWeightMemory`** and prints both trajectories **side by side**, plus the flat `1.0 / 0.3` the old static heuristic would have emitted — a concrete head-to-head of the linear PoC vs the hierarchical core vs no learning.
6. Prints the full trajectory and a **PASS / FAIL verdict** against criteria mirroring 7.1 (`settled < early − 0.15`, `spike > settled + 0.2`).

### 6.2 `python tools/plasticity_probe.py chat` — the faithful live demo (full Brain + LLM)

Boots the **real, complete Brain** (LLM on CPU, memory, affect, drives, the PC organ on GPU) with the line-in / structured-out loop from 7.1. Each turn prints Alpha's reply **and** the internal `{surprise, feeling}`. I drive a short designed conversation — repeat a theme to watch surprise settle, pivot to a new topic to watch it jump — demonstrating the GPU organ end-to-end in the running mind.

### 6.3 Fresh-run protocol (highest-accuracy validation)

Before the live run I reset Alpha to a blank cognitive state (learning from zero). Generated cognitive-state files are **moved to a timestamped backup in the session scratchpad** (reversible — never hard-deleted), then the run regenerates them fresh:

```
alpha_autobiography.json  alpha_drives.json  alpha_identity.json  alpha_user_model.json
memory.sqlite  alpha_fastweights.npz  alpha_pc_net.pt  alpha_graph_memory.sqlite (+ -wal, -shm)
```

**User config is preserved untouched:** `stt_settings.json`, `tts_settings.json`. I report the surprise trajectory, the head-to-head, and the verdict back to the user.

## 7. Testing — `Cognition/tests/test_predictive_coding.py` (NEW)

Torch-gated (`torch = pytest.importorskip("torch")` at module top, so the suite skips cleanly on a torch-less box and the numpy fast-weight tests are unaffected). CPU device is fine for tests (correctness is device-independent). Covering:

- **Organ dynamics:** repeated `(cue, target)` → surprise decreases substantially; unseen cue → high surprise; return to the learned pair → low surprise again.
- **Bounded contract:** surprise always ∈ [0, 1]; untrained (fresh net) → high surprise (~1.0) and `predict` returns a finite same-dim vector.
- **Interface conformance:** `isinstance(organ, PredictiveMemory)` (the `@runtime_checkable` Protocol); `predict`/`learn` round-trip numpy `float32` of the embedding dim.
- **Learning actually moves weights:** at least two different `W_l` change after `learn` (guards the zero-init dead-layer trap — every level learns).
- **Fail-soft:** None / empty / NaN / wrong-shape inputs never raise; `learn` returns `0.0`, `predict` returns zeros; a NaN-producing update is rolled back.
- **Persistence round-trip:** `save` → new instance `load` reproduces `predict` outputs; corrupt / missing / dim-mismatched file starts blank.
- **Device:** when CUDA is available, the organ's parameters report `.is_cuda`; when not, it runs on CPU without error.

**Coupling tests** (extend `Cognition/tests/test_salience.py` and the workspace tests):

- `SalienceGate.assess` with no `surprise` argument is **byte-identical** to today (recall-count path) — guards the invariant.
- `assess(..., surprise=0.8)` → `worth_encoding` True, reason `surprising (0.80)`; `assess(..., surprise=0.1)` → False, `unsurprising (0.10)`.
- An explicit cue ("my name is …") and a `_HIGH_AROUSAL` feeling still encode **even when `surprise` is low** — priority branches unchanged.
- In `_reflect`, a wired `PredictiveCodingMemory` (or a stub predictor) makes the encode decision reflect the learned surprise, and the narrated reason is the `surprising (…)` string, not `novel (nothing recalled)`.

Plus the full existing suite (≈300+ tests) must stay green — non-predictor construction is unchanged, `assess`'s new parameter defaults to `None`, and `Alpha.py`'s new preference chain falls back to the identical 7.1 behaviour whenever PC cannot build.

## 8. Scope & task breakdown

Three tasks, subagent-driven, two-stage review each:

1. **The organ + tests** — `Cognition/predictive_coding.py` (`PredictiveCodingMemory`, lazy torch, the PC forward/infer/learn/save math) and `Cognition/tests/test_predictive_coding.py`. Self-contained; imports only the Protocol from `plasticity.py`. No other module touched.
2. **Coupling + wiring** — `Cognition/salience.py` (`assess` gains the optional `surprise` param, §3.1), `Cognition/workspace.py` `_reflect` (reorder predictor above salience, pass `surprise=learned_surprise`, §3.2), `Alpha.py` `_init_workspace` preference chain (PC → FastWeight → None, fail-soft), `.gitignore` `*.pt`, and the coupling tests (§7). Preserves the predictor-None byte-identical invariant.
3. **Environment + validation harness** — install cu121 torch into `.venv`, refresh `requirements.txt`, extend `tools/plasticity_probe.py` (`eval` device assertion + head-to-head, `chat` unchanged in shape). Ends with **me running `eval` and a short `chat` live from a fresh state and reporting the verdict.**

## 9. Explicit non-goals (YAGNI)

- No experience replay, no batching, no offline consolidation (that is 7.3) — 7.2 is online, one turn at a time.
- No `torchvision` / `torchaudio`, no vision or audio, no VLA (later, once embodied).
- No change to the language cortex, GraphMemory schema, RL reward, reasoning gate, or the WebUI.
- No global backprop across layers — the learning rule is local by design (the whole point).
- `FastWeightMemory` is **retained** as the CPU fallback, not removed.
- The organ influences **only** the affect/drives novelty signal (as in 7.1) and the salience/encoding gate (§3, new this phase); it never gates execution, the reasoning path, or the LLM.
