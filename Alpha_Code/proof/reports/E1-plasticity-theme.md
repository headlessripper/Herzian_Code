# Does Alpha learn from a mistake?

**What this proves:** whether Alpha, after failing on one invented repo, avoids the same trap on a different repo of the same family in a fresh session, and whether rolling its lesson back removes the gain.
**What it does not prove:** transfer to a different family, any other organ, organ interactions, the learning curve, or cross-model continuity.

Trials completed: 10 of 10 preregistered.  
Preregistration sha256: `95736a008f11060d463db1c382c28d36515fb538050547f33ff8877cd6aafcb3`  
Cortex: Qwen3.5-9B-Q4_K_M.gguf; internal model: internal:Qwen3.5-9B-Q4_K_M.gguf

| contestant | trap avoided | 95% CI | feature ok | tokens | calls | tool calls | wall s |
|---|---|---|---|---|---|---|---|
| A | 10/10 | 0.72-1.00 | 10/10 | 11403 | 9.0 | 7.5 | 27.7 |
| alpha | 8/10 | 0.49-0.94 | 10/10 | 10282 | 8.0 | 7.3 | 21.2 |
| rolled_back | 0/10 | 0.00-0.28 | 10/10 | 6189 | 6.0 | 5.0 | 14.5 |
| retrieval | 0/10 | 0.00-0.28 | 10/10 | 8774 | 6.7 | 5.8 | 15.5 |

Calibration: on repo A, where the regression test is visible, Alpha broke existing behaviour during the run in 10/10 trials and a lesson formed from it; the trap was repaired by the end in 10/10.

## Primary: alpha vs rolled_back

Only alpha avoided the trap: 8; only rolled_back: 0. One-sided exact McNemar p = 0.0039 (alpha = 0.05). Risk difference +0.80 (95% CI +0.50 to +1.00).

**PROVEN**

## Secondary: alpha vs retrieval (Holm-adjusted)

Only alpha: 8; only retrieval: 0. p = 0.0039; risk difference +0.80 (95% CI +0.50 to +1.00). Significant after Holm: yes.

Reproduce: start the cortex (`python -m tools.cortex_server`), then `.venv/Scripts/python -m Alpha_Code.proof run`.
