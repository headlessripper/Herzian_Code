"""SelfModel Alpha's metacognition.

Estimates how sure Alpha is (from how strongly memory activated), tracks its recent
confidence, and lets it introspect. Confidence is always narrated to the inner
monologue; it only bends the spoken reply through a hedging hint when Alpha is
genuinely unsure honest uncertainty, the human way.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from Core.config import setting

WINDOW = setting("ALPHA_SELF_CONFIDENCE_WINDOW", 8, "Recent turns the self-model averages confidence over.")
HIGH_RECALLS = setting("ALPHA_SELF_HIGH_CONFIDENCE_RECALLS", 3,
                       "Memories recalled for Alpha to feel highly confident.")
SCORES = setting("ALPHA_SELF_CONFIDENCE_SCORES", [0.85, 0.55, 0.15],
                 "Confidence score at high, medium, low.")
SURE_AVERAGE = setting("ALPHA_SELF_SURE_AVERAGE", 0.6,
                       "Average confidence above which Alpha feels 'sure of itself lately'.")


@dataclass
class Confidence:
    level: str    # "high" | "medium" | "low"
    score: float  # 0..1
    reason: str


class SelfModel:
    def __init__(self, window: int = WINDOW):
        self._recent: deque[float] = deque(maxlen=window)

    def assess(self, recalled, feeling: str | None = None) -> Confidence:
        n = len(recalled) if recalled else 0
        if n >= HIGH_RECALLS:
            return Confidence("high", SCORES[0], f"{n} memories came to mind")
        if n >= 1:
            return Confidence("medium", SCORES[1], f"{n} memory came to mind")
        return Confidence("low", SCORES[2], "nothing came to mind")

    def record(self, confidence: Confidence, error: float | None = None) -> None:
        self._recent.append(confidence.score)

    def hedging_hint(self, confidence: Confidence) -> str | None:
        if confidence.level == "low":
            return ("You have little to go on here. If you are unsure or guessing, "
                    "say so plainly rather than inventing specifics.")
        return None

    def introspect(self, identity, feeling: str | None = None) -> str:
        name = getattr(identity, "name", "Alpha") if identity is not None else "Alpha"
        parts = [f"You are {name}."]
        if feeling:
            parts.append(f"You currently feel {feeling}.")
        if self._recent:
            avg = sum(self._recent) / len(self._recent)
            parts.append("Lately you've felt sure of yourself."
                         if avg >= SURE_AVERAGE else
                         "Lately you've been uncertain more often than not.")
        return " ".join(parts)
