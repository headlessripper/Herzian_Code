"""The specialist operations: small jobs done by small models so the primary LLM's context is spent on
the person's work. Each returns None when no backend serves its role; callers keep their
deterministic path then.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from Core.config import setting

from ..core.internal import first_json
from .registry import ModelRouter, NoBackend

SUMMARY_INPUT_CHARS = setting("HERZIAN_SUMMARY_INPUT_CHARS", 12000, "Characters of conversation the summarizer reads (newest kept).")
SUMMARY_TOKENS = setting("HERZIAN_SUMMARY_TOKENS", 400, "Tokens the summarizer may write.")
REVIEW_DIFF_CHARS = setting("HERZIAN_REVIEW_DIFF_CHARS", 10000, "Characters of a diff the reviewer specialist reads.")
REVIEW_TOKENS = setting("HERZIAN_REVIEW_TOKENS", 600, "Tokens the reviewer specialist may write.")
REASON_TOKENS = setting("HERZIAN_REASON_TOKENS", 4096,
                        "Tokens a reasoner may write when asked for a second opinion (its thinking counts against this).")
DESCRIBE_TOKENS = setting("HERZIAN_DESCRIBE_TOKENS", 500, "Tokens a vision model may write describing an image.")
REVIEW_FINDINGS = setting("HERZIAN_REVIEW_FINDINGS", 6, "Most findings the reviewer specialist reports.")

_SUMMARY = ("Summarize this work log for the engineer who continues it. Keep: the goal, decisions made and why, "
            "files changed, commands run and their outcome, what failed, and what is left. Plain bullet points, "
            "no preamble. Never invent anything that is not in the log.")
_REVIEW = ("You review a code change. Report only real defects: bugs, broken behaviour, missed cases, unsafe code. "
           "No style comments. Reply with JSON only: {\"findings\": [{\"file\": \"path\", \"line\": 0, "
           "\"severity\": \"high|medium|low\", \"issue\": \"one sentence\"}]}. An empty list when the change is sound.")


@dataclass
class Finding:
    file: str
    line: int
    severity: str
    issue: str

    def render(self) -> str:
        return f"- {self.file}{':' + str(self.line) if self.line else ''} [{self.severity}] {self.issue}"


def summarize(models: ModelRouter | None, text: str, purpose: str = "") -> str | None:
    if models is None or not text.strip():
        return None
    text = text[-int(SUMMARY_INPUT_CHARS):]
    msgs = [{"role": "system", "content": _SUMMARY}, {"role": "user", "content": (f"Goal: {purpose}\n\n" if purpose else "") + text}]
    try:
        out = models.run("summarize", lambda b: b.complete(msgs, int(SUMMARY_TOKENS)), {"text": text, "purpose": purpose})
    except NoBackend:
        return None
    return out.strip() or None


def review_diff(models: ModelRouter | None, objective: str, diff: str) -> list[Finding] | None:
    if models is None or not diff.strip():
        return None
    msgs = [{"role": "system", "content": _REVIEW},
            {"role": "user", "content": f"The task: {objective[:600]}\n\nThe diff:\n{diff[:int(REVIEW_DIFF_CHARS)]}"}]
    try:
        raw = models.run("review", lambda b: b.complete(msgs, int(REVIEW_TOKENS)), {"diff": diff[:int(REVIEW_DIFF_CHARS)]})
    except NoBackend:
        return None
    data = first_json(raw)
    items = data.get("findings") if isinstance(data, dict) else data if isinstance(data, list) else None
    if not isinstance(items, list):
        return None
    out = []
    for f in items[:int(REVIEW_FINDINGS)]:
        if isinstance(f, dict) and str(f.get("issue", "")).strip():
            try:
                line = int(f.get("line") or 0)
            except (TypeError, ValueError):
                line = 0
            sev = str(f.get("severity") or "medium").lower()
            out.append(Finding(str(f.get("file") or "?"), line, sev if sev in ("high", "medium", "low") else "medium",
                               str(f["issue"]).strip()[:300]))
    return out


def extract(models: ModelRouter | None, text: str, schema: dict, instruction: str = "") -> dict | None:
    """Text -> JSON matching `schema` (keys and types described in the prompt)."""
    if models is None:
        return None
    msgs = [{"role": "system", "content": "Extract the fields described by this JSON schema from the text. Reply with JSON "
             "only; use null for anything the text does not state.\n" + json.dumps(schema)[:3000]
             + (f"\n{instruction}" if instruction else "")},
            {"role": "user", "content": text[:8000]}]
    try:
        raw = models.run("extract", lambda b: b.complete(msgs, 500), {"text": text[:8000], "schema": schema})
    except NoBackend:
        return None
    data = first_json(raw)
    return data if isinstance(data, dict) else None


def embed(models: ModelRouter | None, texts: list[str]) -> tuple[list[list[float]], str] | None:
    """Vectors for code/text, and the model that made them (vectors from different models never mix)."""
    if models is None or not texts:
        return None
    try:
        return models.run("embed_code", lambda b: (b.embed(texts), f"{b.name}:{b.model_id}"), {"texts": texts})
    except NoBackend:
        return None


def reason(models: ModelRouter | None, question: str, context: str = "") -> str | None:
    """A second opinion from a reasoning model on a question the primary LLM wants thought through."""
    if models is None or not question.strip():
        return None
    msgs = [{"role": "system", "content": "Think the question through carefully, then answer plainly. Say what you are "
             "unsure of. Use only the context given; do not invent facts about the code."},
            {"role": "user", "content": (f"Context:\n{context[:12000]}\n\n" if context else "") + f"Question: {question}"}]
    try:
        out = models.run("reason", lambda b: b.complete(msgs, int(REASON_TOKENS)), {"question": question})
    except NoBackend:
        return None
    return out.strip() or None


def _image_part(image: str) -> dict:
    """An OpenAI image_url part from base64 data, a data: URL or a file path."""
    import base64
    import mimetypes
    import os
    if image.startswith("data:"):
        url = image
    elif os.path.isfile(image):
        mime = mimetypes.guess_type(image)[0] or "image/png"
        with open(image, "rb") as f:
            url = f"data:{mime};base64," + base64.b64encode(f.read()).decode()
    else:
        url = "data:image/png;base64," + image
    return {"type": "image_url", "image_url": {"url": url}}


def describe_image(models: ModelRouter | None, image: str, question: str = "") -> str | None:
    """Perception for a primary LLM that cannot see: a vision model describes the image (or answers about it)."""
    if models is None or not image:
        return None
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": question or "Describe this image precisely: what it shows, any text in it, and anything unusual."},
        _image_part(image)]}]
    try:
        out = models.run("describe_image", lambda b: b.complete(msgs, int(DESCRIBE_TOKENS)), {"question": question, "image": True})
    except NoBackend:
        return None
    return out.strip() or None


def route(models: ModelRouter | None, request) -> dict:
    """Any request, end to end: classify what it needs, send it to the backend best at that, judge the result.
    {"need": ..., "result": ..., "verdict": ..., "backend": ...}; result None when nothing could serve it."""
    from .capabilities import classify
    need = classify(request)
    r = {"text": request} if isinstance(request, str) else dict(request or {})
    out = {"need": need.to_dict(), "result": None, "verdict": None, "backend": None}
    if models is None:
        return out
    calls = {
        "summarize": lambda: summarize(models, str(r.get("text") or ""), str(r.get("purpose") or "")),
        "review": lambda: review_diff(models, str(r.get("purpose") or r.get("question") or ""), str(r.get("diff") or r.get("text") or "")),
        "extract": lambda: extract(models, str(r.get("text") or ""), r.get("schema") or {}, str(r.get("instruction") or "")),
        "embed_code": lambda: embed(models, list(r.get("texts") or [])),
        "reason": lambda: reason(models, str(r.get("question") or r.get("text") or ""), str(r.get("context") or "")),
        "describe_image": lambda: describe_image(models, str(r.get("image") or ""), str(r.get("question") or "")),
    }
    models.last.pop(need.role, None)
    result = calls[need.role]()
    out["result"] = [f.__dict__ for f in result] if isinstance(result, list) and result and isinstance(result[0], Finding) else result
    if result is not None and need.role in models.last:
        out.update(models.last[need.role])
    return out
