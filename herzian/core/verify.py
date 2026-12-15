"""Verification sized to the change: no tests for talk, the affected tests for a change, the
whole suite only when the change is wide or risky (spec §3.9).

    nothing changed            -> nothing to run
    only non-code files        -> nothing to run
    code changed               -> syntax check of the changed .py files, then the tests the world
                                  model maps to them (importers' tests, same-named test files)
    many files or risky paths  -> the full suite
    TS/JS, Rust or Go changed  -> each owning project's own checks (tsc, cargo check, go vet) and tests
                                  (core/langcheck.py)

A run is cached on the content of the files it covers, so a continuation that changed nothing
does not run the same tests again.

Calibration (spec P3, learned from outcomes): every so often a targeted run that passed is audited with the
whole suite. A failure the targeted run missed is an escape: the changed files are linked to the test files that
caught it, so the next change to them runs those tests too, and a project whose targeted runs keep missing
failures is verified with the whole suite until they stop.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
from dataclasses import dataclass, field

from Core.config import setting

from ..instruments.tools import TestRun, Workspace
from . import langcheck

VERIFY_FULL_FILES = setting("HERZIAN_VERIFY_FULL_FILES", 12, "Changed code files at which verification runs the whole test suite.")
VERIFY_MAX_TESTS = setting("HERZIAN_VERIFY_MAX_TESTS", 25, "Affected test files above which verification runs the whole suite instead.")
VERIFY_RISKY = setting("HERZIAN_VERIFY_RISKY", r"(?:^|/)(?:conftest\.py|setup\.py|pyproject\.toml|requirements[^/]*\.txt|__init__\.py)$",
                       "Regex of paths whose change makes verification run the whole suite.")

VERIFY_AUDIT_EVERY = setting("HERZIAN_VERIFY_AUDIT_EVERY", 8, "Every Nth passing targeted verification in a project is audited with the whole suite (0 = never).")
VERIFY_ESCAPE_MAX = setting("HERZIAN_VERIFY_ESCAPE_MAX", 0.25, "Share of audits that found missed failures above which a project is always verified in full.")
VERIFY_MIN_AUDITS = setting("HERZIAN_VERIFY_MIN_AUDITS", 2, "Audits needed before a project's escape rate can force full verification.")

PY = (".py",)
CODE = PY + langcheck.CODE          # every file whose change needs verifying


@dataclass
class Verification:
    tier: str                                   # none | syntax | targeted | full
    targets: list[str] = field(default_factory=list)
    run: TestRun | None = None
    syntax: list[str] = field(default_factory=list)     # "path: error"
    cached: bool = False
    checks: list = field(default_factory=list)          # langcheck.Check: the other languages' checks

    @property
    def ran_tests(self) -> bool:
        return self.run is not None and bool(self.run.passed or self.run.failed or self.run.timed_out
                                             or getattr(self.run, "error", ""))

    @property
    def ok(self) -> bool:
        if self.syntax or any(not c.ok for c in self.checks):
            return False
        if self.run is None:
            return True
        return self.run.ok

    def failing(self) -> list[str]:
        out = list(self.syntax)
        if self.run is not None:
            out += self.run.failed[:10]
            if self.run.timed_out:
                out.append("the tests timed out")
            if getattr(self.run, "error", ""):
                out.append(f"the test run broke: {self.run.error}")
        out += [f"{c.name} failed" for c in self.checks if not c.ok]
        return out

    def render(self) -> str:
        if self.tier == "none":
            return "nothing to verify (no code changed)"
        parts = [f"verification: {self.tier}" + (" (cached)" if self.cached else "")]
        if self.syntax:
            parts.append("syntax errors:\n" + "\n".join(f"- {s}" for s in self.syntax))
        if self.run is not None:
            parts.append(self.run.render())
        if self.checks:
            parts.append("checks:\n" + "\n".join(c.render() for c in self.checks))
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
    code = [c for c in changed if c.endswith(PY) and not is_test(c)]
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


class Calibration:
    """What audits taught about a project's tests: learned change->test links, and how often targeted runs miss."""

    def __init__(self, path: str | None):
        import json
        import threading
        self.path, self._lock = path, threading.Lock()
        self.data: dict = {}
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError):
                self.data = {}

    def _p(self, project: str) -> dict:
        return self.data.setdefault(project or "?", {"links": {}, "targeted": 0, "audits": 0, "escapes": 0})

    def save(self) -> None:
        if not self.path:
            return
        import json
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self.path)

    def links(self, project: str, changed: list[str]) -> list[str]:
        p = self.data.get(project or "?") or {}
        return [t for c in changed for t in (p.get("links") or {}).get(c.replace(os.sep, "/"), [])]

    def audit_due(self, project: str) -> bool:
        with self._lock:
            p = self._p(project)
            p["targeted"] += 1
            every = int(VERIFY_AUDIT_EVERY)
            return every > 0 and p["targeted"] % every == 0

    def escape_rate(self, project: str) -> float | None:
        p = self.data.get(project or "?") or {}
        if p.get("audits", 0) < int(VERIFY_MIN_AUDITS):
            return None
        return p["escapes"] / p["audits"]

    def record_audit(self, project: str, changed: list[str], missed: list[str]) -> None:
        with self._lock:
            p = self._p(project)
            p["audits"] += 1
            if missed:
                p["escapes"] += 1
                files = sorted({m.split("::")[0].replace(os.sep, "/") for m in missed})
                for c in changed:
                    if c.endswith(PY) and not is_test(c):
                        cur = p["links"].setdefault(c.replace(os.sep, "/"), [])
                        cur += [f for f in files if f not in cur]
            self.save()


