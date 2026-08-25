"""
World model: Alpha's internal simulation of "what happens next".

Brain analogy: the brain builds a model of how the environment works and uses it
for active inference — constantly predicting the next state, and correcting the
model when reality disagrees. Crucially it can also run the model *offline* to
imagine the consequences of actions without acting (mental time travel).

There is no separate store here: the world model IS the situation --action-->
outcome graph that Phase 2's reflection already learns into GraphMemory. This
class just reads that graph to predict and to simulate.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Prediction:
    next_state: str | None
    confidence: float                     # P(next_state | state, action)
    distribution: dict[str, float] = field(default_factory=dict)


class WorldModel:
    def __init__(self, memory):
        self.memory = memory

    def predict(self, state: str, action: str) -> Prediction:
        """Predict the outcome of taking `action` in `state`, from learned edges."""
        nbrs = self.memory.neighbors(state, relation=action)
        if not nbrs:
            return Prediction(next_state=None, confidence=0.0, distribution={})
        total = sum(w for _, w, _ in nbrs)
        dist = {name: (w / total) for name, w, _ in nbrs} if total > 0 else {}
        best_name, best_w, _ = nbrs[0]
        confidence = best_w / total if total > 0 else 0.0
        return Prediction(next_state=best_name, confidence=confidence, distribution=dist)

    def learn(self, state: str, action: str, next_state: str, weight: float = 1.0) -> None:
        """Correct the model with an observed transition (active inference update)."""
        self.memory.relate(state, action, next_state, weight_delta=weight)

    def simulate(self, state: str, action_sequence: list[str]) -> list[Prediction]:
        """Roll the model forward through a sequence of actions (imagination).
        Follows the most-likely branch at each step."""
        current = state
        out: list[Prediction] = []
        for action in action_sequence:
            pred = self.predict(current, action)
            out.append(pred)
            if pred.next_state is None:
                break
            current = pred.next_state
        return out

    def known_actions(self, state: str) -> list[str]:
        """Actions ever taken from this state (distinct relation types)."""
        seen: list[str] = []
        for _, _, rel in self.memory.neighbors(state):
            if rel not in seen:
                seen.append(rel)
        return seen
