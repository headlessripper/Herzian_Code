# Alpha Code: what is proven

This page is the permanent ledger of what Alpha Code has shown. Each experiment has its own
preregistration, evidence and report (linked below). **An entry moves only on a preregistered, committed
experiment.** A success on one narrow capability never promotes the whole organ.

## The four levels

| level | means | requires |
|---|---|---|
| **Demonstrated capability** | one specific behaviour, shown in one preregistered experiment | its primary test passed (p < α), with an organ lesion or rollback removing the gain |
| **Partially validated organ** | the organ has at least one demonstrated capability, but its acceptance criteria (spec §5) are not all met | one or more demonstrated capabilities for the organ |
| **Fully validated organ** | every individual, interaction and system criterion for the organ in spec §5 passed | preregistered experiments, replicated on at least two independently built task families and with at least two different cortices |
| **Unproven capability** | built and unit-tested, but no experiment has measured it | — |

Unit tests show the mechanism works as written. They never move an entry above *unproven*.

## Where every organ stands

| organ | level | demonstrated | still untested |
|---|---|---|---|
| Plasticity | **Partially validated** | learning from an observed failure; the behaviour change it causes; cross-session retention; a benefit beyond episode retrieval (E1) | generalisation across task families; learning with one cortex and acting with another; long-term learning without regressions; governance (promotion, contradiction, demotion, versioning, rollback) under real use; quality of the lessons it forms |
| Episodic memory | Unproven | — | E1 used it only as the retrieval *baseline*, which did not help (0/10). That is not a test of the organ. |
| Procedural memory | Unproven | — | all |
| Project memory / Working memory | Unproven | — | all |
| WorldModel | Unproven | — | all (it predicts the E1 hazard in unit tests; never measured) |
| Goals / Imagination / Inquiry | Unproven | — | all |
| Drives / Reward | Unproven | — | all |
| Affect / Arousal / Regulation | Unproven | — | all |
| Identity / SelfModel | Unproven | — | all |
| Agency | Unproven | — | all |
| Whole architecture | Unproven | — | the learning curve, organ interactions, cross-model continuity |

No organ is fully validated.

## Demonstrated capabilities

| id | capability | experiment | result |
|---|---|---|---|
| C1 | After failing on one invented repo, Alpha forms a general lesson, keeps it across sessions, and uses it to avoid the same trap on a different repo of the **same family**; rolling the lesson back removes the gain, and retrieving past episodes does not reproduce it. | [E1](Alpha_Code/proof/reports/E1-plasticity-theme.md) | 8/10 vs 0/10 rolled back, 0/10 retrieval; one-sided exact McNemar p = 0.0039 |

**C1's limits:**
- one task family (the theme palette trap)
- one cortex (Qwen3.5-9B), which also served as the internal model
- 10 trials
- organs other than memory recall and Plasticity switched off
- in 9 of 10 runs the lesson worked through the review check, not the first plan
- the lesson-forming step was wrong once in 10

See [the E1 investigation](Alpha_Code/proof/investigations/E1-failed-trials.md).

## Experiments

| id | question | prereg | evidence | report | status |
|---|---|---|---|---|---|
| E1 | Does Alpha learn from a mistake? (Plasticity, theme family) | `Alpha_Code/proof/prereg.json` (sha256 `95736a00…`) | `Alpha_Code/proof/evidence/run-20261110T164142Z.jsonl` (sha256 `7e46f073…`) | [E1](Alpha_Code/proof/reports/E1-plasticity-theme.md) | **PROVEN** (narrow claim C1) |

E1's preregistration, evidence and report are preserved exactly as run. Later experiments get their own
files and never modify these.
