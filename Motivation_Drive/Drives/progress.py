"""LearningProgress: curiosity aimed at what Alpha is getting better at (Phase 11).

In the gridworld, curiosity only worked once it aimed at what the organ could
not predict yet. Children, and monkeys' dopamine neurons, prefer what they are
learning, not pure noise (Oudeyer & Kaplan, 2007; Gottlieb et al., 2013). Per
conversational topic (the predictor's own clusters) this keeps a fast and a
slow running average of the turn's surprise: progress is the error falling.
Interest is high error that is falling; error that stays high and never falls
is noise and loses interest. A topic's subject is the concept said most in it."""
from __future__ import annotations

import json
import logging
import os

from Core.config import setting

log = logging.getLogger("alpha.cognition")

FAST = setting("ALPHA_LP_FAST", 0.5, "How fast a topic's recent error is tracked.")
SLOW = setting("ALPHA_LP_SLOW", 0.1, "How fast a topic's long-run error is tracked.")
MIN_PROGRESS = setting("ALPHA_LP_MIN_PROGRESS", 0.02, "Error drop that counts as learning.")
NOISE_DAMP = setting("ALPHA_LP_NOISE_DAMP", 0.3, "Interest kept by a topic that is not being learned.")
SPARK = setting("ALPHA_LP_SPARK", 0.3, "Interest at which curiosity fires about a topic.")


class LearningProgress:
    def __init__(self, path: str | None = None):
        self.path = path
        self.topics: dict[int, dict] = {}

    def observe(self, topic, surprise: float, concepts) -> None:
        if topic is None or int(topic) < 0:
            return
        s = max(0.0, min(1.0, float(surprise)))
        t = self.topics.setdefault(int(topic), {"fast": s, "slow": s, "concepts": {}})
        t["fast"] += FAST * (s - t["fast"])
        t["slow"] += SLOW * (s - t["slow"])
        for c in concepts or []:
            c = str(c).strip().lower()
            if c:
                t["concepts"][c] = t["concepts"].get(c, 0) + 1

    def interest(self, topic) -> float:
        t = self.topics.get(int(topic))
        if t is None:
            return 0.0
        progress = t["slow"] - t["fast"]
        return t["fast"] * (1.0 if progress > MIN_PROGRESS else NOISE_DAMP)

    def best(self, exclude=None):
        """(subject, interest) of the most interesting topic, or None."""
        exclude = exclude or (lambda s: False)
        best = None
        for k, t in self.topics.items():
            subjects = [c for c, _ in sorted(t["concepts"].items(), key=lambda kv: -kv[1]) if not exclude(c)]
            if subjects:
                cand = (subjects[0], self.interest(k))
                if best is None or cand[1] > best[1]:
                    best = cand
        return best

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({str(k): v for k, v in self.topics.items()}, f)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("learning progress save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "LearningProgress":
        lp = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                lp.topics = {int(k): v for k, v in json.load(f).items()}
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("learning progress load failed: %s", e)
        return lp
