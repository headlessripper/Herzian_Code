"""Reconsolidator — recalling a memory makes it labile; re-storing updates it.

On encode, if a highly-similar observation already exists, UPDATE that one (refresh
its access/strength, and keep the longer/more-detailed text) instead of appending a
near-duplicate. Otherwise insert as usual. Fails soft: any error falls back to a plain
insert so a memory is never lost.
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger("alpha.cognition")


class Reconsolidator:
    def __init__(self, memory, threshold: float = 0.9):
        self.memory = memory
        self.threshold = threshold

    def encode(self, text: str, mentions=None, valence=None, arousal=None) -> tuple[str, int]:
        text = (text or "").strip()
        try:
            hit = self.memory.find_similar_observation(text, threshold=self.threshold)
            if hit is not None:
                oid, existing = hit
                # Keep the richer text; reconsolidation integrates detail.
                merged = text if len(text) > len(existing or "") else existing
                self.memory.storage.update_observation_content(oid, merged, now=time.time())
                try:
                    if mentions:
                        ids = [self.memory.add_concept(m) for m in mentions]
                        self.memory.storage.add_mentions(oid, ids)
                except Exception:
                    pass
                return ("merged", oid)
        except Exception as e:
            log.error("reconsolidation lookup failed, inserting fresh: %s", e)
        oid = self.memory.remember(text, mentions=mentions or None, valence=valence, arousal=arousal)
        return ("new", oid)
