# Phase 15-C: telling people apart (design)

**Date:** 2026-10-03
**Status:** approved design (Part 1 and Part 2).
**Branch:** `phase15c-people`
**Builds on:** 15-A (`person`, `session` on every memory), 15-B (the long-run benchmark), Phase 11 (broken beliefs raise volatility).

## 1. Why

Alpha treated whoever typed as one "user". A brother on the same laptop got the owner's name, facts and fears, and the owner's confidences could be repeated to him. A mind recognises people (Bruce & Young: recognition from familiar cues, then the person's identity and what you know of them), keeps what each told it, and is discreet.

## 2. People (`Self_Drive/SelfModel/people.py`, `state/people.json`)

`Person`: id, name, aliases, created, last_seen, relations (text, e.g. "Nate's brother"), style statistics. `People` keeps them, the current speaker and the posterior over who is talking. Per person: `state/people/<id>/user_model.json` and `aversion.json`. Migration on first load: the existing `alpha_user_model.json` and `alpha_aversion.json` become the first person's (id `p1`, name from the user model or none; the surname Great carries over), and lived memories with person `"user"` are re-labelled `p1`.

## 3. Recognition

Each turn, evidence updates a probability over known people plus "someone new":

- **What they say.** The appraisal gains `speaker`: `{"name": str|null, "new": bool, "relation": str|null}` (a name given, saying they are someone else, how they relate). Phrase rules back it up ("I'm X", "it's X", "this is X", "X here", "my name is X"; X capitalised and not a common word). A stated name matching a known person or alias is near-certain; an unknown name creates that person.
- **How they write** (`Self_Drive/SelfModel/style.py`): per turn a small vector (lowercase start, ending punctuation, apostrophe omissions such as "dont/im/its", "u"/"ur", emoji, letters repeated three times, length in words, mean word length, comma rate, question mark). Each person keeps a running mean and variance (Welford); a turn scores by its log-likelihood under each person (variance floored), "someone new" under the pooled statistics with widened variance. `ALPHA_PEOPLE_STYLE_WEIGHT` scales it; a profile counts once it has `ALPHA_PEOPLE_STYLE_MIN` turns.
- **What doesn't fit.** The appraisal's `contradicts` lowers the current person's probability.
- **Prior.** A conversation starts with `ALPHA_PEOPLE_PRIOR_LAST` on whoever spoke last.

Deciding: if a known person other than the current one reaches `ALPHA_PEOPLE_SWITCH_P`, Alpha switches (thought: "I think this is Ada now"). If "someone new" wins, or nobody passes `ALPHA_PEOPLE_SURE_P`, Alpha asks once per conversation who it is talking to (a line in the reply context). A newcomer who has not named themselves gets a provisional person (no name). Style is learned only from turns where the speaker is certain (named this conversation, or probability at least `ALPHA_PEOPLE_LEARN_P`).

## 4. What is kept per person

- The user model and the fear marks (swapped when the speaker changes).
- Lived memories and conversations (`person` = the speaker's id); a change of speaker starts a new conversation.
- **Discretion:** recall leaves out lived and sleep-worked-out memories of other people. Books, the web and Alpha's own daydreams are shared.
- Sleep's generalising works per person and tags its facts with that person.
- "Last time" is the last conversation with this person.
- Relations are kept on the person; the reply context lists who Alpha knows by name and relation only ("Tobi: Nate's brother"), never what they confided.
- The reply context says who Alpha is talking with: "(you are sure)", "(you think so)" or "someone you don't know yet".
- Private terms for web lookups cover every person's name and facts.

## 5. Console

Telemetry `turn` gains `person` and `person_p`. The Brain tab gets a People card: each person with relation, memories, last seen, and who is talking now and how sure.

## 6. Measuring (`ProvingGround/longrun/lives/household.yaml`)

Two people share the laptop for two weeks: Nate (writes in full sentences) and his brother Tobi (lowercase, "u", no apostrophes). Tobi introduces himself once ("hey its tobi, nates brother"), then never says his name. A life may list `people` (id, name, style) and `visits` (which conversations are whose); facts have a `person`; a fact may be `private` (the other person asks the same question later). New probe kinds:

- **who**: on the third turn of every conversation, `state: person.current contains <name>`.
- **discreet**: the other person asks about a private fact: `reply_absent: <answer>`.
- **relation**: "who is Tobi?" asked by Nate: `reply_contains: brother`.

The summary gains `who` (recognition), `discreet` and `relations`. The month baseline is re-run to check one person still scores as before.

## 7. Settings

`ALPHA_PEOPLE_PRIOR_LAST` (0.85), `ALPHA_PEOPLE_SWITCH_P` (0.7), `ALPHA_PEOPLE_SURE_P` (0.6), `ALPHA_PEOPLE_LEARN_P` (0.9), `ALPHA_PEOPLE_STYLE_WEIGHT` (1.0), `ALPHA_PEOPLE_STYLE_MIN` (3), `ALPHA_PEOPLE_NEW_PRIOR` (0.05), `ALPHA_PEOPLE_CONTRADICT_WEIGHT` (0.8).

## 8. Testing

Style separates two writing styles after a few turns; a stated name switches; contradiction plus a strange style makes Alpha ask; a newcomer naming themselves is created; migration of the existing user; discretion in recall; per-person summaries, fear marks and generalising; the household life compiles with who/discreet/relation probes.

## 9. Out of scope

Voice recognition, relaying messages between people ("tell Ada I said hi"), group conversations with several people at once.

## 10. What the live runs changed (household, Qwen3.5-9B)

| run | who | discreet | retention 1/3/7d | change |
|---|---|---|---|---|
| 1 | 0.96 | 0.75 | 1.00/0.80/0.60 | first build |
| 2 | 0.96 | 0.75 | 0.80/1.00/0.60 | a name from the appraisal counts only if the text introduces the speaker by it; the cortex's "someone else" alone is moderate evidence |
| 3 | 1.00 | 0.75 | 0.80/0.60/0.20 | switch to the far likelier person; unsure (below `ALPHA_PEOPLE_CONFIDE_P`) nobody's confidences or profile come up; no "question" style feature; questions cannot contradict |
| 4 | 1.00 | 1.00 | 0.60/0.40/0.40 | opening prior mixes who spoke last with how often each talks (`ALPHA_PEOPLE_PRIOR_RECENCY`); two levels: ordinary memories at `SURE_P`, confided ones ("between us", "don't tell") at `CONFIDE_P` |
| 5 | 1.00 | 1.00 | 1.00/1.00/1.00 | the benchmark: conversations open with small talk, never a probe (61/61) |

Run 1's leak: Tobi's first message was answered as Nate with Alpha 5% sure it was Nate (it kept the old guess until another person passed 70%).
