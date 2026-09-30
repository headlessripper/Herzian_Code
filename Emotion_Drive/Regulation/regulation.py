"""EmotionRegulator Alpha composing itself.

Affect already reacts to events and passively relaxes toward baseline. This is the
ACTIVE layer: when a feeling is extreme strongly negative, or highly aroused Alpha
applies a regulation strategy (reappraisal nudges valence up toward its settled mood;
self-soothing brings arousal down toward baseline) beyond the passive decay. Ordinary
feelings are left to run and show; only genuine extremes are touched. Pure and
deterministic; fails soft.
"""

from __future__ import annotations

import logging

log = logging.getLogger("alpha.cognition")

from Core.config import setting

VALENCE_FLOOR = setting("ALPHA_REGULATE_VALENCE_FLOOR", -0.5, "Below this valence, Alpha reappraises.")
AROUSAL_CEIL = setting("ALPHA_REGULATE_AROUSAL_CEILING", 0.8, "Above this arousal, Alpha self-soothes.")
REAPPRAISE_GAIN = setting("ALPHA_REGULATE_REAPPRAISE_GAIN", 0.4,
                          "Fraction of the gap to mood that reappraisal closes.")
SOOTHE_GAIN = setting("ALPHA_REGULATE_SOOTHE_GAIN", 0.4,
                      "Fraction of the gap to resting arousal that soothing closes.")


class EmotionRegulator:
    def regulate(self, affect) -> "str | None":
        if affect is None:
            return None
        try:
            strategies = []
            valence = getattr(affect, "valence", 0.0)
            arousal = getattr(affect, "arousal", 0.0)
            if valence < VALENCE_FLOOR:
                target = getattr(affect, "mood", 0.0)
                affect.valence = valence + REAPPRAISE_GAIN * (target - valence)
                strategies.append("reappraised")
            if arousal > AROUSAL_CEIL:
                target = getattr(affect, "arousal_baseline", 0.1)
                affect.arousal = arousal + SOOTHE_GAIN * (target - arousal)
                strategies.append("self-soothed")
            return " + ".join(strategies) if strategies else None
        except Exception as e:
            log.error("emotion regulation failed: %s", e)
            return None
