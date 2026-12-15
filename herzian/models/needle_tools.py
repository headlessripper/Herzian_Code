"""Needle 3 as a general tool-calling specialist (not only a router or an embedder).

Needle 3 is a small model built to emit function calls. Herzian uses it where the primary model is weakest:

  intent -> call   a primary model that says what it will do ("Let me read app.py", "I'll run the tests") and then
                   stops without calling a tool: Needle turns the sentence into the tool call it describes, from the
                   job's loaded tools, and the job carries on instead of ending (or being nudged and stalling again).
  pick             given a need in words and candidate tools, Needle picks the one to use (tool discovery's tiebreak).

It runs in-process on the CPU through Cactus (bundled), loaded once, lazily. Everything fails soft: no Cactus, no
call, and the job goes on exactly as before. A call Needle proposes is validated against the tool's schema by the
ToolBox like any other, and passes the permission gate like any other.
"""
from __future__ import annotations

import json
import os
import threading

from Core.config import setting

NEEDLE_TOOL_ASSIST = setting("HERZIAN_NEEDLE_TOOL_ASSIST", True,
                             "Let Needle 3 turn a model's stated next step ('Let me read X') into the tool call when the model made none.")
NEEDLE_TOOL_MAX = setting("HERZIAN_NEEDLE_TOOL_MAX", 12, "Most tools shown to Needle 3 at once (it is small).")
NEEDLE_TOOL_TOKENS = setting("HERZIAN_NEEDLE_TOOL_TOKENS", 160, "Tokens Needle 3 may write for one tool call.")


class NeedleToolCaller:
    _inst = None
    _lock = threading.Lock()

    def __init__(self):
        self.error = ""
        self._agents: dict[tuple, object] = {}
        self._run = threading.Lock()

    @classmethod
    def get(cls) -> "NeedleToolCaller":
        with cls._lock:
            if cls._inst is None:
                cls._inst = cls()
            return cls._inst

    def _agent(self, tools: list[dict]):
        key = tuple(sorted(t["name"] for t in tools))
        a = self._agents.get(key)
        if a is not None:
            return a
        from .bundled import use_bundled_cactus
        use_bundled_cactus()
        os.environ["CACTUS_TELEMETRY"] = "0"
        import cactus
        from ..core.router import NEEDLE_WEIGHTS
        a = cactus.Cactus(tools=[{"type": "function", "function": t} for t in tools], weights=NEEDLE_WEIGHTS or None,
                          stateless=True)
        if len(self._agents) > 8:                         # a few tool sets per process, never unbounded
            for old in list(self._agents.values())[:4]:
                try:
                    old.close()
                except Exception:
                    pass
            self._agents = dict(list(self._agents.items())[4:])
        self._agents[key] = a
        return a

    def call(self, text: str, tools: list[dict]) -> list[dict]:
        """[{"name", "arguments"}] that `text` describes, from `tools` (function specs); [] when none or no Needle."""
        if not NEEDLE_TOOL_ASSIST or not text.strip() or not tools:
            return []
        fns = [t.get("function", t) for t in tools][:int(NEEDLE_TOOL_MAX)]
        try:
            with self._run:
                r = self._agent(fns).complete(text.strip()[-1200:], max_new_tokens=int(NEEDLE_TOOL_TOKENS))
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            return []
        out = []
        names = {f["name"] for f in fns}
        for c in (r.get("function_calls") or []) if isinstance(r, dict) else []:
            name = c.get("name")
            args = c.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            if name in names and isinstance(args, dict):
                out.append({"name": name, "arguments": args})
        return out


def relevant(specs: list[dict], text: str, n: int | None = None) -> list[dict]:
    """The loaded tools most likely meant by `text` (names and words it mentions first), at most NEEDLE_TOOL_MAX."""
    import re
    words = set(re.findall(r"[a-z_]{3,}", text.lower()))

    def score(s):
        f = s.get("function", s)
        name = f["name"]
        hay = set(re.findall(r"[a-z_]{3,}", (name.replace("_", " ") + " " + f.get("description", "")).lower()))
        return (name in text, len(words & hay))
    return sorted(specs, key=score, reverse=True)[:int(n or NEEDLE_TOOL_MAX)]
