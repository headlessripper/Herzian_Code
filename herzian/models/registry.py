"""The model router (spec §3.4): capability -> model -> execution.

Each role names the capability it needs and, in order, the backends that may serve it. A call goes
to the first backend that has the capability and answers now; a failure falls through to the next.
Every call is recorded (successes, failures, latency) so `status()` shows what serves each role and
how well. A role whose list ends in "none" is optional: with no backend up, callers fall back to
their deterministic path. The user's primary LLM is never in these lists.
"""
from __future__ import annotations

import threading
import time

from Core.config import setting

from ..organs.store import load_json, save_json
from .backends import Backend

ROLE_SUMMARIZE = setting("ALPHA_AC_ROLE_SUMMARIZE", "specialist,internal,none",
                         "Backends, in order, that summarize a conversation when the context is compacted.")
ROLE_REVIEW = setting("ALPHA_AC_ROLE_REVIEW", "specialist,internal,none",
                      "Backends, in order, that independently review a job's diff before its review pass.")
ROLE_EXTRACT = setting("ALPHA_AC_ROLE_EXTRACT", "specialist,internal,none",
                       "Backends, in order, that turn text into typed JSON (tool output, memory facts).")
ROLE_EMBED_CODE = setting("ALPHA_AC_ROLE_EMBED_CODE", "embedder,graph,needle",
                          "Backends, in order, that embed code for semantic code search.")

ROLES = {
    "summarize": ("complete", lambda: ROLE_SUMMARIZE),
    "review": ("complete", lambda: ROLE_REVIEW),
    "extract": ("complete", lambda: ROLE_EXTRACT),
    "embed_code": ("embed", lambda: ROLE_EMBED_CODE),
}


class NoBackend(RuntimeError):
    pass


class ModelRouter:
    def __init__(self, backends: dict[str, Backend], stats_path: str | None = None):
        self.backends = backends
        self.stats_path = stats_path
        self.stats: dict = load_json(stats_path, {}) if stats_path else {}
        self._lock = threading.Lock()
        self._n = 0

    def order(self, role: str) -> list[str]:
        cap, names = ROLES[role]
        return [n.strip() for n in str(names()).split(",") if n.strip()]

    def pick(self, role: str) -> Backend | None:
        """Capability router + model router: the first backend in the role's order that can and is up."""
        cap, _ = ROLES[role]
        for n in self.order(role):
            if n == "none":
                return None
            b = self.backends.get(n)
            if b is not None and cap in b.can and b.available():
                return b
        return None

    def _record(self, role: str, b: Backend, ok: bool, ms: float) -> None:
        with self._lock:
            k = f"{role}|{b.name}"
            s = self.stats.setdefault(k, {"calls": 0, "fails": 0, "ms": 0.0, "model": b.model_id})
            s["calls"] += 1
            s["fails"] += 0 if ok else 1
            s["ms"] = round(s["ms"] + (ms - s["ms"]) / s["calls"], 1)       # running mean latency
            s["model"] = b.model_id
            self._n += 1
            if self.stats_path and (self._n % 10 == 0 or not ok):
                save_json(self.stats_path, self.stats)

    def run(self, role: str, fn):
        """fn(backend) on the first backend that serves the role, falling through on failure."""
        cap, _ = ROLES[role]
        errors = []
        for n in self.order(role):
            if n == "none":
                break
            b = self.backends.get(n)
            if b is None or cap not in b.can or not b.available():
                continue
            t = time.monotonic()
            try:
                out = fn(b)
                self._record(role, b, True, (time.monotonic() - t) * 1000)
                return out
            except Exception as e:
                self._record(role, b, False, (time.monotonic() - t) * 1000)
                errors.append(f"{n}: {e}")
        raise NoBackend(f"no backend served {role}" + (f" ({'; '.join(errors)})" if errors else ""))

    def status(self) -> dict:
        out = {}
        for role in ROLES:
            b = self.pick(role)
            out[role] = {"order": self.order(role), "serving": b.describe() if b else None,
                         "stats": {k.split("|", 1)[1]: v for k, v in self.stats.items() if k.startswith(role + "|")}}
        out["backends"] = {n: {**b.describe(), "up": b.available()} for n, b in self.backends.items()}
        return out
