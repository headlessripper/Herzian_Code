"""Reward Alpha's internal reward-prediction-error.

Reward = outcome - expectation, both in [-1, 1]. The outcome proxy is the coarse
sentiment of the turn (text_valence); the expectation is set by the self-model's
confidence. A better-than-expected turn is rewarding; a confident turn that lands
flat is mildly disappointing. This is a read-only consumer of signals Alpha already
has it does not change affect. Fail-soft: bad input yields 0.0 (no learning)."""

from __future__ import annotations

import re

from Core.config import setting

WORD_WEIGHT = setting("ALPHA_REWARD_WORD_WEIGHT", 0.3,
                      "Sentiment added per positive (or removed per negative) cue word.")
EXPECTATION = setting("ALPHA_REWARD_EXPECTATION", [0.3, 0.0, -0.3],
                      "Expected outcome at high, medium, low confidence (reward = outcome - expected).")

_POS = {"thanks", "thank", "good", "great", "love", "like", "happy", "nice",
        "awesome", "cool", "yes", "please", "wonderful", "glad"}
_NEG = {"no", "bad", "hate", "angry", "sad", "stop", "wrong", "terrible",
        "awful", "annoying", "worse", "worst"}


def text_valence(text: str) -> float:
    """Coarse sentiment of a message in [-1, 1] from positive/negative cue words."""
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    score = WORD_WEIGHT * len(words & _POS) - WORD_WEIGHT * len(words & _NEG)
    return max(-1.0, min(1.0, score))


class RewardSignal:
    """Turns an outcome and an expectation into a reward-prediction-error in [-1, 1]."""

    _EXPECT = dict(zip(("high", "medium", "low"), EXPECTATION))

    def evaluate(self, outcome_valence, confidence=None) -> float:
        try:
            outcome = max(-1.0, min(1.0, float(outcome_valence)))
        except (TypeError, ValueError):
            return 0.0
        expected = self._EXPECT.get(getattr(confidence, "level", None), 0.0)
        return max(-1.0, min(1.0, outcome - expected))
