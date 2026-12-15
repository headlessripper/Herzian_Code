"""The Instrument Forge (Settings > Capabilities > Forge tools): Alpha makes the tools it is missing.

Two kinds:
  executable  Python source defining run(...) plus its own pytest file. The test runs in a sandbox folder (python -I,
              its own folder, a timeout); the source is scanned for what it reaches (processes, network, deletes) and
              the review says so. Its parameters come from run's own signature, so a job calls it like any other tool.
  composed    no code: a named sequence of existing tools with ${param} placeholders ("read the changelog, then grep it
              for the version"), run through the same ToolBox and permission gate as any call.

A tool that passes waits in the Tool library for the person's review; only an approved tool reaches later jobs.
Forging a name again makes a new version (name v2, v3 ...): the approved one keeps working until the new one is
approved. Every call of a forged tool is a "run" action, so the permission gate sees it."""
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

FORGE_TIMEOUT_S = setting("HERZIAN_FORGE_TIMEOUT_S", 60.0, "Seconds a forged tool's own test may run in the sandbox.")
FORGED_RUN_S = setting("HERZIAN_FORGED_RUN_S", 30.0, "Seconds one call of an approved forged tool may run.")
FORGED_OUT_CHARS = setting("HERZIAN_FORGED_OUT_CHARS", 8000, "Characters of a forged tool's answer handed back.")

NAME = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
FORGE_STEPS_MAX = setting("HERZIAN_FORGE_STEPS_MAX", 8, "Most steps a composed (no-code) forged tool may have.")
_REACH = {"processes": re.compile(r"\bsubprocess\b|\bos\.system\b|\bos\.popen\b|\bPopen\b"),
          "network": re.compile(r"\bsocket\b|\burllib\b|\bhttpx\b|\brequests\b|\bhttp\.client\b"),
          "deletes": re.compile(r"\brmtree\b|\bos\.remove\b|\bunlink\(|\brmdir\b"),
          "dynamic code": re.compile(r"\beval\(|\bexec\(|__import__\(")}


def params_of(code: str) -> tuple[dict, list[str]]:
    """JSON-schema properties and required names from run's own signature (annotations give the types)."""
    import ast
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {}, []
    fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run"), None)
    if fn is None:
        return {}, []
    types = {"str": "string", "int": "integer", "float": "number", "bool": "boolean", "list": "array", "dict": "object"}
    args = fn.args.args
    defaults = [None] * (len(args) - len(fn.args.defaults)) + list(fn.args.defaults)
    props, required = {}, []
    for a, d in zip(args, defaults):
        t = types.get(getattr(a.annotation, "id", ""), "string")
        props[a.arg] = {"type": t, "description": a.arg.replace("_", " ")}
        if d is None:
            required.append(a.arg)
    for a, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults):
        props[a.arg] = {"type": types.get(getattr(a.annotation, "id", ""), "string"), "description": a.arg.replace("_", " ")}
        if d is None:
            required.append(a.arg)
    return props, required


