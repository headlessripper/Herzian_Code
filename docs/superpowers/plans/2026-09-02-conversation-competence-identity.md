# Conversational Competence + Identity Sanity (Phase 6.5a) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Alpha speak like a person and obey the person in front of it — stop verbatim persona recitation, elevate the current-turn instruction, bound the personality generator so it is never a caricature, tether curiosity to real subjects, and stop the double-reply/spontaneity leak.

**Architecture:** Five small, independent, prompt/identity-level changes across `Identity/traits.py`, `Cognition/self_model.py`, `Cognition/workspace.py`, `Cognition/drives.py`, and `Alpha.py`. No memory-retrieval changes (those are Phase 6.5b). Character is injected once (system persona); the reply body is decluttered of self-talk and the current turn is elevated; the trait sampler is clamped; curiosity requires a substantive subject; the `processing` flag guards every user-turn entry.

**Tech Stack:** Python 3 (stdlib `random`/`math` in traits; no numpy there), pytest. No new dependencies.

## Global Constraints

- No new third-party dependencies.
- Every change is fail-soft: a new rule/guard/helper that errors must fall through to the prior behavior; it must never break a turn.
- With the new pieces absent/disabled, behavior is the prior Phase-6 behavior (no regression); the existing suite stays green.
- `Alpha.py` and `test.py` MUST remain byte-identical after every task.
- Trait clamp is exactly ±1.5σ on the latent correlated value (`_Z_CLAMP = 1.5`), applied before the normal-CDF mapping.
- `_CONVERSATION_RULES` text is copied verbatim from the spec (see Task 3).
- `self_narrative` must appear in the model prompt at most once (system persona), never in the reply body.
- Run from repo root `C:/Users/nateg/Documents/Alpha_Project` with `python -m pytest ...` (Windows).
- TDD: failing test first, watch it fail, implement minimally, watch it pass, commit.

---

## File Structure

- **Modify** `Identity/traits.py` — clamp the latent value in `BigFive.sample`. (Task 1)
- **Modify** `Cognition/self_model.py` — `introspect()` drops the `self_narrative` line. (Task 2)
- **Modify** `Cognition/drives.py` — curiosity sparks only on a substantive subject; seed forbids inventing a topic. (Task 3)
- **Modify** `Cognition/workspace.py` — `_CONVERSATION_RULES` in `_persona()`; `_respond` body restructured (drop introspect+wants, elevate current turn); `_maybe_wonder` echo/duplicate/empty suppression + helpers. (Task 4)
- **Modify** `Alpha.py` + `test.py` — `processing` guard around the typed `think_and_reply` path; runtime identity reroll. (Task 5)
- **Create** tests: `Identity/tests/test_trait_bounds.py`, `Cognition/tests/test_introspect.py`, `Cognition/tests/test_curiosity_tethering.py`, `Cognition/tests/test_prompt_discipline.py`, `Cognition/tests/test_processing_guard.py`.

---

## Task 1: Bound the trait sampler (±1.5σ)

**Files:**
- Modify: `Identity/traits.py`
- Test: `Identity/tests/test_trait_bounds.py`

**Interfaces:**
- Consumes: existing `BigFive.sample(rng)`, `_phi`, `_L`.
- Produces: `Identity/traits._Z_CLAMP = 1.5`; `BigFive.sample` clamps each latent component to `[-_Z_CLAMP, _Z_CLAMP]` before `_phi`, so every trait percentile ∈ `[_phi(-1.5), _phi(1.5)] ≈ [6.68, 93.32]`.

- [ ] **Step 1: Write the failing test**

Create `Identity/tests/test_trait_bounds.py`:

```python
import random
import statistics
from Identity.traits import BigFive, TRAITS, _phi, _Z_CLAMP


def test_no_trait_is_a_caricature_across_many_seeds():
    lo, hi = _phi(-_Z_CLAMP), _phi(_Z_CLAMP)
    for seed in range(2000):
        p = BigFive.sample(random.Random(seed))
        for t in TRAITS:
            v = getattr(p, t)
            assert lo - 0.05 <= v <= hi + 0.05, f"{t}={v} out of band on seed {seed}"


def test_the_old_caricature_seed_is_now_in_band():
    # This seed produced neuroticism 98.9 under the unbounded sampler.
    p = BigFive.sample(random.Random(458386250078941754))
    assert p.neuroticism <= _phi(_Z_CLAMP) + 0.05


def test_individuality_is_preserved():
    # Traits must still spread widely — clamping tails must not collapse variance.
    ns = [getattr(BigFive.sample(random.Random(s)), "openness") for s in range(1000)]
    assert statistics.pstdev(ns) > 12.0  # still a broad population, not all ~50


def test_correlation_sign_preserved_neuroticism_vs_conscientiousness():
    # N is negatively tied to C; the sign must survive clamping.
    xs, ys = [], []
    for s in range(1500):
        p = BigFive.sample(random.Random(s))
        xs.append(p.neuroticism); ys.append(p.conscientiousness)
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / len(xs)
    assert cov < 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Identity/tests/test_trait_bounds.py -v`
