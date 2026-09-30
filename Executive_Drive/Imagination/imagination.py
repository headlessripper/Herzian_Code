"""Simulator Alpha's imagination: think before acting.

Two modes. `foresee` is model-based action lookahead it reuses the WorldModel's
learned situation→action→outcome statistics (cheap, no LLM), the same foresight the
Planner uses, exposed cleanly. `consequence_check` is a sparing LLM "what if" for
conversation: imagine how a draft reply would land, so the caller can reconsider.
Both fail soft.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from Core.config import setting

CHECK_MAX_TOKENS = setting("ALPHA_IMAGINE_CHECK_MAX_TOKENS", 60,
                           "Token budget for imagining how a draft reply will land.")
CHECK_TEMPERATURE = setting("ALPHA_IMAGINE_CHECK_TEMPERATURE", 0.3,
                            "Temperature for the consequence check.")

log = logging.getLogger("alpha.cognition")

_CHECK_SYS = (
    "You briefly imagine how a reply will land. Given the user's message and a draft "
    "reply, answer in ONE short sentence how the user is likely to react. If the draft "
    "seems fine, reply exactly 'fine'."
)


@dataclass
class Prediction:
    outcome: str | None
    confidence: float
    source: str


class Simulator:
    def foresee(self, situation: str, action: str, world_model=None) -> Prediction:
        if world_model is not None:
            try:
                p = world_model.predict(situation, action)
                return Prediction(outcome=getattr(p, "next_state", None),
                                  confidence=float(getattr(p, "confidence", 0.0)),
                                  source="world_model")
            except Exception as e:
                log.error("foresee failed: %s", e)
        return Prediction(outcome=None, confidence=0.0, source="default")

    def consequence_check(self, user_text: str, draft_reply: str, llm) -> "str | None":
        if llm is None:
            return None
        try:
            note = llm.ask(f"User said: {user_text}\nDraft reply: {draft_reply}",
                           system=_CHECK_SYS, max_tokens=CHECK_MAX_TOKENS,
                           temperature=CHECK_TEMPERATURE)
            note = (note or "").strip()
            if not note or note.lower().strip(".") == "fine":
                return None
            return note
        except Exception as e:
            log.error("consequence check failed: %s", e)
            return None
