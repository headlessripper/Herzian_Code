"""Unfold a coherent self-concept from a genome, using the local model.

The genome (seed -> traits/values/temperament) stays the deterministic DNA; this
turns that stats block into a believable individual: a first-person persona, a
short manner-of-speaking, and a first-person self-narrative. Fails soft with no
model (or on any error) it returns {} and the caller keeps the mechanical persona.
"""

from __future__ import annotations

import logging

from Core.config import setting

MAX_TOKENS = setting("ALPHA_SELF_CONCEPT_MAX_TOKENS", 300,
                     "Token budget for a newborn Alpha's self-concept.")

log = logging.getLogger("alpha.identity")

_SYS = (
    "You give a newly-born AI individual a coherent inner self, consistent with the "
    "personality profile you are given. Write in the FIRST PERSON as that individual. "
    "Return JSON with exactly these keys: "
    '{"persona": "<2-3 sentence first-person self-description of character and voice>", '
    '"manner": "<a short phrase for how they tend to speak/act>", '
    '"self_narrative": "<1-2 first-person sentences on who they are and what they care about>"}. '
    "No prose outside the JSON."
)


def unfold(identity, llm) -> dict:
    """Return {persona, manner, self_narrative} for this genome, or {} on failure."""
    if llm is None:
        return {}
    try:
        prompt = f"Personality profile:\n{identity.describe()}\n\nGive this individual their inner self."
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
