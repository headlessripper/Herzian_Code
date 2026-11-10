"""The internal-model interface: the one way an organ that needs language gets it.

Organs never call the connected cortex. They call an InternalModel, pinned and
recorded with every run, so swapping Claude for Qwen never changes Alpha's own
machinery. The default implementation wraps a local OpenAI-compatible model (the
Legion's llama-server today)."""
from __future__ import annotations

import json
import re
from typing import Protocol

from Alpha_Code.instruments.cortex import Cortex, CortexError, OpenAICortex, Usage


class InternalModel(Protocol):
    model_id: str

    def complete(self, messages: list[dict], max_tokens: int) -> tuple[str, Usage]:
        ...


class CortexInternal:
    """A cortex used as the pinned internal model."""

    def __init__(self, cortex: Cortex | None = None):
        self.cortex = cortex or OpenAICortex()

    @property
    def model_id(self) -> str:
        return "internal:" + self.cortex.model_id

    def complete(self, messages: list[dict], max_tokens: int) -> tuple[str, Usage]:
        r = self.cortex.chat(messages, None, max_tokens, 0.0)
        return r.content, r.usage


class NoInternal:
    """No language model: organs fall back to their native mechanisms."""
    model_id = "none"

    def complete(self, messages, max_tokens):
        raise CortexError("no internal model", down=False)


def first_json(text: str):
    """The first JSON object in a reply that may wrap it in prose or code fences."""
    if not text:
        return None
    depth, start = 0, None
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                try:
                    return json.loads(text[start:i + 1])
                except ValueError:
                    start = None
    m = re.search(r"\[.*\]", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            return None
    return None
