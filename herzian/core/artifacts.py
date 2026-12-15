"""Artifacts: big inputs kept whole outside the conversation, and read back in parts (Context Intelligence, L0/L1).

A long attachment used to be pasted into the objective, which compaction never touches, so a 100-page PDF or a
large log overflowed a small model's window and nothing could recover. Now an input bigger than its share of the
window becomes an artifact:

  L0  the original text, saved whole (per session, on disk);
  L1  its structure (pages, sections, sheets, files) as numbered parts, an outline, and a summary;

and the conversation gets the outline, the summary and the first part, with a handle the model reads the rest
through (read_attachment for a part, search_attachment for the parts that match a question). The text is indexed
by words, so the search needs no model; the summary is the extractive one unless a summarizer is up.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field

from Core.config import setting

PART_CHARS = setting("HERZIAN_ARTIFACT_PART_CHARS", 6000, "Characters in one part of a big attachment (what read_attachment returns).")
SEARCH_PARTS = setting("HERZIAN_ARTIFACT_SEARCH_PARTS", 4, "Parts of an attachment search_attachment returns.")
ATTACH_WINDOW_SHARE = setting("HERZIAN_ATTACH_WINDOW_SHARE", 0.25,
                              "Share of the model's window a message's attachments may fill; bigger ones become artifacts read in parts.")
SUMMARY_LINES = setting("HERZIAN_ARTIFACT_SUMMARY_LINES", 14, "Lines of an artifact's summary shown with its outline.")

_SPLIT = re.compile(r"^(?:\[(?:page|slide|sheet\d*|[^\]]{1,40})\s*\d*\]|#{1,4} .+|={3,}.*|### .+)$", re.M)
_WORD = re.compile(r"[a-z0-9_]{3,}")


@dataclass
class Artifact:
    id: str
    name: str
    kind: str
    chars: int
    parts: list[dict] = field(default_factory=list)      # {"n", "title", "start", "end"}
    summary: str = ""
    path: str = ""

    def outline(self, n: int = 40) -> str:
        rows = [f"  {p['n']}. {p['title'][:90]}" for p in self.parts[:n]]
        more = f"\n  … {len(self.parts) - n} more parts" if len(self.parts) > n else ""
        return "\n".join(rows) + more


def _parts(text: str) -> list[dict]:
    """Numbered parts: at the document's own boundaries (pages, headings, sheets) when it has them, then cut to size."""
    cuts = [m.start() for m in _SPLIT.finditer(text)]
    if not cuts or cuts[0] != 0:
        cuts = [0] + cuts
    cuts.append(len(text))
    spans = []
    for a, b in zip(cuts, cuts[1:]):
        while b - a > int(PART_CHARS):                          # a long section: cut at a line near the size
            cut = text.rfind("\n", a + int(PART_CHARS) // 2, a + int(PART_CHARS))
            cut = cut if cut > a else a + int(PART_CHARS)
            spans.append((a, cut))
            a = cut
        if b > a:
            spans.append((a, b))
    merged: list[tuple[int, int]] = []                          # tiny sections join their neighbour
    for a, b in spans:
        if merged and (b - a) < int(PART_CHARS) // 6 and (b - merged[-1][0]) <= int(PART_CHARS):
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    out = []
    for i, (a, b) in enumerate(merged, 1):
        first = next((l.strip() for l in text[a:b].splitlines() if l.strip()), "")
        out.append({"n": i, "title": first[:120] or f"part {i}", "start": a, "end": b})
    return out


class ArtifactStore:
    def __init__(self, folder: str | None = None):
        self.dir = folder
        self.items: dict[str, Artifact] = {}
        self.text: dict[str, str] = {}
        self._lock = threading.Lock()
        if folder:
            os.makedirs(folder, exist_ok=True)
            for f in os.listdir(folder):
                if f.endswith(".json"):
                    try:
                        with open(os.path.join(folder, f), encoding="utf-8") as fh:
                            a = Artifact(**json.load(fh))
                        self.items[a.id] = a
                    except (OSError, ValueError, TypeError):
                        continue

    def add(self, name: str, text: str, kind: str = "text", summarize=None) -> Artifact:
        aid = "a" + uuid.uuid4().hex[:6]
        a = Artifact(aid, name, kind, len(text), _parts(text))
        a.summary = self._summary(text, name, summarize)
        with self._lock:
            self.items[aid] = a
            self.text[aid] = text
        if self.dir:
            a.path = os.path.join(self.dir, aid + ".txt")
            try:
                with open(a.path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
                with open(os.path.join(self.dir, aid + ".json"), "w", encoding="utf-8", newline="\n") as f:
                    json.dump(asdict(a), f)
            except OSError:
                pass
        return a

    @staticmethod
    def _summary(text: str, name: str, summarize) -> str:
        if summarize is not None:
            try:
                s = summarize(text)
                if s:
                    return str(s).strip()
            except Exception:
                pass
        from ..models.backends import ExtractiveSummarizer
        msgs = [{"role": "user", "content": text[-200000:]}]
        s = ExtractiveSummarizer().complete(msgs, 60 * int(SUMMARY_LINES))
        return "\n".join(s.splitlines()[:int(SUMMARY_LINES)])

    def get(self, aid: str) -> Artifact | None:
        return self.items.get(str(aid).strip())

    def _text(self, a: Artifact) -> str:
        t = self.text.get(a.id)
        if t is None and a.path and os.path.isfile(a.path):
            with open(a.path, encoding="utf-8", errors="replace") as f:
                t = f.read()
            self.text[a.id] = t
        return t or ""

    def read(self, aid: str, part: int = 1) -> str:
        a = self.get(aid)
        if a is None:
            return f"error: no attachment {aid} (the ids are in the message that attached it)"
        try:
            n = int(part)
        except (TypeError, ValueError):
            return "error: part must be a number"
        p = next((x for x in a.parts if x["n"] == n), None)
        if p is None:
            return f"error: {a.name} has parts 1..{len(a.parts)}"
        body = self._text(a)[p["start"]:p["end"]]
        nxt = f"\n(part {n} of {len(a.parts)}; read_attachment {aid} part {n + 1} for the next)" if n < len(a.parts) else \
            f"\n(part {n} of {len(a.parts)}: the end)"
        return f"{a.name}, part {n}: {p['title'][:80]}\n{body}{nxt}"

    def search(self, aid: str, query: str, k: int | None = None) -> str:
        """The parts that best match the query (word overlap weighted by rarity), most relevant first."""
        a = self.get(aid)
        if a is None:
            return f"error: no attachment {aid}"
        q = set(_WORD.findall((query or "").lower()))
        if not q:
            return "error: give some words to search for"
        text = self._text(a)
        docs = [(p, set(_WORD.findall(text[p["start"]:p["end"]].lower()))) for p in a.parts]
        df = {w: sum(1 for _, d in docs if w in d) for w in q}
        n = max(1, len(docs))
        scored = []
        for p, d in docs:
            s = sum(math.log(1 + n / df[w]) for w in q if w in d and df[w])
            if s > 0:
                scored.append((s, p))
        scored.sort(key=lambda x: -x[0])
        top = scored[:int(k or SEARCH_PARTS)]
        if not top:
            return f"nothing in {a.name} matches {query!r}; read_attachment {aid} part 1 reads it from the start"
        out = []
        for s, p in top:
            body = text[p["start"]:p["end"]]
            out.append(f"--- part {p['n']} ({p['title'][:60]}) ---\n{body[:int(PART_CHARS)]}")
        return f"{a.name}: the {len(top)} part(s) that best match {query!r}\n" + "\n".join(out)

    def handle(self, a: Artifact, first_chars: int = 2500) -> str:
        """What the conversation carries for a big attachment instead of all of it."""
        head = self._text(a)[:max(0, int(first_chars))]
        return (f"(This attachment is large: {a.chars:,} characters in {len(a.parts)} parts. It is saved whole as "
                f"attachment {a.id}. Read any part with read_attachment(id=\"{a.id}\", part=N), or find the parts "
                f"about something with search_attachment(id=\"{a.id}\", query=...). Read what you need before "
                f"answering; never guess at parts you have not read.)\n"
                f"Outline:\n{a.outline()}\n\nSummary:\n{a.summary}\n\nThe beginning:\n{head}…")


def inline_budget(window_tokens: int, chars_per_token: float = 3.5) -> int:
    """Characters of attachments a message may carry inline for a model with this window."""
    return max(4000, int(int(window_tokens or 8192) * float(chars_per_token) * float(ATTACH_WINDOW_SHARE)))
