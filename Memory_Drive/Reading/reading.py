"""The reading organ: works through the library a few passages at a time,
resuming where it stopped, and grounds each passage into memory.

Books take turns, one passage each (interleaved, not blocked: people learn
more from mixed study than from finishing one subject first; Kornell & Bjork,
2008). Each book is opened once: its passages are cached, so a 200 MB
textbook is not re-extracted for every passage."""
from __future__ import annotations

import hashlib
import json
import logging
import os

from .filler import is_front_matter
from .reader import chunk

from Core.config import setting

MAX_SKIPS = setting("ALPHA_READ_MAX_SKIPS", 200, "Front-matter passages one reading session may skip.")

log = logging.getLogger("alpha.reading")


class ReadingOrgan:
    def __init__(self, source, ledger, grounder, cache_dir: str | None = None, on_passage=None):
        self.source = source
        self.on_passage = on_passage    # called after a passage is understood: (item, index, passages)
        self.ledger = ledger
        self.grounder = grounder
        self.cache_dir = cache_dir
        self._open: dict[str, tuple[str, list[str]]] = {}     # id -> (fingerprint, passages)

    def _cache_path(self, item) -> str | None:
        if not self.cache_dir:
            return None
        return os.path.join(self.cache_dir, hashlib.sha1(item.id.encode("utf-8")).hexdigest() + ".json")

    def passages(self, item) -> list[str]:
        """The item's passages: from memory, else the cache, else read once and cached."""
        hit = self._open.get(item.id)
        if hit is not None and hit[0] == item.fingerprint:
            return hit[1]
        path = self._cache_path(item)
        passages = None
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
                if d.get("fingerprint") == item.fingerprint:
                    passages = list(d["passages"])
            except Exception as e:
                log.error("reading: cache for %s unreadable: %s", item.id, e)
        if passages is None:
            passages = chunk(self.source.text(item))
            if path:
                try:
                    os.makedirs(self.cache_dir, exist_ok=True)
                    tmp = path + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump({"id": item.id, "fingerprint": item.fingerprint, "passages": passages}, f)
                    os.replace(tmp, path)
                except Exception as e:
                    log.error("reading: caching %s failed: %s", item.id, e)
        self._open[item.id] = (item.fingerprint, passages)
        return passages

    def prepare(self) -> None:
        """Open (extract and cache) every book still to read. Touches no memory,
        so the mind runs it outside its lock: opening a 200 MB textbook can take
        two minutes, and a conversation should not wait for it. Never raises."""
        try:
            pending = self.ledger.sync(self.source.items())
        except Exception as e:
            log.error("reading: listing sources failed: %s", e)
            return
        for item in pending:
            hit = self._open.get(item.id)
            if hit is not None and hit[0] == item.fingerprint:
                continue
            try:
                self.passages(item)
            except Exception as e:
                log.exception("reading: cannot open %s: %s", item.id, e)
                self.ledger.mark_unreadable(item.id)

    def read(self, n: int) -> dict:
        """Ground up to `n` passages (each attempt counts), one from each book in
        turn, least recently read first. Never raises."""
        stats = {"passages": 0, "facts": 0, "failed": 0, "skipped": 0, "items_done": []}
        try:
            items = self.source.items()
        except Exception as e:
            log.error("reading: listing sources failed: %s", e)
            return stats
        attempts, tried_to_open = 0, set()
        while attempts < n:
            try:
                pending = [i for i in self.ledger.sync(items) if i.id not in tried_to_open]
            except Exception as e:
                log.error("reading: ledger failed: %s", e)
                break
            if not pending:
                break
            item = pending[0]                              # books take turns
            try:
                passages = self.passages(item)
            except Exception as e:
                log.exception("reading: cannot open %s: %s", item.id, e)
                self.ledger.mark_unreadable(item.id)       # retried later; skipped after repeated failures
                tried_to_open.add(item.id)
                continue
            self.ledger.set_length(item.id, len(passages))
            idx = self.ledger.position(item.id)
            if idx >= len(passages):
                tried_to_open.add(item.id)                 # finished (set_length marked it done)
                continue
            if stats["skipped"] < MAX_SKIPS and is_front_matter(passages[idx], idx, len(passages)):
                self.ledger.mark_done(item.id, idx)        # front matter: passed over, no cortex call
                stats["skipped"] += 1
                continue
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
                if self.on_passage is not None:
                    try:
                        self.on_passage(item, idx, passages, len(facts))
                    except Exception as e:
                        log.error("reading: on_passage failed: %s", e)
            else:
                self.ledger.mark_failed(item.id, idx)
                stats["failed"] += 1
            if self.ledger.status(item.id) == "done":
                stats["items_done"].append(item.title)
        return stats
