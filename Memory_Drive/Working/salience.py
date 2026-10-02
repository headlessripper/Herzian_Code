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
from Core.config import setting

_SURPRISE_ENCODE = setting("ALPHA_SALIENCE_SURPRISE", 0.5,
                           "Surprise (or appraised worth) at which a turn is worth encoding.")
MIN_WORDS = setting("ALPHA_SALIENCE_MIN_WORDS", 3, "Turns shorter than this are never encoded.")
CUE_AROUSAL = setting("ALPHA_SALIENCE_CUE_AROUSAL", 0.6,
                      "Arousal tag of a turn saved because of an explicit memory cue.")
NOVEL_AROUSAL = setting("ALPHA_SALIENCE_NOVEL_AROUSAL", 0.3,
                        "Arousal tag of a turn saved because nothing was recalled.")


@dataclass
class Salience:
    worth_encoding: bool
    reason: str
    arousal: float


class SalienceGate:
    def __init__(self, min_words: int = MIN_WORDS):
        self.min_words = min_words

    def assess(self, user_text: str, recalled, feeling: str | None = None,
               surprise: float | None = None, worth_remembering: float | None = None,
               encode_threshold: float | None = None) -> Salience:
        text = (user_text or "").strip().lower()
        if len(text.split()) < self.min_words:
            return Salience(False, "too short", 0.0)

        if worth_remembering is not None:                     # appraisal path
            thr = encode_threshold if encode_threshold is not None else _SURPRISE_ENCODE
            if surprise is not None and surprise >= thr and surprise > worth_remembering:
                # the learned signal can gate encoding too: an unexpected turn is kept
                return Salience(True, f"surprising ({surprise:.2f})", min(max(surprise, 0.0), 1.0))
            if worth_remembering >= thr:
                return Salience(True, f"worth remembering ({worth_remembering:.2f})",
                                min(max(worth_remembering, 0.0), 1.0))
            return Salience(False, f"not worth remembering ({worth_remembering:.2f})", 0.1)

        for cue in _MEMORY_CUES:
            if cue in text:
                return Salience(True, f"explicit cue: {cue}", CUE_AROUSAL)

        if feeling and feeling.lower() in _HIGH_AROUSAL:
            return Salience(True, f"high arousal: {feeling}", 1.0)

        if surprise is not None:                       # learned plastic signal
            if surprise >= _SURPRISE_ENCODE:
                return Salience(True, f"surprising ({surprise:.2f})",
                                min(max(surprise, 0.0), 1.0))
            return Salience(False, f"unsurprising ({surprise:.2f})", 0.1)

        recalled_count = len(recalled) if recalled else 0   # 7.1 fallback
        if recalled_count == 0:
            return Salience(True, "novel (nothing recalled)", NOVEL_AROUSAL)

        return Salience(False, "familiar small-talk", 0.1)
