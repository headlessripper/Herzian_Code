# Phase 7.1 — Plasticity Proof-of-Concept: Predictive Fast-Weight Associative Memory

**Date:** 2026-09-03
**Status:** Design — approved for spec
**Branch (proposed):** `phase7.1-plasticity`

## 1. Why this phase exists

Every organ Alpha has so far is either **frozen** (the local GGUF language cortex) or **symbolic-Hebbian** (the GraphMemory synapse graph). Nothing in Alpha has a *distributed representation that changes with experience* — no continuously-learning neural substrate. Phase 7 is the introduction of **plasticity**: an organ whose own weights adapt turn-by-turn.

This phase (7.1) is deliberately the **proof-of-concept**, not the final organ. Its job is to answer one question cheaply, in pure numpy on CPU, before we spend a GPU training stack on it:

> **Does a learned plasticity signal actually improve Alpha's affect / RL loop?**

Today the loop is driven by a hardcoded guess: `novelty = 1.0 if not recalled else 0.3`. That is a static heuristic — it never learns, and it is binary. This phase replaces it with a **learned surprise** produced by a plastic organ that predicts the trajectory of the conversation and measures how wrong it was. If that learned signal adapts sensibly (falls when the world becomes predictable, spikes on genuine novelty) and the loop behaves better for it, the concept is proven and the phased roadmap continues.

### Roadmap staging (context — not built here)

This is **Phase 1 of 3** in the plasticity arc, and it is built behind an interface so the later phases swap the organ internals with **zero change to the mind around it**:

- **7.1 (this phase):** Hebbian fast-weight associative memory, numpy/CPU. Validates the coupling; defines the `PredictiveMemory` seam.
- **7.2 (next, the ambitious core):** Predictive Coding network on the GPU (PyTorch/CUDA, the NVIDIA 4060). A hierarchical world-model that predicts sensory/representational input and minimizes prediction error — the same machinery an embodied agent needs.
- **7.3:** Fast-weight / PC net on GPU with batched experience replay for offline consolidation.

