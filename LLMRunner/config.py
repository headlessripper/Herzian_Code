"""Configuration and model discovery for the local LLM."""

from __future__ import annotations

import os

DEFAULT_MODEL_FILENAME = "Alpha.gguf"

# Llama 3.2 1B Instruct settings (from the GGUF metadata).
DEFAULTS = {
    "n_ctx": 4096,          # model supports 131072; keep modest for RAM/speed
    "n_threads": None,      # None -> llama.cpp auto-detects
    "n_gpu_layers": 0,      # CPU by default; raise if a CUDA build is installed
    "chat_format": "llama-3",
    "verbose": False,
}


def find_model(explicit: str | None = None) -> str | None:
    """Locate the GGUF model. Checks an explicit path, ALPHA_GGUF env var, then
    Alpha.gguf in the current directory and this package's parent."""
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
