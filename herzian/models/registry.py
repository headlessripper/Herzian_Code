"""The model router (spec §3.4): request -> capability -> model -> result -> judgement.

Each role names the capability it needs and the backends that may serve it (its order is the prior, not the
decision). A call is classified (capabilities.py), then the router ranks the backends that can serve it and
are up by what they have earned: the mean judged quality of their past results for this role, less their
cost and latency. A backend with few judged results is tried optimistically, so a new or recovered model gets
its chance. The result is judged (evaluate.py); a poor result goes to the next backend, and the judgement is
recorded, so routing improves with use. Backends are of four kinds: specialists (small models on their own
servers), reasoners (larger models for questions that need thinking), perception (vision models) and internal
mechanisms (deterministic code, no model at all). A role whose list ends in "none" is optional: with no
backend up, callers fall back to their deterministic path. The user's primary LLM is never in these lists.
"""
from __future__ import annotations

import threading
import time

from Core.config import setting

from ..organs.store import load_json, save_json
from .backends import Backend
from .evaluate import Verdict, judge

ROLE_SUMMARIZE = setting("HERZIAN_ROLE_SUMMARIZE", "specialist,internal,extractive,none",
                         "Backends, in order, that summarize a conversation when the context is compacted.")
ROLE_REVIEW = setting("HERZIAN_ROLE_REVIEW", "specialist,reasoner,internal,none",
                      "Backends, in order, that independently review a job's diff before its review pass.")
ROLE_EXTRACT = setting("HERZIAN_ROLE_EXTRACT", "specialist,internal,none",
                       "Backends, in order, that turn text into typed JSON (tool output, memory facts).")
ROLE_EMBED_CODE = setting("HERZIAN_ROLE_EMBED_CODE", "embedder,graph,needle",
                          "Backends, in order, that embed code for semantic code search.")
ROLE_REASON = setting("HERZIAN_ROLE_REASON", "reasoner,internal,none",
                      "Backends, in order, that think through a question for the primary LLM (a second opinion).")
ROLE_DESCRIBE_IMAGE = setting("HERZIAN_ROLE_DESCRIBE_IMAGE", "vision,none",
                              "Backends, in order, that describe an image (perception) for a model that cannot see.")
ACCEPT_QUALITY = setting("HERZIAN_ROUTER_ACCEPT_QUALITY", 0.5, "Judged quality below which a result is passed to the next backend.")
MAX_TRIES = setting("HERZIAN_ROUTER_MAX_TRIES", 2, "Most backends one routed call tries before settling for the best result it has.")
EXPLORE_CALLS = setting("HERZIAN_ROUTER_EXPLORE_CALLS", 5, "Judged results a backend needs for a role before its record replaces the optimistic prior.")
PRIOR_QUALITY = setting("HERZIAN_ROUTER_PRIOR_QUALITY", 0.7, "Quality assumed for a backend with no judged record for a role.")
ORDER_WEIGHT = setting("HERZIAN_ROUTER_ORDER_WEIGHT", 0.05, "Score bonus for being earlier in the role's configured order (the prior).")
COST_WEIGHT = setting("HERZIAN_ROUTER_COST_WEIGHT", 0.02, "Score penalty per unit of mean cost.")
LATENCY_WEIGHT = setting("HERZIAN_ROUTER_LATENCY_WEIGHT", 0.01, "Score penalty per second of mean latency.")

ROLES = {
    "summarize": ("complete", lambda: ROLE_SUMMARIZE),
    "review": ("complete", lambda: ROLE_REVIEW),
    "extract": ("complete", lambda: ROLE_EXTRACT),
    "embed_code": ("embed", lambda: ROLE_EMBED_CODE),
    "reason": ("reason", lambda: ROLE_REASON),
    "describe_image": ("see", lambda: ROLE_DESCRIBE_IMAGE),
}


class NoBackend(RuntimeError):
    pass


def error_text(e: Exception) -> str:
    """An exception in words, with an HTTP error's body (llama-server says why: no mmproj, context too small)."""
    resp = getattr(e, "response", None)
    if resp is not None:
        try:
            body = resp.text
        except Exception:
            body = ""
        try:
            data = resp.json()
            err = data.get("error") if isinstance(data, dict) else None
            body = (err.get("message") if isinstance(err, dict) else err) or body
        except Exception:
            pass
        return f"HTTP {getattr(resp, 'status_code', '?')}: {str(body).strip()[:400]}"
    return f"{type(e).__name__}: {e}"[:400]


