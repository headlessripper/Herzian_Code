# Phase 7.3 — Semantic Cognition (design)

**Status:** approved in brainstorming 2026-09-04, pending user review of this spec.

**Framing:** Alpha is a **synthetic mind**, not an assistant/chatbot. This constraint
binds all code, comments, docstrings, UI copy, and printed output.

## 1. Goal & context

Alpha's cognitive control layer is a **regex brain**: every faculty that should
*understand* something instead matches hand-tuned word lists or trips a frozen
threshold. Audited offenders (judgments faked as heuristics):

| Faculty | Where | Faked by |
|---|---|---|
| Intent / task recognition | `Cognition/intent.py:40-63` | regex `_PATTERNS`, `_KNOWN_APPS` |
| Reward / RL signal | `Cognition/reward.py:13-23` | 26-word `_POS`/`_NEG` bag |
| Emotion | `Affect/affect.py:39-43` | 9 fixed grid labels |
| Worth remembering | `Cognition/salience.py:15-23` | cue strings, `_HIGH_AROUSAL`, `_SURPRISE_ENCODE=0.5` |
| Facts about the user | `Cognition/user_model.py:40-43` | `_NAME_CUES`/`_FACT_CUES` substrings |
| Memory relevance | `Cognition/memory_engine.py:35-41` | `W_*` fusion + `SEM_FLOOR=0.30` |
| Whether to reason | `Cognition/workspace.py:47,186-207` | `_REASONING_CUES` |
| Curiosity | `Cognition/drives.py:22-47` | `_SPARK_NOVELTY`, `_TRIVIAL` |

Consequences observed live (Briallaes session, 2026-09-04): the user model is
starved (only "Samuel", never the surname or reinforcement); `"what is 2+2-5"`
recalled nothing and was never linked to the earlier matrix problem (no concept
layer, flat cosine below `SEM_FLOOR`); a posed math problem was **never
attempted** (matched no intent regex → routed to chat → deflection loop);
strong profanity scored ~0 reward (not in the word bag).

**This phase replaces the judgment layer with comprehension**, on three moves:
(A) a single model-driven **Appraisal** per turn, (B) a **concept/association
memory** where recall traverses connections between ideas (not just cosine
nearest-neighbour), and (C) **adaptive thresholds** that learn their trip points
from experience. Folded in: the structural bugs that share the same code path
(A1 prompt structure, D11 decode crash, C7 repetition). A one-time **quarantine**
cleanup drops corrupt persisted state.

**Config-vs-judgment line (held):** we replace runtime *judgments* about meaning,
salience, sentiment, relevance, and intent. We keep physics/safety constants —
time constants (`COOLDOWN_*`, half-lives, TTLs), numeric clamps (`_W_MAX`,
`_Z_CLAMP`), server limits, the identity "genome" (naming phonemes, `_CORR`,
`_VALUES`), and the destructive-action veto `intent._DENY` (a guardrail, not a
judgment).

**Deferred to 7.4:** batched **experience-replay consolidation** over the now-clean,
concept-organised corpus. Not in this phase.

**Reused, not invented:** `GraphMemory.recall()` already does cue → vector seeds →
spreading activation → Hebbian co-recall; `remember(mentions=…)` already wires
co-occurring concepts; `set_extractor` is the empty seam "meant to be filled by
Alpha's LLM later." The PC net already produces a learned surprise. MiniLM is
already on the GPU. This phase connects these organs through the appraisal.

## 1b. Problem coverage (complete)

Every problem raised in the diagnosis, with its disposition. "7.3" = fixed this
phase; "7.4" = deferred to consolidation; "ceiling" = bounded by the frozen 8B's
raw capability, not by architecture.

