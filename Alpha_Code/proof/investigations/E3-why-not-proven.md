# E3 investigation: why the families did not replicate E1

Source: `Alpha_Code/proof/evidence/E3.jsonl` (unchanged) and the lessons each trial's repo-A run formed.
This note only reads them.

## Result

NOT PROVEN. Every primary arm leaned towards alpha, and alpha never did worse than rolled back
(discordant pairs 2/0, 2/0, 2/0), but no arm was significant with 10 trials and Holm over three.

## What separates the lessons that helped

A lesson is *specific* when its rule or check names the mechanism (copying, in-place change, mutation,
`dict(...)`/`list(...)`/`set(...)`). Lessons matched and were applied in every within-family B run.

| arm | lessons formed | specific | B solved with a specific lesson | B solved with a vague lesson |
|---|---|---|---|---|
| catalog | 10 | 5 | 2/5 | 0/5 |
| pipeline | 7 | 7 | 4/7 | — |
| roles | 10 | 7 | 2/7 | 0/3 |
| **all within-family** | 27 | 19 | **8/19** | **0/8** |

1. **Formation quality decides the outcome.** A vague lesson ("keep the change isolated; run the full
   test suite") never helped: its check cannot see a hidden regression. This is E1 trial 3's failure,
   now in 8 of 27 lessons instead of 1 of 10. The theme family's trap was easier to name than a sort
   or a set update.
2. **Even a specific lesson works less than half the time.** The cortex reads it and still writes the
   obvious call first; the review then runs the visible tests, which pass. Lessons act through a check
   the cortex has to carry out, and it does not always do so.
3. **Cross-family transfer failed at retrieval, not at content.** In the secondary arm 11 of 12 theme
   lessons were specific, yet none was ever shown: the lesson's scope (the theme task's text) scored
   0.12-0.19 against the new tasks, below the 0.35 a lesson needs. Alpha retrieves lessons by surface
   similarity of tasks, not by the mechanism they share.

## What this suggests (each a hypothesis for a new, preregistered experiment)

- Make formation name the mechanism: the lesson prompt should require the operation that caused the
  break and the value it changed, and reject lessons that do not name one.
- Index lessons by mechanism as well as by task text, so a lesson about changing shared state in place
  can match a task in another domain.
- Make checks executable where possible (snapshot module-level values, run the new function, compare)
  instead of relying on the cortex to read the check.

None of these changes E3.
