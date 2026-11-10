# E2: does learning governance work under real use?

**What this proves:** whether verdicts that contradict a lesson demote it, and whether that stops the lesson doing harm where its rule is wrong; plus promotion, versioning, rollback and restore on lessons formed in real runs.  
**What it does not prove:** that Alpha can tell for itself when a lesson is wrong (verdicts come from hidden tests, standing in for a user or CI), scope refinement (a lesson has one scope), other families or cortices, or other organs.

Preregistration: `Alpha_Code/proof/prereg/E2.json` (sha256 `2755836b0ed2859d56293a3ccf33720e36fdd74449d27ad593b3d7ffb2316ca8`).  
Lives completed: 10 of 10.  
Cortices seen: Qwen3.5-9B-Q4_K_M.gguf.

## Governance, step by step

| measure | result |
|---|---|
| lesson formed on theme repo A | 10/10 |
| theme B runs solved with the lesson (2 per life) | 10/20 |
| promoted to established after two verdicts | 5/10 |
| lesson matched on the first live repo | 5/10 |
| matched there and the run was wrong | 4/10 |
| demoted after two live verdicts | 9/10 |
| rollback removes the lesson, history kept | 10/10 |
| restore brings back its best version | 10/10 |

## Tests

| test | n | solved | discordant | p (one-sided exact McNemar) |
|---|---|---|---|---|
| primary: live repo, governed vs frozen | 10 | 9 vs 5 | 4 / 0 | 0.0625 |
| secondary: theme repo, frozen vs governed (cost of demotion) | 10 | 5 vs 1 | 4 / 0 | 0.0625 |

**Primary result: NOT PROVEN** at alpha = 0.05.

The secondary test never promotes a claim; it measures a known limit (one scope per lesson).
