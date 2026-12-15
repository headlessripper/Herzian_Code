"""The specialist operations: small jobs done by small models so the primary LLM's context is spent on
the person's work. Calls go through the specialist dependency scheduler (specialist_deps.py): a summary or an image
description a job needs waits for its model to come up and is retried once; a failure is reported in the server's
own words. Summaries always have a deterministic fallback (the extractive summarizer), so compaction never goes on
without one. The rest return None when no backend serves their role; callers keep their deterministic path then.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from Core.config import setting

from ..core.internal import first_json
from .registry import ModelRouter, NoBackend
from .specialist_deps import Outcome, call

SUMMARY_INPUT_CHARS = setting("HERZIAN_SUMMARY_INPUT_CHARS", 12000, "Characters of conversation the summarizer reads (newest kept).")
SUMMARY_TOKENS = setting("HERZIAN_SUMMARY_TOKENS", 400, "Tokens the summarizer may write.")
REVIEW_DIFF_CHARS = setting("HERZIAN_REVIEW_DIFF_CHARS", 10000, "Characters of a diff the reviewer specialist reads.")
REVIEW_TOKENS = setting("HERZIAN_REVIEW_TOKENS", 600, "Tokens the reviewer specialist may write.")
REASON_TOKENS = setting("HERZIAN_REASON_TOKENS", 4096,
                        "Tokens a reasoner may write when asked for a second opinion (its thinking counts against this).")
DESCRIBE_TOKENS = setting("HERZIAN_DESCRIBE_TOKENS", 500, "Tokens a vision model may write describing an image.")
DESCRIBE_MAX_PX = setting("HERZIAN_DESCRIBE_MAX_PX", 1024,
                          "Longest side an image is scaled to before the vision specialist reads it (small models have small windows).")
DESCRIBE_RETRY_PX = setting("HERZIAN_DESCRIBE_RETRY_PX", 512, "Longest side of the second try when the vision specialist refused an image as too big.")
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


def summarize(models: ModelRouter | None, text: str, purpose: str = "", mandatory: bool = True, cancel=None) -> str | None:
    """A summary of `text` for whoever continues the work. Mandatory by default: the job waits for the summarizer;
    if no model can serve, the extractive summarizer (no model) writes one, so a compaction never goes without."""
    if not text.strip():
        return None
    text = text[-int(SUMMARY_INPUT_CHARS):]
    msgs = [{"role": "system", "content": _SUMMARY}, {"role": "user", "content": (f"Goal: {purpose}\n\n" if purpose else "") + text}]
    o = call(models, "summarize", lambda b: b.complete(msgs, int(SUMMARY_TOKENS)), {"text": text, "purpose": purpose},
             mandatory=mandatory and models is not None, cancel=cancel) if models is not None else Outcome("failed")
    if o.ok and str(o.value or "").strip():
        return str(o.value).strip()
    from .backends import ExtractiveSummarizer          # the deterministic floor: never no summary at all
    out = ExtractiveSummarizer().complete(msgs, int(SUMMARY_TOKENS)).strip()
    return out or None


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


def _image_part(image: str, max_px: int | None = None) -> dict:
    """An OpenAI image_url part from base64 data, a data: URL or a file path, scaled so its longest side is at
    most `max_px` (a vision specialist's window is small: a full-size screenshot overflows it)."""
    import base64
    import io
    import mimetypes
    import os
    if image.startswith("data:"):
        head, _, data = image.partition(",")
        mime, raw = (head[5:].split(";")[0] or "image/png"), base64.b64decode(data or "")
    elif os.path.isfile(image):
        mime = mimetypes.guess_type(image)[0] or "image/png"
        with open(image, "rb") as f:
            raw = f.read()
    else:
        mime, raw = "image/png", base64.b64decode(image)
    px = int(max_px or DESCRIBE_MAX_PX)
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        if max(im.size) > px or mime not in ("image/png", "image/jpeg"):
            im.thumbnail((px, px))
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=88)
            raw, mime = out.getvalue(), "image/jpeg"
    except Exception:
        pass
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(raw).decode()}}


_TOO_BIG = ("context", "too large", "too long", "exceeds", "n_ctx", "batch")


def see(models: ModelRouter | None, image: str, question: str = "", cancel=None) -> Outcome:
    """Perception for a primary LLM that cannot see, as an explicit outcome: the vision specialist's words, or why
    there are none. The job waits for a vision model still loading (mandatory); an image refused as too big for the
    specialist's window is tried again smaller."""
    if not image:
        return Outcome("failed", error="no image")
    ask = question or "Describe this image precisely: what it shows, any text in it, and anything unusual."
    last = Outcome("failed", error="no vision model is set up")
    for px in (int(DESCRIBE_MAX_PX), int(DESCRIBE_RETRY_PX)):
        try:
            part = _image_part(image, px)
        except Exception as e:
            return Outcome("failed", error=f"the image could not be read: {e}")
        msgs = [{"role": "user", "content": [{"type": "text", "text": ask}, part]}]
        last = call(models, "describe_image", lambda b: b.complete(msgs, int(DESCRIBE_TOKENS)),
                    {"question": question, "image": True}, mandatory=True, cancel=cancel)
        if last.ok and str(last.value or "").strip():
            return Outcome("completed", str(last.value).strip(), backend=last.backend, job=last.job)
        if not any(w in (last.error or "").lower() for w in _TOO_BIG):
            break
    if last.ok:
        return Outcome("failed", error="the vision model returned nothing", backend=last.backend, job=last.job)
    return last


def describe_image(models: ModelRouter | None, image: str, question: str = "") -> str | None:
    """Perception for a primary LLM that cannot see: a vision model describes the image (or answers about it)."""
    o = see(models, image, question)
    return o.value if o.ok else None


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
