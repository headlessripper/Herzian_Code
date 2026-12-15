"""Verification beyond Python: each changed file is checked with its own ecosystem's tools.

A change is grouped by the project that owns it (the nearest manifest above the file: package.json, Cargo.toml,
go.mod), and each project gets its checks once:

    JavaScript / TypeScript   tsc --noEmit (with a tsconfig.json), node --check (plain .js), the package's
                              test script (when it has a real one; CI=1 so watchers run once)
    Rust                      cargo check, then cargo test
    Go                        go vet, then go test

A missing toolchain is a skipped check (said so in the report), never a pass or a failure. Every check has a
timeout, and its result carries the command's exit code.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from Core.config import setting

LANG_CHECKS = setting("HERZIAN_VERIFY_LANG_CHECKS", True, "Verify TypeScript/JavaScript, Rust and Go changes with their own toolchains.")
LANG_TESTS = setting("HERZIAN_VERIFY_LANG_TESTS", True, "Also run a changed non-Python project's tests (npm test, cargo test, go test).")
LANG_TIMEOUT_S = setting("HERZIAN_VERIFY_LANG_TIMEOUT_S", 300.0, "Seconds one language check (a type check, a build, a test run) may take.")
LANG_OUTPUT_CHARS = setting("HERZIAN_VERIFY_LANG_OUTPUT_CHARS", 1500, "Characters of a failed check's output kept in the report.")

JS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
RUST = (".rs",)
GO = (".go",)
CODE = JS + RUST + GO
MANIFEST = {"js": "package.json", "rust": "Cargo.toml", "go": "go.mod"}
NO_TEST = "no test specified"


@dataclass
class Check:
    name: str               # "tsc desktop", "cargo test desktop/src-tauri"
    ok: bool
    output: str = ""
    exit_code: int | None = None
    skipped: str = ""       # why it did not run (tool missing)
    timed_out: bool = False

    def render(self) -> str:
        if self.skipped:
            return f"- {self.name}: skipped ({self.skipped})"
        head = f"- {self.name}: " + ("ok" if self.ok else ("timed out" if self.timed_out else f"FAILED (exit {self.exit_code})"))
        return head if self.ok else head + "\n" + self.output[-int(LANG_OUTPUT_CHARS):]


def lang_of(path: str) -> str | None:
    p = path.lower()
    if p.endswith(JS):
        return "js"
    if p.endswith(RUST):
        return "rust"
    if p.endswith(GO):
        return "go"
    return None


def owner(root: Path, rel: str, lang: str) -> Path | None:
    """The folder of the nearest manifest for `lang` above the file, inside the workspace."""
    d = (root / rel).parent
    name = MANIFEST[lang]
    while True:
        if (d / name).is_file():
            return d
        if d == root or root not in d.parents:
            return None
        d = d.parent


def _run(argv: list[str], cwd: Path, cancel=None) -> tuple[int | None, str, bool]:
    from ..instruments.procs import Missing, resolve_argv, run_cancellable
    try:
        argv = resolve_argv(argv)
    except Missing:
        raise
    env = dict(os.environ, CI="1", FORCE_COLOR="0", NO_COLOR="1")
    code, out, err, timed_out, _ = run_cancellable(argv, cwd=str(cwd), timeout=float(LANG_TIMEOUT_S), env=env, cancel=cancel)
    return code, (out or "") + (("\n" + err) if err else ""), timed_out


def _check(name: str, argv: list[str], cwd: Path, cancel=None) -> Check:
    from ..instruments.procs import Missing
    try:
        code, out, timed_out = _run(argv, cwd, cancel)
    except Missing as e:
        return Check(name, True, skipped=str(e))
    except OSError as e:
        return Check(name, True, skipped=f"could not start: {e}")
    return Check(name, code == 0 and not timed_out, out, code, timed_out=timed_out)


def _has_test_script(pkg: Path) -> bool:
    try:
        scripts = (json.loads((pkg / "package.json").read_text(encoding="utf-8")) or {}).get("scripts") or {}
    except (OSError, ValueError):
        return False
    t = str(scripts.get("test") or "")
    return bool(t) and NO_TEST not in t


def checks_for(root: Path, changed: list[str], tests: bool | None = None, cancel=None) -> list[Check]:
    """Every check the non-Python part of a change needs, run now."""
    if not LANG_CHECKS:
        return []
    tests = bool(LANG_TESTS) if tests is None else tests
    groups: dict[tuple[str, Path], list[str]] = {}
    loose_js: list[str] = []
    for c in changed:
        lang = lang_of(c)
        if lang is None or not (root / c).is_file():
            continue
        d = owner(root, c, lang)
        if d is None:
            if lang == "js" and c.lower().endswith((".js", ".mjs", ".cjs")):
                loose_js.append(c)
            continue
        groups.setdefault((lang, d), []).append(c)
    out: list[Check] = []
    for (lang, d), files in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        where = d.relative_to(root).as_posix() or "."
        if lang == "js":
            if (d / "tsconfig.json").is_file() and any(f.lower().endswith((".ts", ".tsx", ".mts", ".cts")) for f in files):
                tsc = d / "node_modules" / ".bin" / ("tsc.cmd" if os.name == "nt" else "tsc")
                argv = [str(tsc), "--noEmit", "-p", "."] if tsc.is_file() else ["npx", "--no-install", "tsc", "--noEmit", "-p", "."]
                out.append(_check(f"tsc {where}", argv, d, cancel))
            for f in files:
                if f.lower().endswith((".js", ".mjs", ".cjs")):
                    out.append(_check(f"node --check {f}", ["node", "--check", str(root / f)], d, cancel))
            if tests and _has_test_script(d) and (d / "node_modules").is_dir():
                out.append(_check(f"npm test {where}", ["npm", "test", "--silent"], d, cancel))
        elif lang == "rust":
            out.append(_check(f"cargo check {where}", ["cargo", "check", "--quiet"], d, cancel))
            if tests and out[-1].ok and not out[-1].skipped:
                out.append(_check(f"cargo test {where}", ["cargo", "test", "--quiet"], d, cancel))
        elif lang == "go":
            out.append(_check(f"go vet {where}", ["go", "vet", "./..."], d, cancel))
            if tests and out[-1].ok and not out[-1].skipped:
                out.append(_check(f"go test {where}", ["go", "test", "./..."], d, cancel))
    for f in loose_js:
        out.append(_check(f"node --check {f}", ["node", "--check", str(root / f)], root, cancel))
    return out