class Verifier:
    """One per job: decides the tier, runs it, caches by content."""

    def __init__(self, ws: Workspace, world=None, has_tests: bool | None = None, onto=None, project: str = "",
                 calibration: Calibration | None = None):
        self.ws, self.world, self.onto, self.project = ws, world, onto, project
        self.calibration = calibration
        self.audits = 0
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
        code = [c for c in changed if c.endswith(PY)]
        if not code:
            return ("check", []) if any(c.lower().endswith(langcheck.CODE) for c in changed) else ("none", [])
        if not self.has_tests:
            return "syntax", []
        risky = re.compile(VERIFY_RISKY)
        if len(code) >= int(VERIFY_FULL_FILES) or any(risky.search(c.replace(os.sep, "/")) for c in code):
            return "full", ["tests"]
        cal = self.calibration
        if cal is not None:
            rate = cal.escape_rate(self.project)
            if rate is not None and rate > float(VERIFY_ESCAPE_MAX):
                return "full", ["tests"]
        tests = affected_tests(self.ws, changed, self.world, self.onto, self.project)
        if cal is not None:
            tests += [t for t in cal.links(self.project, changed) if t not in tests and (self.ws.root / t).is_file()]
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
            return Verification(v.tier, v.targets, v.run, v.syntax, cached=True, checks=v.checks)
        syn = syntax_errors(self.ws, changed)
        checks = langcheck.checks_for(self.ws.root, changed)
        run = None
        if not syn and tier in ("targeted", "full"):
            run = self.ws.run_tests(target=targets)
            self.runs += 1
        if (run is not None and tier == "targeted" and run.ok
                and self.calibration is not None and self.calibration.audit_due(self.project)):
            full = self.ws.run_tests(target="tests")         # the audit: did the targeted run miss anything?
            self.runs += 1
            self.audits += 1
            missed = [f for f in full.failed if f not in run.failed]
            self.calibration.record_audit(self.project, changed, missed)
            if missed or full.timed_out:
                tier, targets, run = "full", ["tests"], full
        v = Verification(tier, targets, run, syn, checks=checks)
        self._cache[key] = v
        return v
