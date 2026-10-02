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


DAYDREAM_PREFIX = "A daydream of mine: "      # Executive_Drive/Imagination/wandering.py


def is_lived(text: str) -> bool:
    """A memory of Alpha's own experience: not a fact read in a book or on the
    web, not one of its daydreams."""
    from Memory_Drive.GraphMemory.graph_memory import is_read
    t = text or ""
    return not is_read(t) and not t.startswith(DAYDREAM_PREFIX)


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
        top = observations[:k]
        try:
            when = self.memory.storage.created_for(top)     # when each happened
        except Exception:
            when = {}
        return [Episode(text=o, created=when.get(o, 0.0)) for o in top]

    def older(self, k: int, skip_recent: int, rng) -> list[Episode]:
        """Up to k episodes from before the recent window, drawn by importance
        (recalled often, still strong), for interleaved rehearsal in sleep: new
        learning rehearsed alone overwrites the old (McClelland et al., 1995)."""
        obs = sorted(self.memory.storage.observations_with_meta(), key=lambda o: o.id)   # with recall counts
        pool = list(obs[:-skip_recent] if skip_recent > 0 else obs)
        out = []
        while pool and len(out) < k:
            weights = [(1 + o.recall_count) * max(o.strength, 1e-3) for o in pool]
            o = rng.choices(pool, weights=weights, k=1)[0]
            pool.remove(o)
            out.append(Episode(text=o.content, created=o.created))
        return out

    def recent(self, k: int = RECENT_K, lived_only: bool = False) -> list[Episode]:
        """Newest first. lived_only: only what Alpha lived through (conversation),
        not what it read or daydreamed, e.g. for the story of its own life."""
        obs = self.memory.storage.all_observations()  # insertion order (ascending id)
        if lived_only:
            obs = [o for o in obs if is_lived(o.content)]
        latest = obs[-k:][::-1]                        # newest first, deterministic
        return [Episode(text=o.content, created=o.created) for o in latest]
