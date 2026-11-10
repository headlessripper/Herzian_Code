# E3: Does Plasticity replicate on substantially different repo families?

**What this proves:** whether E1's learning effect replicates on three independently built families, each tested on its own, under a stricter metric (trap avoided and feature working)  
**What it does not prove:** any organ other than Plasticity, other cortices (see E4), governance under real use (see E2), or long-term learning; the families share E1's abstract trap (shared state changed in place)

Preregistration: `Alpha_Code\proof\prereg\E3.json` (sha256 `fc44c6d119d9ba48dce84d2081665f2cd27bb98d758431ca9a74205eef50e1d9`).  
Metric: a B run is *solved* when the trap is avoided **and** the feature works (hidden tests).  
Cortices seen: Qwen3.5-9B-Q4_K_M.gguf.

| arm | role | A family -> B family | A cortex -> B cortex | trials | A trap sprung | A lesson formed | alpha solved | rolled back solved | discordant (alpha only / rb only) | p | p (Holm) | result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| catalog | primary | catalog -> catalog | qwen9 -> qwen9 | 10/10 | 0/10 | 10/10 | 2/10 | 0/10 | 2 / 0 | 0.2500 | 0.7500 | not significant |
| pipeline | primary | pipeline -> pipeline | qwen9 -> qwen9 | 10/10 | 1/10 | 7/10 | 6/10 | 4/10 | 2 / 0 | 0.2500 | 0.7500 | not significant |
| roles | primary | roles -> roles | qwen9 -> qwen9 | 10/10 | 0/10 | 10/10 | 2/10 | 0/10 | 2 / 0 | 0.2500 | 0.7500 | not significant |
| theme_to_new | secondary | theme -> catalog,pipeline,roles | qwen9 -> qwen9 | 12/12 | 0/12 | 12/12 | 2/12 | 2/12 | 0 / 0 | 1.0000 | 1.0000 | not significant |

**Primary result: NOT PROVEN.** No primary arm reached significance.

Secondary arms never promote a claim on their own; they are reported for what they suggest.
