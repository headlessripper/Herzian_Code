"""AversionMemory: one hurtful moment is enough, and safety can undo it (Phase 11).

In the gridworld one touch of lava was enough to avoid it for good; real
minds learn harm in one trial (the amygdala; Garcia's taste aversion). Unlike
the gridworld, conversation brings a topic back by itself, so the fear can be
tested: each time a marked topic comes back without hurt, the mark weakens
until it is gone (extinction learning, which is new learning on top of the
fear, not forgetting). Marks are kept per concept the appraisal names."""
from __future__ import annotations

import json
import logging
import os

from Core.config import setting

log = logging.getLogger("alpha.cognition")

HURT = setting("ALPHA_AVERSION_HURT", -0.6, "Appraised sentiment at or below which a turn hurts.")
EXTINCTION = setting("ALPHA_AVERSION_EXTINCTION", 0.5, "Fear kept each time a marked topic returns safely.")
FLOOR = setting("ALPHA_AVERSION_FLOOR", 0.1, "Fear below which a mark is gone.")
AVOID = setting("ALPHA_AVERSION_AVOID", 0.2, "Fear at which curiosity still steers away from a topic.")
VALENCE = setting("ALPHA_AVERSION_VALENCE", 0.3, "Valence drop per unit of fear when a marked topic returns.")
AROUSAL = setting("ALPHA_AVERSION_AROUSAL", 0.3, "Arousal rise per unit of fear when a marked topic returns.")


def _norm(c) -> str:
    return str(c or "").strip().lower()


class AversionMemory:
    def __init__(self, path: str | None = None):
        self.path = path
        self.marks: dict[str, float] = {}
        self.ever: set[str] = set()      # every concept ever marked (so a faded fear reads as 0, not unknown)

    def observe(self, concepts, sentiment: float) -> None:
        cs = [c for c in (_norm(c) for c in concepts or []) if c]
        if sentiment <= HURT:
            for c in cs:
                self.marks[c] = 1.0
                self.ever.add(c)
        else:
            for c in cs:
                if c in self.marks:
                    self.marks[c] *= EXTINCTION
                    if self.marks[c] < FLOOR:
                        del self.marks[c]

    def fear(self, concepts) -> float:
        return max((self.marks.get(_norm(c), 0.0) for c in concepts or []), default=0.0)

    def feared(self, subject) -> bool:
        return self.marks.get(_norm(subject), 0.0) >= AVOID

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"marks": self.marks, "ever": sorted(self.ever)}, f)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("aversion save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "AversionMemory":
        a = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if "marks" not in d:                     # an early file: just the marks
                d = {"marks": d, "ever": list(d)}
            a.marks = {str(k): float(v) for k, v in d["marks"].items()}
            a.ever = set(d.get("ever", [])) | set(a.marks)
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("aversion load failed: %s", e)
        return a
