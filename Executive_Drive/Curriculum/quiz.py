"""Alpha quizzes itself on what it read (Phase 8c).

Questions come from the facts it stored; each answer must appear word for word
in one of those facts, so the cortex cannot grade itself with an invented
answer. A question passes when recall brings the answer back."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from Core.config import setting

from .planner import MAX_TOKENS

PER_TOPIC = setting("ALPHA_CURRICULUM_QUIZ_PER_TOPIC", 2, "Quiz questions Alpha writes per topic it read.")

log = logging.getLogger("alpha.curriculum")

_SYSTEM = ("Write quiz questions that test recall of the given facts. Each answer must be a "
           "short phrase copied word for word from one of the facts. Reply as JSON: "
           "{\"items\": [{\"question\": ..., \"answer\": ...}]}.")


@dataclass
class QuizItem:
    question: str
    answer: str
    fact: str = ""


class QuizMaker:
    def __init__(self, llm):
        self.llm = llm

    def make(self, topic: str, facts: list[str]) -> list[QuizItem]:
        if not facts:
            return []
        try:
            raw = self.llm.json(f"Topic: {topic}\nFacts:\n" + "\n".join(f"- {f}" for f in facts),
                                system=_SYSTEM, max_tokens=MAX_TOKENS)
        except Exception as e:
            log.error("writing a quiz failed: %s", e)
            return []
        items = raw.get("items") if isinstance(raw, dict) else None
        out: list[QuizItem] = []
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            q = " ".join(str(it.get("question") or "").split())
            a = " ".join(str(it.get("answer") or "").split())
            if not q or not 2 <= len(a) <= 60:
                continue
            fact = next((f for f in facts if a.lower() in f.lower()), None)
            if fact is None:
                continue
            out.append(QuizItem(q, a, fact))
            if len(out) >= PER_TOPIC:
                break
        return out


def grade(item: QuizItem, recalled) -> bool:
    """Did memory surface the answer?"""
    a = item.answer.lower()
    return any(a in str(r).lower() for r in recalled or [])
