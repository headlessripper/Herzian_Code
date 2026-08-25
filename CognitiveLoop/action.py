"""
Action: execute the chosen action through an effector.

Brain analogy: motor regions turn a decision into signals that change the world,
which then produces new sensory input.

`Effector` is a registry of tools. A tool is `Callable[[Observation], ActionResult]`
— it embodies whatever the action actually does (in Alpha this becomes real
system tools; in tests it's a deterministic world). Unknown actions fail
gracefully rather than raising.
"""

from __future__ import annotations

from typing import Callable

from .types import ActionResult, Observation

Tool = Callable[[Observation], ActionResult]


class Effector:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, name: str, tool: Tool) -> None:
        self._tools[name] = tool

    @property
    def actions(self) -> list[str]:
        return list(self._tools.keys())

    def execute(self, action: str, observation: Observation) -> ActionResult:
        tool = self._tools.get(action)
        if tool is None:
            return ActionResult(
                outcome="unknown_action",
                success=False,
                detail={"action": action},
            )
        return tool(observation)
