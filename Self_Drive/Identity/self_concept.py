"""Unfold a coherent self-concept from a genome, using the local model.

The genome (seed -> traits/values/temperament) stays the deterministic DNA; this
turns that stats block into a believable individual: a first-person persona, a
short manner-of-speaking, and a first-person self-narrative. Fails soft with no
model (or on any error) it returns {} and the caller keeps the mechanical persona.
"""

from __future__ import annotations

import logging

from Core.config import setting
from Core.system_msg import msg, render

MAX_TOKENS = setting("ALPHA_SELF_CONCEPT_MAX_TOKENS", 300,
                     "Token budget for a newborn Alpha's self-concept.")

log = logging.getLogger("alpha.identity")

_SYS = msg("self/self_concept")


def unfold(identity, llm) -> dict:
    """Return {persona, manner, self_narrative} for this genome, or {} on failure."""
    if llm is None:
        return {}
    try:
        prompt = render("self/self_concept_request", profile=identity.describe(temperament=False))
        data = llm.json(prompt, system=_SYS, max_tokens=MAX_TOKENS)
        if not isinstance(data, dict):
            return {}
        return {
            "persona": str(data.get("persona", "") or "").strip(),
            "manner": str(data.get("manner", "") or "").strip(),
            "self_narrative": str(data.get("self_narrative", "") or "").strip(),
        }
    except Exception as e:
        log.warning("self-concept unfold failed, keeping mechanical persona: %s", e)
        return {}
