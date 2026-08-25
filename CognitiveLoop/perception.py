"""
Perception: turn raw observation into a Percept, predictively.

Brain analogy: perception is not passive recording. The brain predicts what it
expects based on past experience (top-down), compares that to the incoming
signal, and the mismatch is *surprise*. A never-before-seen situation is maximally
surprising; a familiar one is not.

Here, "familiarity" is read straight from GraphMemory: a situation that has
strong learned associations is familiar (low surprise); a brand-new one has no
outgoing edges and is fully surprising.
"""

from __future__ import annotations

from .types import Observation, Percept


class Perceptor:
    def __init__(self, memory):
        self.memory = memory

    def perceive(self, observation: Observation) -> Percept:
        situation = observation.situation

        # Associative recall: what does this cue bring to mind?
        recall = self.memory.recall(situation)
        recalled = [c.name for c in recall.concepts]

        # Top-down expectation: the strongest thing memory links this situation to
        # (excluding the situation itself), i.e. "when I see X, I usually expect Y".
        neighbors = self.memory.neighbors(situation)
        expected = neighbors[0][0] if neighbors else None

        # Surprise = novelty. More learned outgoing weight -> more familiar.
        total_w = self.memory.total_outgoing_weight(situation)
        surprise = 1.0 / (1.0 + total_w)

        return Percept(
            observation=observation,
            situation=situation,
            expected=expected,
            surprise=surprise,
            recalled=recalled,
        )
