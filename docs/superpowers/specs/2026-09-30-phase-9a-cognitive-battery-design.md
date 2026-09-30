# Phase 9a: Cognitive battery (design)

**Date:** 2026-09-30
**Status:** approved design, ready for an implementation plan.
**Branch (proposed):** `phase9a-cognitive-battery`
**Builds on:** 7.5 Proving Ground (store, tiers, console), the organs (`ValueSystem`, `ProceduralMemory`), Identity temperament, the remote cortex.

## 1. Why

Chat can't show whether Alpha's brain-inspired organs do anything the language model doesn't. Classic cognitive-science tasks can: they isolate reward learning, flexibility and perseveration, and they come with published human results. 9a runs three of them against three contestants (Alpha's organs alone, the bare model, the full mind) and scores each against the others and against human reference bands.

## 2. Decisions (settled in brainstorming)

1. **Three contestants:** organs alone (Alpha's own temperament), the bare LLM over chat, and the full mind over chat with its organs' learned values ("gut feeling") in context.
2. **Tasks v1:** Iowa gambling task (IGT), probabilistic reversal learning, Wisconsin card sort (64-card short form). **n-back deferred** until Alpha has a capacity-limited working-memory organ: today every contestant either keeps a perfect transcript or no stimulus memory at all, so its score would be meaningless.
3. **Where:** a new Proving Ground tier `cog`, results in the same store and console as every other tier.

## 3. Units

### 3.1 `ValueSystem.choose` (`Executive_Drive/WorldModel/value.py`)
`choose(state, actions, temperature, rng, bonus=None) -> str`: softmax over `q(state, a) + bonus.get(a, 0)` at `temperature` (numerically stable; `temperature <= 0` is argmax, ties broken by `rng`). Additive: `best_action` and `update` are unchanged, so live Alpha is unaffected. It gives the organs the exploration they lack.

### 3.2 Tasks (`ProvingGround/cognition/tasks.py`)
A task is seeded (every contestant sees the same sequence) and exposes: `name`, `instructions` (chat text), `done`, `situation() -> str` (the organs' state key), `options(organs: bool) -> list[str]`, `prompt() -> str` (the current trial as chat text, options named), `act(choice) -> Outcome(reward, text, correct)`, `metrics() -> dict`.
- **IGT** (`ALPHA_COG_IGT_TRIALS`, 100): decks A B C D with the classic schedule (Bechara et al., 1994): A and B win 100 per card, C and D win 50; per block of 10 cards A loses 1250 over 5 losses, B loses 1250 once, C loses 250 over 5 losses, D loses 250 once. So A and B net -250 per 10 cards, C and D net +250. The position of losses within each deck's block of 10 is shuffled by the seed. Metrics: `net_total` = (C+D) - (A+B) picks, `net_last40`, net score per block of 20, `good_share_last40`.
- **Reversal** (`ALPHA_COG_REVERSAL_TRIALS`, 80): options A and B; the good one pays +1 with p = 0.8 (else -1), the bad one +1 with p = 0.2. The good option flips at fixed trials (30 and 55). Metrics: `trials_to_criterion` (mean over the two post-reversal phases; criterion = 8 of the last 10 choices on the good option, counted from the phase start, capped at the phase length; averaging in the first phase let a never-switching player pass), `acquisition` (the same for the first phase), `perseverative_errors` (choices of the old good option immediately after a flip, before the first switch).
- **WCST-64** (`ALPHA_COG_WCST_CARDS`, 64): key cards 1 red triangle, 2 green stars, 3 yellow crosses, 4 blue circles; seeded response cards (each attribute 1-4 of colour, shape, number); rules colour → shape → number → colour → shape → number, switching silently after 10 consecutive correct. Chat contestants pick a key card 1-4; the organs pick a rule (`colour|shape|number`), which the task maps to the key card matching on that dimension. Metrics: `categories` completed, `errors`, `perseverative_errors` (errors matching the previous rule), `failure_to_maintain` (an error after 5+ consecutive correct).

### 3.3 Contestants (`ProvingGround/cognition/contestants.py`)
Protocol: `begin(task)`, `choose(task) -> str` (an option name), `feedback(task, choice, outcome)`, `close()`, plus `invalid` (unparseable answers).
- **`OrganContestant(temperament, seed)`**: a fresh `ValueSystem(alpha=learning_rate, gamma=0)` (the tasks are bandits) and a `ProceduralMemory` on a throwaway `GraphMemory` (temp dir). Choice: `value.choose(situation, options, temperature, rng, bonus={a: HABIT_WEIGHT * habit.bias(situation, a)})` with `temperature = TEMP_MIN + exploration * (TEMP_MAX - TEMP_MIN)`. Learning: reward divided by the task's scale (IGT ÷ 250, so a -1150 loss is -4.6) and **never clamped** (a clamp to [-1, 1] squashed deck B's rare catastrophic loss and made B look best), gains × `reward_sensitivity`, losses × `threat_sensitivity`; `value.update(s, a, r, s)` and `habit.reinforce(s, a, sign(r))`. `gut_feeling(task) -> str` renders its current values for the full mind.
- **`BareChatContestant(llm)`**: the cortex over chat. One system message (the task instructions), then per trial a user turn with the last outcome and the current prompt; the answer is the first option named in the reply (word-bounded, case-insensitive); none → a seeded random option, counted in `invalid`. History is capped to the last `ALPHA_COG_CHAT_WINDOW` (40) turns.
- **`MindContestant`**: a sandboxed full Brain (temp state/library, empty web fixture, seeded identity, as the Proving Ground does) plus an inner `OrganContestant`. Each trial's turn is the last outcome, the prompt, and the gut-feeling line; the reply is parsed like the bare model's; the inner organs learn from every outcome.
- Temperament: the live identity's (`state/alpha_identity.json`, read-only) when present, else `Identity.generate(stable_seed)`.

### 3.4 Tier (`ProvingGround/cognition/tier.py`)
`run_cog_tier(store, *, configs=("organs", "bare_llm", "full"), tasks=None, seed=0, progress=None, notes="", contestant_factory=None) -> run_id`. For each task × contestant: fresh seeded task, play to the end, record every banded check as pass/fail with its value, and the full metrics in the detail. An error in one pairing records `error` and moves on.

Reference bands (approximate, healthy adults; `ALPHA_COG_*` settings so they can be refined):
- IGT: `net_last40 > 0` (healthy participants shift to the good decks over the task; Bechara et al., 1994).
- Reversal: `trials_to_criterion <= 15` (healthy adults re-learn within roughly 10 to 15 trials of a probabilistic reversal; e.g. Cools et al., 2002).
- WCST-64: `categories >= 3` (healthy adults average about 3 to 4 categories on the 64-card form; Kongs et al., 2000).
Every band is reported next to the value, so a near miss is visible.

### 3.5 Entry points
- CLI: `python -m ProvingGround run --tier cog [--configs organs,bare_llm,full]`.
- Console: `cog` joins the tiers in the Runs tab; the scorecard shows its checks like any other tier.

## 4. Settings

`ALPHA_COG_IGT_TRIALS` (100), `ALPHA_COG_REVERSAL_TRIALS` (80), `ALPHA_COG_WCST_CARDS` (64), `ALPHA_COG_TEMP_MIN` (0.05), `ALPHA_COG_TEMP_MAX` (1.0), `ALPHA_COG_HABIT_WEIGHT` (0.5), `ALPHA_COG_CHAT_WINDOW` (40), `ALPHA_COG_BAND_IGT` (0), `ALPHA_COG_BAND_REVERSAL` (15), `ALPHA_COG_BAND_WCST` (3).

## 5. Testing

Model-free:
- `ValueSystem.choose`: argmax at temperature 0; softmax frequencies follow values; the bonus shifts choice; `best_action` unchanged.
- Tasks: IGT schedule nets exactly -250 / +250 per 10 cards per deck; the same seed gives the same sequence; reversal flips at 30 and 55 and its criterion math; WCST rule switches after 10 correct and its perseverative-error counting.
- Players bracket the scores: an oracle beats every band, a random player misses them.
- `OrganContestant` beats random on IGT and reversal over several seeds; high threat sensitivity avoids the big-loss decks sooner than low.
- Chat parsing: option extraction, invalid fallback; `BareChatContestant` with a fake cortex.
- Tier: results land in the store with the right checks; an erroring contestant records `error`.

## 6. Out of scope

n-back (needs a working-memory organ), MiniGrid (9b), long unattended runs (9c), ARC, comparing temperaments across many identities (a later analysis on top of this tier).