Expected: FAIL — `_Z_CLAMP` does not exist / traits exceed the band.

- [ ] **Step 3: Write minimal implementation**

In `Identity/traits.py`, add the constant near the top (after `_L = _cholesky(_CORR)`):

```python
# Clamp the latent correlated value to +/-1.5 sigma before the CDF, so no trait
# lands in caricature territory (percentiles stay within ~[6.7, 93.3]) while
# individuality is preserved. Clamping is monotone per-axis, so the correlation
# structure is kept; only the extreme tails are removed.
_Z_CLAMP = 1.5
```

In `BigFive.sample`, clamp `x` before mapping to percentiles:

```python
    @classmethod
    def sample(cls, rng: random.Random) -> "BigFive":
        """Draw one correlated Big Five profile."""
        z = [rng.gauss(0.0, 1.0) for _ in TRAITS]
        # Correlate: x = L·z gives the target covariance structure.
        x = [sum(_L[i][k] * z[k] for k in range(len(TRAITS))) for i in range(len(TRAITS))]
        # Bound the tails so no one is a caricature (98.9 neuroticism, etc.).
        x = [max(-_Z_CLAMP, min(_Z_CLAMP, xi)) for xi in x]
        scores = {t: round(_phi(x[i]), 1) for i, t in enumerate(TRAITS)}
        return cls(**scores)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest Identity/tests/test_trait_bounds.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Run the identity suite for no regression**

Run: `python -m pytest Identity/tests -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add Identity/traits.py Identity/tests/test_trait_bounds.py
git commit -m "feat(identity): clamp trait sampler to +/-1.5 sigma (no caricatures, individuality kept)"
```

---

## Task 2: De-narrate `SelfModel.introspect`

**Files:**
- Modify: `Cognition/self_model.py`
- Test: `Cognition/tests/test_introspect.py`

**Interfaces:**
- Consumes: existing `SelfModel`, its `_recent` deque.
- Produces: `SelfModel.introspect(identity, feeling=None) -> str` that includes the name and (optional) feeling and confidence-trend, but **never** the identity's `self_narrative`.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_introspect.py`:

```python
from Cognition.self_model import SelfModel, Confidence


class FakeIdentity:
    name = "Zephyr"
    self_narrative = "I am a blend of curious openness and a touch of neuroticism."


def test_introspect_never_contains_self_narrative():
    sm = SelfModel()
    out = sm.introspect(FakeIdentity(), feeling="content")
    assert "Zephyr" in out
    assert "content" in out
    assert FakeIdentity.self_narrative not in out
    assert "blend of curious openness" not in out


def test_introspect_handles_missing_identity_and_feeling():
    sm = SelfModel()
    out = sm.introspect(None, feeling=None)
    assert "Alpha" in out  # falls back to default name, no crash
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Cognition/tests/test_introspect.py -v`
Expected: FAIL — `self_narrative` is currently included.

- [ ] **Step 3: Write minimal implementation**

In `Cognition/self_model.py`, replace `introspect` with the de-narrated version:

```python
    def introspect(self, identity, feeling: str | None = None) -> str:
        name = getattr(identity, "name", "Alpha") if identity is not None else "Alpha"
        parts = [f"You are {name}."]
        if feeling:
            parts.append(f"You currently feel {feeling}.")
        if self._recent:
            avg = sum(self._recent) / len(self._recent)
            parts.append("Lately you've felt sure of yourself."
                         if avg >= 0.6 else
                         "Lately you've been uncertain more often than not.")
        return " ".join(parts)
```

(The `narrative = getattr(...)` line and its append are removed.)

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest Cognition/tests/test_introspect.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Run the self-model suite for no regression**

