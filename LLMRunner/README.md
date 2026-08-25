# LLMRunner — the hook-up layer

Runs **Alpha.gguf** (Meta **Llama 3.2 1B Instruct**, Q8_0, ~1.3 GB) locally via
`llama-cpp-python`, and fills the LLM seams the earlier phases left open. No API
key, no network — Alpha's "language cortex" is now local and private.

## What it replaces

Alpha.py previously sent its reasoning to **OpenRouter** (cloud) with a bearer
key, in `WindowsAutomationAI.get_interpretation` and `ExtendedNLU`. `LocalLLM`
returns the same thing (`choices[0].message.content`) from the on-disk model.

## Pieces

| Class | Fills | Does |
|---|---|---|
| `LocalLLM` | the cloud LLM call | `chat` / `ask` / `json` on Alpha.gguf |
| `LLMExtractor` | GraphMemory `set_extractor` | text → knowledge-graph concepts & relations |
| `LLMReasoner` | CognitiveLoop `Reasoner` | LLM chooses an action + predicts outcome inside the loop |

## Install & run

```bash
pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu
python -m pytest LLMRunner/tests -q
```

Live tests load the model; they skip automatically if `llama_cpp` or `Alpha.gguf`
is missing. The model is found via `Alpha.gguf` in the project root, or the
`ALPHA_GGUF` env var.

## Use

```python
from LLMRunner import LocalLLM, LLMExtractor, LLMReasoner
from GraphMemory import GraphMemory

llm = LocalLLM()                       # loads Alpha.gguf (~2s)
print(llm.ask("What are you?"))

memory = GraphMemory("alpha_memory.sqlite")
LLMExtractor(llm).attach_to(memory)    # now remember(text) auto-builds the graph
memory.remember("Nate is building Alpha.")

# LLM as the loop's reasoner:
# CognitiveLoop(memory, effector, reasoner=LLMReasoner(llm))
```

## Notes

- **License:** Alpha.gguf is Meta's Llama 3.2 1B Instruct under the Llama 3.2
  Community License. Keep "Built with Llama" attribution.
- Q8_0 on CPU loads in ~2s and generates fast enough for interactive use. For
  NVIDIA GPU, install a CUDA wheel and set `n_gpu_layers > 0`.
- `n_ctx` defaults to 4096 (model supports 131072) to keep RAM modest.
