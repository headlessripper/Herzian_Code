"""
Hierarchical goals — the prefrontal cortex's plan structure.

Brain analogy (from anterior → posterior PFC):
  * Anterior PFC (CEO): the abstract, long-term goal.
  * Mid PFC (Manager): subgoals that break it down.
  * Posterior PFC (Worker): concrete, immediately-actionable targets.

A goal's `priority` doubles as the reward magnitude for reaching its
`target_state` — "the brain rates how rewarding a goal is." Concrete leaves carry
a target_state; abstract nodes just organize.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class GoalNode:
    description: str
    level: str = "abstract"               # "abstract" | "subgoal" | "action"
    priority: float = 1.0
    target_state: str | None = None       # a world state that satisfies this goal
    children: list["GoalNode"] = field(default_factory=list)
    achieved: bool = False

    def add(self, child: "GoalNode") -> "GoalNode":
        self.children.append(child)
        return child


class GoalTree:
    def __init__(self, root: GoalNode):
        self.root = root

    def _walk(self, node: GoalNode):
        yield node
        for c in node.children:
            yield from self._walk(c)

    def leaves(self) -> list[GoalNode]:
        """Concrete goals: those with a target_state."""
        return [n for n in self._walk(self.root) if n.target_state is not None]

    def active_goal(self) -> GoalNode | None:
        """The highest-priority concrete goal not yet achieved."""
        pending = [g for g in self.leaves() if not g.achieved]
        if not pending:
            return None
        return max(pending, key=lambda g: g.priority)

    def reward_map(self) -> dict[str, float]:
        """{target_state: priority} across all concrete goals."""
        return {g.target_state: g.priority for g in self.leaves() if g.target_state}

    def mark_progress(self, state: str) -> list[GoalNode]:
        """Mark any goal whose target is `state` as achieved. Returns those goals."""
        hit = [g for g in self.leaves() if g.target_state == state and not g.achieved]
        for g in hit:
            g.achieved = True
        return hit

    def all_achieved(self) -> bool:
        return all(g.achieved for g in self.leaves()) if self.leaves() else True

    def describe(self, node: GoalNode | None = None, indent: int = 0) -> str:
        node = node or self.root
        mark = "x" if node.achieved else " "
        tgt = f"  -> {node.target_state}" if node.target_state else ""
        line = f"{'  ' * indent}[{mark}] ({node.level}) {node.description}{tgt}"
        lines = [line]
        for c in node.children:
            lines.append(self.describe(c, indent + 1))
        return "\n".join(lines)