| # | Problem | Disposition |
|---|---|---|
| A1 | Completion-style prompt → fake `User:`/`Alpha:` transcripts, double-bubble, reasoning-leak | **7.3** §6 |
| B2 | Corrupt/hallucinated gists stored, recalled, recited | **7.3** §7 quarantine + appraisal-driven gists |
| B3 | Corrupt autobiography / self_narrative | **7.3** §7 (drop → regenerate) |
| B4 | User model starved (cue-list gated) | **7.3** §5 `salient_facts` |
| B5 | No concept/topic layer | **7.3** §3 |
| B6 | No task classification / carry-forward | **7.3** §2 `task_type`, §3 persistent concept links |
| C5 | Off-topic, broken curiosity follow-up ("aspects of giving") | **7.3** §5 (spark on an appraised concept, not a raw-text token) |
| C6 | Drives saturated at 1.0 (no homeostatic gradient) | **7.3** §5 (homeostasis fix) |
| C7 | Degenerate repetition ("the cosmos… the cosmos…") | **7.3** §6 sampling |
| C8 | Won't attempt / deflection loop | **7.3** §5 for *attempting* the task; correct *solving* of hard proofs = **ceiling** |
| C9 | Assistant-register drift ("how can I assist you") | **7.3** §6 (persona restored to `system`) |
| C10 | Feeling reported as traits, not emotions | **7.3** §6 (self-report from affect state, not personality) |
| D11 | `llama_decode returned -1` on long input | **7.3** §6 budgeting |
| — | Retroactive experience-replay consolidation | **7.4** |

**Honest ceiling:** 7.3 makes Alpha *recognise* a math problem, *link* it to
related problems, *attempt* it via reasoning, and *carry it forward* — it cannot
guarantee the frozen 8B solves an olympiad proof. That gap is a model-power issue
addressed by the larger-model/embodiment arc, not this phase.

## 2. The Appraisal — one comprehension per turn

New module `Cognition/appraisal.py`.

```python
@dataclass
class Appraisal:
    intent: str                 # "chat" | "question" | "problem" | "request" | "self_disclosure"
    task_type: str | None       # e.g. "math", "definition", "planning", None
    concepts: list[str]         # named ideas in this turn (2-8), for the concept graph
    sentiment: float            # -1..1, real read of tone (replaces the reward word-bag)
    emotion: str | None         # a felt label the 8B names (informs, does not override, affect)
    salient_facts: list[str]    # free-form facts about the user worth keeping ("surname is Great")
    worth_remembering: float    # 0..1 encode pressure (fused: 8B judgment + surprise + novelty)
    novelty: float              # 0..1, from the PC-net surprise passed in
    needs_reasoning: bool       # should this turn think before answering
    relevance: float            # 0..1 confidence the recalled context is on-topic
    degraded: bool = False      # True when the 8B call failed and this is embedder-only
```

```python
class Appraiser:
    def __init__(self, llm, embedder, *, timeout_s: float = ...): ...
    def appraise(self, user_text, recalled, history, surprise=None) -> Appraisal: ...
    def concepts_of(self, text) -> list[str]:   # the GraphMemory.set_extractor callable
        return self.appraise(text, [], "").concepts
```

**Engine (embedder-first hybrid):**
- **One bounded 8B `llm.json` call** (low temperature, capped `max_tokens`) returns
  the language fields: `intent, task_type, concepts, sentiment, emotion,
  salient_facts, needs_reasoning`.
- **MiniLM (GPU, already free)** vectorises concepts and computes `relevance`
  against the recalled context.
- **`novelty`** is the PC-net `surprise` passed in; `worth_remembering` fuses the
  8B judgment, `novelty`, and `relevance`.

**Fail-soft (hard requirement):** any error/timeout/parse failure yields a
`degraded=True` Appraisal built from embedder + surprise only (`concepts=[]`,
`sentiment=0.0`, `intent="chat"`, `task_type=None`, `needs_reasoning` from the
existing heuristic, `worth_remembering` from `novelty`). A turn never breaks
because appraisal failed.

