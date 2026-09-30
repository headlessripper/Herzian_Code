"""Configuration and model discovery for the local LLM."""

from __future__ import annotations

import os

DEFAULT_MODEL_FILENAME = "DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf"

# DeepSeek-R1-Distill-Llama-8B settings. It is a Llama 3 8B base distilled on
# R1 reasoning traces, so the llama-3 chat format still applies; Q4_K_M is
# ~4.9GB, so expect slower CPU inference and higher RAM use. Being a reasoning
# model it emits a <think>...</think> block before its answer, which the runner
# strips and budgets for (see think_floor and LocalLLM._strip_think).
DEFAULTS = {
    "n_ctx": 8192,          # model supports 8192; keep modest for RAM/speed
    "n_threads": None,      # None -> llama.cpp auto-detects
    "n_gpu_layers": 0,      # CPU by default; raise if a CUDA build is installed
    "chat_format": "llama-3",
    "verbose": True,
    # Reasoning models spend their first hundreds of tokens inside <think>.
    # Any generation on such a model is floored to at least this many tokens so
    # the model can finish thinking AND still emit its actual answer/JSON; an
    # instruct-model call site's small max_tokens would otherwise truncate
    # mid-thought and yield an empty result. Ignored for non-reasoning models.
    "think_floor": 640,
}


def find_model(explicit: str | None = None) -> str | None:
    """Locate the GGUF model. Checks an explicit path, the ALPHA_GGUF env var,
    then DEFAULT_MODEL_FILENAME in the project's models/ folder, the current
    directory, and the project root."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("ALPHA_GGUF")
    if env:
        candidates.append(env)
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))  # Language_Drive/LLMRunner -> project
    candidates.append(os.path.join(root, "models", DEFAULT_MODEL_FILENAME))
    candidates.append(os.path.join(os.getcwd(), DEFAULT_MODEL_FILENAME))
    candidates.append(os.path.join(root, DEFAULT_MODEL_FILENAME))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None
