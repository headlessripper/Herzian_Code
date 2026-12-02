"""Where Alpha reads from. One seam, many sources: the library folder now,
the web in 8b, each behind the same two calls."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

from Core.config import setting

from .reader import extract

TYPES = setting("ALPHA_READ_TYPES", [".txt", ".md", ".pdf"], "File types Alpha reads from its library.")


@dataclass(frozen=True)
class SourceItem:
    id: str            # stable key within its source
    title: str
    fingerprint: str   # content hash: a change means read it again


class Source(Protocol):
    def items(self) -> list[SourceItem]: ...
    def text(self, item: SourceItem) -> str: ...


# Bump when extraction changes, so every file is read again with the new reader.
READER_VERSION = "2"


def content_digest(path: str) -> str:
    """SHA-256 of the file's bytes plus the reader version: a same-size, same-timestamp replacement is still
    noticed, and a new reader reads everything again."""
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return f"r{READER_VERSION}:{h.hexdigest()}"


class LibrarySource:
    """Every allowed file under a folder, keyed by its relative path."""

    def __init__(self, folder: str):
        self.folder = folder

    def items(self) -> list[SourceItem]:
        out = []
        if not os.path.isdir(self.folder):
            return out
        allowed = {t.lower() for t in TYPES}
        for root, _, files in os.walk(self.folder):
            for name in files:
                if os.path.splitext(name)[1].lower() not in allowed:
                    continue
                path = os.path.join(root, name)
                try:
                    digest = content_digest(path)
                except OSError:
                    continue
                rel = os.path.relpath(path, self.folder).replace(os.sep, "/")
                out.append(SourceItem(rel, os.path.splitext(name)[0], digest))
        return sorted(out, key=lambda i: i.id)

    def text(self, item: SourceItem) -> str:
        return extract(os.path.join(self.folder, *item.id.split("/")))
