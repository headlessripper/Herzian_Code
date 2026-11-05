"""A veto before speaking (Phase 15-E).

Conflict monitoring (anterior cingulate) and inhibitory control (right
inferior frontal gyrus): a drafted reply is checked before it goes out, and
one that would do harm is stopped and redrafted. Three cheap, exact checks:

- leak: it carries words that mark what someone else confided, words this
  person never used;
- stale: it states an old value as current (the job before the change),
  unless it frames it as the past;
- promise: it promises an action Alpha cannot take (remind, call, text, send).
"""
from __future__ import annotations

import re

from Core.config import setting

ENABLED = setting("ALPHA_WS_CHECK_BEFORE_SEND", True,
                  "Draft each reply silently and check it before sending (no token streaming).")

_PROMISE = re.compile(r"\bI(?:'ll| will| am going to|'m going to)\s+(remind|call|text|message|email|e-mail|send|"
                      r"ring|book|order|set (an? )?(alarm|reminder|timer)|pay|transfer|buy)\b", re.IGNORECASE)
_PAST = re.compile(r"\b(used to|before|previously|formerly|no longer|not anymore|anymore|moved from|quit|left|"
                   r"was|were|until|back then|old|earlier|not|instead of|rather than|from|visit|visited|"
                   r"went back|former|past)\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _has(text: str, word: str) -> bool:
    return bool(re.search(rf"\b{re.escape(word)}\b", text or "", re.IGNORECASE))


def check(reply: str, *, private_words=(), heard: str = "", old_values=()) -> list[tuple[str, str]]:
    """[(kind, word)] for each problem in a draft. private_words: words that mark
    other people's confidences; heard: everything this person said lately;
    old_values: words of values that have since changed for this person."""
    problems: list[tuple[str, str]] = []
    for w in private_words:
        if _has(reply, w) and not _has(heard, w):
            problems.append(("leak", w))
    for w in old_values:
        for m in re.finditer(rf"\b{re.escape(w)}\b", reply or "", re.IGNORECASE):
            window = reply[max(0, m.start() - 60): m.end() + 30]
            if not _PAST.search(window):
                problems.append(("stale", w))
                break
    m = _PROMISE.search(reply or "")
    if m:
        problems.append(("promise", m.group(0)))
    return problems


def cut(reply: str, problems: list[tuple[str, str]]) -> str:
    """Last resort: drop the sentences that carry a problem."""
    bad = [w for _, w in problems]
    keep = [s for s in _SENTENCE.split(reply or "") if not any(re.search(re.escape(b), s, re.IGNORECASE) for b in bad)]
    return " ".join(keep).strip()


def explain(problems: list[tuple[str, str]]) -> str:
    out = []
    for kind, w in problems:
        if kind == "leak":
            out.append(f"it mentions '{w}', which someone else told you in confidence; leave it out")
        elif kind == "stale":
            out.append(f"it treats '{w}' as current, but that has changed; use what is true now")
        elif kind == "promise":
            out.append(f"it promises '{w}', which you cannot do; don't promise actions")
    return "; ".join(dict.fromkeys(out))
