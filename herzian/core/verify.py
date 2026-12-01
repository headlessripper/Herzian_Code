"""Verification sized to the change: no tests for talk, the affected tests for a change, the
whole suite only when the change is wide or risky (spec §3.9).

    nothing changed            -> nothing to run
    only non-code files        -> nothing to run
    code changed               -> syntax check of the changed .py files, then the tests the world
                                  model maps to them (importers' tests, same-named test files)
    many files or risky paths  -> the full suite

A run is cached on the content of the files it covers, so a continuation that changed nothing
does not run the same tests again.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
from dataclasses import dataclass, field

from Core.config import setting

from ..instruments.tools import TestRun, Workspace

VERIFY_FULL_FILES = setting("ALPHA_AC_VERIFY_FULL_FILES", 12, "Changed code files at which verification runs the whole test suite.")
VERIFY_MAX_TESTS = setting("ALPHA_AC_VERIFY_MAX_TESTS", 25, "Affected test files above which verification runs the whole suite instead.")
VERIFY_RISKY = setting("ALPHA_AC_VERIFY_RISKY", r"(?:^|/)(?:conftest\.py|setup\.py|pyproject\.toml|requirements[^/]*\.txt|__init__\.py)$",
                       "Regex of paths whose change makes verification run the whole suite.")

CODE = (".py",)


@dataclass
class Verification:
    tier: str                                   # none | syntax | targeted | full
    targets: list[str] = field(default_factory=list)
    run: TestRun | None = None
    syntax: list[str] = field(default_factory=list)     # "path: error"
    cached: bool = False

    @property
    def ran_tests(self) -> bool:
        return self.run is not None and bool(self.run.passed or self.run.failed or self.run.timed_out)

    @property
    def ok(self) -> bool:
        if self.syntax:
            return False
        if self.run is None:
            return True
        return not self.run.failed and not self.run.timed_out

    def failing(self) -> list[str]:
        out = list(self.syntax)
        if self.run is not None:
            out += self.run.failed[:10]
            if self.run.timed_out:
                out.append("the tests timed out")
        return out

    def render(self) -> str:
        if self.tier == "none":
            return "nothing to verify (no code changed)"
        parts = [f"verification: {self.tier}" + (" (cached)" if self.cached else "")]
        if self.syntax:
            parts.append("syntax errors:\n" + "\n".join(f"- {s}" for s in self.syntax))
        if self.run is not None:
            parts.append(self.run.render())
        return "\n".join(parts)


def is_test(path: str) -> bool:
    b = os.path.basename(path)
    return b.endswith(".py") and (b.startswith("test_") or b.endswith("_test.py"))


def affected_tests(ws: Workspace, changed: list[str], world=None, onto=None, project: str = "") -> list[str]:
    """Test files a change can affect: changed test files, the world model's mapped tests, test files
    named after a changed module, and (with the ontology) every test file that depends on it transitively."""
    out: list[str] = []

    def add(t: str) -> None:
        t = t.replace(os.sep, "/")
        if t not in out and (ws.root / t).is_file():
            out.append(t)

    for c in changed:
        if is_test(c):
            add(c)
    code = [c for c in changed if c.endswith(CODE) and not is_test(c)]
    if world is not None:
        for c in code:
            try:
                for t in world.predict(c).tests:
                    add(t)
            except Exception:
                pass
    if onto is not None and code:
        for c in code:
            e = onto.get(c, project)
            if e is None:
                continue
            for x in onto.closure(e, "depends_on", reverse=True):
                if x.type == "software.TestFile":
                    add(x.name)
    if code:
        names = {os.path.splitext(os.path.basename(c))[0] for c in code}
        for dp, dns, fns in os.walk(ws.root):
            dns[:] = [d for d in dns if not d.startswith(".") and d not in ("node_modules", "__pycache__", ".venv", "venv")]
            for f in fns:
                m = re.match(r"test_(\w+)\.py$|(\w+)_test\.py$", f)
                if m and (m.group(1) or m.group(2)) in names:
                    add(os.path.relpath(os.path.join(dp, f), ws.root))
    return out


def syntax_errors(ws: Workspace, changed: list[str]) -> list[str]:
    errs = []
    for c in changed:
        if not c.endswith(".py"):
            continue
        p = ws.root / c
        if not p.is_file():
            continue
        try:
            ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError as e:
            errs.append(f"{c}:{e.lineno}: {e.msg}")
    return errs


class Verifier:
    """One per job: decides the tier, runs it, caches by content."""

    def __init__(self, ws: Workspace, world=None, has_tests: bool | None = None, onto=None, project: str = ""):
        self.ws, self.world, self.onto, self.project = ws, world, onto, project
        self.has_tests = ws.has_tests() if has_tests is None else has_tests
        self._cache: dict[str, Verification] = {}
        self.runs = 0                                  # test runs actually executed

    def _digest(self, paths: list[str]) -> str:
        h = hashlib.sha256()
        for p in sorted(set(paths)):
            h.update(p.encode())
            try:
                h.update((self.ws.root / p).read_bytes())
            except OSError:
                h.update(b"-")
        return h.hexdigest()

    def plan(self, changed: list[str]) -> tuple[str, list[str]]:
        code = [c for c in changed if c.endswith(CODE)]
        if not code:
            return "none", []
        if not self.has_tests:
            return "syntax", []
        risky = re.compile(VERIFY_RISKY)
        if len(code) >= int(VERIFY_FULL_FILES) or any(risky.search(c.replace(os.sep, "/")) for c in code):
            return "full", ["tests"]
        tests = affected_tests(self.ws, changed, self.world, self.onto, self.project)
        if len(tests) > int(VERIFY_MAX_TESTS):
            return "full", ["tests"]
        return ("targeted", tests) if tests else ("syntax", [])

    def verify(self, changed: list[str]) -> Verification:
        tier, targets = self.plan(changed)
        if tier == "none":
            return Verification("none")
        key = tier + "|" + ",".join(targets) + "|" + self._digest(list(changed) + [t for t in targets if t != "tests"])
        if key in self._cache:
            v = self._cache[key]
            return Verification(v.tier, v.targets, v.run, v.syntax, cached=True)
        syn = syntax_errors(self.ws, changed)
        run = None
        if not syn and tier in ("targeted", "full"):
            run = self.ws.run_tests(target=targets)
            self.runs += 1
        v = Verification(tier, targets, run, syn)
        self._cache[key] = v
        return v