**Latency budget (accepted):** one extra CPU 8B pass per turn (the "think" step
roughly doubles; the reply stream is unchanged). Mitigations: bounded
`max_tokens`, and the reply pass is unaffected.

## 3. Concept & association memory

The appraisal fills the long-empty extractor seam and the conversational recall
path routes through the associative graph.

- **Encoding:** on an encoded turn, call
  `memory.remember(text, mentions=appraisal.concepts, valence=…, arousal=…)`.
  This already reinforces co-occurring concept edges (`co_occurs`, Hebbian —
  fire together, wire together).
- **Semantic seeding:** for each newly-created concept, add up to `k`
  `relate(concept, "similar_to", neighbour)` edges to its top embedder-cosine
  neighbours among existing concepts, so spreading activation can cross a
  semantic gap even before co-occurrence is observed. `k` and the cosine floor
  for seeding are bounded constants (config, not judgment).
- **Recall:** conversational recall routes through `GraphMemory.recall(query)`,
  returning ranked `RecalledConcept`s (with `activation`) plus attached
  observations. Relevance is **activation strength gated by an adaptive
  threshold** (§4), replacing the flat `SEM_FLOOR` cosine cutoff. This is what
  links `2+2-5 → arithmetic → math → {matrix problem}` and lets unrelated ideas
  discussed together surface each other later.
- **Extractor wiring:** `memory.set_extractor(appraiser.concepts_of)` so any path
  that stores text populates concepts consistently.
- **`memory_engine` — retired as a recall path (user decision, 2026-09-04).**
  Concept-spread recall (`GraphMemory.recall`) becomes the **single** conversational
  retrieval path. The flat `SEM_FLOOR` cosine gate and flat-cosine-primary
  retrieval are removed. The parts the fusion did well — **recency and
  emotional-congruence re-ranking** — are absorbed as a secondary sort over the
  observations associative recall returns (rank by activation, then re-rank by
  recency + emotional congruence). No dual path to maintain. Cold start is safe:
  `recall()`'s vector-seed step already finds nearest concepts by cosine before
  spreading, so a sparse concept graph degrades gracefully.

**Bounds:** cap concepts per turn (≤8) and semantic-seed edges per concept; the
existing `decay()` prunes unused synapses so the graph does not explode.

## 4. Adaptive thresholds

New module `Cognition/adaptive.py`.

```python
class AdaptiveThreshold:
    def __init__(self, name, initial, lo, hi, lr=...): ...
    @property
    def value(self) -> float: ...
    def observe(self, sample: float, useful: bool) -> None:   # nudge toward the useful/not boundary
    def to_dict(self)/from_dict(...): ...                     # persisted in alpha_thresholds.json
```

Update rule: each threshold tracks samples that landed above/below it and whether
they proved **useful**, and moves slowly (bounded `lr`) toward the value that best
separates useful from not. The frozen constant becomes the **initial value and
prior**; `lo`/`hi` are hard safety bounds; unreadable state falls back to
`initial`. Fail-soft throughout.

Gates that learn this phase:
- **Encode threshold** (`worth_remembering` cutoff). "Useful" is a
  **predictive-usefulness** signal, grounded in memory neuroscience rather than
  raw recall count (recall conflates with usefulness — you can recall junk). A
  stored memory earns its keep when it fuses three signals: (1) it is retrieved
  **while relevant** (high `appraisal.relevance` when it surfaces, not merely
  retrieved); (2) its presence **coincides with reduced prediction error** on the
  following turn (the PC-net surprise drops — the memory helped Alpha predict);
  and (3) it carried an **emotional/reward tag at encode** (arousal + |sentiment|
  — the amygdala-tagging prior). Memories stored but never relevantly retrieved
  and never surprise-reducing push the threshold up; emotionally-tagged,
  prediction-improving memories pull it down.
- **Recall-relevance threshold** (activation cutoff, replacing `SEM_FLOOR`).
  Useful signal: the appraisal's `relevance` read of what was actually recalled.
