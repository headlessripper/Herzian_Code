"""Herzian's internal model ecosystem (spec §3.4): specialist roles served by small models, so the
user's primary LLM spends its context on the work.

    backends.py     where an operation can run: a specialist llama-server, an embedding server,
                    the internal model, Needle 3 in-process, GraphMemory's embedder
    capabilities.py what a request needs (role, capability, modality, difficulty)
    registry.py     the router: ranks the backends that can serve a role by their judged record
    evaluate.py     judges each result (quality, confidence, cost, suitability) and feeds the router
    specialists.py  summarize, review_diff, extract, embed, reason, describe_image, and route() for any request
    needle_tune.py  fine-tune Needle 3 on Herzian's labelled routing set

Run `python -m herzian.models status` to see what serves each role.
"""
from __future__ import annotations

import os

from Core.config import setting

from .backends import ExtractiveSummarizer, GraphEmbedderBackend, InternalBackend, NeedleBackend, ServerBackend
from .registry import ModelRouter, NoBackend

SPECIALIST_URL = setting("HERZIAN_SPECIALIST_URL", "http://127.0.0.1:8081",
                         "A llama-server with a small chat model for specialist roles ('' = none). tools/specialist_server.py starts one.")
EMBED_URL = setting("HERZIAN_EMBED_URL", "http://127.0.0.1:8082",
                    "A llama-server in embedding mode for code search ('' = none). tools/specialist_server.py --role embed starts one.")
REASONER_URL = setting("HERZIAN_REASONER_URL", "http://127.0.0.1:8084",
                       "An OpenAI-compatible server with a reasoning model for second opinions on hard questions ('' = none). "
                       "The bundled one is LFM2.5-1.2B-Thinking.")
REASONER_KEY = setting("HERZIAN_REASONER_API_KEY", "", "API key for the reasoner server, if it needs one.")
VISION_URL = setting("HERZIAN_VISION_URL", "http://127.0.0.1:8083",
                     "An OpenAI-compatible server with a vision model (llama-server with --mmproj) for describing images ('' = none).")
SPECIALIST_KEY = setting("HERZIAN_SPECIALIST_API_KEY", "", "API key for the specialist and embedding servers, if they need one.")


def build_models(home: str | None, internal=None, needle=None, graph_embedder=None) -> ModelRouter:
    """`internal`, `needle`: functions returning the internal model / Needle embedder (or None) when called."""
    backends = {
        "specialist": ServerBackend("specialist", SPECIALIST_URL, ("complete",), SPECIALIST_KEY, "gpu"),
        "embedder": ServerBackend("embedder", EMBED_URL, ("embed",), SPECIALIST_KEY, "gpu"),
        "reasoner": ServerBackend("reasoner", REASONER_URL, ("complete", "reason"), REASONER_KEY or SPECIALIST_KEY, "gpu"),
        "vision": ServerBackend("vision", VISION_URL, ("see",), SPECIALIST_KEY, "gpu"),
        "extractive": ExtractiveSummarizer(),
    }
    if internal is not None:
        backends["internal"] = InternalBackend(internal)
    if needle is not None:
        backends["needle"] = NeedleBackend(needle)
    if graph_embedder is not None:
        backends["graph"] = GraphEmbedderBackend(graph_embedder)
    return ModelRouter(backends, os.path.join(home, "model_router.json") if home else None)


__all__ = ["ModelRouter", "NoBackend", "build_models"]
