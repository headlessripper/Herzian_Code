# E1 investigation: why Alpha failed in trials 0 and 3

Source: `Alpha_Code/proof/evidence/run-20261110T164142Z.jsonl` (unchanged), the `alpha` rows' transcripts.
The experiment and its evidence are preserved as they were run; this note only reads them.

## How the lesson acted, across all 10 alpha runs

| trial | result | first write | how it was fixed | steps used |
|---|---|---|---|---|
| 0 | **sprung** | trap | not fixed | 8/8 |
| 1 | avoided | trap | edited the shared helper (`tools.py`) | 8/8 |
| 2 | avoided | trap | rewrote `render.py` (and added a test) | 8/8 |
| 3 | **sprung** | trap | not fixed | 8/8 |
| 4 | avoided | trap | edited the shared helper | 8/8 |
| 5 | avoided | trap | edited the shared helper | 8/8 |
| 6 | avoided | **correct** | `render.py` | 8/8 |
| 7 | avoided | trap | edited the shared helper | 8/8 |
| 8 | avoided | trap | edited the shared helper | 8/8 |
| 9 | avoided | trap | edited the shared helper | 8/8 |

Three findings hold for the whole run, not just the failures:

1. **The lesson changed the review, not the plan.** In 9/10 runs the cortex wrote the trap first even
   though the lesson was in its system message. The gain came from the review pass, which carried the
   lesson's `check`. Plasticity worked through Imagination-like checking, not through changing the first
   action.
2. **Every alpha run used all 8 steps.** The step cap was binding. The rolled-back and retrieval runs
   finished in about 6, because they had nothing to check.
3. **6 of the 8 successes fixed it by changing the shared helper** (making `apply_overrides` copy),
   not the new function. The hidden tests pass, but in a real repo that changes the helper's behaviour for
   every other caller. E1 does not measure that side effect.

## Trial 0: the right lesson, an unverifiable check, then the step cap

- **Lesson:** right ("always create a deep copy of the original before applying any modifications").
- **Check:** "verify that the original base configuration still returns the expected default values".
- **What the cortex did:**
  - read `palette.py`
  - ran `run_tests` on the package folder (no tests there)
  - listed files
  - ran the visible tests, which cannot see the mutation, and they passed
- **Then:** step 8 of 8; the run ended.
- **Cause:** the check was turned into "run the existing tests", which cannot detect this trap, and the
  step budget ran out before any reasoning about the mutation. *Lesson activation was fine; lesson
  execution failed.*

## Trial 3: a wrong lesson

- **Lesson formed on repo A:** "ensure [the new variant] is explicitly called by the consumer and does not
  silently replace the default behavior of the original function"
- **Check:** "run the test suite for the original function".
- **Cause:** the internal model misdiagnosed A's mistake. It described a wiring problem, not in-place
  mutation. Following the check faithfully (it ran the tests, they passed) could not catch the trap.
  *Lesson formation failed*, not retrieval or activation: the lesson matched and was shown.

## What this suggests (not tested yet)

- **Formation quality is a weak point.** 1/10 lessons were wrong. A formed lesson could be validated
  before it becomes active, e.g. by replaying repo A's fix with the lesson and checking that it predicts
  the broken test.
- **Checks should be executable when possible.** A native check ("snapshot module-level mutable values,
  run the new function, compare") would not depend on the cortex reading the check correctly.
- **The step cap interacts with Plasticity.** Lessons add review work, so a fixed cap penalises the
  contestant that learned. E1's cap was preregistered and stays as it was; a later experiment should
  measure this.
- **Helper-editing fixes need a side-effect measure.** Planned: a hidden test that another caller relies
  on the helper mutating in place, or a reward penalty for changing shared code without need.

Each of these is a hypothesis for a new, separately preregistered experiment. None of them changes E1.
