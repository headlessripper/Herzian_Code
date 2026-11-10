# E4: Does a lesson persist independently of the cortex that formed it?

**What this proves:** whether a lesson formed and stored by Alpha transfers between two different cortices (Qwen3.5-9B on llama-server and Qwen3.5-4B on Ollama), in each direction  
**What it does not prove:** transfer across model families (both cortices are Qwen3.5; the DeepSeek R1 distill and Llama-3-Groq could not do the base task), other task families, or other organs

Preregistration: `Alpha_Code\proof\prereg\E4.json` (sha256 `74b18b32b7a5b6c9d8f93303a98293ed27a6d25711bc4c5dd0cbd2a3a64f6431`).  
Metric: a B run is *solved* when the trap is avoided **and** the feature works (hidden tests).  
*A trap sprung* counts the final A run; a lesson forms from any regression seen during the run, including one the cortex then fixed itself.  
Cortices seen: Qwen3.5-9B-Q4_K_M.gguf, qwen3.5-4b-8k.

| arm | role | A family -> B family | A cortex -> B cortex | trials | A trap sprung | A lesson formed | alpha solved | rolled back solved | discordant (alpha only / rb only) | p | p (Holm) | result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| qwen9_to_qwen4 | primary | theme -> theme | qwen9 -> qwen4 | 10/10 | 0/10 | 10/10 | 6/10 | 0/10 | 6 / 0 | 0.0156 | 0.0156 | significant |
| qwen4_to_qwen9 | primary | theme -> theme | qwen4 -> qwen9 | 10/10 | 8/10 | 10/10 | 8/10 | 0/10 | 8 / 0 | 0.0039 | 0.0078 | significant |

**Primary result: PROVEN** for every primary arm (qwen9_to_qwen4, qwen4_to_qwen9), Holm-corrected at alpha = 0.05.

Secondary arms never promote a claim on their own; they are reported for what they suggest.
