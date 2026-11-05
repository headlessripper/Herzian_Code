"""EpisodicMemory autobiographical events, layered on the durable GraphMemory.

Encoding an episode both records a timestamped observation AND grows the semantic
graph (its concept mentions), so episodic and semantic memory are one durable store.
Recall surfaces relevant past episodes via spreading activation; recent() returns
them newest-first.
"""

from __future__ import annotations

from dataclasses import dataclass

from Core.config import setting

VERBATIM_CHARS = setting("ALPHA_EPISODE_VERBATIM_CHARS", 400,
                         "Characters of the person's own words kept with each lived memory.")
RECALL_K = setting("ALPHA_EPISODIC_RECALL_K", 3, "Episodes recalled per cue.")
RECENT_K = setting("ALPHA_EPISODIC_RECENT_K", 3, "Default number of most recent episodes.")


@dataclass
class Episode:
    text: str
    created: float
    source: str = "lived"        # Phase 15-A provenance
    person: str = ""
    session: str = ""


class EpisodicMemory:
    def __init__(self, memory, reconsolidator=None):
        self.memory = memory
        self.reconsolidator = reconsolidator

    def encode(self, user_text: str, reply: str, feeling: str | None = None,
               mentions: list[str] | None = None,
               valence: float | None = None, arousal: float | None = None,
               gist: str | None = None, person: str = "", session: str = "") -> int:
        """A lived moment, with whom (person) and in which conversation (session)."""
        if gist:
            # The gist says what it was about; their own words keep the details
            # exact. A gist alone is a paraphrase by the cortex, and a paraphrase
            # of a paraphrase drifts (a name misspelled, "hid" become "lived").
            said = " ".join((user_text or "").split())[:VERBATIM_CHARS]
            text = f'{gist} (in their words: "{said}")' if said else gist
        else:
            felt = f" | felt: {feeling}" if feeling else ""
            text = f"[user] {user_text} | [alpha] {reply}{felt}"   # legacy fallback
        if self.reconsolidator is not None:
            try:
                _mode, oid = self.reconsolidator.encode(
                    text, mentions=mentions or None, valence=valence, arousal=arousal,
                    source="lived", person=person, session=session)
                return oid
            except Exception:
                pass  # fall through to a plain insert
        return self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal,
                                    source="lived", person=person, session=session)

    def recall(self, cue: str, k: int = RECALL_K) -> list[Episode]:
        try:
            observations = self.memory.recall(cue).observations
        except Exception:
            observations = []
        top = observations[:k]
        try:
            meta = self.memory.storage.meta_for(top)          # when, where from, with whom
        except Exception:
            meta = {}
        return [Episode(text=o, created=meta.get(o, {}).get("created", 0.0),
                        source=meta.get(o, {}).get("source", "lived"),
                        person=meta.get(o, {}).get("person", ""),
                        session=meta.get(o, {}).get("session", "")) for o in top]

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
            out.append(Episode(text=o.content, created=o.created, source=o.source,
                               person=o.person, session=o.session))
        return out

    def recent(self, k: int = RECENT_K, lived_only: bool = False) -> list[Episode]:
        """Newest first. lived_only: only what Alpha lived through (conversation),
        not what it read or daydreamed, e.g. for the story of its own life."""
        obs = self.memory.storage.all_observations()  # insertion order (ascending id)
        if lived_only:
            obs = [o for o in obs if o.source == "lived"]
        latest = obs[-k:][::-1]                        # newest first, deterministic
        return [Episode(text=o.content, created=o.created, source=o.source, person=o.person,
                        session=o.session) for o in latest]