Run: `python -m pytest Cognition/tests/test_self_model.py Cognition/tests/test_workspace_self.py -q`
Expected: PASS. (If a pre-existing test asserted the narrative appeared in `introspect`, update that assertion to match the new contract — the narrative now lives only in the system persona.)

- [ ] **Step 6: Commit**

```bash
git add Cognition/self_model.py Cognition/tests/test_introspect.py
git commit -m "feat(self): introspect drops self_narrative (character lives once, in the system persona)"
```

---

## Task 3: Tether curiosity to a substantive subject

**Files:**
- Modify: `Cognition/drives.py`
- Test: `Cognition/tests/test_curiosity_tethering.py`

**Interfaces:**
- Consumes: existing `DriveSystem`, `_SPARK_NOVELTY`, `_THRESHOLD`, `Impulse`, `reflex()`.
- Produces: module-level `_TRIVIAL: set[str]` and `_is_substantive(subject) -> bool`; `observe(...)` sparks curiosity only when `novelty >= _SPARK_NOVELTY` **and** `_is_substantive(subject)`; the `reflex()` seed constrains the model to the exact subject and forbids new topics.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_curiosity_tethering.py`:

```python
import random
from Cognition.drives import DriveSystem, _is_substantive


def _ds():
    return DriveSystem(rng=random.Random(0))


def test_substantive_helper():
    assert _is_substantive("combustion")
    assert not _is_substantive("feeling")   # trivial/filler
    assert not _is_substantive("hi")        # too short
    assert not _is_substantive("")          # blank
    assert not _is_substantive("today")     # trivial


def test_substantive_subject_sparks_and_seed_is_constrained():
    ds = _ds()
    ds.observe(novelty=1.0, interacted=True, subject="combustion")
    imp = ds.reflex(now=10_000_000_000.0)  # far past any cooldown
    assert imp is not None
    assert "combustion" in imp.seed
    assert "do not introduce any new topic" in imp.seed.lower()


def test_trivial_subject_does_not_spark():
    ds = _ds()
    ds.observe(novelty=1.0, interacted=True, subject="feeling")
    assert ds.reflex(now=10_000_000_000.0) is None


def test_blank_subject_does_not_spark_even_on_high_novelty():
    ds = _ds()
    ds.observe(novelty=1.0, interacted=True, subject="")
    assert ds.reflex(now=10_000_000_000.0) is None


def test_low_novelty_does_not_spark():
    ds = _ds()
    ds.observe(novelty=0.2, interacted=True, subject="combustion")
    assert ds.reflex(now=10_000_000_000.0) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Cognition/tests/test_curiosity_tethering.py -v`
Expected: FAIL — `_is_substantive` does not exist; blank/trivial subjects still spark.

- [ ] **Step 3: Write minimal implementation**

In `Cognition/drives.py`, add the helper and set near the other module constants (after `_SEEDS`):

```python
# Words that pass the keyword filter but are not real topics — a greeting/filler
# subject must NOT spark curiosity (it makes the model invent a topic).
_TRIVIAL = {
    "name", "nice", "meet", "meeting", "feeling", "feelings", "today", "hello",
    "hey", "thanks", "thank", "please", "okay", "yeah", "sure", "good", "fine",
    "well", "just", "like", "want", "need", "know", "think", "really", "thing",
    "things", "stuff", "talk", "chat", "hear", "heard",
}


def _is_substantive(subject: str) -> bool:
    """A real topic word: alphabetic, length >= 4, not a greeting/filler word."""
    s = (subject or "").strip().lower()
    return s.isalpha() and len(s) >= 4 and s not in _TRIVIAL
```

Replace the spark branch in `observe`:

```python
    def observe(self, novelty: float, interacted: bool, subject: str = "") -> None:
        novelty = max(0.0, min(1.0, novelty))
        # Curiosity is a REFLEX to content: a novel thing Alpha has no memory of,
        # about a SUBSTANTIVE subject. A trivial/greeting subject never sparks it
        # (that is what made Alpha invent an off-topic question).
        if novelty >= _SPARK_NOVELTY and _is_substantive(subject):
            self._spark_subject = subject.strip()
            self._levels["curiosity"] = 1.0
        else:
            self._levels["curiosity"] = self._clamp(self._levels["curiosity"] - 0.3)
            if self._levels["curiosity"] < _THRESHOLD:
                self._spark_subject = None
        # A rich turn relieves boredom; a dull one slowly builds it.
        self._levels["boredom"] = self._clamp(
            self._levels["boredom"] + (-0.5 if novelty > 0.4 else 0.1))
        if interacted:
            self._levels["social"] = 0.0
