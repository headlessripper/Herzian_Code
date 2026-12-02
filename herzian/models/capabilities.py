"""Capability classification (spec §3.4, the first stage of orchestration): what a request needs before
anything is chosen to serve it.

A request is a dict (or plain text) such as {"text": ..., "purpose": ...}, {"diff": ...},
{"text": ..., "schema": {...}}, {"texts": [...]}, {"image": <base64 or path>, "question": ...} or
{"question": ..., "context": ...}. The classifier reads its shape first (an image needs perception, a diff a
reviewer, a schema an extractor) and its words second. The answer names the role, the capability that role
needs, the modality and how hard it looks; the router then picks the backend.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from Core.config import setting

HARD_CHARS = setting("HERZIAN_CLASSIFY_HARD_CHARS", 6000, "Requests longer than this count as hard (multi-step) when classified.")

ROLE_CAPABILITY = {"summarize": "complete", "review": "complete", "extract": "complete", "embed_code": "embed",
                   "reason": "reason", "describe_image": "see"}

_REASON = re.compile(r"\b(why|prove|derive|plan|trade-?offs?|compare|design|root cause|step by step|which is better)\b", re.I)
_SUMMARY = re.compile(r"\b(summari[sz]e|tl;?dr|recap|condense|digest)\b", re.I)
_EXTRACT = re.compile(r"\b(extract|pull out|fields?|as json|into json|structured)\b", re.I)
_REVIEW = re.compile(r"\b(review|audit|find (the )?bugs?|what('s| is) wrong)\b", re.I)
_DIFF = re.compile(r"^(diff --git|@@ |\+\+\+ |--- )", re.M)


@dataclass
class Need:
    role: str
    capability: str
    modality: str          # text | code | image | vectors
    difficulty: str        # easy | hard
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def _need(role: str, modality: str, text: str, why: str) -> Need:
    hard = len(text or "") > int(HARD_CHARS) or bool(_REASON.search(text or ""))
    return Need(role, ROLE_CAPABILITY[role], modality, "hard" if hard else "easy", why)


def classify(request) -> Need:
    if isinstance(request, str):
        request = {"text": request}
    r = request or {}
    words = " ".join(str(r.get(k) or "") for k in ("question", "purpose", "instruction", "text"))[:4000]
    if r.get("image"):
        return _need("describe_image", "image", words, "the request carries an image")
    if isinstance(r.get("texts"), list):
        return _need("embed_code", "vectors", "", "a list of texts to embed")
    if r.get("diff") or (r.get("text") and _DIFF.search(str(r["text"]))):
        return _need("review", "code", str(r.get("diff") or r.get("text")), "the request carries a diff")
    if isinstance(r.get("schema"), dict):
        return _need("extract", "text", words, "the request carries a schema")
    if _SUMMARY.search(words):
        return _need("summarize", "text", str(r.get("text") or ""), "asks for a summary")
    if _EXTRACT.search(words):
        return _need("extract", "text", words, "asks for structured fields")
    if _REVIEW.search(words):
        return _need("review", "code", words, "asks for a review")
    if r.get("question") or _REASON.search(words):
        return _need("reason", "text", words + str(r.get("context") or ""), "a question to think through")
    return _need("summarize", "text", str(r.get("text") or ""), "plain text with no other ask: condense it")
