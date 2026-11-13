"""Forge tools (Settings > Capabilities > Forge tools): Alpha writes a new tool with its own test,
the test runs in a sandbox folder, and a tool that passes waits in the Tool library for the
person's review. Only an approved tool reaches later jobs, and it always runs in its own
process (python -I), from its sandbox folder, with a timeout, through the permission gate."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from Core.config import setting

from ..contract import now
from ..instruments.procs import python_argv
from ..instruments.tools import BY_NAME, Tool

FORGE_TIMEOUT_S = setting("ALPHA_AC_FORGE_TIMEOUT_S", 60.0, "Seconds a forged tool's own test may run in the sandbox.")
FORGED_RUN_S = setting("ALPHA_AC_FORGED_RUN_S", 30.0, "Seconds one call of an approved forged tool may run.")
FORGED_OUT_CHARS = setting("ALPHA_AC_FORGED_OUT_CHARS", 8000, "Characters of a forged tool's answer handed back.")

NAME = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
RUNNER = """import json, sys
sys.path.insert(0, sys.argv[1])
from tool import run
print(run(**json.loads(sys.argv[2])))
"""


class Forge:
    def __init__(self, backend):
        self.b = backend
        self.dir = os.path.join(backend.home, "forged")

    def _flags(self) -> int:
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)

    # ---- making one -------------------------------------------------------------------------
    def tool(self, session_id: str = "") -> Tool:
        def forge(ctx, name, description, code, test):
            return self.forge(name, description, code, test, session_id)
        return Tool("forge_tool",
                    "Make a new tool when none fits: Python source defining run(**kwargs) -> str, plus a pytest file that "
                    "imports run from tool and checks it. It is tested in a sandbox; the person reviews it before any job uses it.",
                    {"name": {"type": "string", "description": "snake_case tool name"},
                     "description": {"type": "string", "description": "what the tool does, one line"},
                     "code": {"type": "string", "description": "tool.py source; must define run(**kwargs) -> str"},
                     "test": {"type": "string", "description": "test_tool.py source using `from tool import run`"}},
                    ["name", "description", "code", "test"], "run", forge, "forged")

    def forge(self, name: str, description: str, code: str, test: str, session_id: str = "") -> str:
        if not NAME.match(name or ""):
            return "error: the name must be snake_case, 3 to 41 characters"
        if name in BY_NAME or any(l.content.get("name") == name for l in self._forged()):
            return f"error: a tool named {name} already exists"
        if "def run(" not in code:
            return "error: tool.py must define run(**kwargs) -> str"
        home = os.path.join(self.dir, name)
        os.makedirs(home, exist_ok=True)
        for fn, src in (("tool.py", code), ("test_tool.py", test)):
            with open(os.path.join(home, fn), "w", encoding="utf-8", newline="\n") as f:
                f.write(src)
        try:
            r = subprocess.run([*python_argv(), "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_tool.py"],
                               cwd=home, capture_output=True, text=True, timeout=FORGE_TIMEOUT_S, creationflags=self._flags())
            ok, out = r.returncode == 0, (r.stdout + r.stderr)[-1500:]
        except subprocess.TimeoutExpired:
            ok, out = False, f"the test ran past {FORGE_TIMEOUT_S:.0f}s"
        if not ok:
            return f"error: its test failed, so it was not kept:\n{out}"
        lesson = self.b.mind.lessons.add_provisional(
            {"name": name, "description": description, "dir": home}, description,
            {"time": now(), "episode": session_id, "tests": out.strip().splitlines()[-1:]}, kind="forged tool")
        if self.b.settings.get("notify.toolReview") is not False:
            self.b.emit({"type": "notify", "kind": "toolReview", "sessionId": session_id, "title": f"New tool to review: {name}",
                         "body": f"{description} Its test passes; it waits in the Tool library for your yes."})
        return f"forged {name}: its test passes. It waits for the person's review ({lesson.id}) before any job may use it."

    # ---- using approved ones ----------------------------------------------------------------
    def _forged(self):
        return [l for l in self.b.mind.lessons.all() if l.kind == "forged tool" and l.status != "rolled_back"]

    def approved(self) -> list[Tool]:
        out = []
        for l in self._forged():
            if self.b.tool_reviews.get(l.id) != "registered" or not os.path.isfile(os.path.join(l.content.get("dir", ""), "tool.py")):
                continue
            home = l.content["dir"]

            def call(ctx, args=None, _home=home):
                try:
                    r = subprocess.run([*python_argv(), "-I", "-c", RUNNER, _home, json.dumps(args or {})], cwd=_home,
                                       capture_output=True, text=True, timeout=FORGED_RUN_S, creationflags=self._flags())
                except subprocess.TimeoutExpired:
                    return f"error: ran past {FORGED_RUN_S:.0f}s"
                return (r.stdout if r.returncode == 0 else "error: " + r.stderr[-800:])[:FORGED_OUT_CHARS]
            out.append(Tool(l.content["name"], l.content.get("description", "A tool Alpha forged."),
                            {"args": {"type": "object", "description": "keyword arguments for run()"}}, [], "run", call, "forged"))
        return out
