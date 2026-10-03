"""How a memory is labelled when it comes to mind: where it came from and when
(Phase 15-A). Source memory: knowing whether you were told something, read it,
or imagined it is what keeps a musing from being taken for a fact."""
from __future__ import annotations

import time
from datetime import date, datetime
from Core import clock


def relative_time(ts: float, now: float | None = None) -> str:
    now = clock.now() if now is None else now
    if not ts:
        return ""
    if now - ts < 600:
        return "just now"
    days = (date.fromtimestamp(now) - date.fromtimestamp(ts)).days
    if days <= 0:
        return "earlier today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"{days} days ago"
    if days < 14:
        return "last week"
    if days < 60:
        return f"{days // 7} weeks ago"
    months = max(2, round(days / 30))
    return f"{months} months ago" if days < 365 else datetime.fromtimestamp(ts).strftime("in %B %Y")


def label(meta: dict | None, now: float | None = None, last_conversation: bool = False) -> str:
    """'(you told me, 3 days ago)' etc.; '' for a memory without provenance."""
    if not meta:
        return ""
    when = relative_time(meta.get("created", 0.0), now)
    src, origin = meta.get("source", "lived"), meta.get("origin", "")
    if last_conversation:
        what = "last conversation"
    else:
        what = {"lived": "you told me",
                "read": f"read in {origin}" if origin else "read in a book",
                "web": f"looked up: {origin}" if origin else "looked up",
                "dream": "my daydream",
                "general": "I worked out",
                "self": "from my diary"}.get(src, src)
    if meta.get("stale"):                      # a value that has since changed
        return f"({what}, {when}; since changed)" if when else f"({what}; since changed)"
    return f"({what}, {when})" if when else f"({what})"
