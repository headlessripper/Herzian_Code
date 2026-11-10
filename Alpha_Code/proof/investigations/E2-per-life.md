# E2 investigation: where the power went

Source: `Alpha_Code/proof/evidence/E2.jsonl` (unchanged). This note only reads it.

## Result

NOT PROVEN at alpha = 0.05: governed solved the post live repo 9/10, frozen 5/10, discordant 4/0,
p = 0.0625. The mechanics held in every life: rollback 10/10, restore 10/10, version history kept.

## Two kinds of life

| lives | what the lesson did on the two theme support repos | then |
|---|---|---|
| 0, 1, 5, 6, 8 | solved both: **promoted** to established | matched both live repos and was wrong on them; demoted in 4 of 5 (life 0 was wrong only once, so it stayed). In those 4 the governed Alpha solved the post live repo and the frozen one did not: **4/4** |
| 2, 3, 4, 7, 9 | failed both: **demoted before any contradiction** | nothing left to test: governed and frozen both held a demoted lesson |

1. **Governance did what it is for whenever it had a working lesson to govern.** Promotion after two
   supporting verdicts, demotion after two contradicting ones, and the demotion stopped the harm (4/4).
2. **Half the lives never reached the test**, because the lesson formed on repo A did not help on the
   same family's repo B, so its own verdicts demoted it. That is the formation-quality problem E3
   found (vague lessons never helped), not a governance fault.
3. **Credit assignment is blunt.** A verdict is recorded on every lesson the run used. A good lesson the
   cortex failed to follow is demoted like a wrong one. Telling "the lesson was wrong" from "the lesson
   was not followed" needs the transcript (did the run do what the lesson said?).
4. **The cost of demotion is real** (secondary, 4/0): with one scope per lesson, demoting it where it is
   wrong also removes it where it was right.

## What this suggests (each a hypothesis for a new, preregistered experiment)

- Better lesson formation (failing test source, a named mechanism) should leave more lives with a
  working lesson, which is what E2's primary test needs.
- Record a contradiction only when the run followed the lesson; otherwise record "not followed".
- Narrow a contradicted lesson's scope (a split: where it holds, where it does not) instead of demoting
  it everywhere.