```

Update the `reflex()` seed to constrain the model to the subject (only the `seed = (...)` string changes):

```python
            seed = (f"You just became genuinely curious about {subject}. Ask the user one "
                    f"natural, specific follow-up question about {subject}. Ask only about "
                    "that exact subject; do not introduce any new topic. If you have nothing "
                    "specific to ask, ask nothing.")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest Cognition/tests/test_curiosity_tethering.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Run the drives suite for no regression**

Run: `python -m pytest Cognition/tests/test_drives.py Cognition/tests/test_workspace_drives.py -q`
Expected: PASS. (A pre-existing test that sparked curiosity with a trivial/blank subject must be updated to use a substantive subject like `"combustion"` — the new contract requires it.)

- [ ] **Step 6: Commit**

```bash
git add Cognition/drives.py Cognition/tests/test_curiosity_tethering.py
git commit -m "feat(drives): curiosity sparks only on a substantive subject; seed forbids inventing a topic"
```

---

## Task 4: Prompt discipline in the workspace

**Files:**
- Modify: `Cognition/workspace.py`
- Test: `Cognition/tests/test_prompt_discipline.py`

**Interfaces:**
- Consumes: existing `GlobalWorkspace`, `_persona`, `_respond`, `_maybe_wonder`, `WorkingMemory`.
- Produces: module-level `_CONVERSATION_RULES: str`, `_words(text) -> list[str]`, `_too_similar(a, b, thresh=0.6) -> bool`, `_echoes_persona(text, identity) -> bool`; `_persona()` always appends the rules; `_respond` drops the `introspect`/`wants` body appends and elevates the current turn; `_maybe_wonder` suppresses echo/duplicate/empty follows.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_prompt_discipline.py`:

```python
from Cognition.workspace import (
    GlobalWorkspace, _CONVERSATION_RULES, _too_similar, _echoes_persona,
)


class FakeLLM:
    def __init__(self, reply="ok"):
        self.reply = reply
        self.last_prompt = None
        self.last_system = None
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        self.last_prompt = prompt
        self.last_system = system
        return self.reply


class FakeIdentity:
    name = "Zephyr"
    self_narrative = "I am a blend of curious openness and a touch of neuroticism, driven by justice."
    def system_prompt(self):
        return ("I am Zephyr. " + self.self_narrative +
                " Speak as this individual; be genuine.")


class FakeUserModel:
    def summary(self):
        return "Their name is Samuel."


def _ws(llm, **kw):
    return GlobalWorkspace(llm=llm, memory=None, identity=FakeIdentity(), **kw)


def test_persona_always_includes_rules():
    ws = _ws(FakeLLM())
    sysp = ws._persona()
    assert _CONVERSATION_RULES in sysp
    assert "Zephyr" in sysp  # character still present, once


def test_respond_elevates_current_turn_and_drops_self_talk():
    llm = FakeLLM()
    ws = _ws(llm, user_model=FakeUserModel())
    ws.working.add("user", "do you believe in God?")
    ws._respond("do you believe in God?", recalled=["a past memory"])
    body, system = llm.last_prompt, llm.last_system
    # current turn elevated near the end with the follow-the-instruction frame
    assert "follow any instruction in it above all else" in body
    assert body.rstrip().endswith("Alpha:")
    assert "do you believe in God?" in body
    # self-talk removed from the body
    assert "You currently feel" not in body           # introspect gone from body
    assert "You feel restless" not in body            # wants gone from body
    # the self_narrative appears at most once across system+body (in the system only)
    nar = FakeIdentity.self_narrative
    assert body.count(nar) == 0
    assert system.count(nar) == 1
    # rules present in system
    assert _CONVERSATION_RULES in system
    # useful context kept
    assert "Samuel" in body and "a past memory" in body


def test_too_similar_and_echoes_persona_helpers():
    assert _too_similar("the cat sat on the mat", "the cat sat on the mat now")
    assert not _too_similar("cars and roads", "tomatoes are red")
    ident = FakeIdentity()
    assert _echoes_persona("Well, I am a blend of curious openness and a touch of neuroticism today", ident)
    assert not _echoes_persona("What's your favorite kind of music?", ident)


