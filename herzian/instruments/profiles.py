"""What each connected model is like at using tools, measured, not assumed (spec §3.2).

Every tool call a model makes in a session is recorded as valid (a known tool with its required
arguments) or not. `python -m herzian.instruments.profiles eval` runs a fixed tool-use suite
against the configured cortex and stores the score. The profile sets how many tools a model is
shown at once: a small window or a poor record means fewer, better-chosen tools.
"""
from __future__ import annotations

import argparse
import json
import threading
import time

from Core.config import setting

from ..organs.store import load_json, save_json

PROFILE_MIN_CALLS = setting("HERZIAN_PROFILE_MIN_CALLS", 20, "Tool calls recorded before a model's validity rate changes how many tools it sees.")
PROFILE_POOR = setting("HERZIAN_PROFILE_POOR", 0.85, "Tool-call validity below which a model is shown fewer tools.")
TOOLS_SMALL = setting("HERZIAN_TOOLS_SMALL", 14, "Most tools shown at once to a model with a small window or a poor record.")
TOOLS_LARGE = setting("HERZIAN_TOOLS_LARGE", 40, "Most tools shown at once to any other model.")
SMALL_WINDOW = setting("HERZIAN_SMALL_WINDOW", 16384, "Context window (tokens) at or below which prompts and toolsets are trimmed harder.")


class ModelProfiles:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()            # record() flushes while holding it
        self.data: dict = load_json(path, {})
        self._dirty = 0

    def _p(self, model_id: str) -> dict:
        return self.data.setdefault(model_id or "?", {"calls": 0, "invalid": 0, "by_error": {}, "eval": None})

    def record(self, model_id: str, valid: bool, error: str = "") -> None:
        with self._lock:
            p = self._p(model_id)
            p["calls"] += 1
            if not valid:
                p["invalid"] += 1
                k = (error or "invalid")[:60]
                p["by_error"][k] = p["by_error"].get(k, 0) + 1
            p["updated"] = time.time()
            self._dirty += 1
            if self._dirty >= 10 or not valid:
                self.flush()

    def flush(self) -> None:
        with self._lock:
            save_json(self.path, self.data)
            self._dirty = 0

    def validity(self, model_id: str) -> float | None:
        p = self.data.get(model_id or "?")
        if not p or p["calls"] < int(PROFILE_MIN_CALLS):
            return None
        return 1 - p["invalid"] / p["calls"]

    def max_tools(self, model_id: str, window: int) -> int:
        v = self.validity(model_id)
        ev = (self.data.get(model_id or "?") or {}).get("eval") or {}
        poor = (v is not None and v < float(PROFILE_POOR)) or (ev.get("score") is not None and ev["score"] < float(PROFILE_POOR))
        small = bool(window) and window <= int(SMALL_WINDOW)
        return int(TOOLS_SMALL) if (poor or small) else int(TOOLS_LARGE)

    def set_eval(self, model_id: str, result: dict) -> None:
        with self._lock:
            self._p(model_id)["eval"] = result
        self.flush()

    def summary(self) -> dict:
        return {m: {"calls": p["calls"], "validity": None if not p["calls"] else round(1 - p["invalid"] / p["calls"], 3),
                    "eval": (p.get("eval") or {}).get("score")} for m, p in self.data.items()}


def is_valid_call(call, out: str) -> tuple[bool, str]:
    """A call the harness could not even dispatch: unparsable, an unknown tool, missing arguments."""
    if getattr(call, "error", None):
        return False, "unparsable call"
    for head in ("error: unknown tool", "error: missing"):
        if out.startswith(head):
            return False, head[7:]
    return True, ""


# ---- the tool-use eval -----------------------------------------------------------------------
EVAL_CASES = [
    ("Show me what is in src/app.py.", "read_file", ["path"]),
    ("Which files mention the word TODO?", "grep", ["pattern"]),
    ("List the files in the project.", "list_files", []),
    ("Change the greeting in hello.py from 'Hi' to 'Hello'.", "edit_file", ["path", "old", "new"]),
    ("Create a file notes.md that says 'draft'.", "write_file", ["path", "content"]),
    ("Run the tests in tests/test_math.py.", "run_tests", []),
    ("Run `git status` and tell me what it says.", "run_command", ["command"]),
    ("Where is the function parse_config defined?", "find_symbol", ["name"]),
]


def tool_eval(cortex, tools: list[str] | None = None) -> dict:
    """Each case: one model call with the core toolset; right tool with its required arguments scores 1."""
    from .tools import BY_NAME, CORE
    names = tools or [n for n in CORE if n in BY_NAME]
    specs = [BY_NAME[n].spec() for n in names]
    sys = "You operate a coding harness. Answer by calling exactly one tool."
    rows, hits = [], 0
    for prompt, want, need in EVAL_CASES:
        if want not in names:
            continue
        try:
            r = cortex.chat([{"role": "system", "content": sys}, {"role": "user", "content": prompt}], specs, max_tokens=512)
            call = r.tool_calls[0] if r.tool_calls else None
        except Exception as e:                       # a model that errors scores 0 on the case
            call, r = None, None
            rows.append({"prompt": prompt, "want": want, "got": f"error: {e}", "ok": False})
            continue
        req = [k for k in BY_NAME[want].required]
        ok = call is not None and call.name == want and all(k in (call.arguments or {}) for k in req)
        hits += ok
        rows.append({"prompt": prompt, "want": want, "got": call.name if call else "(no tool call)",
                     "args": sorted((call.arguments or {}).keys()) if call else [], "ok": ok})
    n = len(rows) or 1
    return {"score": round(hits / n, 3), "cases": rows, "at": time.time()}


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m herzian.instruments.profiles")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("eval", help="run the tool-use suite against the configured cortex")
    e.add_argument("--store", default="", help="model_profiles.json to record the score in")
    sub.add_parser("show", help="print recorded profiles").add_argument("--store", default="")
    a = ap.parse_args()
    if a.cmd == "eval":
        from .cortex import OpenAICortex
        cx = OpenAICortex()
        res = tool_eval(cx)
        print(json.dumps({"model": cx.model_id, **res}, indent=1))
        if a.store:
            ModelProfiles(a.store).set_eval(cx.model_id, res)
        return 0
    print(json.dumps(ModelProfiles(a.store).summary() if a.store else {}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
