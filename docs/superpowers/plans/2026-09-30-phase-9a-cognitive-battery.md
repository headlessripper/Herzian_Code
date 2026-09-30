# Phase 9a Cognitive Battery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `cog` Proving Ground tier running IGT, probabilistic reversal and WCST-64 against three contestants (organs, bare LLM, full mind), scored against human reference bands.

**Architecture:** `ValueSystem.choose` (softmax exploration) in the WorldModel; `ProvingGround/cognition/` with `tasks.py` (seeded environments + metrics), `contestants.py` (organs / bare chat / full mind), `tier.py` (runner into the ResultStore); CLI and console wiring.

**Tech Stack:** Python 3.11 (stdlib `random`, `math`), existing organs, ResultStore.

Spec: `docs/superpowers/specs/2026-09-30-phase-9a-cognitive-battery-design.md`

## Global Constraints

- Settings `ALPHA_COG_*` via `Core.config.setting`; `python -m Core.config sync` after adding.
- Model-free, network-free tests; tasks deterministic for a seed.
- `ValueSystem.best_action` / `update` behaviour unchanged.
- Run tests with `.venv/Scripts/python -m pytest -q -p no:cacheprovider <paths>`; never import from the bare `tests` package.

---

### Task 1: `ValueSystem.choose`
**Files:** Modify `Executive_Drive/WorldModel/value.py`; Test `Executive_Drive/WorldModel/tests/test_value_choose.py`.
- [ ] Tests: argmax at temperature 0 (ties by rng); at temperature 1 with Q = {a: 2, b: 0} over 2000 draws a is chosen ~88% (softmax e²/(e²+1)); a bonus of +3 on b makes b dominant; `best_action` unchanged.
- [ ] Implement:
```python
    def choose(self, state, actions, temperature, rng, bonus=None):
        """Softmax choice over learned value (+ an optional per-action bonus, e.g.
        habit strength). temperature <= 0 is greedy; ties are broken by rng."""
        if not actions:
            return None
        bonus = bonus or {}
        scores = [self.q(state, a) + bonus.get(a, 0.0) for a in actions]
        if temperature <= 0:
            top = max(scores)
            return rng.choice([a for a, s in zip(actions, scores) if s == top])
        m = max(scores)
        weights = [math.exp((s - m) / temperature) for s in scores]
        return rng.choices(actions, weights=weights, k=1)[0]
```
- [ ] Commit `feat(value): softmax choice with an exploration temperature`

### Task 2: Tasks
**Files:** Create `ProvingGround/cognition/{__init__,tasks}.py`; Test `ProvingGround/tests/test_cog_tasks.py`.
**Interfaces:** `Outcome(reward: float, text: str, correct: bool)`; `IowaGambling(seed, trials)`, `Reversal(seed, trials, flips=(30, 55), p=0.8)`, `CardSort(seed, cards)`; each with `name`, `instructions`, `done`, `trial`, `situation()`, `options(organs)`, `prompt()`, `act(choice)`, `metrics()`, `reward_scale`; `TASKS = {"igt": IowaGambling, "reversal": Reversal, "wcst": CardSort}`.
- [ ] Tests per spec §5 (schedule nets, determinism, flips + criterion, WCST switching + perseverative errors, oracle vs random bracketing via `metrics()`).
- [ ] Commit `feat(cog): seeded IGT, reversal and WCST-64 tasks with standard metrics`

### Task 3: Contestants
**Files:** Create `ProvingGround/cognition/contestants.py`; Test `ProvingGround/tests/test_cog_contestants.py`.
**Interfaces:** `OrganContestant(temperament, seed)`, `BareChatContestant(llm, seed)`, `MindContestant(temperament, seed, adapter_factory=None)`; `parse_choice(reply, options) -> str | None`; `load_temperament(seed) -> Temperament`.
- [ ] Tests: `OrganContestant` beats random on IGT (`net_last40`) and reversal (`trials_to_criterion`) averaged over 5 seeds; high `threat_sensitivity` picks decks A/B less over the last 40 than low; `parse_choice` ("I'll take deck C." → C; "card 3" → 3; "nothing" → None; word-bounded so "Cat" ≠ "A"); `BareChatContestant` with a fake cortex that always answers "C" plays IGT to the end with 0 invalid; an unparseable cortex counts invalid.
- [ ] Commit `feat(cog): organ, bare-model and full-mind contestants`

### Task 4: Tier + CLI + console
**Files:** Create `ProvingGround/cognition/tier.py`; Modify `ProvingGround/__main__.py`, `Interface/WebUI/console.py`, `Interface/WebUI/static/console.js`, `Interface/WebUI/templates/console.html`; Test `ProvingGround/tests/test_cog_tier.py`.
- [ ] Tests: with a factory giving organs + a fake chat contestant, `run_cog_tier` writes one check per task per config into the store (`igt / net_last40 > 0`, `reversal / trials_to_criterion <= 15`, `wcst / categories >= 3`), values recorded, metrics in detail; a raising contestant records `error`; progress events.
- [ ] `--tier cog` in the CLI (configs default `organs,bare_llm,full`); console accepts tier `cog` and lists it.
- [ ] Commit `feat(cog): the cog tier in the Proving Ground, CLI and console`

### Task 5: Full suite, docs, merge
- [ ] `Core.config sync`; full suite (only the two known failures); README 9a row; merge `--no-ff` into `main`; push.