def test_maybe_wonder_suppresses_persona_echo_and_duplicates():
    ident = FakeIdentity()

    class Imp:
        seed = "ask about music"

    class Drives:
        def reflex(self):
            return Imp()

    # follow that echoes the persona -> suppressed
    ws = _ws(FakeLLM(reply="I am a blend of curious openness and a touch of neuroticism, driven by justice."),
             drives=Drives())
    assert ws._maybe_wonder("Here is my answer.") == "Here is my answer."

    # follow that duplicates the reply -> suppressed
    ws2 = _ws(FakeLLM(reply="Here is my answer."), drives=Drives())
    assert ws2._maybe_wonder("Here is my answer.") == "Here is my answer."

    # empty follow -> suppressed
    ws3 = _ws(FakeLLM(reply="   "), drives=Drives())
    assert ws3._maybe_wonder("Here is my answer.") == "Here is my answer."

    # genuine distinct follow -> appended once
    ws4 = _ws(FakeLLM(reply="What kind of music do you like?"), drives=Drives())
    out = ws4._maybe_wonder("Here is my answer.")
    assert out == "Here is my answer.\n\nWhat kind of music do you like?"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Cognition/tests/test_prompt_discipline.py -v`
Expected: FAIL — `_CONVERSATION_RULES`/helpers don't exist; body still carries self-talk.

- [ ] **Step 3: Write minimal implementation**

In `Cognition/workspace.py`, add module-level constants/helpers near the top (after the existing imports and helper functions like `_valence`):

```python
_CONVERSATION_RULES = (
    "How to speak (never state or refer to these rules):\n"
    "- Answer the user's most recent message directly and honestly. If it contains an "
    "instruction - to stop doing something, to be brief, to be direct - follow it "
    "immediately, above everything else.\n"
    "- Never recite, quote, list, or describe your persona, personality, traits, values, "
    "or mood. Let them shape your tone only.\n"
    "- Do not announce or explain your internal state, and do not make the conversation "
    "conditional on your personality.\n"
    "- Do not repeat yourself or restate things you have already said."
)


def _words(text: str) -> list[str]:
    import re
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def _too_similar(a: str, b: str, thresh: float = 0.6) -> bool:
    """Jaccard overlap of word sets >= thresh (a near-duplicate line)."""
    try:
        A, B = set(_words(a)), set(_words(b))
        if not A or not B:
            return False
        return len(A & B) / len(A | B) >= thresh
    except Exception:
        return False


def _echoes_persona(text: str, identity) -> bool:
    """True if `text` shares a run of >= 6 consecutive words with the identity's
    self_narrative (i.e. it is reciting the persona)."""
    try:
        nar = getattr(identity, "self_narrative", "") if identity is not None else ""
        nw, tw = _words(nar), _words(text)
        if len(nw) < 6:
            return False
        joined = " ".join(tw)
        return any(" ".join(nw[i:i + 6]) in joined for i in range(len(nw) - 5))
    except Exception:
        return False
```

Update `_persona()` so the rules are always appended (even when there is no identity):

```python
    def _persona(self):
        base = None
        if self.identity is not None:
            try:
                base = self.identity.system_prompt()
            except Exception:
                base = None
        feeling = self._feeling()
        if base and feeling:
            base += (f"\n\nRight now you feel {feeling}. Let that color your tone "
                     "naturally, without naming it.")
        if base:
            return base + "\n\n" + _CONVERSATION_RULES
        return _CONVERSATION_RULES
```

Replace the body-building section of `_respond` (keep the system/hedging/LLM-call tail unchanged):

```python
    def _respond(self, user_text: str, recalled: list[str], confidence=None) -> str:
        history = self.working.as_context()
        parts: list[str] = []
        if self.user_model is not None:
            you = self.user_model.summary()
            if you:
                parts.append("About the person you're talking with: " + you)
        if recalled:
            parts.append("Relevant things you remember:\n"
                         + "\n".join(f"- {r}" for r in recalled[:5]))
        if history:
            parts.append(history)
        parts.append("The user's latest message - answer it directly and follow any "
                     "instruction in it above all else:\n" + user_text)
        parts.append("Alpha:")
        prompt = "\n\n".join(parts)

        system = self._persona()
        if confidence is not None and self.self_model is not None:
            hint = self.self_model.hedging_hint(confidence)
            if hint:
                system = (system + "\n\n" + hint) if system else hint
        try:
            reply = self.llm.ask(prompt, system=system, max_tokens=200, temperature=0.7)
            reply = (reply or "").strip()
        except Exception as e:
            log.error("LLM response failed: %s", e)
            reply = ""

        if self.simulator is not None and self._feeling() in _HIGH_AROUSAL:
            try:
                note = self.simulator.consequence_check(user_text, reply, self.llm)
                if note:
                    self._say_thought(f"(imagining how that lands) {note}")
            except Exception as e:
                log.error("consequence check failed: %s", e)

        return reply or _FAILED_REPLY  # never empty
