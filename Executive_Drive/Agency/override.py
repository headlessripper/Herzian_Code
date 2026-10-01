"""HabitOverride: the prefrontal veto on a habit that stopped paying.

Brain analogy: orbitofrontal and prefrontal cortex inhibit a prepotent habit when
its outcomes turn worse than expected, long before the habit itself has
unlearned (perseveration is what happens without it). Each worse-than-expected
outcome suppresses that habit's pull on choice; better-than-expected outcomes
release it. The habit's memory is untouched: only its pull is gated."""
from __future__ import annotations

from Core.config import setting

GAIN = setting("ALPHA_HABIT_OVERRIDE_GAIN", 1.0,
               "How strongly one worse-than-expected outcome suppresses a habit's pull.")
RELEASE = setting("ALPHA_HABIT_OVERRIDE_RELEASE", 0.5,
                  "Share of a habit's suppression a better-than-expected outcome lifts.")


class HabitOverride:
    def __init__(self, gain: float = GAIN, release: float = RELEASE):
        self.gain = gain
        self.release = release
        self._suppressed: dict[tuple[str, str], float] = {}

    def gate(self, situation: str, action: str) -> float:
        """How much of the habit's pull gets through (1 = all, 0 = vetoed)."""
        return 1.0 - self._suppressed.get((situation, action), 0.0)

    def observe(self, situation: str, action: str, rpe: float) -> None:
        key = (situation, action)
        s = self._suppressed.get(key, 0.0)
        if rpe < 0:
            s = min(1.0, s + self.gain * min(1.0, -rpe))
        elif rpe > 0:
            s *= 1.0 - self.release
        self._suppressed[key] = s
