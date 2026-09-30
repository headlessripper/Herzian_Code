"""
Data structures passed around the perception → reasoning → action → reflection
loop. Deliberately small and explicit so the loop's mechanics are legible.

Situations, actions, and outcomes are represented as short string labels in this
phase. Real sensory encoding produces richer signals, but labels are enough to
prove the loop and the prediction-error learning that drives it.
"""

from __future__ import annotations

from Core.config import setting

SURPRISE_THRESHOLD = setting("ALPHA_LOOP_SURPRISE_THRESHOLD", 0.5,
                             "Prediction error at which an outcome counts as surprising.")

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Observation:
    """Raw input from the world for one moment."""

    situation: str                       # a label summarizing what's happening
    data: dict[str, Any] = field(default_factory=dict)
    text: str = ""                       # optional natural-language description


@dataclass
class Percept:
    """The processed situation. Perception is predictive: it carries a top-down
    expectation and a `surprise` score for how novel the input is."""

    observation: Observation
    situation: str
    expected: str | None                 # what memory expected to see here
    surprise: float                      # 0 = familiar, 1 = never seen before
    recalled: list[str] = field(default_factory=list)  # related concepts from memory


@dataclass
class Decision:
    """The chosen action plus a prediction of what it will cause (working memory
    holding the reasoner's forecast so reflection can score it)."""

    action: str
    predicted_outcome: str | None
    confidence: float                    # 0..1, how sure the forecast is
    rationale: str = ""


@dataclass
class ActionResult:
    """What actually happened when the action was executed."""

    outcome: str
    success: bool = True
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class PredictionError:
    """The single learning signal. magnitude = 1 - P(actual | situation, action)
    measured *before* this experience updated memory. Novel/unexpected outcomes
    produce large error; well-predicted ones produce ~0."""

    magnitude: float
    predicted: str | None
    actual: str
    kind: str = "outcome"                # "outcome" or "perception"

    def surprising(self, threshold: float = SURPRISE_THRESHOLD) -> bool:
        return self.magnitude >= threshold


@dataclass
class Goal:
    description: str
    priority: float = 1.0


@dataclass
class Cycle:
    """One full turn of the loop, kept for history / inspection."""

    percept: Percept
    decision: Decision
    result: ActionResult
    error: PredictionError
