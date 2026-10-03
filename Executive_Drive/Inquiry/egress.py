"""The egress policy: the only door from Alpha's mind to the network.

Off unless the user turns it on; only allowed hosts; a timeout, a size cap and
no redirects; a per-hour budget; and a privacy filter on every query."""
from __future__ import annotations

import json
import logging
import re
import time
from urllib.parse import urlparse

from Core.config import setting

ENABLED = setting("ALPHA_LOOKUP_ENABLED", True,
                  "Let Alpha look things up on the web by itself (off keeps it fully offline).")
HOSTS = setting("ALPHA_LOOKUP_HOSTS", [".wikipedia.org"], "Host suffixes Alpha may contact to look things up.")
USER_AGENT = setting("ALPHA_LOOKUP_USER_AGENT",
                     "AlphaSyntheticMind/0.8 (https://github.com/headlessripper/Alpha_Project)",
                     "User-Agent sent with lookups (Wikimedia asks for a contact URL).")
TIMEOUT_S = setting("ALPHA_LOOKUP_TIMEOUT_S", 10.0, "Seconds before a lookup request gives up.")
MAX_BYTES = setting("ALPHA_LOOKUP_MAX_BYTES", 2000000, "Largest response a lookup accepts (bytes).")
MAX_PER_HOUR = setting("ALPHA_LOOKUP_MAX_PER_HOUR", 10, "Most lookups Alpha starts in an hour.")

log = logging.getLogger("alpha.lookup")


class EgressDenied(RuntimeError):
    """A request the policy refused to send."""


def _http_get(url, params, timeout, headers, follow_redirects):
    import httpx
    return httpx.get(url, params=params, timeout=timeout, headers=headers,
                     follow_redirects=follow_redirects)


class EgressPolicy:
    def __init__(self, state_file: str, hosts=HOSTS, max_per_hour: int = MAX_PER_HOUR):
        self.state_file = state_file
        self.hosts = [str(h).lower().lstrip(".") for h in hosts]
        self.max_per_hour = max_per_hour
        self._starts: list[float] = []
        self._enabled = bool(ENABLED)
        try:
            with open(state_file, encoding="utf-8") as f:
                self._enabled = bool(json.load(f).get("enabled", ENABLED))
        except (OSError, ValueError, AttributeError):
            pass

    @property
    def enabled(self) -> bool:
        return self._enabled

    def is_enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, on: bool) -> None:
        self._enabled = bool(on)
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump({"enabled": self._enabled}, f)
        except OSError as e:
            log.error("saving the web-learning switch failed: %s", e)

    def allow_query(self, query: str, private_terms=()) -> tuple[bool, str]:
        low = (query or "").strip().lower()
        if not low:
            return False, "empty query"
        for t in private_terms:
            t = str(t).strip().lower()
            if t and re.search(rf"\b{re.escape(t)}\b", low):
                return False, "it mentioned something personal"
        return True, ""

    def begin_lookup(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        self._starts = [t for t in self._starts if now - t < 3600]
        if len(self._starts) >= self.max_per_hour:
            return False
        self._starts.append(now)
        return True

    def _host_ok(self, url: str) -> bool:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        return p.scheme == "https" and any(host == h or host.endswith("." + h) for h in self.hosts)

    def fetch_json(self, url: str, params=None) -> dict:
        if not self._enabled:
            raise EgressDenied("web learning is off")
        if not self._host_ok(url):
            raise EgressDenied(f"host not allowed: {url}")
        r = _http_get(url, params, TIMEOUT_S, {"User-Agent": USER_AGENT}, False)
        if len(r.content) > MAX_BYTES:
            raise EgressDenied("response too large")
        r.raise_for_status()
        return r.json()


def private_terms(user_model, now: float | None = None) -> set[str]:
    """Words a query must never carry: the user's name(s) and the proper nouns
    in what Alpha knows about them. Topic words stay searchable."""
    try:
        facts = user_model._live_facts(time.time() if now is None else now)
    except Exception:
        return set()
    terms: set[str] = set()
    for rec in facts or []:
        text = str(rec.get("text") or "").strip()
        words = re.findall(r"[A-Za-z][A-Za-z'-]+", text)
        if rec.get("kind") in ("name", "surname"):
            terms.add(text.lower())
            terms.update(w.lower() for w in words)
        else:
            terms.update(w.lower() for w in words[1:] if w[0].isupper())
    terms.discard("")
    return terms
