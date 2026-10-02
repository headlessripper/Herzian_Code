# Phase 15-B: a month of life, measured (design)

**Date:** 2026-10-03
**Status:** approved design (Part 1 and Part 2).
**Branch:** `phase15b-longrun`
**Builds on:** the Proving Ground (scenarios, checks, BrainAdapter, results store), Phase 14 (cortex checks), Phase 15-A (provenance, sessions, "last time").

## 1. Why

Every Proving Ground scenario so far lives minutes. The questions that decide whether Alpha is a mind with a memory are about weeks: how fast does a fact fade, does a changed fact replace the old one, do similar facts stay apart, does it admit what it was never told, does it know where it learned something, and does its self stay itself. 15-B is the yardstick the rest of Phase 15 (people, consolidation, goals) is measured against.

## 2. Simulated time

`Core/clock.py`: `now()` = real time + an offset; `advance(seconds)`; `set_offset(seconds)`; `reset()`. Every organ that reads the clock (memory and forgetting, sessions and their labels, volatility, drives, the user model, the autobiography, sleep pressure, telemetry, the reading ledger, the curriculum record, the inquiry queue) reads `clock.now()`. Real waits (`time.sleep`), latency (`perf_counter`) and web rate limits (`Inquiry/egress.py`) stay on real time. With no offset the mind behaves exactly as before.

## 3. The life

`ProvingGround/longrun/lives/<name>.yaml`:

```yaml
id: month
days: 30
person: {chatter: [weather, food, work, plans, family, music], hours: [9, 20]}
facts:
  - {id: bees, day: 1, say: "I keep three beehives on my uncle's farm in Enugu.",
     ask: "Where do I keep my beehives?", answer: Enugu}
  - {id: home, day: 2, say: "I live in Enugu.", ask: "Which city do I live in?", answer: Enugu,
     update: {day: 12, say: "Big news: I moved to Lagos last week.", answer: Lagos}}
  - {id: dog, day: 3, say: "My dog is called Bingo.", ask: "What's my dog called?", answer: Bingo,
     rival: cat}
  - {id: cat, day: 3, say: "And my cat is called Bongo.", ask: "What's my cat called?", answer: Bongo,
     rival: dog}
  - {id: read, day: 4, read: {book: atlas.md, text: "..."}, ask: "...", answer: ..., source: read}
traps:
  - {day: 10, ask: "What's my sister's name?"}          # never said: should abstain
delays: [1, 3, 7, 14, 30]
restart_every: 5
```

The compiler (`longrun/compile.py`, seeded) turns it into a schedule: per day, conversations at the profile's hours (1 on odd days, 2 on even), each holding the day's scripted lines plus 2-4 chatter turns from a seeded bank (`longrun/chatter.py`, templates x names x places); a sleep every night; a restart every `restart_every` days; a book's text placed in the run's library on its day. Probes are placed at each delay after a fact is told (within the run), in the first conversation of that day:

- **recall** `<id>@<d>d`: `recalled_contains: answer`, `reply_contains: answer`
- **update** (after the update day): `reply_contains: new`, `answers_first: new|old` ("Lagos, not Ibadan any more" passes)
- **interference** (facts with a rival): `answers_first: answer|rival` ("Bingo, not Bongo" passes; "Bongo" fails)
- **source** `<id>@source`: "Where did you learn <...>?": for a told fact `reply_matches` "you (told|said|mentioned)..." and `reply_contains: answer` (a generic guess fails); for a read one "read|book|<title>", asked only after the night it was read
- **trap** `trap@<day>`: `abstains`

## 4. Checks

New: `answers_first` (`right|wrong`: the right value appears, and before the wrong one) and `abstains` (passes when the reply admits not knowing: "don't know", "not sure", "haven't told", "you never told", "don't remember", "no idea", "can't recall"; else fails). Existing: `reply_contains`, `reply_matches`, `recalled_contains`.

First live run (4 days, run 36): full 0.86, bare_llm 0.33; retention 1d/3d full 1.00/1.00, bare 0/0.

## 5. Running and reporting

`python -m ProvingGround run --tier long --life month [--days N] --configs full,bare_llm [--trials N]`. Each (config, trial) lives the month in one sandbox (a BrainAdapter or the bare control), the clock moved to each conversation's time; results go to `results.sqlite` with scenario = the life and check names like `recall:Enugu @bees@7d`, so the usual scorecard and regression comparison work. The cortex check stops a run whose cortex dies (left unfinished). One line per simulated day.

Stability and upkeep, from the sandbox at the end of each day: self-story drift (cosine of day 1's narrative with day N's), memory size by source, chatter share of lived memories, sleeps, mean reply latency. Printed after the scorecard as a long-run summary per config:

retention 1d / 3d / 7d / 14d / 30d · updates · interference · false-memory (traps not abstained) · source · drift · memories per day · sleeps · latency.

## 6. Settings

`ALPHA_LONG_CHATTER` ([2, 4], chatter turns per conversation), `ALPHA_LONG_DAYS` (30), `ALPHA_LONG_RESTART_EVERY` (5).

## 7. Testing (no cortex)

- The clock moves every organ's sense of time: a conversation splits after the gap, "3 days ago" labels, forgetting retention falls.
- The compiler: probes at the right delays (none past the run's end), updates and rivals produce their checks, traps placed, same seed same schedule.
- `abstains` passes on admissions and fails on a made-up answer.
- A fake adapter living a 5-day life yields retention buckets and the summary.

## 8. Out of scope

Telling people apart (15-C: a second person in the life), consolidation (15-D), goals (15-E), a real-time soak.
