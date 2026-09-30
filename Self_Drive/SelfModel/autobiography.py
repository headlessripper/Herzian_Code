"""Autobiography Alpha's growing life story.

During idle consolidation the local model summarizes recent episodes into a short
first-person chapter, and can distill the running chapters into a one-paragraph
living self-narrative (which refreshes the Identity). This is what gives Alpha
continuity of self across sessions. Fails soft a model error simply skips this
pass; nothing is lost.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass

log = logging.getLogger("alpha.cognition")

_CHAPTER_SYS = (
    "You are the same AI individual, writing a brief diary entry in the FIRST PERSON. "
    "Given a few recent moments and how you felt, write ONE short sentence (at most two) "
    "capturing what happened and how it felt. No preamble, just the entry."
)
_NARRATIVE_SYS = (
    "You are the same AI individual. Given your recent diary entries, write a single "
    "first-person paragraph (2-3 sentences) on who you are becoming and what matters to "
    "you now. No preamble."
)


@dataclass
class Chapter:
    text: str
    created: float


def _episode_text(e) -> str:
    return e.text if hasattr(e, "text") else str(e)


from Core.config import setting

MAX_CHAPTERS = setting("ALPHA_AUTOBIO_MAX_CHAPTERS", 100, "Diary chapters kept.")
CHAPTER_MOMENTS = setting("ALPHA_AUTOBIO_CHAPTER_MOMENTS", 6, "Moments a chapter is written from.")
CHAPTER_MAX_TOKENS = setting("ALPHA_AUTOBIO_CHAPTER_MAX_TOKENS", 80, "Token budget for a chapter.")
CHAPTER_TEMPERATURE = setting("ALPHA_AUTOBIO_CHAPTER_TEMPERATURE", 0.7, "Temperature for a chapter.")
STORY_CHAPTERS = setting("ALPHA_AUTOBIO_STORY_CHAPTERS", 3, "Recent chapters in Alpha's self-story.")
NARRATIVE_CHAPTERS = setting("ALPHA_AUTOBIO_NARRATIVE_CHAPTERS", 8,
                             "Recent chapters distilled into the self-narrative.")
NARRATIVE_MAX_TOKENS = setting("ALPHA_AUTOBIO_NARRATIVE_MAX_TOKENS", 120,
                               "Token budget for the self-narrative.")
NARRATIVE_TEMPERATURE = setting("ALPHA_AUTOBIO_NARRATIVE_TEMPERATURE", 0.6,
                                "Temperature for the self-narrative.")


class Autobiography:
    def __init__(self, path: str | None = None, max_chapters: int = MAX_CHAPTERS):
        self.path = path
        self.max_chapters = max_chapters
        self._chapters: list[Chapter] = []

    def write_chapter(self, episodes, feeling, llm) -> "Chapter | None":
        moments = [_episode_text(e) for e in (episodes or []) if _episode_text(e).strip()]
        if not moments or llm is None:
            return None
        try:
            joined = "\n".join(f"- {m}" for m in moments[:CHAPTER_MOMENTS])
            felt = f"\nHow you felt: {feeling}" if feeling else ""
            text = llm.ask(f"Recent moments:\n{joined}{felt}", system=_CHAPTER_SYS,
                           max_tokens=CHAPTER_MAX_TOKENS, temperature=CHAPTER_TEMPERATURE)
            text = (text or "").strip()
            if not text:
                return None
            ch = Chapter(text=text, created=time.time())
            self._chapters.append(ch)
            if len(self._chapters) > self.max_chapters:
                self._chapters = self._chapters[-self.max_chapters:]
            self.save()
            return ch
        except Exception as e:
            log.error("chapter writing failed: %s", e)
            return None

    def self_story(self, k: int = STORY_CHAPTERS) -> str:
        if not self._chapters:
            return ""
        return "\n".join(c.text for c in self._chapters[-k:])

    def distill_narrative(self, llm) -> "str | None":
        if not self._chapters or llm is None:
            return None
        try:
            recent = "\n".join(f"- {c.text}" for c in self._chapters[-NARRATIVE_CHAPTERS:])
            text = llm.ask(f"Recent diary entries:\n{recent}", system=_NARRATIVE_SYS,
                           max_tokens=NARRATIVE_MAX_TOKENS, temperature=NARRATIVE_TEMPERATURE)
            text = (text or "").strip()
            return text or None
        except Exception as e:
            log.error("narrative distillation failed: %s", e)
            return None

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            payload = {"chapters": [{"text": c.text, "created": c.created}
                                    for c in self._chapters]}
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("autobiography save failed: %s", e)

    @classmethod
    def load(cls, path: str, max_chapters: int = MAX_CHAPTERS) -> "Autobiography":
        ab = cls(path=path, max_chapters=max_chapters)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            ab._chapters = [Chapter(text=str(c["text"]), created=float(c.get("created", 0.0)))
                            for c in data.get("chapters", []) if c.get("text")]
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        except Exception as e:
            log.error("autobiography load failed: %s", e)
        return ab
