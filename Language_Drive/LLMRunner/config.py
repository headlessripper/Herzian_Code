"""Configuration and model discovery for the local LLM."""

from __future__ import annotations

import os

from Core.config import setting

DEFAULT_MODEL_FILENAME = setting(
    "ALPHA_LLM_MODEL_FILE", "DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf",
    "GGUF file name looked up in models/ (ALPHA_GGUF, a full path, wins if set).")

# DeepSeek-R1-Distill-Llama-8B settings. It is a Llama 3 8B base distilled on
# R1 reasoning traces, so the llama-3 chat format still applies; Q4_K_M is
# ~4.9GB, so expect slower CPU inference and higher RAM use. Being a reasoning
# model it emits a <think>...</think> block before its answer, which the runner
# strips and budgets for (see think_floor and LocalLLM._strip_think).
GGUF_PATH = setting("ALPHA_GGUF", "", "Full path to a GGUF model; overrides ALPHA_LLM_MODEL_FILE.")
_THREADS = setting("ALPHA_LLM_THREADS", 0, "CPU threads for llama.cpp; 0 = auto-detect.")
DEFAULTS = {
    "n_ctx": setting("ALPHA_LLM_CONTEXT", 8192,
                     "Context window in tokens (the model supports 8192)."),
    "n_threads": _THREADS or None,   # None -> llama.cpp auto-detects
    "n_gpu_layers": setting("ALPHA_LLM_GPU_LAYERS", 0,
                            "Layers offloaded to the GPU; 0 = CPU only, -1 = all (needs a CUDA build)."),
    "chat_format": setting("ALPHA_LLM_CHAT_FORMAT", "llama-3", "llama.cpp chat template name."),
    "verbose": setting("ALPHA_LLM_VERBOSE", True, "llama.cpp load/inference logging."),
    # Reasoning models spend their first hundreds of tokens inside <think>.
    # Any generation on such a model is floored to at least this many tokens so
    # the model can finish thinking AND still emit its actual answer/JSON; an
    # instruct-model call site's small max_tokens would otherwise truncate
    # mid-thought and yield an empty result. Ignored for non-reasoning models.
    "think_floor": setting("ALPHA_LLM_THINK_FLOOR", 640,
                           "Minimum tokens per call on a reasoning model, so it can finish <think> and answer."),
}


def find_model(explicit: str | None = None) -> str | None:
    """Locate the GGUF model. Checks an explicit path, the ALPHA_GGUF env var,
    then DEFAULT_MODEL_FILENAME in the project's models/ folder, the current
    directory, and the project root."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("ALPHA_GGUF") or GGUF_PATH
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