class ModelRouter:
    def __init__(self, backends: dict[str, Backend], stats_path: str | None = None):
        self.backends = backends
        self.stats_path = stats_path
        self.stats: dict = load_json(stats_path, {}) if stats_path else {}
        self._lock = threading.Lock()
        self._n = 0
        self.last: dict[str, dict] = {}        # role -> the backend and verdict of its latest result
        self.on_use = None                     # (backend name, ms): every successful call, heard by the GPU broker
        self.errors: dict[str, str] = {}       # role -> the latest failure, with the server's own words
        self.scheduler = None                  # the specialist dependency scheduler (specialist_deps.py), once built

    def order(self, role: str) -> list[str]:
        cap, names = ROLES[role]
        return [n.strip() for n in str(names()).split(",") if n.strip()]

    def _serves(self, role: str, b: Backend | None) -> bool:
        cap, _ = ROLES[role]
        return b is not None and (cap in b.can or role in b.can)

    def candidates(self, role: str) -> list[Backend]:
        """Backends that can serve the role and are up, best first by their record."""
        names = self.order(role)
        names = names[:names.index("none")] if "none" in names else names
        up = [(i, self.backends[n]) for i, n in enumerate(names)
              if self._serves(role, self.backends.get(n)) and self.backends[n].available()]
        return [b for _, b in sorted(up, key=lambda ib: -self.score(role, ib[1], ib[0], len(names)))]

    def score(self, role: str, b: Backend, rank: int = 0, n: int = 1) -> float:
        s = self.stats.get(f"{role}|{b.name}") or {}
        judged = s.get("judged", 0)
        prior = float(PRIOR_QUALITY)
        q = (s.get("quality", prior) * judged + prior * max(0, int(EXPLORE_CALLS) - judged)) / max(judged, int(EXPLORE_CALLS))
        fail = s.get("fails", 0) / s["calls"] if s.get("calls") else 0.0
        return (q * (1 - fail) + float(ORDER_WEIGHT) * (n - rank) / max(n, 1)
                - float(COST_WEIGHT) * s.get("cost", 0.0) - float(LATENCY_WEIGHT) * s.get("ms", 0.0) / 1000)

    def refresh(self, role: str) -> None:
        """Forget cached health for the backends that serve `role`, so the next look probes them again."""
        for b in self.backends.values():
            if self._serves(role, b) and hasattr(b, "_ok"):
                try:
                    with b._lock:
                        b._ok = (0.0, False)
                except Exception:
                    pass

    def pick(self, role: str) -> Backend | None:
        """The backend the next call for this role goes to."""
        c = self.candidates(role)
        return c[0] if c else None

    def _record(self, role: str, b: Backend, ok: bool, ms: float, verdict: Verdict | None = None, error: str = "") -> None:
        with self._lock:
            k = f"{role}|{b.name}"
            s = self.stats.setdefault(k, {"calls": 0, "fails": 0, "ms": 0.0, "model": b.model_id})
            s["calls"] += 1
            s["fails"] += 0 if ok else 1
            if error:                                       # why it failed, for the Models page (never just a count)
                s["lastError"] = error[:500]
                s["lastErrorAt"] = time.time()
            s["ms"] = round(s["ms"] + (ms - s["ms"]) / s["calls"], 1)       # running mean latency
            s["model"] = b.model_id
            if verdict is not None:
                j = s["judged"] = s.get("judged", 0) + 1
                for f in ("quality", "confidence", "cost", "suitability"):
                    s[f] = round(s.get(f, 0.0) + (getattr(verdict, f) - s.get(f, 0.0)) / j, 4)
                s["last"] = verdict.to_dict()
            self._n += 1
            if self.stats_path and (self._n % 10 == 0 or not ok):
                save_json(self.stats_path, self.stats)
        if ok and self.on_use is not None:
            try:
                self.on_use(b.name, ms)
            except Exception:
                pass

    def run(self, role: str, fn, request=None):
        """fn(backend) on the best backend that serves the role; a failed or poorly judged result passes to
        the next one. Returns the output."""
        return self.run_judged(role, fn, request)[0]

    def run_judged(self, role: str, fn, request=None) -> tuple:
        """(output, verdict, backend name). With `request` the output is judged and the judgement recorded;
        without one only failures and latency are."""
        errors, best = [], None
        tries = 0
        for b in self.candidates(role):
            if tries >= int(MAX_TRIES) and best is not None:
                break
            tries += 1
            t = time.monotonic()
            try:
                out = fn(b)
            except Exception as e:
                why = error_text(e)
                self._record(role, b, False, (time.monotonic() - t) * 1000, error=why)
                errors.append(f"{b.name}: {why}")
                self.errors[role] = f"{b.name}: {why}"
                continue
            ms = (time.monotonic() - t) * 1000
            v = judge(role, request, out, b.where, ms) if request is not None else None
            self._record(role, b, True, ms, v)
            if v is None or v.quality >= float(ACCEPT_QUALITY):
                self.last[role] = {"backend": b.name, "verdict": v.to_dict() if v else None}
                return out, v, b.name
            if best is None or v.suitability > best[1].suitability:
                best = (out, v, b.name)
            errors.append(f"{b.name}: judged {v.quality:.2f} ({v.notes})")
        if best is not None:
            self.last[role] = {"backend": best[2], "verdict": best[1].to_dict()}
            return best
        raise NoBackend(f"no backend served {role}" + (f" ({'; '.join(errors)})" if errors else ""))

    def status(self) -> dict:
        out = {}
        for role in ROLES:
            b = self.pick(role)
            out[role] = {"order": self.order(role), "serving": b.describe() if b else None,
                         "ranked": [x.name for x in self.candidates(role)],
                         "stats": {k.split("|", 1)[1]: v for k, v in self.stats.items() if k.startswith(role + "|")}}
        out["backends"] = {n: {**b.describe(), "up": b.available()} for n, b in self.backends.items()}
        return out
