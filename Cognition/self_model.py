"""SelfModel — Alpha's metacognition.

Estimates how sure Alpha is (from how strongly memory activated), tracks its recent
confidence, and lets it introspect. Confidence is always narrated to the inner
monologue; it only bends the spoken reply through a hedging hint when Alpha is
genuinely unsure — honest uncertainty, the human way.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass
class Confidence:
    level: str    # "high" | "medium" | "low"
    score: float  # 0..1
    reason: str


class SelfModel:
    def __init__(self, window: int = 8):
        self._recent: deque[float] = deque(maxlen=window)

    def assess(self, recalled, feeling: str | None = None) -> Confidence:
        n = len(recalled) if recalled else 0
        if n >= 3:
            return Confidence("high", 0.85, f"{n} memories came to mind")
        if n >= 1:
            return Confidence("medium", 0.55, f"{n} memory came to mind")
        return Confidence("low", 0.15, "nothing came to mind")

    def record(self, confidence: Confidence, error: float | None = None) -> None:
        self._recent.append(confidence.score)

    def hedging_hint(self, confidence: Confidence) -> str | None:
        if confidence.level == "low":
            return ("You have little to go on here. If you are unsure or guessing, "
                    "say so plainly rather than inventing specifics.")
        return None

    def introspect(self, identity, feeling: str | None = None) -> str:
        name = getattr(identity, "name", "Alpha") if identity is not None else "Alpha"
        narrative = getattr(identity, "self_narrative", "") if identity is not None else ""
        parts = [f"You are {name}."]
        if narrative:
            parts.append(narrative)
        if feeling:
            parts.append(f"You currently feel {feeling}.")
        if self._recent:
            avg = sum(self._recent) / len(self._recent)
            parts.append("Lately you've felt sure of yourself."
                         if avg >= 0.6 else
                         "Lately you've been uncertain more often than not.")
        return " ".join(parts)
