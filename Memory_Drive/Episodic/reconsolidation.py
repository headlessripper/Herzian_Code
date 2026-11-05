"""Reconsolidator recalling a memory makes it labile; re-storing updates it.

On encode, if a highly-similar observation already exists, UPDATE that one (refresh
its access/strength, and keep the longer/more-detailed text) instead of appending a
near-duplicate. Otherwise insert as usual. Fails soft: any error falls back to a plain
insert so a memory is never lost.
"""

from __future__ import annotations

import logging
import time

from Core.config import setting
from Core import clock

log = logging.getLogger("alpha.cognition")

MERGE_THRESHOLD = setting("ALPHA_RECONSOLIDATE_SIMILARITY", 0.9,
                          "Cosine similarity at which a new memory updates an old one instead of adding.")


class Reconsolidator:
    def __init__(self, memory, threshold: float = MERGE_THRESHOLD):
        self.memory = memory
        self.threshold = threshold

    def encode(self, text: str, mentions=None, valence=None, arousal=None, **provenance) -> tuple[str, int]:
        """Update an old memory only when the new one is the same memory told
        again: very similar, about the same person, from the same kind of source,
        and with no detail of either missing from the other (one's distinctive
        words contain the other's). Two people's dogs, or a town that changed,
        are different memories however alike their sentences look."""
        text = (text or "").strip()
        try:
            hit = self.memory.find_similar_observation(text, threshold=self.threshold)
            if hit is not None and self._same_memory(hit[0], hit[1], text, provenance):
                oid, existing = hit
                if details(existing) <= details(text) and len(text) > len(existing or ""):
                    self.memory.storage.update_observation_content(oid, text, now=clock.now(),
                                                                   embedding=self.memory.embedder.embed(text))
                else:                                # nothing new: it was simply remembered again
                    self.memory.storage.touch_observations([oid], now=clock.now())
                try:
                    if mentions:
                        ids = [self.memory.add_concept(m) for m in mentions]
                        self.memory.storage.add_mentions(oid, ids)
                except Exception:
                    pass
                if provenance.get("session"):      # it came up again: it belongs to this conversation too
                    try:
                        self.memory.storage.set_provenance(oid, session=provenance["session"])
                        self.memory.storage.conn.commit()
                    except Exception:
                        pass
                return ("merged", oid)
        except Exception as e:
            log.error("reconsolidation lookup failed, inserting fresh: %s", e)
        oid = self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal,
                                   **provenance)
        return ("new", oid)

    def _same_memory(self, oid: int, existing: str, text: str, provenance: dict) -> bool:
        try:
            row = self.memory.storage.conn.execute(
                "SELECT COALESCE(person, ''), COALESCE(source, 'lived') FROM observations WHERE id=?",
                (int(oid),)).fetchone()
        except Exception:
            return False
        if row is None:
            return False
        person, source = row
        if person != (provenance.get("person") or "") or source != (provenance.get("source") or "lived"):
            return False
        a, b = details(existing), details(text)
        return a <= b or b <= a


_COMMON = set("""the a an and or but of to in on at for with from by about as is are was were be been being
this that these those it its they them their there here i me my mine you your he him his she her we us our
user alpha shared said says told mentioned asked words has have had do does did not no yes so very
just also really now then than when where what which who whom whose why how into over under after before
again still some any all each every more most much many few one two""".split())


def details(text: str) -> set[str]:
    """The words that carry a memory's particulars (names, places, numbers),
    lower-cased, without the template words every gist shares."""
    import re
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _COMMON}
