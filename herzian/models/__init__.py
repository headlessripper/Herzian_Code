"""Herzian's internal model ecosystem (spec §3.4): specialist roles served by small models, so the
user's primary LLM spends its context on the work.

    backends.py     where an operation can run: a specialist llama-server, an embedding server,
                    the internal model, Needle 3 in-process, GraphMemory's embedder
    registry.py     the router: role -> first available backend, falling through, with stats
    specialists.py  summarize, review_diff, extract, embed
    needle_tune.py  fine-tune Needle 3 on Herzian's labelled routing set

Run `python -m herzian.models status` to see what serves each role.
"""
from __future__ import annotations

import os

from Core.config import setting

from .backends import GraphEmbedderBackend, InternalBackend, NeedleBackend, ServerBackend
from .registry import ModelRouter, NoBackend

SPECIALIST_URL = setting("ALPHA_AC_SPECIALIST_URL", "http://127.0.0.1:8081",
                         "A llama-server with a small chat model for specialist roles ('' = none). tools/specialist_server.py starts one.")
EMBED_URL = setting("ALPHA_AC_EMBED_URL", "http://127.0.0.1:8082",
                    "A llama-server in embedding mode for code search ('' = none). tools/specialist_server.py --role embed starts one.")
SPECIALIST_KEY = setting("ALPHA_AC_SPECIALIST_API_KEY", "", "API key for the specialist and embedding servers, if they need one.")


def build_models(home: str | None, internal=None, needle=None, graph_embedder=None) -> ModelRouter:
    """`internal`, `needle`: functions returning the internal model / Needle embedder (or None) when called."""
    backends = {
        "specialist": ServerBackend("specialist", SPECIALIST_URL, ("complete",), SPECIALIST_KEY, "gpu"),
        "embedder": ServerBackend("embedder", EMBED_URL, ("embed",), SPECIALIST_KEY, "gpu"),
    }
    if internal is not None:
        backends["internal"] = InternalBackend(internal)
    if needle is not None:
        backends["needle"] = NeedleBackend(needle)
    if graph_embedder is not None:
        backends["graph"] = GraphEmbedderBackend(graph_embedder)
    return ModelRouter(backends, os.path.join(home, "model_router.json") if home else None)


__all__ = ["ModelRouter", "NoBackend", "build_models"]
