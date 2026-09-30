"""The reading organ: works through the library a few passages at a time,
resuming where it stopped, and grounds each passage into memory."""
from __future__ import annotations

import logging

from .reader import chunk

log = logging.getLogger("alpha.reading")


class ReadingOrgan:
    def __init__(self, source, ledger, grounder):
        self.source = source
        self.ledger = ledger
        self.grounder = grounder

    def read(self, n: int) -> dict:
        """Ground up to `n` passages (each attempt counts). Never raises."""
        stats = {"passages": 0, "facts": 0, "failed": 0, "items_done": []}
        try:
            pending = self.ledger.sync(self.source.items())
        except Exception as e:
            log.error("reading: listing sources failed: %s", e)
            return stats
        attempts = 0
        for item in pending:
            if attempts >= n:
                break
            try:
                passages = chunk(self.source.text(item))
            except Exception as e:
                log.error("reading: cannot read %s: %s", item.id, e)
                self.ledger.mark_unreadable(item.id)
                continue
            self.ledger.set_length(item.id, len(passages))
            while attempts < n:
                idx = self.ledger.position(item.id)
                if idx >= len(passages):
                    break
                attempts += 1
                try:
                    facts = self.grounder.ground(passages[idx], item.title).facts
                except Exception as e:
                    log.error("reading: grounding %s[%d] failed: %s", item.id, idx, e)
                    facts = []
                if facts:
                    self.ledger.mark_done(item.id, idx)
                    stats["passages"] += 1
                    stats["facts"] += len(facts)
                else:
                    self.ledger.mark_failed(item.id, idx)
                    stats["failed"] += 1
            if self.ledger.status(item.id) == "done":
                stats["items_done"].append(item.title)
        return stats
