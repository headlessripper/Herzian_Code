"""Reading, step two: understand a passage and keep what it teaches.

The cortex names the passage's concepts and the facts it states; each fact
becomes a memory tagged with where it was read, filed under those concepts,
so sleep's merge and hierarchy organize it and recall can reach it."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from Core.config import setting
from Core.system_msg import msg

MAX_CONCEPTS = setting("ALPHA_READ_MAX_CONCEPTS", 6, "Concepts kept per passage read.")
MAX_FACTS = setting("ALPHA_READ_MAX_FACTS", 5, "Facts kept per passage read.")
MAX_FACT_CHARS = setting("ALPHA_READ_MAX_FACT_CHARS", 300, "Longest fact kept from a passage (characters).")
MAX_TOKENS = setting("ALPHA_READ_MAX_TOKENS", 400, "Token budget for understanding one passage.")

log = logging.getLogger("alpha.reading")

_SYSTEM = msg("reading/grounder")


@dataclass
class GroundResult:
    concepts: list[str] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)


def _strings(value, cap: int, max_chars: int) -> list[str]:
    out: list[str] = []
    if not isinstance(value, list):
        return out
    for x in value:
        if not isinstance(x, str):
            continue
        s = " ".join(x.split())[:max_chars]
        if s and s not in out:
            out.append(s)
        if len(out) >= cap:
            break
    return out


class Grounder:
    def __init__(self, llm, memory):
        self.llm = llm
        self.memory = memory

    def ground(self, passage: str, title: str) -> GroundResult:
        try:
            raw = self.llm.json(f"Title: {title}\n<passage>\n{passage}\n</passage>",
                                system=_SYSTEM, max_tokens=MAX_TOKENS)
        except Exception as e:
            log.error("grounding failed: %s", e)
            return GroundResult()
        if not isinstance(raw, dict):
            return GroundResult()
        concepts = [c.lower() for c in _strings(raw.get("concepts"), MAX_CONCEPTS, 60)]
        from .filler import is_filler_fact
        facts = [f for f in _strings(raw.get("facts"), MAX_FACTS, MAX_FACT_CHARS) if not is_filler_fact(f)]
        stored = []
        for fact in facts:
            try:
                web = title.startswith("Wikipedia: ")
                self.memory.remember(fact, mentions=concepts or None, source="web" if web else "read",
                                     origin=title[len("Wikipedia: "):] if web else title)
                stored.append(fact)
            except Exception as e:
                log.error("storing a read fact failed: %s", e)
        if stored and concepts:
            try:
                self.memory.seed_similar(concepts)
            except Exception as e:
                log.error("linking read concepts failed: %s", e)
        return GroundResult(concepts, stored)