def reach_of(code: str) -> list[str]:
    return [k for k, pat in _REACH.items() if pat.search(code or "")]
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
    def tools(self, session_id: str = "") -> list[Tool]:
        return [self.tool(session_id), self.compose_tool(session_id)]

    def compose_tool(self, session_id: str = "") -> Tool:
        def compose(ctx, name, description, steps, params=None):
            return self.compose(name, description, steps, params, session_id)
        return Tool("compose_tool",
                    "Make a new tool from existing ones, no code: a list of steps, each {\"tool\": name, \"arguments\": {...}} "
                    "where \"${param}\" in an argument is filled from the new tool's own parameters. The person reviews it.",
                    {"name": {"type": "string", "description": "snake_case tool name"},
                     "description": {"type": "string", "description": "what the tool does, one line"},
                     "steps": {"type": "string", "description": "JSON list of {tool, arguments}"},
                     "params": {"type": "string", "description": "JSON object: parameter name -> one-line description"}},
                    ["name", "description", "steps"], "run", compose, "forged")

    def compose(self, name: str, description: str, steps, params=None, session_id: str = "") -> str:
        if not NAME.match(name or ""):
            return "error: the name must be snake_case, 3 to 41 characters"
        try:
            steps = json.loads(steps) if isinstance(steps, str) else steps
            params = json.loads(params) if isinstance(params, str) and params.strip() else (params or {})
        except ValueError as e:
            return f"error: steps and params must be JSON: {e}"
        if not isinstance(steps, list) or not steps or len(steps) > int(FORGE_STEPS_MAX):
            return f"error: give 1 to {int(FORGE_STEPS_MAX)} steps"
        for st in steps:
            if not isinstance(st, dict) or st.get("tool") not in BY_NAME or BY_NAME[st["tool"]].group == "alpha":
                return f"error: each step must name an existing tool (not {st.get('tool') if isinstance(st, dict) else st!r})"
        used = set(re.findall(r"\$\{(\w+)\}", json.dumps(steps)))
        missing = used - set(params or {})
        if missing:
            return f"error: the steps use parameters that are not declared: {', '.join(sorted(missing))}"
        version, home = self._home(name)
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "composed.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"steps": steps, "params": params or {}}, f, indent=1)
        return self._propose(name, description, home, version, "composed", [], session_id,
                             "it calls " + " -> ".join(st["tool"] for st in steps))

    def _home(self, name: str) -> tuple[int, str]:
        """The next version's folder: name, then name_v2, name_v3 ..."""
        n = 1 + sum(1 for l in self._forged() if l.content.get("name") == name)
        return n, os.path.join(self.dir, name if n == 1 else f"{name}_v{n}")

    def _propose(self, name, description, home, version, kind, reach, session_id, note) -> str:
        lesson = self.b.mind.lessons.add_provisional(
            {"name": name, "description": description, "dir": home, "version": version, "kind": kind, "reach": reach},
            description, {"time": now(), "episode": session_id, "tests": [note]}, kind="forged tool")
        if self.b.settings.get("notify.toolReview") is not False:
            self.b.emit({"type": "notify", "kind": "toolReview", "sessionId": session_id,
                         "title": f"New tool to review: {name}" + (f" (version {version})" if version > 1 else ""),
                         "body": f"{description} ({note}{'; it reaches ' + ', '.join(reach) if reach else ''}). "
                                 "It waits in the Tool library for your yes."})
        return (f"forged {name}{f' v{version}' if version > 1 else ''} ({kind}; {note}). It waits for the person's review "
                f"({lesson.id}) before any job may use it" + (f"; it reaches {', '.join(reach)}" if reach else "") + ".")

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
        if name in BY_NAME:
            return f"error: a tool named {name} already exists (a built-in one); pick another name"
        if "def run(" not in code:
            return "error: tool.py must define run(...) -> str"
        try:
            compile(code, "tool.py", "exec")
            compile(test, "test_tool.py", "exec")
        except SyntaxError as e:
            return f"error: {e.filename} does not parse: line {e.lineno}: {e.msg}"
        if "from tool import" not in test and "import tool" not in test:
            return "error: the test must import the tool (from tool import run) and check what it returns"
        version, home = self._home(name)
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
            return f"error: its test failed, so it was not kept. Fix the tool or the test and forge it again:\n{out}"
        last = (out.strip().splitlines() or ["tests pass"])[-1]
        return self._propose(name, description, home, version, "executable", reach_of(code), session_id, f"its test passes: {last}")

    # ---- using approved ones ----------------------------------------------------------------
    def _forged(self):
        return [l for l in self.b.mind.lessons.all() if l.kind == "forged tool" and l.status != "rolled_back"]

    def approved(self) -> list[Tool]:
        """Approved forged tools, newest approved version of each name, with their real parameters."""
        best: dict[str, object] = {}
        for l in self._forged():
            if self.b.tool_reviews.get(l.id) != "registered":
                continue
            home = l.content.get("dir", "")
            kind = l.content.get("kind") or "executable"
            if not os.path.isfile(os.path.join(home, "tool.py" if kind == "executable" else "composed.json")):
                continue
            n = l.content.get("name")
            if n not in best or int(l.content.get("version", 1)) > int(best[n].content.get("version", 1)):
                best[n] = l
        return [self._tool_of(l) for l in best.values()]

    def _tool_of(self, l) -> Tool:
        home, kind = l.content["dir"], l.content.get("kind") or "executable"
        desc = l.content.get("description", "A tool Alpha forged.")
        if kind == "composed":
            with open(os.path.join(home, "composed.json"), encoding="utf-8") as f:
                spec = json.load(f)
            props = {k: {"type": "string", "description": str(v)} for k, v in (spec.get("params") or {}).items()}

            def run_steps(ctx, _spec=spec, **kw):
                from ..instruments.cortex import ToolCall
                from ..instruments.tools import ToolBox
                box, outs = ToolBox(ctx), []
                for i, st in enumerate(_spec["steps"], 1):
                    raw = json.dumps(st.get("arguments") or {})
                    for k, v in kw.items():
                        raw = raw.replace("${" + k + "}", json.dumps(str(v))[1:-1])
                    out = box.dispatch(ToolCall(f"forged{i}", st["tool"], json.loads(raw)))
                    outs.append(f"[{i}. {st['tool']}]\n{out}")
                    if str(out).startswith("error:"):
                        break
                return "\n\n".join(outs)[:int(FORGED_OUT_CHARS)]
            return Tool(l.content["name"], desc, props, list(props), "run", run_steps, "forged")
        with open(os.path.join(home, "tool.py"), encoding="utf-8") as f:
            props, required = params_of(f.read())

        def call(ctx, _home=home, **kw):
            args = kw.pop("args", None) if set(kw) == {"args"} else None
            payload = args if isinstance(args, dict) else kw
            try:
                r = subprocess.run([*python_argv(), "-I", "-c", RUNNER, _home, json.dumps(payload)], cwd=_home,
                                   capture_output=True, text=True, timeout=FORGED_RUN_S, creationflags=self._flags())
            except subprocess.TimeoutExpired:
                return f"error: ran past {FORGED_RUN_S:.0f}s"
            return (r.stdout if r.returncode == 0 else "error: " + r.stderr[-800:])[:FORGED_OUT_CHARS]
        if not props:                                     # run(**kwargs): one free-form object
            props, required = {"args": {"type": "object", "description": "keyword arguments for run()"}}, []
        return Tool(l.content["name"], desc, props, required, "run", call, "forged")
