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
| Plasticity | **Partially validated** | learning from an observed failure; the behaviour change it causes; cross-session retention; a benefit beyond episode retrieval (E1, theme family only); the lesson persisting across cortices, both directions (E4, theme family, two Qwen3.5 sizes) | replication on other families (E3: leaned towards alpha in all three, 2/0 each, not significant); cross-family transfer (E3: lessons never retrieved); transfer across model *families* (E4 used two Qwen3.5 sizes); governance under real use (E2: mechanics 10/10, benefit 4/0, not significant); quality of the lessons it forms (E3: vague lessons never helped, 0/8) |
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
| C2 | A lesson formed while one cortex did the work keeps working when a **different cortex** does the next task: formed with Qwen3.5-9B and used by Qwen3.5-4B, and the reverse; rolling the lesson back removes the gain. | [E4](Alpha_Code/proof/reports/E4-cross-model.md) | 9B->4B: 6/10 vs 0/10, p = 0.0156; 4B->9B: 8/10 vs 0/10, p = 0.0039 (Holm 0.0156, 0.0078) |

**C1's limits:**
- one task family (the theme palette trap)
- one cortex (Qwen3.5-9B), which also served as the internal model
- 10 trials
- organs other than memory recall and Plasticity switched off
- in 9 of 10 runs the lesson worked through the review check, not the first plan
- the lesson-forming step was wrong once in 10
- **did not replicate on three new families (E3)** under a stricter metric (trap avoided and feature working)

**C2's limits:**
- one task family (the theme palette trap, the same as E1)
- both cortices are Qwen3.5 (9B and 4B); other model families could not do the base task
- each direction 10 trials; the internal model that formed the lesson was the A-stage cortex
- the 9B sprang the trap mid-run and fixed it itself (0/10 final failures), yet still formed a lesson from the regression it saw

See [the E1 investigation](Alpha_Code/proof/investigations/E1-failed-trials.md).

## Mechanisms shown working (not capabilities)

These passed in every real-model case but were not the preregistered primary test, so they do not
move any entry above *partially validated*:

- **Lesson versioning, rollback and restore** on lessons formed in real runs: 10/10 each (E2).
- **Promotion and demotion from verdicts**: a lesson supported twice was promoted every time; one
  contradicted twice was demoted every time (E2).

## Experiments

| id | question | prereg | evidence | report | status |
|---|---|---|---|---|---|
| E1 | Does Alpha learn from a mistake? (Plasticity, theme family) | `Alpha_Code/proof/prereg.json` (sha256 `95736a00…`) | `Alpha_Code/proof/evidence/run-20261110T164142Z.jsonl` (sha256 `7e46f073…`) | [E1](Alpha_Code/proof/reports/E1-plasticity-theme.md) | **PROVEN** (narrow claim C1) |
| E2 | Does learning governance work under real use? | `Alpha_Code/proof/prereg/E2.json` (sha256 `2755836b…`) | `Alpha_Code/proof/evidence/E2.jsonl` | [E2](Alpha_Code/proof/reports/E2-governance.md), [investigation](Alpha_Code/proof/investigations/E2-per-life.md) | **NOT PROVEN** (9/10 vs 5/10, discordant 4/0, p = 0.0625) |
| E3 | Does Plasticity replicate on substantially different families? | `Alpha_Code/proof/prereg/E3.json` (sha256 `fc44c6d1…`) | `Alpha_Code/proof/evidence/E3.jsonl` | [E3](Alpha_Code/proof/reports/E3-families.md), [investigation](Alpha_Code/proof/investigations/E3-why-not-proven.md) | **NOT PROVEN** (2/0 discordant in each of three families) |
| E4 | Does a lesson persist independently of the connected cortex? | `Alpha_Code/proof/prereg/E4.json` (sha256 `74b18b32…`) | `Alpha_Code/proof/evidence/E4.jsonl` | [E4](Alpha_Code/proof/reports/E4-cross-model.md) | **PROVEN** (narrow claim C2) |

E1's preregistration, evidence and report are preserved exactly as run. Later experiments get their own
files and never modify these.
