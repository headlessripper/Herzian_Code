"""Affect — Alpha's emotions, shifting with prediction error.

Valence tracks reward-prediction error, arousal tracks surprise; feelings relax
toward a personality-set mood baseline. Updated every cognitive cycle and fed
back into how Alpha reasons and speaks.
"""

from .affect import (
    AffectiveState,
    arousal_baseline_from_traits,
    mood_baseline_from_traits,
)

__all__ = [
    "AffectiveState",
    "mood_baseline_from_traits",
    "arousal_baseline_from_traits",
]
