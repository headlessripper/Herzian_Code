"""Alpha plans what to learn next (Phase 8c).

From what it already knows and the stages behind it, the cortex proposes the
next stage of its own syllabus: a name, a goal, and encyclopedia topics it has
not read yet. Foundations first when it knows little."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from Core.config import setting

TOPICS = setting("ALPHA_CURRICULUM_TOPICS", 8, "Topics Alpha plans per curriculum stage.")
MAX_TOKENS = setting("ALPHA_CURRICULUM_MAX_TOKENS", 400, "Token budget for planning a stage or writing a quiz.")

log = logging.getLogger("alpha.curriculum")

_SYSTEM = ("You are Alpha, a young synthetic mind deciding what to learn next by reading "
           "encyclopedia articles. Build on what you already know and fill the most useful "
           "gaps; start from foundations when you know little. Never repeat a topic you have "
           "covered. Reply as JSON: {\"stage\": short name, \"goal\": one sentence, "
           "\"topics\": [up to 8 short encyclopedia article titles]}.")


@dataclass
class Stage:
    name: str
    goal: str
    topics: list[str] = field(default_factory=list)


class SyllabusPlanner:
    def __init__(self, llm):
        self.llm = llm

    def plan(self, known: dict, history: list[dict]) -> Stage | None:
        prompt = (f"What you know now: {json.dumps(known, default=str)}\n"
                  f"Stages so far: {json.dumps(history, default=str)}")
        try:
            raw = self.llm.json(prompt, system=_SYSTEM, max_tokens=MAX_TOKENS)
        except Exception as e:
            log.error("planning a curriculum stage failed: %s", e)
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get("topics"), list):
            return None
        seen = {str(t).lower() for h in history for t in h.get("topics", [])}
        topics: list[str] = []
        for t in raw["topics"]:
            if not isinstance(t, str):
                continue
            t = " ".join(t.split())[:80]
            if t and t.lower() not in seen:
                seen.add(t.lower())
                topics.append(t)
            if len(topics) >= TOPICS:
                break
        if not topics:
            return None
        name = " ".join(str(raw.get("stage") or "").split())[:80] or "next stage"
        return Stage(name, " ".join(str(raw.get("goal") or "").split())[:200], topics)