- **Reasoning gate.** Extend the existing 6.7 learned two-arm policy to consume
  the **real** reward (§5 sentiment-based), instead of the coarse prior.

Honest limitation: these learning signals are weak and noisy; slow `lr` + bounds
+ the constant prior keep them stable. This is directional adaptation, not
optimisation.

## 5. Retiring the judgment heuristics

Each gate stops deciding and **reads the appraisal**, behind an injectable seam.

| Gate | Now reads |
|---|---|
| `salience.assess` | `worth_remembering` (+ adaptive encode threshold), `emotion` |
| `user_model.note` | `salient_facts` (free-form, no cue list) |
| `reward.text_valence` | `sentiment` (real tone) |
| `intent.classify` | `intent` + `task_type`; **`InhibitionControl._DENY` veto stays** as a hard safety guardrail over any proposed action |
| `workspace._should_reason` | `needs_reasoning` + the learned policy (§4) |
| memory relevance | activation + adaptive recall threshold (§3/§4) |
| `drives` curiosity spark (`_SPARK_NOVELTY`/`_TRIVIAL`) | sparks on an **appraised concept** + `novelty`, not a token grabbed from raw text (fixes the broken off-topic follow-up); drive levels get a **homeostasis fix** so they decay toward baseline instead of saturating at 1.0 |

**Task attempting:** because `task_type` is recognised (e.g. `"math"`,
`"problem"`), a posed problem routes to the reasoning path and is **attempted**,
instead of matching no regex and deflecting.

**Injectable seam:** `GlobalWorkspace(appraiser=None)` (and the gates given no
appraisal) fall back to today's heuristics **byte-identically**, preserving the
~346-test suite and allowing a clean task-by-task transition (same discipline as
the `predictor=None` invariant).

## 6. Structural fixes folded in (same code path)

- **A1 — chat-native prompting.** Rewrite `_respond` and `self_initiate` to use
  real chat roles: persona + conversation rules + current feeling as the
  `system` message; recalled/appraisal context as system context; working
  history as alternating `user`/`assistant` messages; the latest user text as the
  final `user` message. **Remove the trailing `"Alpha:"`** and pass
  `stop=["User:", "\n" + name + ":", …]`. Eliminates the fabricated
  `User:`/`Briallaes:` transcripts, the double-bubble from `self_initiate`, and
  the `"Your reasoning so far…"` leak (reasoning goes into system context, not the
  user blob).
- **D11 — prompt budgeting.** Cap assembled prompt tokens against `n_ctx`,
  truncating history oldest-first and clipping oversized pastes, so
  `llama_decode` never overflows (`self_initiate failed: llama_decode returned -1`).
- **C7 — sampling.** Thread `repeat_penalty`/`top_p`/`top_k` through
  `LLMRunner/llm.py` `chat`/`chat_stream` with sane defaults to reduce degenerate
  repetition ("the cosmos… the cosmos… the cosmos").
- **C9 — assistant-drift.** A1 restores the persona + conversation rules to the
  `system` message (today they are buried under the giant user blob), so Alpha
  speaks as itself, not "how can I assist you." No new mechanism — a consequence
  of correct chat-role prompting.
- **C10 — feeling self-report.** When the appraisal `intent`/`task_type` is a
  question about Alpha's own feelings, the answer is drawn from the **affect
  state** (valence/arousal → `_GRID` label) and the appraised `emotion`, not from
  personality traits. A small `system` hint on those turns; affect dynamics
  unchanged.

## 7. Quarantine cleanup (one-time, reversible)

A tool under `tools/` that: backs up all state files; detects corrupt persisted
text (garbage `alpha_autobiography.json` chapters, `alpha_identity.json`
`self_narrative`, and unreadable stored gists) via a simple readability/entropy
check; **drops** the corrupt fields (they regenerate under the new appraisal) while
**keeping** valid entities/relations/observations. Briallaes survives; the garbage
does not. Backup path reported; nothing deleted irreversibly.

