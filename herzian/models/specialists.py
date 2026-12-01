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

SUMMARY_INPUT_CHARS = setting("ALPHA_AC_SUMMARY_INPUT_CHARS", 12000, "Characters of conversation the summarizer reads (newest kept).")
SUMMARY_TOKENS = setting("ALPHA_AC_SUMMARY_TOKENS", 400, "Tokens the summarizer may write.")
REVIEW_DIFF_CHARS = setting("ALPHA_AC_REVIEW_DIFF_CHARS", 10000, "Characters of a diff the reviewer specialist reads.")
REVIEW_TOKENS = setting("ALPHA_AC_REVIEW_TOKENS", 600, "Tokens the reviewer specialist may write.")
REVIEW_FINDINGS = setting("ALPHA_AC_REVIEW_FINDINGS", 6, "Most findings the reviewer specialist reports.")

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
        out = models.run("summarize", lambda b: b.complete(msgs, int(SUMMARY_TOKENS)))
    except NoBackend:
        return None
    return out.strip() or None


def review_diff(models: ModelRouter | None, objective: str, diff: str) -> list[Finding] | None:
    if models is None or not diff.strip():
        return None
    msgs = [{"role": "system", "content": _REVIEW},
            {"role": "user", "content": f"The task: {objective[:600]}\n\nThe diff:\n{diff[:int(REVIEW_DIFF_CHARS)]}"}]
    try:
        raw = models.run("review", lambda b: b.complete(msgs, int(REVIEW_TOKENS)))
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
        raw = models.run("extract", lambda b: b.complete(msgs, 500))
    except NoBackend:
        return None
    data = first_json(raw)
    return data if isinstance(data, dict) else None


def embed(models: ModelRouter | None, texts: list[str]) -> tuple[list[list[float]], str] | None:
    """Vectors for code/text, and the model that made them (vectors from different models never mix)."""
    if models is None or not texts:
        return None
    try:
        return models.run("embed_code", lambda b: (b.embed(texts), f"{b.name}:{b.model_id}"))
    except NoBackend:
        return None
