"""WorkingMemory the conscious 'now'.

A capacity-limited, decaying buffer of recent turns: the prefrontal working-memory
slot that lets Alpha hold a conversational thread. This is *conversational* working
memory, distinct from CognitiveLoop.working_memory.WorkingMemory (which holds goals).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Turn:
    role: str   # "user" | "alpha"
    text: str
    t: float = field(default_factory=time.time)


from Core.config import setting

CAPACITY = setting("ALPHA_DIALOGUE_WINDOW", 8,
                   "Recent exchanges (user + Alpha) kept in the conversation window.")


class WorkingMemory:
    def __init__(self, capacity: int = CAPACITY):
        # capacity counts exchanges; one exchange is up to a user + an alpha turn,
        # so the buffer holds the most recent 2*capacity turns.
        self.capacity = capacity
        self._turns: list[Turn] = []

    def add(self, role: str, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self._turns.append(Turn(role, text))
        limit = self.capacity * 2
        if len(self._turns) > limit:
            self._turns = self._turns[-limit:]

    def recent(self, n: int | None = None) -> list[Turn]:
        return self._turns[-n:] if n else list(self._turns)

    def as_context(self) -> str:
        """Recent dialogue as a compact block for an LLM prompt."""
        label = {"user": "User", "alpha": "Alpha"}
        return "\n".join(f"{label.get(t.role, t.role)}: {t.text}" for t in self._turns)

    def as_messages(self) -> list[dict[str, str]]:
        """Recent dialogue as real chat-role turns: [{'role': 'user'|'assistant', ...}].
        Unlike as_context() (a flattened block for legacy completion-style prompts),
        this keeps each turn separate so a chat model sees genuine conversational
        structure instead of a transcript it might start scripting extra lines onto."""
        role = {"user": "user", "alpha": "assistant"}
        return [{"role": role.get(t.role, t.role), "content": t.text} for t in self._turns]

    def clear(self) -> None:
        self._turns.clear()
