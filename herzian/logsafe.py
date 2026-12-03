"""Keep secrets out of the log: API keys travel in URLs (?key=...) and headers, and httpx logs every URL at INFO."""
from __future__ import annotations

import logging
import re

_PATTERNS = [
    (re.compile(r"(?i)([?&](?:key|api_key|apikey|access_token|token|sig|signature)=)[^&\s\"']+"), r"\1[redacted]"),
    (re.compile(r"(?i)(authorization:\s*(?:bearer|basic)\s+)\S+"), r"\1[redacted]"),
    (re.compile(r"(?i)((?:x-api-key|api-key|x-goog-api-key):\s*)\S+"), r"\1[redacted]"),
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{8})[A-Za-z0-9_-]{8,}"), r"\1[redacted]"),
    (re.compile(r"\b(AIza[0-9A-Za-z_-]{4})[0-9A-Za-z_-]{20,}"), r"\1[redacted]"),
]


def redact(text: str) -> str:
    for pat, sub in _PATTERNS:
        text = pat.sub(sub, text)
    return text


class Redact(logging.Filter):
    """A filter that rewrites each record's message with the secrets taken out."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, None
        return True


def install() -> None:
    """Redact on every handler of the root logger, and keep httpx/httpcore's per-request lines out of the log."""
    f = Redact()
    for h in logging.getLogger().handlers:
        h.addFilter(f)
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
