"""Reward — Alpha's internal reward-prediction-error.

Reward = outcome - expectation, both in [-1, 1]. The outcome proxy is the coarse
sentiment of the turn (text_valence); the expectation is set by the self-model's
confidence. A better-than-expected turn is rewarding; a confident turn that lands
flat is mildly disappointing. This is a read-only consumer of signals Alpha already
has — it does not change affect. Fail-soft: bad input yields 0.0 (no learning)."""

from __future__ import annotations

import re

_POS = {"thanks", "thank", "good", "great", "love", "like", "happy", "nice",
        "awesome", "cool", "yes", "please", "wonderful", "glad"}
_NEG = {"no", "bad", "hate", "angry", "sad", "stop", "wrong", "terrible",
        "awful", "annoying", "worse", "worst"}


def text_valence(text: str) -> float:
    """Coarse sentiment of a message in [-1, 1] from positive/negative cue words."""
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    score = 0.3 * len(words & _POS) - 0.3 * len(words & _NEG)
    return max(-1.0, min(1.0, score))


class RewardSignal:
    """Turns an outcome and an expectation into a reward-prediction-error in [-1, 1]."""

    _EXPECT = {"high": 0.3, "medium": 0.0, "low": -0.3}

    def evaluate(self, outcome_valence, confidence=None) -> float:
        try:
            outcome = max(-1.0, min(1.0, float(outcome_valence)))
        except (TypeError, ValueError):
            return 0.0
        expected = self._EXPECT.get(getattr(confidence, "level", None), 0.0)
        return max(-1.0, min(1.0, outcome - expected))