The long-term goal is embodiment — Alpha eventually gets a **physical robot body** (the user's reference: "Sonny" from *I, Robot*). Predictive Coding (7.2) is the backbone of embodied control, and a **Vision-Language-Action (VLA) model becomes the right call once there is a body to ground it**. This phase is the first, smallest, reversible step onto that path.

## 2. The plastic organ — `Cognition/plasticity.py` (NEW)

### 2.1 `PredictiveMemory` — the interface (Protocol)

The seam that Phase 7.2's Predictive Coding net will implement. Minimal, representation-agnostic:

```python
class PredictiveMemory(Protocol):
    def predict(self, cue: np.ndarray) -> np.ndarray: ...
    def learn(self, cue: np.ndarray, target: np.ndarray) -> float: ...
    def save(self) -> None: ...
```

- `predict(cue)` → the organ's expected next representation.
- `learn(cue, target)` → updates the organ toward `target` given `cue`, and **returns the surprise** ∈ [0, 1] it felt *before* updating (0 = perfectly predicted, 1 = maximally surprised).
- `save()` → persist weights (no-op allowed).

### 2.2 `FastWeightMemory` — the Hebbian implementation

A single associative weight matrix `W` (shape `dim × dim`, numpy float32), learned online with the delta rule.

- **Lazy sizing:** `W` is `None` until the first vector arrives; its length fixes `dim`. This avoids hard-coding the embedder's dimension (MiniLM = 384) and survives an embedder swap by resetting on dimension mismatch at load time.
- **Predict:** `predict(cue) = W @ cue` (zero vector when `W` is `None`).
- **Surprise (bounded contract):** normalized prediction-error magnitude,
  `surprise = clamp(‖target − pred‖ / ‖target‖, 0, 1)`; when `‖target‖ == 0`, `surprise = 1.0`. Untrained (`W is None`, `pred == 0`) gives `‖target‖/‖target‖ = 1.0` — maximally surprised, correct. This yields a smooth geometric decay (`≈ (1−η)ⁿ`) as a pair repeats, which demonstrates gradual learning more convincingly than a one-shot cosine collapse.
- **Learn (delta rule):** `e = target − predict(cue)`; `W += η · outer(e, cue)` with learning rate `η` (default `0.5`). Return the surprise computed *before* the update.
- **Dynamics that make it a valid PoC:** for a repeated `(cue, target)` pair, `predict(cue)` converges toward `target`, so surprise → 0. For a cue whose association was never learned, prediction is off, so surprise stays high. This monotone decay-on-repetition / spike-on-novelty is exactly what we validate.
- **Stability:** optional weight-norm clip (`‖W‖_F ≤ W_MAX`, default large) so runaway inputs cannot blow up the matrix. Pure numpy, microseconds per turn.
- **Persistence:** `save()`/`load()` a `.npz` (`W`, `dim`, `eta`). Fail-soft: a missing/corrupt/mismatched file starts blank.

Everything is **fail-soft**: any bad input (`None`, empty, NaN, wrong shape) makes `predict` return zeros and `learn` return a sentinel that the caller treats as "no signal," never raising.

## 3. Coupling into the affect / drives loop — `Cognition/workspace.py`

The organ predicts **the next turn's representation from the current turn's**, and its surprise replaces the novelty heuristic.

- **New constructor param:** `GlobalWorkspace(..., predictor: PredictiveMemory | None = None)`. When `None`, behavior is **byte-identical to today** (the heuristic path is untouched).
- **New transient state:** `self._last_cue: np.ndarray | None = None` (set at construction; persists *across* turns within a session — it is the organ's across-turn memory — and is NOT reset per `process`, unlike `_reasoning_choice`).
- **New helper:** `_embed_turn(text) -> np.ndarray | None` — `self.memory.embedder.embed(text)`, fail-soft to `None`.
- **In `_reflect`,** compute the learned surprise once, before the affect/drives blocks:

  ```
  learned_surprise = None
  if self.predictor is not None:
      cue = self._embed_turn(user_text)
      if cue is not None:
          if self._last_cue is not None:
              learned_surprise = self.predictor.learn(self._last_cue, cue)  # predict prev→now, learn
          self._last_cue = cue
  ```

  Then both existing sites use it when available, falling back to the heuristic otherwise:

  ```
  novelty = learned_surprise if learned_surprise is not None else (1.0 if not recalled else 0.3)
  ```

  Applied at **both** workspace.py:374 (affect.update surprise=) and workspace.py:383 (drives.observe). `rpe=_valence(user_text)` and every other argument are unchanged.

- **Narration:** when a learned surprise is used, emit one `thought` via the existing `_say_thought` (e.g. `f"surprise {learned_surprise:.2f}"`) so the adapting signal is *visible* in the UI and the transcript — no new event type, no frontend change. Skipped on the heuristic path (keeps non-predictor turns byte-identical).
- **Save cadence:** the organ persists its weights each turn via `self.predictor.save()` in `_reflect`, guarded fail-soft (a ~590 KB `.npz` write, harmless for a local PoC; a future organ can throttle this).

The turn representation is the **user turn's** embedding (Alpha's input side — "where is this conversation going"). Keeping it to one vector keeps the PoC legible; 7.2 can enrich the representation behind the same seam.

## 4. Brain wiring — `Alpha.py`

In `_init_workspace` (where `reasoning_policy` is already built and passed):

- Construct `predictor = FastWeightMemory(path="alpha_fastweights.npz")` (lazy dim; loads existing weights if present).
- Pass `predictor=predictor` into `GlobalWorkspace(...)`.
- The embedder the workspace uses is the one it already holds via `self.memory.embedder` (MiniLM) — no new embedder is created.

Fail-soft: if construction raises, log and pass `predictor=None` (Alpha runs exactly as today).

`.gitignore`: add `*.npz` (the weight file is generated cognitive state, like the sqlite/json files).

## 5. Validation — proving the concept on the user's machine

Per the user's requirement, **I run the validation live on their computer at the end of the build**, from a **fresh cognitive state**, and there is a dedicated tool to interact-and-evaluate. Two harnesses in `tools/plasticity_probe.py` (NEW):

### 5.1 `python tools/plasticity_probe.py eval` — the rigorous proof (headless, no LLM)

Boots only the real MiniLM embedder + `FastWeightMemory` + the affect coupling (no language model, so it runs in seconds and is deterministic). It:

1. Feeds a **predictable repeated sequence** (the same cue→target pair several times) and records surprise each step → asserts surprise **monotonically decreases** (learning).
2. Injects a **novel turn** → asserts surprise **spikes** relative to the settled baseline.
3. Returns to the learned pattern → asserts surprise **drops again** (retention).
4. Prints the full surprise trajectory and a **PASS/FAIL verdict** against these criteria, plus a side-by-side of what the old static heuristic would have emitted (flat 1.0/0.3) to make the improvement concrete.

This is the artifact that "proves the concept": a static heuristic cannot produce a decaying, novelty-sensitive curve; the plastic organ does.

### 5.2 `python tools/plasticity_probe.py chat` — the faithful live demo (full Brain + LLM)

Boots the **real, complete Brain** (loads the GGUF language cortex on the 4060, memory, affect, drives, the organ) and gives a line-in / structured-out loop. Each turn prints Alpha's reply **and** the internal `{surprise, feeling}` so the adapting signal is observable while actually conversing. I drive a short designed conversation — repeat a theme to watch surprise settle, then pivot to a new topic to watch it jump — demonstrating the learned signal end-to-end in the running mind.

### 5.3 Fresh-run protocol (highest-accuracy validation)

Before the live run I **reset Alpha to a blank cognitive state** so learning starts from zero (no pre-existing `alpha_graph_memory.sqlite`, drives, identity, etc. skewing the signal). Generated cognitive-state files:

```
alpha_autobiography.json   alpha_drives.json   alpha_identity.json
alpha_user_model.json      memory.sqlite       alpha_fastweights.npz
alpha_graph_memory.sqlite (+ -wal, -shm)
```

These are **moved to a timestamped backup in the session scratchpad** (reversible — never hard-deleted), then the run regenerates them fresh. **User config is preserved untouched:** `stt_settings.json`, `tts_settings.json`. I report the surprise trajectory and verdict back to the user.

## 6. Testing — `Cognition/tests/test_plasticity.py` (NEW)

Unit + integration, pure numpy (no LLM), covering:

- **Organ dynamics:** repeated `(cue, target)` → surprise strictly decreases; unseen cue → high surprise; return to learned pair → low surprise again.
- **Bounded contract:** surprise always ∈ [0, 1]; untrained (`W is None`) → prediction is zeros and surprise 1.0.
- **Fail-soft:** `None` / empty / NaN / wrong-shape inputs never raise; dimension-mismatch load resets to blank.
- **Persistence round-trip:** save → load reproduces `W`; corrupt/missing file starts blank.
- **Coupling / fail-soft in workspace:** with `predictor=None`, `_reflect` is byte-identical (heuristic path); with a predictor, the learned surprise flows into `affect.update` / `drives.observe` and a `surprise …` thought is narrated; embedder failure falls back to the heuristic without raising.

Full existing suite (≈300 tests) must stay green — non-predictor construction is unchanged.

## 7. Scope & task breakdown

Three tasks, subagent-driven, two-stage review each:

1. **The organ + interface + tests** — `Cognition/plasticity.py` (`PredictiveMemory` Protocol, `FastWeightMemory`) and its dynamics/fail-soft/persistence tests. Self-contained, no other module touched.
2. **The coupling** — `workspace.py` `predictor` param, `_last_cue`, `_embed_turn`, `_reflect` wiring (both novelty sites), narration, fail-soft; coupling tests. Byte-identical when `predictor=None`.
3. **Wiring + validation harness** — `Alpha.py` construction/pass-through, `.gitignore`, and `tools/plasticity_probe.py` (`eval` + `chat`). Ends with **me running `eval` (and a short `chat`) live from a fresh state and reporting the verdict.**

## 8. Explicit non-goals (YAGNI)

- No GPU, no PyTorch, no CUDA (that is 7.2).
- No change to the language cortex, GraphMemory schema, RL reward, or reasoning gate.
- No multi-layer / hierarchical prediction, no experience replay (7.2 / 7.3).
- No new UI event types or frontend work — surprise rides the existing `thought` stream.
- The organ influences **only** the affect/drives novelty signal; it never gates execution or the LLM.
