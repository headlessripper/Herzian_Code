"""UserModel — Alpha's theory of mind: a persistent model of the person it talks to.

Phase 2 keeps it a simple, durable record of the user's self-disclosures (name,
preferences, where they live, ...), captured heuristically from the same kind of
cues the salience gate watches for. It is read into every reply so Alpha relates to
a specific person, and updated each turn. Its own concern (facts ABOUT the user) is
distinct from the salience gate (is-this-worth-remembering-at-all), so it keeps its
own cue list.
"""

from __future__ import annotations

import json
import logging
import os
import time

log = logging.getLogger("alpha.cognition")

# Self-disclosure cues (matched anywhere in the utterance): the utterance states a durable fact about the user.
_DISCLOSURE_CUES = (
    "my name is", "i am called", "i'm called",
    "i like", "i love", "i prefer", "i hate", "i enjoy",
    "i live", "i work", "my favorite", "my favourite",
    "remember that i",
)


class UserModel:
    def __init__(self, path: str | None = None, max_facts: int = 50):
        self.path = path
        self.max_facts = max_facts
        self._facts: list[str] = []

    def note(self, user_text: str) -> None:
        text = (user_text or "").strip()
        low = text.lower()
        if not text:
            return
        if not any(cue in low for cue in _DISCLOSURE_CUES):
            return
        fact = text.rstrip(".!?")
        if fact in self._facts:
            return
        self._facts.append(fact)
        if len(self._facts) > self.max_facts:
            self._facts = self._facts[-self.max_facts:]
        self.save()

    def summary(self) -> str:
        if not self._facts:
            return ""
        lines = "\n".join(f"- {f}" for f in self._facts[-12:])
        return f"What you know about the user:\n{lines}"

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"facts": self._facts, "updated": time.time()}, f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("user model save failed: %s", e)

    @classmethod
    def load(cls, path: str, max_facts: int = 50) -> "UserModel":
        um = cls(path=path, max_facts=max_facts)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            um._facts = [str(x) for x in data.get("facts", []) if str(x).strip()]
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        except Exception as e:
            log.error("user model load failed: %s", e)
        return um
