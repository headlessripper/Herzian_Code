"""EpisodicMemory autobiographical events, layered on the durable GraphMemory.

Encoding an episode both records a timestamped observation AND grows the semantic
graph (its concept mentions), so episodic and semantic memory are one durable store.
Recall surfaces relevant past episodes via spreading activation; recent() returns
them newest-first.
"""

from __future__ import annotations

from dataclasses import dataclass

from Core.config import setting

RECALL_K = setting("ALPHA_EPISODIC_RECALL_K", 3, "Episodes recalled per cue.")
RECENT_K = setting("ALPHA_EPISODIC_RECENT_K", 3, "Default number of most recent episodes.")


@dataclass
class Episode:
    text: str
    created: float


class EpisodicMemory:
    def __init__(self, memory, reconsolidator=None):
        self.memory = memory
        self.reconsolidator = reconsolidator

    def encode(self, user_text: str, reply: str, feeling: str | None = None,
               mentions: list[str] | None = None,
               valence: float | None = None, arousal: float | None = None,
               gist: str | None = None) -> int:
        if gist:
            text = gist                                   # store the gist (embedded + recalled)
        else:
            felt = f" | felt: {feeling}" if feeling else ""
            text = f"[user] {user_text} | [alpha] {reply}{felt}"   # legacy fallback
        if self.reconsolidator is not None:
            try:
                _mode, oid = self.reconsolidator.encode(
                    text, mentions=mentions or None, valence=valence, arousal=arousal)
                return oid
            except Exception:
                pass  # fall through to a plain insert
        return self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal)

    def recall(self, cue: str, k: int = RECALL_K) -> list[Episode]:
        try:
            observations = self.memory.recall(cue).observations
        except Exception:
            observations = []
        # RecallResult.observations is list[str]; timestamps aren't carried through
        # spreading activation, so recalled episodes report created=0.0.
        return [Episode(text=o, created=0.0) for o in observations[:k]]

    def recent(self, k: int = RECENT_K) -> list[Episode]:
        obs = self.memory.storage.all_observations()  # insertion order (ascending id)
        latest = obs[-k:][::-1]                        # newest first, deterministic
        return [Episode(text=o.content, created=o.created) for o in latest]
