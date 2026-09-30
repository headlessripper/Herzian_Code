"""
LLMReasoner fills CognitiveLoop's `Reasoner` seam with the local LLM.

The loop stays exactly as built in Phase 2; only the reasoning step changes. The
LLM sees the current situation, what memory recalled, the active goal, and the
available actions, then chooses an action and predicts its outcome in language,
grounded by everything the lower layers provide.
"""

from __future__ import annotations

from Executive_Drive.CognitiveLoop.types import Decision, Percept
from Executive_Drive.CognitiveLoop.working_memory import WorkingMemory

from Core.config import setting

from .llm import LocalLLM

MAX_TOKENS = setting("ALPHA_REASONER_MAX_TOKENS", 128,
                     "Token budget for the cognitive loop's action choice.")
CONFIDENCE = setting("ALPHA_REASONER_CONFIDENCE", 0.5,
                     "Confidence the cognitive loop assigns to a model-chosen action.")

_SYS = (
    "You are Alpha's reasoning cortex. Given the situation, recalled memory, the "
    "goal, and a list of allowed actions, choose exactly one action from the list "
    "and predict its outcome. Return JSON: "
    '{"action": "<one of the allowed actions>", "predicted_outcome": "<short>", '
    '"rationale": "<short>"}'
)


class LLMReasoner:
    def __init__(self, llm: LocalLLM, persona: str | None = None):
        self.llm = llm
        # Optional persona (Identity.system_prompt): when set, the choice of
        # action not just the wording of a reply reflects who this agent is.
        self.persona = persona

    def _system(self) -> str:
        """Reason as this individual: the persona goes first so its temperament
        and values bias which action it picks, then the fixed selection contract."""
        if self.persona:
            return f"{self.persona}\n\n{_SYS}"
        return _SYS

    def decide(
        self, percept: Percept, working_memory: WorkingMemory, actions: list[str]
    ) -> Decision:
        if not actions:
            return Decision(action="no_op", predicted_outcome=None, confidence=0.0)

        goal = None
        if working_memory is not None:
            g = working_memory.top_goal()
            goal = g.description if g else None

        recalled = ", ".join(percept.recalled[:8]) or "(nothing)"
        prompt = (
            f"Situation: {percept.situation}\n"
            f"Recalled from memory: {recalled}\n"
            f"Goal: {goal or '(none)'}\n"
            f"Allowed actions: {actions}\n"
            "Choose one allowed action and predict the outcome."
        )
        data = self.llm.json(prompt, system=self._system(), max_tokens=MAX_TOKENS)

        action = data.get("action") if isinstance(data, dict) else None
        if action not in actions:
            action = actions[0]  # keep the loop safe if the model strays
        predicted = data.get("predicted_outcome") if isinstance(data, dict) else None
        rationale = data.get("rationale", "") if isinstance(data, dict) else ""

        return Decision(
            action=action,
            predicted_outcome=(str(predicted) if predicted else None),
            confidence=CONFIDENCE,
            rationale=str(rationale),
        )