```

Update `_maybe_wonder` to suppress echo/duplicate/empty follows:

```python
    def _maybe_wonder(self, reply: str) -> str:
        if self.drives is None:
            return reply
        imp = self.drives.reflex()
        if imp is None:
            return reply
        try:
            follow = self.llm.ask(imp.seed, system=self._persona(), max_tokens=60, temperature=0.8)
            follow = (follow or "").strip()
        except Exception as e:
            log.error("curiosity follow-up failed: %s", e)
            return reply
        if not follow or _too_similar(follow, reply) or _echoes_persona(follow, self.identity):
            return reply  # no stray / repeated / persona-reciting second line
        self._say_thought(f"(curious) {follow}")
        return f"{reply}\n\n{follow}"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest Cognition/tests/test_prompt_discipline.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Run the workspace suites for no regression**

Run: `python -m pytest Cognition/tests/test_workspace.py Cognition/tests/test_workspace_self.py Cognition/tests/test_workspace_drives.py Cognition/tests/test_integration.py Cognition/tests/test_workspace_controller.py -q`
Expected: PASS. (Any pre-existing test asserting the old body contained `introspect`/`wants` text, or that `_respond` used `"What comes to mind:"`, must be updated to the new contract: body carries the user-model line, `"Relevant things you remember:"`, history, and the elevated current-turn frame.)

- [ ] **Step 6: Commit**

```bash
git add Cognition/workspace.py Cognition/tests/test_prompt_discipline.py
git commit -m "feat(workspace): inject character once + conversation rules; elevate current turn; stop reply-body self-talk and persona-echo follow-ups"
```

---

## Task 5: Single-reply guard + identity reroll

**Files:**
- Modify: `Alpha.py` (`think_and_reply`)
- Modify: `test.py` (kept byte-identical to `Alpha.py`)
- Test: `Cognition/tests/test_processing_guard.py`

**Interfaces:**
- Consumes: existing `Brain.think_and_reply(text)`, `self.processing`, `self.mind_lock`, `self._reply_buffer`.
- Produces: `think_and_reply` sets `self.processing = True` before calling `self.think(...)` and resets it in a `finally`, so the background spontaneity/wander loops (already guarded on `not self.processing`) never emit during a typed user turn.

- [ ] **Step 1: Write the failing test**

