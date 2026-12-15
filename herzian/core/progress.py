"""The progress intelligence engine: a job that repeats itself is told so, made to change strategy, then stopped.

Four kinds of repetition, each with its own response:

  identical   the same read, with the same arguments, while nothing has changed since: not run again; the earlier
              result comes back with a note saying so (no tokens or time spent learning nothing new).
  semantic    a different query for the same information (grep "Foo" after grep "foo", the same file read in
              overlapping ranges): the earlier evidence is pointed out.
  failure     the same error coming back from the same approach: counted (process.py's repeat check) and, past a
              limit, the strategy-change protocol.
  no-progress different actions, but nothing new learned and nothing changed for PROGRESS_WINDOW steps: the strategy-
              change protocol, then a stop with the reason.

The strategy-change protocol is a message, not a hope: state what was tried, why it did not work, the alternatives,
and pick a different one (or ask the person). State changes (an edit, a command that ran) reset the counters.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from Core.config import setting

PROGRESS_WINDOW = setting("HERZIAN_PROGRESS_WINDOW", 8, "Tool calls without anything new learned or changed before the job is told to change strategy.")
PROGRESS_STOP_AFTER = setting("HERZIAN_PROGRESS_STOP_AFTER", 3, "Strategy-change warnings without progress before the job stops as stuck.")
PROGRESS_SUPPRESS_REPEATS = setting("HERZIAN_PROGRESS_SUPPRESS_REPEATS", True, "Serve an identical read from its earlier result instead of running it again.")

READ_TOOLS = {"read_file", "list_files", "glob", "grep", "file_info", "outline", "find_symbol", "find_references", "recall",
              "knowledge", "code_search", "read_readme", "git_status", "git_diff", "git_log", "git_show", "web_search",
              "web_fetch", "http_get_json", "browser_read", "read_attachment", "search_attachment", "recall_output",
              "list_agents", "agent_status", "task_graph", "dependencies", "json_read", "yaml_read", "csv_head", "toml_read"}
_LIVE = {"agent_status", "task_graph", "git_status", "git_diff", "browser_read", "web_search", "recall_output"}
_EDITS = {"write_file", "edit_file", "append_file", "make_dir", "move_path", "copy_path", "delete_path", "apply_patch"}


def _norm(v) -> str:
    return re.sub(r"\s+", " ", json.dumps(v, sort_keys=True, default=str).lower()).strip()


def _digest(text: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", str(text or "")).strip().encode("utf-8", "replace")).hexdigest()[:16]


@dataclass
class Step:
    tool: str
    key: str
    sem: str
    info: str
    ok: bool
    version: int
    new: bool


@dataclass
class ProgressEngine:
    window: int = int(PROGRESS_WINDOW)
    stop_after: int = int(PROGRESS_STOP_AFTER)
    version: int = 0                                   # bumps whenever the world changed (an edit, a command)
    steps: list[Step] = field(default_factory=list)
    cache: dict = field(default_factory=dict)          # key -> (version, output, step index)
    seen: set = field(default_factory=set)             # digests of every result seen
    stale: int = 0                                     # calls in a row with nothing new
    warnings: int = 0
    repeats: int = 0
    semantic: int = 0

    @staticmethod
    def _sem(name: str, args: dict) -> str:
        """What a read is about, loosely: the same file, the same pattern whatever its case."""
        if name == "read_file":
            return f"read:{str(args.get('path', '')).lower().replace(chr(92), '/')}"
        if name in ("grep", "glob", "find_symbol", "find_references", "code_search", "web_search", "recall", "knowledge"):
            q = str(args.get("pattern") or args.get("query") or args.get("name") or "").lower()
            return f"q:{' '.join(sorted(set(re.findall(r'[a-z0-9_]+', q))))}"
        return f"{name}:{_norm(args)}"

    def before(self, name: str, args: dict, peek: bool = False) -> str | None:
        """An identical read with nothing changed since: its earlier result, to hand back instead of running it.
        `peek`: only ask (nothing is counted)."""
        if not PROGRESS_SUPPRESS_REPEATS or name not in READ_TOOLS or name in _LIVE:
            return None
        key = name + _norm(args)
        hit = self.cache.get(key)
        if hit is None or hit[0] != self.version:
            return None
        if peek:
            return "repeat"
        self.repeats += 1
        return (f"(You already ran this exact {name} at step {hit[2] + 1} and nothing has changed since, so here is that "
                f"result again. Use it; do not repeat the call.)\n{hit[1]}")

    def after(self, name: str, args: dict, output: str, ok: bool, repeated: bool = False) -> str:
        """Record one call; returns a note to add to its result ("" for none)."""
        key, sem, info = name + _norm(args), self._sem(name, args), _digest(output)
        new = not repeated and info not in self.seen
        changed = ok and name not in READ_TOOLS and (name in _EDITS or name.startswith(("run_", "git_", "npm_", "pip_"))
                                                     or name in ("run_command", "bg_start", "deploy_agent"))
        note = ""
        if name in READ_TOOLS and not repeated:
            twin = next((s for s in reversed(self.steps) if s.sem == sem and s.key != key and s.version == self.version), None)
            if twin is not None and not new:
                self.semantic += 1
                note = (f"\n(This is the same information as your earlier {twin.tool} call; you already have it. "
                        "Move on to acting on it.)")
        if changed:
            self.version += 1
            self.stale = 0
        elif new and ok:
            self.stale = 0
        else:
            self.stale += 1
        self.seen.add(info)
        if name in READ_TOOLS and ok:
            self.cache[key] = (self.version, output, len(self.steps))
        self.steps.append(Step(name, key, sem, info, ok, self.version, new))
        return note

    def check(self) -> tuple[int, str]:
        """(level, message): 0 nothing; 1 change strategy; 2 stop, stuck."""
        if self.stale < self.window:
            return 0, ""
        self.stale = 0
        self.warnings += 1
        recent = self.steps[-self.window:]
        tried = ", ".join(dict.fromkeys(f"{s.tool}" for s in recent))
        if self.warnings > self.stop_after:
            return 2, f"no progress: the last {len(recent)} actions ({tried}) learned and changed nothing, after {self.warnings - 1} strategy changes"
        return 1, (f"STRATEGY CHECK ({self.warnings}/{self.stop_after}): your last {len(recent)} actions ({tried}) found "
                   "nothing new and changed nothing. Stop repeating them. In two or three lines: what you were trying, why it "
                   "is not working, and the alternatives (a different tool or file, a narrower question, reading the code "
                   "that produces the error, asking the person). Then take a DIFFERENT one now. If the job is in fact done, "
                   "say so and stop.")

    def state(self) -> dict:
        return {"version": self.version, "stale": self.stale, "warnings": self.warnings, "repeats": self.repeats,
                "semantic": self.semantic, "steps": len(self.steps)}
