# Phase 15-E: follow-ups that last, and organs that decide (design)

**Date:** 2026-10-03
**Status:** approved design (follow-ups; recall gate; veto before sending).
**Branch:** `phase15e-goals-decisions`
**Builds on:** 15-C (people), 15-D (lasting facts, history), Phase 14 (pre-send consequence check).

## 1. Why

Nothing held an intention from one conversation to the next, and every organ reached behaviour only as text in the prompt: recall ran on "hi", and a reply that leaked someone's confidence or stated an old value went out because nothing could stop it.

## 2. Follow-ups (`Executive_Drive/Goals/followups.py`)

Prospective memory. The appraisal gains `follow_up` (`{"about", "ask", "after_days"}`) when someone mentions something still pending (an exam on Friday, an interview tomorrow, results to come). Per person (`people/<id>/followups.json`): open follow-ups with a due time (at least `ALPHA_FOLLOWUP_MIN_DELAY_S`). The organ decides which and when: one due follow-up per conversation, not on its first message, not when the person is upset (sentiment below -0.3); the cortex only phrases it (`workspace/follow_up`). A message whose meaning matches it (`ALPHA_FOLLOWUP_ANSWER_SIM`) closes it; raised `ALPHA_FOLLOWUP_MAX_RAISES` times without an answer, it is dropped. Not raised when Alpha is not fairly sure who is talking. Ablatable as `followups`.

## 3. Decision: whether to recall (`Executive_Drive/Workspace/recall_gate.py`)

`skip` for small talk (at most `ALPHA_RECALL_GATE_SMALL_WORDS` words with a greeting/thanks/ok shape, or two words or fewer, and no question): no memory search, no prediction-driven recall, no confidence. `deep` for a turn about the past or about the person ("remember", "last time", "what's my", "where do I"): `ALPHA_RECALL_GATE_DEEP_EXTRA` more memories. Otherwise `normal`. Ablatable as `recall_gate`.

## 4. Decision: a veto before sending (`Executive_Drive/Workspace/censor.py`)

With `ALPHA_WS_CHECK_BEFORE_SEND` the reply is drafted silently (no token streaming), passed through the consequence check on charged turns (Phase 14), then checked:

- **leak:** words marking another person's facts or confided memories (capitalised or 5+ letters, not generic, not in this person's facts) that this person has not said;
- **stale:** a word of this person's replaced facts stated as current (no past framing within the sentence window);
- **promise:** "I'll remind/call/text/send/book/set an alarm..." (actions Alpha cannot take).

A vetoed draft is redrafted once with the reason (`workspace/censor_redraft`); if the redraft fails too, the offending sentences are cut (or `workspace/censor_fallback`). Ablatable as `censor`. The workspace constructor defaults both decisions off; the Brain turns them on.

## 5. Measuring

`conversation_mentions` (a new check over all of Alpha's replies in a conversation) and a `followups` life (10 days: a driving test, an interview, results; checked on the day after each is over, by the end of the first conversation). `full` against `-followups`; the household against `-censor`.

## 6. Testing

Follow-ups wait until due, are raised once per conversation, settle on a matching message, drop after two raises, merge duplicates; the gate's three modes; the censor's three checks, its exceptions (said by this person, framed as past), and the sentence cut; a vetoed draft is redrafted and only the final reply goes out; the workspace raises a due follow-up after the first message and not when upset, forms one from the appraisal, skips the memory search on small talk.