Create `Cognition/tests/test_processing_guard.py`. This is a structural test (the GUI can't run headless), asserting the guard exists in `think_and_reply`:

```python
import ast


def test_think_and_reply_sets_processing_true_and_resets_in_finally():
    src = open("Alpha.py", encoding="utf-8").read()
    tree = ast.parse(src)
    func = next(
        (n for n in ast.walk(tree)
         if isinstance(n, ast.FunctionDef) and n.name == "think_and_reply"),
        None,
    )
    assert func is not None, "think_and_reply not found"

    def _sets_processing(nodes, value):
        for n in ast.walk(ast.Module(body=list(nodes), type_ignores=[])):
            if isinstance(n, ast.Assign):
                for tgt in n.targets:
                    if (isinstance(tgt, ast.Attribute) and tgt.attr == "processing"
                            and isinstance(n.value, ast.Constant) and n.value.value is value):
                        return True
        return False

    # processing set True somewhere in the body before the work
    assert _sets_processing(func.body, True), "think_and_reply must set self.processing = True"
    # reset to False inside a finally block
    finallies = [n for n in ast.walk(func) if isinstance(n, ast.Try) and n.finalbody]
    assert any(_sets_processing(t.finalbody, False) for t in finallies), \
        "think_and_reply must reset self.processing = False in a finally block"


def test_alpha_and_test_py_are_byte_identical():
    a = open("Alpha.py", "rb").read()
    b = open("test.py", "rb").read()
    assert a == b, "Alpha.py and test.py must be byte-identical"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest Cognition/tests/test_processing_guard.py -v`
Expected: FAIL — `think_and_reply` does not set `self.processing`.

- [ ] **Step 3: Write minimal implementation**

In `Alpha.py`, update `think_and_reply` to raise the `processing` flag around the turn (the method already has the `mind_lock` + `_reply_buffer` try/finally — add the flag to it):

```python
    def think_and_reply(self, text):
        """Run one cognitive cycle and return what Alpha would say, so the GUI can
        display the same thought the voice path speaks. The window's input thus
        flows through the full perceive->reason->act->reflect loop and GraphMemory -
        it perceives and learns exactly like the voice channel."""
        text = (text or "").strip()
        if not text:
            return ""
        # Hold the lock across buffer-set + think so a concurrent voice turn can
        # never write into this buffer (and vice versa). Raise `processing` so the
        # background spontaneity/wander loops never interleave a stray second line.
        with self.mind_lock:
            self._reply_buffer = []
            self.processing = True
            try:
                self.think(text)
                return "\n".join(self._reply_buffer).strip()
            finally:
                self.processing = False
                self._reply_buffer = None
```

- [ ] **Step 4: Keep `test.py` byte-identical**

Run:
```bash
cp Alpha.py test.py
diff Alpha.py test.py && echo IDENTICAL
```
Expected: prints `IDENTICAL`.

- [ ] **Step 5: Run the test + AST syntax check both files**

Run:
```bash
python -m pytest Cognition/tests/test_processing_guard.py -v
python -c "import ast; ast.parse(open('Alpha.py',encoding='utf-8').read()); ast.parse(open('test.py',encoding='utf-8').read()); print('AST OK')"
```
Expected: PASS (2 tests) and `AST OK`.

- [ ] **Step 6: Commit**

```bash
git add Alpha.py test.py Cognition/tests/test_processing_guard.py
git commit -m "fix(brain): raise processing flag around the typed think() path so background loops never emit a stray reply"
```

- [ ] **Step 7: Runtime identity reroll (manual, documented — not a commit)**

`alpha_identity.json` is a gitignored runtime file. With the bounded sampler (Task 1) in place, retire the caricature and let a fresh, in-band Alpha be born on next launch:

```bash
mv alpha_identity.json alpha_identity.json.bak 2>/dev/null || true
```

On the next app launch, `Identity.load_or_create` generates a new bounded identity. (No code change; the sampler guarantees it is in-band. Do not commit `alpha_identity.json` — it stays gitignored.)

---

## Manual re-test (the honest behavioral gate — after all tasks)

Deterministic pieces are unit-tested; whether the small model *stops* reciting and *starts* obeying is its behavior. After merging and rerolling the identity, replay the failing conversation and confirm:

1. Greeting → no gloom-narration, no "aligned with my personality" gatekeeping, no verbatim persona block.
2. Ask a question → a direct answer, not a persona monologue.
3. "stop repeating / answer directly and honestly" → obeyed immediately.
4. Push back / express frustration → no persona re-recitation; one reply per turn.
5. No fabricated tangents (e.g. an unprompted "environmental science" question).

Note anything still off for a follow-up; the deterministic fixes (especially removing the double `self_narrative` dump and the reply-body self-talk) should sharply reduce the failures.

---

## Self-Review (completed while writing)

- **Spec coverage:** persona recite/self-talk (Task 2 introspect + Task 4 body declutter + one-time character); instruction priority (Task 4 elevation + rules); mood-narration/gatekeeping (Task 4 rules); caricature identity (Task 1 clamp + Task 5 reroll); curiosity fabrication (Task 3); double-reply/leak (Task 4 `_maybe_wonder` + Task 5 `processing` guard). All spec sections map to a task.
- **Placeholder scan:** none — every code and test step is concrete, including the verbatim `_CONVERSATION_RULES` and the exact `_TRIVIAL` set.
- **Type consistency:** `_Z_CLAMP`, `_is_substantive`, `_CONVERSATION_RULES`, `_too_similar`, `_echoes_persona`, `_words`, and the `introspect`/`_persona`/`_respond`/`_maybe_wonder`/`think_and_reply` signatures match across tasks and the spec. Tests reference only symbols the tasks define.
```
