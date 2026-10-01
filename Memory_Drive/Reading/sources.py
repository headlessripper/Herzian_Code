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
                    st = os.stat(path)               # size + mtime: a change means read it again
                    digest = f"{st.st_size}:{st.st_mtime_ns}"
                except OSError:
                    continue
                rel = os.path.relpath(path, self.folder).replace(os.sep, "/")
                out.append(SourceItem(rel, os.path.splitext(name)[0], digest))
        return sorted(out, key=lambda i: i.id)

    def text(self, item: SourceItem) -> str:
        return extract(os.path.join(self.folder, *item.id.split("/")))
