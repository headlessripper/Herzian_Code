"""
CognitiveLoop: orchestrates one turn of perception → reasoning → action →
reflection, and runs the loop over a stream of observations or an environment.

It owns nothing clever itself it wires the four stages together and threads
working memory and GraphMemory through them. Every stage is swappable, which is
how Alpha's LLM and real tools plug in later without touching this file.
"""

from __future__ import annotations

from Core.config import setting

MAX_STEPS = setting("ALPHA_LOOP_MAX_STEPS", 100, "Step limit when the loop drives a closed environment.")

from collections import deque
from typing import Iterable, Protocol, runtime_checkable

from .action import Effector
from .perception import Perceptor
from .reasoning import HeuristicReasoner, Reasoner
from .reflection import Reflector
from .types import ActionResult, Cycle, Goal, Observation
from .working_memory import WorkingMemory

HISTORY_CYCLES = setting("ALPHA_LOOP_HISTORY_CYCLES", 500,
                         "Recent cognitive cycles kept in memory for diagnostics (older ones are dropped).")


@runtime_checkable
class Environment(Protocol):
    """A closed-loop world: it yields an observation, receives the action's
    result, and advances."""

    def observe(self) -> Observation: ...
    def apply(self, result: ActionResult) -> None: ...
    def done(self) -> bool: ...


class CognitiveLoop:
    def __init__(
        self,
        memory,
        effector: Effector,
        reasoner: Reasoner | None = None,
        perceptor: Perceptor | None = None,
        reflector: Reflector | None = None,
        working_memory: WorkingMemory | None = None,
        actions: list[str] | None = None,
    ):
        self.memory = memory
        self.effector = effector
        self.perceptor = perceptor or Perceptor(memory)
        self.reasoner = reasoner or HeuristicReasoner(memory)
        self.reflector = reflector or Reflector(memory)
        self.wm = working_memory or WorkingMemory()
        self.actions = actions if actions is not None else effector.actions
        self.history: deque[Cycle] = deque(maxlen=HISTORY_CYCLES)

    def set_goals(self, goals: list[Goal]) -> None:
        self.wm.set_goals(goals)

    def tick(self, observation: Observation) -> Cycle:
        """Run exactly one perception→reasoning→action→reflection cycle."""
        # Perception
        percept = self.perceptor.perceive(observation)
        self.wm.add(("percept", percept.situation, round(percept.surprise, 3)))

        # Reasoning
        decision = self.reasoner.decide(percept, self.wm, self.actions)
        self.wm.add(("decision", decision.action))

        # Action
        result = self.effector.execute(decision.action, observation)

        # Reflection (learning)
        error = self.reflector.reflect(percept, decision, result)
        self.wm.add(("error", round(error.magnitude, 3)))

        cycle = Cycle(percept=percept, decision=decision, result=result, error=error)
        self.history.append(cycle)
        return cycle

    def run_stream(self, observations: Iterable[Observation]) -> list[Cycle]:
        """Process a fixed sequence of observations (open loop)."""
        return [self.tick(obs) for obs in observations]

    def run(self, environment: Environment, max_steps: int = MAX_STEPS) -> list[Cycle]:
        """Drive a closed-loop environment until it's done or steps run out."""
        cycles: list[Cycle] = []
        for _ in range(max_steps):
            if environment.done():
                break
            obs = environment.observe()
            cycle = self.tick(obs)
            environment.apply(cycle.result)
            cycles.append(cycle)
        return cycles

    def average_error(self, last_n: int | None = None) -> float:
        hist = list(self.history) if last_n is None else list(self.history)[-last_n:]
        if not hist:
            return 0.0
        return sum(c.error.magnitude for c in hist) / len(hist)
