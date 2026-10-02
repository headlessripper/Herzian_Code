"""ProceduralMemory how to do things, learned by repetition.

A habit is a situation --habit--> action synapse in the durable graph: each success
strengthens it, a failure weakens it. `bias` maps the accumulated strength through a
saturating curve to a 0..1 prior on choosing that action. Habits only BIAS selection —
they never bypass the intent gate or the inhibition veto.
"""

from __future__ import annotations

import logging
import math

from Core.config import setting

HABIT_SCALE = setting("ALPHA_HABIT_SCALE", 3.0,
                      "Accumulated reinforcement at which a habit's bias reaches ~76% (tanh scale).")

log = logging.getLogger("alpha.cognition")


class ProceduralMemory:
    NODE = "habit"     # habits live in the graph as their own node type, never as concepts to recall

    def __init__(self, memory, relation: str = "habit"):
        self.memory = memory
        self.relation = relation

    def _relate(self, situation, action, delta):
        self.memory.relate(situation, self.relation, action, src_type=self.NODE, dst_type=self.NODE,
                           weight_delta=delta)

    def record(self, situation: str, action: str, success: bool) -> None:
        try:
            self._relate(situation, action, 1.0 if success else -1.0)
        except Exception as e:
            log.error("procedural record failed: %s", e)

    def reinforce(self, situation: str, action: str, reward: float) -> None:
        """Reinforcement with a continuous signal: strengthen (reward>0) or weaken
        (reward<0) the situation->action synapse in proportion to the reward, clamped
        to [-1, 1]. reward==0 is a no-op. Fails soft."""
        try:
            delta = max(-1.0, min(1.0, float(reward)))
            if delta != 0.0:
                self._relate(situation, action, delta)
        except Exception as e:
            log.error("procedural reinforce failed: %s", e)

    def bias(self, situation: str, action: str) -> float:
        try:
            w = self.memory.edge_strength(situation, action, self.relation,
                                          src_type=self.NODE, dst_type=self.NODE)
        except Exception:
            w = 0.0
        if w <= 0.0:
            return 0.0
        # Saturating: 0 reps -> 0, grows toward 1 with repetition (tanh half-life ~3).
        return math.tanh(w / HABIT_SCALE)

    def strongest(self, situation: str, actions: list[str]):
        best = None; best_b = 0.0
        for a in actions or []:
            b = self.bias(situation, a)
            if b > best_b:
                best_b = b; best = a
        return (best, best_b) if best is not None else None
