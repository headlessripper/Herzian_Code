"""Configuration and model discovery for the local LLM."""

from __future__ import annotations

import os

DEFAULT_MODEL_FILENAME = "dolphin-2.9-llama3-8b-q4_K_M.gguf"

# Llama-3-Groq-8B Tool Use settings. It is a Llama 3 8B fine-tune, so the
# llama-3 chat format still applies; it is larger (Q4_K_M ~4.9GB) than the old
# 1B model, so expect slower CPU inference and higher RAM use.
DEFAULTS = {
    "n_ctx": 8192,          # model supports 8192; keep modest for RAM/speed
    "n_threads": None,      # None -> llama.cpp auto-detects
    "n_gpu_layers": 0,      # CPU by default; raise if a CUDA build is installed
    "chat_format": "llama-3",
    "verbose": True,
}


def find_model(explicit: str | None = None) -> str | None:
    """Locate the GGUF model. Checks an explicit path, the ALPHA_GGUF env var,
    then DEFAULT_MODEL_FILENAME in the current directory and this package's
    parent."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("ALPHA_GGUF")
    if env:
        candidates.append(env)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(os.getcwd(), DEFAULT_MODEL_FILENAME))
    candidates.append(os.path.join(os.path.dirname(here), DEFAULT_MODEL_FILENAME))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None
