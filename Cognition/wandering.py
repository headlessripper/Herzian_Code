"""Wanderer — Alpha's default-mode mind: it wanders and dreams.

When idle, instead of only replaying known memories (Phase 4), Alpha recombines two
DISTANT concepts — two entities the graph has never directly linked — and lets the
model find a novel connection. The resulting dream forges a new weak associative edge
(so the creative link persists and can be recalled) and is stored as a memory. This
is where genuinely new thought, not just recall, comes from. Fails soft.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass

log = logging.getLogger("alpha.cognition")

_SYS = (
    "You are a mind quietly wandering. Given two unrelated ideas, have ONE short, "
    "genuine first-person thought that connects them in a fresh or surprising way. "
    "One or two sentences, no preamble."
)


@dataclass
class Dream:
    text: str
    a: str
    b: str


class Wanderer:
    def __init__(self, memory, rng=None):
        self.memory = memory
        self.rng = rng or random.Random()

    def _pick_unlinked_pair(self):
        """Two concept names the graph has NOT directly linked, or None."""
        try:
            nodes = list(self.memory.storage.all_entities())
            if len(nodes) < 2:
                return None
            linked = set()
            for e in self.memory.storage.all_edges():
                linked.add((e.src, e.dst))
                linked.add((e.dst, e.src))
            # a few attempts to find an unlinked, distinct pair
            for _ in range(12):
                a, b = self.rng.sample(nodes, 2)
                if (a.id, b.id) not in linked:
                    return (a.name, b.name)
        except Exception as e:
            log.error("pick_unlinked_pair failed: %s", e)
        return None

    def wander(self, llm) -> "Dream | None":
        if llm is None:
            return None
        pair = self._pick_unlinked_pair()
        if pair is None:
            return None
        a, b = pair
        try:
            text = llm.ask(f"Idea one: {a}\nIdea two: {b}", system=_SYS,
                           max_tokens=80, temperature=0.9)
            text = (text or "").strip()
            if not text:
                return None
            return Dream(text=text, a=a, b=b)
        except Exception as e:
            log.error("wander failed: %s", e)
            return None

    def integrate(self, dream: "Dream", memory=None) -> None:
        """Persist the dream: a new weak associative edge between its two concepts, and
        the dream text as a memory. Fail-soft."""
        mem = memory or self.memory
        try:
            mem.relate(dream.a, "wondered", dream.b, weight_delta=0.5)
            mem.remember(dream.text, mentions=[dream.a, dream.b])
        except Exception as e:
            log.error("dream integrate failed: %s", e)
