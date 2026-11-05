"""Whether to search memory this turn (Phase 15-E).

Retrieval is effortful and not automatic for everything heard: small talk
("hi", "lol", "ok thanks") is answered without a memory search, a question
about the past or about the person searches deeper, everything else is
searched as usual. Less noise in the reply, less time before it."""
from __future__ import annotations

import re

from Core.config import setting

SMALL_TALK_WORDS = setting("ALPHA_RECALL_GATE_SMALL_WORDS", 4,
                           "A message this short, without a question or a past cue, is small talk (no recall).")
DEEP_EXTRA = setting("ALPHA_RECALL_GATE_DEEP_EXTRA", 3, "Extra memories searched for when a turn asks about the past.")

_PAST = re.compile(r"\b(remember|last time|before|yesterday|earlier|you said|i told you|did i (tell|say|mention)|"
                   r"what('s| is| was| did) my|who('s| is) my|where do i|which .* do i|when did i|my (name|job|dog|"
                   r"cat|sister|brother|mum|dad|wife|husband|home|city))\b", re.IGNORECASE)
_SMALL = re.compile(r"^\W*(hi+|hey+|hello|yo|ok(ay)?|k|lol+|haha+|thanks?( you)?|thx|cool|nice|great|sure|yes|"
                    r"yeah|yep|no|nope|good (morning|night|evening|afternoon)|bye|see you|gn|gm)\b", re.IGNORECASE)


def decide(user_text: str, appraisal=None) -> str:
    """"skip" | "normal" | "deep"."""
    t = (user_text or "").strip()
    if _PAST.search(t):
        return "deep"
    words = len(re.findall(r"[A-Za-z']+", t))
    question = "?" in t or (getattr(appraisal, "intent", "") == "question")
    if not question and ((words <= SMALL_TALK_WORDS and _SMALL.search(t)) or words <= 2):
        return "skip"
    return "normal"
