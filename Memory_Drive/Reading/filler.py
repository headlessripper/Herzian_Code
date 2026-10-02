"""What is not worth learning from a book (Phase 14).

Front matter (copyright pages, licences, tables of contents, prefaces) is
skipped without spending a cortex call on it, and facts about the book rather
than its subject ("The passage lists topics...", "It is copyrighted under...")
are not stored. Without this, Alpha spent most of its reading on the first
pages of each book and its memory filled with sentences about textbooks."""
from __future__ import annotations

import re

from Core.config import setting

FRONT_SHARE = setting("ALPHA_READ_FRONT_SHARE", 0.08,
                      "Share of a book at its start where one front-matter mark is enough to skip a passage.")
TOC_LINES = setting("ALPHA_READ_TOC_LINES", 0.4,
                    "Share of a passage's lines ending in a page number that marks a table of contents.")

_MARKS = re.compile(
    r"\bisbn\b|all rights reserved|copyright|\(c\) \d{4}|©|creative commons|\bcc by\b|licen[cs]e|"
    r"table of contents|\bcontents\b|acknowledg|\bpreface\b|foreword|about the authors?|"
    r"published by|printed in|library of congress|edition|permission|attribution|"
    r"download for free|web version|print version|openstax|free high school science texts|"
    r"highlighting|errata|dedicat", re.IGNORECASE)
_TOC_LINE = re.compile(r"(\.{3,}|\s)\d{1,4}\s*$")

_FILLER_FACT = re.compile(
    r"^(the|this) (passage|text|book|textbook|chapter|section|document|excerpt|page)\b|"
    r"\b(copyright\w*|licen[cs]ed?|isbn|rights reserved|attribution|highlighting|"
    r"authored by|end-of-chapter|exercises? (are|is) included|readers are encouraged|"
    r"users must|free distribution|donations?)\b", re.IGNORECASE)


def is_front_matter(passage: str, index: int, total: int) -> bool:
    text = passage or ""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) >= 5 and sum(bool(_TOC_LINE.search(ln)) for ln in lines) / len(lines) >= TOC_LINES:
        return True
    marks = len(_MARKS.findall(text))
    early = total > 0 and index < max(3, int(FRONT_SHARE * total))
    return marks >= 3 or (early and marks >= 1)


def is_filler_fact(fact: str) -> bool:
    return bool(_FILLER_FACT.search(fact or ""))
