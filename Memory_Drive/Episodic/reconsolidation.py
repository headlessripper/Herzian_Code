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
        text = (text or "").strip()
        try:
            hit = self.memory.find_similar_observation(text, threshold=self.threshold)
            if hit is not None:
                oid, existing = hit
                # Keep the richer text; reconsolidation integrates detail.
                merged = text if len(text) > len(existing or "") else existing
                self.memory.storage.update_observation_content(oid, merged, now=clock.now())
                try:
                    if mentions:
                        ids = [self.memory.add_concept(m) for m in mentions]
                        self.memory.storage.add_mentions(oid, ids)
                except Exception:
                    pass
                if provenance.get("session"):      # it came up again: it belongs to this conversation too
                    try:
                        self.memory.storage.set_provenance(oid, session=provenance["session"],
                                                           person=provenance.get("person", ""))
                        self.memory.storage.conn.commit()
                    except Exception:
                        pass
                return ("merged", oid)
        except Exception as e:
            log.error("reconsolidation lookup failed, inserting fresh: %s", e)
        oid = self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal,
                                   **provenance)
        return ("new", oid)
