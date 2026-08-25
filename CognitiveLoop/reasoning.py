"""
Reasoning: choose an action and predict its outcome.

Brain analogy: the prefrontal cortex weighs choices against goals held in
working memory and simulates the likely result before committing. The outcome
forecast is the key thing reflection will later score.

`Reasoner` is a seam. The default `HeuristicReasoner` picks actions by a simple
policy and predicts outcomes from GraphMemory. Alpha's LLM will drop in here as a
smarter reasoner without changing the rest of the loop.
"""

from __future__ import annotations

from typing import Callable, Protocol, runtime_checkable

from .types import Decision, Percept
from .working_memory import WorkingMemory


@runtime_checkable
class Reasoner(Protocol):
    def decide(
        self, percept: Percept, working_memory: WorkingMemory, actions: list[str]
    ) -> Decision:
        ...


class HeuristicReasoner:
    """Default reasoner.

    Action selection is a pluggable `policy(percept, actions) -> action`
    (defaults to the first available action — choosing *well* is Phase 3's value
    system). Outcome prediction is real: it reads the strongest learned
    association for (situation, action) out of GraphMemory.
    """

    def __init__(
        self,
        memory,
        policy: Callable[[Percept, list[str]], str] | None = None,
    ):
        self.memory = memory
        self.policy = policy or (lambda percept, actions: actions[0])

    def decide(
        self, percept: Percept, working_memory: WorkingMemory, actions: list[str]
    ) -> Decision:
        if not actions:
            return Decision(action="no_op", predicted_outcome=None, confidence=0.0,
                            rationale="no actions available")

        action = self.policy(percept, actions)
        predicted, confidence = self.predict_outcome(percept.situation, action)
        rationale = (
            f"In '{percept.situation}', expect '{action}' -> "
            f"'{predicted}' (conf {confidence:.2f})"
        )
        return Decision(
            action=action,
            predicted_outcome=predicted,
            confidence=confidence,
            rationale=rationale,
        )

    def predict_outcome(self, situation: str, action: str) -> tuple[str | None, float]:
        """Forecast from memory: the strongest outcome previously seen for this
        situation+action, with confidence = its share of the total weight."""
        nbrs = self.memory.neighbors(situation, relation=action)
        if not nbrs:
            return None, 0.0
        name, weight, _ = nbrs[0]
        total = sum(w for _, w, _ in nbrs)
        confidence = weight / total if total > 0 else 0.0
        return name, confidence
