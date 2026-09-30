"""
Working memory: the small, bounded scratchpad the reasoner holds active.

Brain analogy: working memory keeps goals and recent context "in mind" to guide
the next decision, and it is famously limited in capacity (~7 items). Old items
fall out as new ones arrive.
"""

from __future__ import annotations

from collections import deque
from typing import Any

from .types import Goal


from Core.config import setting

CAPACITY = setting("ALPHA_LOOP_WORKING_MEMORY", 7, "Items the cognitive loop holds in working memory.")


class WorkingMemory:
    def __init__(self, capacity: int = CAPACITY):
        # ~7 items: a nod to the classic span of working memory.
        self.capacity = capacity
        self._items: deque[Any] = deque(maxlen=capacity)
        self.goals: list[Goal] = []

    def add(self, item: Any) -> None:
        self._items.appendleft(item)

    def contents(self) -> list[Any]:
        return list(self._items)

    def set_goals(self, goals: list[Goal]) -> None:
        self.goals = sorted(goals, key=lambda g: g.priority, reverse=True)

    def top_goal(self) -> Goal | None:
        return self.goals[0] if self.goals else None

    def clear(self) -> None:
        self._items.clear()
