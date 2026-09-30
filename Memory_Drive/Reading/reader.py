"""Reading, step one: turn a document into passages.

Brain analogy: the eyes take a page in working-memory-sized spans, never
cutting a thought mid-sentence."""
from __future__ import annotations

import os
import re

from Core.config import setting

CHUNK_CHARS = setting("ALPHA_READ_CHUNK_CHARS", 1500, "Longest passage Alpha reads in one go (characters).")

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def extract(path: str) -> str:
    """The text of a .txt/.md (utf-8, bad bytes replaced) or .pdf file."""
    if os.path.splitext(path)[1].lower() == ".pdf":
        from pypdf import PdfReader
        return "\n\n".join((page.extract_text() or "") for page in PdfReader(path).pages)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _pieces(paragraph: str, limit: int) -> list[str]:
    if len(paragraph) <= limit:
        return [paragraph]
    out, cur = [], ""
    for s in _SENTENCE_END.split(paragraph):
        while len(s) > limit:                     # a sentence longer than a passage
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:limit])
            s = s[limit:]
        if cur and len(cur) + 1 + len(s) > limit:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}" if cur else s
    if cur:
        out.append(cur)
    return out


def chunk(text: str, limit: int = CHUNK_CHARS) -> list[str]:
    """Paragraphs packed into passages of at most `limit` characters."""
    out, cur = [], ""
    for raw in re.split(r"\n\s*\n", text or ""):
        para = re.sub(r"\s+", " ", raw).strip()
        if not para:
            continue
        for piece in _pieces(para, limit):
            if cur and len(cur) + 2 + len(piece) > limit:
                out.append(cur)
                cur = piece
            else:
                cur = f"{cur}\n\n{piece}" if cur else piece
    if cur:
        out.append(cur)
    return out