## 8. Data flow (per turn)

```
perceive(user_text)
  appraisal = appraiser.appraise(user_text, recalled_prev, history, surprise)   # 1 bounded 8B call + embedder
  learned_surprise = predictor.learn(last_cue, cue)                             # PC net (unchanged)
  recalled = memory.recall(user_text) via spreading activation                  # concept-aware
  if salience(worth_remembering, adaptive) -> memory.remember(mentions=appraisal.concepts, …)
  user_model.note(appraisal.salient_facts)
  reward = RewardSignal.evaluate(appraisal.sentiment, confidence)               # real tone -> RL/affect
  reply = _respond(...) with needs_reasoning gate + chat-native prompt          # attempts tasks
  adaptive thresholds.observe(...) from this turn's outcomes
```

## 9. Back-compat & invariants

- `appraiser=None` / gates without an appraisal → **byte-identical** to pre-7.3.
- `intent._DENY` destructive-action veto intact.
- Existing suite stays green each task; new tests added (§ below).
- All Python via `.venv/Scripts/python.exe`. Never `git add -A`. Lazy/optional
  imports; fail-soft everywhere.

## 10. Validation (live, on the user's machine, from a fresh state — standing rule)

I run it and report the verdict. Prove:
1. A posed math problem is **attempted** (routed to reasoning), not deflected.
2. `"what is 2+2-5"` **recalls the earlier math** via concept spread.
3. `"my surname is Great"` is **captured and reused** (user model no longer starved).
4. Profanity/frustration reads as **negative sentiment** (real reward).
5. Replies contain **no fabricated `User:`/`Alpha:`/name labels** and no double-bubble.

## 11. Non-goals

- No experience-replay consolidation (7.4).
- No LLM weight training; the 8B stays frozen and CPU-bound.
- No new large model; the hybrid uses the existing 8B + MiniLM.
- `Affect._GRID` label lookup stays (fed a real appraised valence).
- Emotion never lies: appraisal `emotion` informs, it does not overwrite the
  affect dynamics.

## 12. Risks & mitigations

- **Latency** (extra CPU pass): bounded `max_tokens`, reply stream unaffected,
  fail-soft skips it under load.
- **Appraisal hallucination:** strict JSON, field validation, `degraded` fallback,
  adaptive thresholds bounded so a bad appraisal can't run away.
- **Concept explosion:** per-turn caps + `decay()` pruning.
- **Adaptive instability:** slow `lr`, hard bounds, constant prior.
- **Behavioural regression risk:** the injectable seam + byte-identical fallback
  keep every step reversible and testable.

## 13. Task decomposition (for the plan)

1. `Appraiser` + `Appraisal` (mocked-LLM tests, fail-soft, hybrid fields).
2. Chat-native prompt rewrite (A1: persona/rules/feeling → `system`, real
   user/assistant history, no trailing `"Alpha:"`, `stop` tokens; C9/C10 as
   consequences) + budgeting (D11) + sampling (C7).
3. Wire appraisal into the gates behind the injectable seam (salience, user_model,
   reward, intent/task routing, reasoning, **drives curiosity spark + homeostasis
   fix**); byte-identical fallback tests.
4. Concept/association recall: extractor wiring, `remember(mentions=…)`, semantic
   seeding, concept-spread recall as the **single** conversational path; retire the
   flat `SEM_FLOOR` path, absorbing recency + emotional-congruence re-ranking.
5. Adaptive thresholds (`adaptive.py`) + the three learning gates, incl. the
   **predictive-usefulness** encode signal (relevance + PC-surprise drop +
   encode-time emotional tag).
6. Quarantine cleanup tool (backup, detect, drop, keep) + tests.
7. Integration in `Alpha.py._init_workspace`; live validation (§10).
```
