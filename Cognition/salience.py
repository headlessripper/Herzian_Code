"""SalienceGate the hippocampal encoding gate.

Decide whether a moment is worth remembering. Encode on an explicit memory cue,
on novelty (little/nothing recalled), or on strong feeling. Trivial low-arousal
small-talk with nothing new is not encoded humans store what matters, not every
sentence.
"""

from __future__ import annotations

from dataclasses import dataclass

# Specific self-disclosure / instruction cues (kept narrow to avoid over-triggering
# on common words like "i am").
_MEMORY_CUES = (
    "remember", "don't forget", "dont forget", "note that", "keep in mind",
    "my name is", "my favorite", "my favourite",
    "i like", "i love", "i prefer", "i hate", "i want", "i need", "i live",
)
# The activating emotions the affect system actually emits (Affect/affect.py _GRID):
# a strongly-felt moment is worth remembering. Calm/neutral/pleasant-low are not.
_HIGH_AROUSAL = {"excited", "alert", "distressed"}


@dataclass
class Salience:
    worth_encoding: bool
    reason: str
    arousal: float


class SalienceGate:
    def __init__(self, min_words: int = 3):
        self.min_words = min_words

    def assess(self, user_text: str, recalled, feeling: str | None = None) -> Salience:
        text = (user_text or "").strip().lower()
        if len(text.split()) < self.min_words:
            return Salience(False, "too short", 0.0)

        for cue in _MEMORY_CUES:
            if cue in text:
                return Salience(True, f"explicit cue: {cue}", 0.6)

        if feeling and feeling.lower() in _HIGH_AROUSAL:
            return Salience(True, f"high arousal: {feeling}", 1.0)

        recalled_count = len(recalled) if recalled else 0
        if recalled_count == 0:
            return Salience(True, "novel (nothing recalled)", 0.3)

        return Salience(False, "familiar small-talk", 0.1)
