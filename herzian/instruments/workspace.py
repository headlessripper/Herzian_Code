"""The workspace a job acts in: a project folder with paths confined to it, snapshots and change tracking, and test
runs (pytest with JUnit results). Split out of tools.py (spec P2); tools.py re-exports these names."""
from __future__ import annotations

import os
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from Core.config import setting

from .procs import Missing, python_argv

TEST_TIMEOUT_S = setting("HERZIAN_TEST_TIMEOUT_S", 60.0, "Seconds a test run may take before it is killed.")
SNAPSHOT_MAX_FILES = setting("HERZIAN_SNAPSHOT_MAX_FILES", 4000, "Past this many files a folder is not snapshotted; changes are tracked from Alpha's own edits.")
SNAPSHOT_MAX_BYTES = setting("HERZIAN_SNAPSHOT_MAX_BYTES", 1000000, "Files bigger than this are left out of a snapshot.")
READ_MAX_CHARS = setting("HERZIAN_READ_MAX_CHARS", 8000, "Characters a read returns before truncating.")
OPEN_PATHS = setting("HERZIAN_OPEN_PATHS", True,
                     "Tools take absolute paths anywhere on this computer; the permission gate decides (outside the allowed folders it asks).")
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", "node_modules", ".venv", "venv", "target", "dist", ".mypy_cache"}


class OutsideWorkspace(ValueError):
    pass


@dataclass
class TestRun:
    passed: list[str]
    failed: list[str]
    output: str
    timed_out: bool = False
    full: bool = True            # the whole suite (not one file)
    exit_code: int | None = None     # the runner's own exit code (None: it never ran)
    error: str = ""              # the run itself broke: runner missing, crashed, collection failed, results unreadable

    @property
    def ok(self) -> bool:
        """Passed: nothing failed, nothing timed out, and the runner itself finished cleanly. An empty or unreadable
        report is never a pass."""
        return not self.failed and not self.timed_out and not self.error

    def to_dict(self) -> dict:
        return {"passed": self.passed, "failed": self.failed, "timed_out": self.timed_out,
                "exit_code": self.exit_code, "error": self.error, "output": self.output[-1500:]}

    def render(self) -> str:
        head = ("timed out\n" if self.timed_out else "") + (f"test run broken: {self.error}\n" if self.error else "")
        fails = "".join(f"- {f}\n" for f in self.failed)
        return f"{head}passed: {len(self.passed)}\nfailed: {len(self.failed)}\n{fails}{self.output[-1500:]}"


class Workspace:
    """The folders a job works in: its project root (relative paths resolve there), the other roots the person
    allowed (absolute paths inside them, or "<root name>:path"), and, with OPEN_PATHS, any absolute path, which the
    permission gate then decides about (it asks before acting outside the allowed folders). Never a silent escape:
    ".." out of a root is refused, and every action still passes the gate."""

    def __init__(self, root: str, roots: list[str] | None = None):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.roots = [self.root] + [Path(r).resolve() for r in (roots or []) if r and Path(r).resolve() != self.root]
        self.touched: dict[str, str | None] = {}     # path -> its text before Alpha first changed it (None: new)
        self.aliases: dict[str, Path] = {}           # file name -> where an attached file really is (outside the root)

    def remember(self, rel: str) -> None:
        """Keep a file's text from before Alpha's first change to it: the Changes pane diffs against it, in
        folders without git too."""
        if rel in self.touched:
            return
        p = self.root / rel
        try:
            self.touched[rel] = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
        except OSError:
            self.touched[rel] = None

    def changes(self) -> dict[str, tuple[str | None, str | None]]:
        """Every file Alpha changed: (before, now); None where it did not exist."""
        out = {}
        for rel, before in self.touched.items():
            p = self.root / rel
            try:
                now = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
            except OSError:
                now = None
            if now != before:
                out[rel] = (before, now)
        return out

    def has_tests(self) -> bool:
        """Whether there are Python tests to run (a tests folder, or test_*.py near the top)."""
        if (self.root / "tests").is_dir() or (self.root / "test").is_dir():
            return True
        try:
            for dp, dns, fns in os.walk(self.root):
                dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith(".")]
                if any(f.startswith("test_") and f.endswith(".py") or f.endswith("_test.py") for f in fns):
                    return True
                if dp.count(os.sep) - str(self.root).count(os.sep) >= 2:
                    dns[:] = []
        except OSError:
            return False
        return False

    def _inside(self, p: Path) -> bool:
        return any(p == r or r in p.parents for r in self.roots)

    def attach(self, paths) -> None:
        """Files the person attached: a bare name the model uses for one ("report.pdf") finds it where it is."""
        for a in paths or []:
            try:
                q = Path(os.path.expanduser(str(a))).resolve()
            except (OSError, ValueError):
                continue
            if q.name:
                self.aliases[q.name.lower()] = q

    def path(self, rel: str) -> Path:
        if not isinstance(rel, str) or not rel.strip():
            raise OutsideWorkspace("a path is required")
        rel = rel.strip()
        if rel.startswith("~"):                                      # the person's home folder
            rel = os.path.expanduser(rel)
        named = re.match(r"^([\w .-]+):(?![\\/])(.*)$", rel)        # "<root name>:sub/path" (not a drive letter)
        if named and len(named.group(1)) > 1:
            base = next((r for r in self.roots if r.name.lower() == named.group(1).strip().lower()), None)
            if base is None:
                raise OutsideWorkspace(f"no folder named {named.group(1)} (folders: {', '.join(r.name for r in self.roots)})")
            p = (base / named.group(2)).resolve()
            if p != base and base not in p.parents:
                raise OutsideWorkspace(f"{rel} leaves {base.name}")
            return p
        if os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel) or (rel.startswith(("/", "\\")) and os.name != "nt"):
            p = Path(rel).resolve()
            if self._inside(p) or OPEN_PATHS:
                return p
            raise OutsideWorkspace(f"{rel} is outside the allowed folders ({', '.join(str(r) for r in self.roots)})")
        if rel.startswith(("/", "\\")):
            rel = rel.lstrip("/\\")
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise OutsideWorkspace(f"{rel} is outside the repo")
        if not p.exists():                       # not in the project: an attached file the model named by its name
            a = self.aliases.get(Path(rel).name.lower())
            tail = rel.replace("\\", "/").lower().lstrip("./")
            if a is not None and a.exists() and str(a).replace("\\", "/").lower().endswith("/" + tail):
                return a
        return p

    def list_dir(self, folder: str, limit: int = 2000) -> list[str]:
        """Files under any folder (absolute, ~ or a named root), as absolute paths."""
        base = self.path(folder)
        out = []
        for dp, dns, fns in os.walk(base):
            dns[:] = [d for d in dns if d not in SKIP_DIRS]
            for fn in fns:
                out.append(str(Path(dp) / fn))
                if len(out) >= limit:
                    return sorted(out)
        return sorted(out)

    def outside(self, folder: str) -> bool:
        """Whether `folder` names a place outside the project root (absolute, ~ or another root)."""
        try:
            p = self.path(folder)
        except OutsideWorkspace:
            return False
        return p != self.root and self.root not in p.parents

    def rel(self, p: Path) -> str:
        p = p.resolve()
        try:
            return p.relative_to(self.root).as_posix()
        except ValueError:
            return p.as_posix()                       # another root, or an absolute path the gate allowed

    def read_file(self, path: str) -> str:
        text = self.path(path).read_text(encoding="utf-8", errors="replace")
        return text if len(text) <= READ_MAX_CHARS else text[:READ_MAX_CHARS] + "\n[... truncated]"

    def write_file(self, path: str, content: str) -> str:
        if not isinstance(content, str):
            raise ValueError("content must be text")
        p = self.path(path)
        self.remember(self.rel(p))
        p.parent.mkdir(parents=True, exist_ok=True)
        data = content.replace("\r\n", "\n")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
        return f"wrote {len(data.encode('utf-8'))} bytes to {self.rel(p)}"

    def list_files(self, limit: int | None = None) -> list[str]:
        out = []
        for dp, dns, fns in os.walk(self.root):
            dns[:] = [d for d in dns if d not in SKIP_DIRS]
            for fn in fns:
                if fn.endswith((".pyc", ".xml")):
                    continue
                out.append(self.rel(Path(dp) / fn))
                if limit is not None and len(out) > limit:
                    return sorted(out)
        return sorted(out)

    def snapshot(self) -> dict[str, str]:
        """Every text file's content, for a before/after diff. A huge folder (a home folder, a drive) is not
        read: Alpha's own edits are tracked instead (touched)."""
        files = self.list_files(SNAPSHOT_MAX_FILES)
        if len(files) > SNAPSHOT_MAX_FILES:
            return {}
        snap = {}
        for rel in files:
            p = self.root / rel
            try:
                if p.stat().st_size > SNAPSHOT_MAX_BYTES:
                    continue
                b = p.read_bytes()
                if b"\0" in b[:4096]:
                    continue
                snap[rel] = b.decode("utf-8", errors="replace")
            except OSError:
                pass
        return snap

    def run_tests(self, timeout: float = TEST_TIMEOUT_S, target: str | list[str] = "tests", cancel=None) -> TestRun:
        """pytest over `target`: the tests folder (a full run), or one or more files / node ids (a targeted run)."""
        targets = [t for t in ([target] if isinstance(target, str) else list(target)) if t] or ["tests"]
        target = targets[0] if len(targets) == 1 else " ".join(targets)
        fd, xml = tempfile.mkstemp(suffix=".xml", prefix="alpha_code_junit_")
        os.close(fd)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", ALPHA_ENV_FILE="none")
        try:
            py = python_argv()
        except Missing as e:
            _rm(xml)
            return TestRun([], [], f"tests not run: {e}", False, target == "tests", None, f"no test runner: {e}")
        cmd = [*py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--continue-on-collection-errors",
               "--junitxml", xml, *targets]
        from .procs import run_cancellable
        try:
            code, so, se, timed_out, cancelled = run_cancellable(cmd, cwd=self.root, timeout=timeout, env=env, cancel=cancel)
        except OSError as e:
            _rm(xml)
            return TestRun([], [], f"tests not run: {e}", False, target == "tests", None, f"could not start pytest: {e}")
        out = (so or "") + (se or "")
        if timed_out or cancelled:                       # the whole process tree was killed
            _rm(xml)
            return TestRun([], [], ("tests timed out after %.0fs\n" % timeout if timed_out else "tests stopped\n") + out,
                           timed_out, target == "tests", code, "" if timed_out else "the run was stopped")
        passed, failed = _junit(xml)
        _rm(xml)
        return TestRun(passed, failed, out, False, target == "tests", code, pytest_error(code, passed, failed))


# pytest's exit codes: 0 all passed, 1 some failed, 2 interrupted, 3 internal error, 4 usage error, 5 none collected
PYTEST_EXIT = {2: "the run was interrupted (often a collection error)", 3: "pytest hit an internal error",
               4: "pytest was called wrongly (bad arguments or paths)"}


def pytest_error(code: int | None, passed: list[str], failed: list[str]) -> str:
    """What broke the run itself, from pytest's exit code, or "" when the report can be trusted."""
    if code in (0, 5) or code is None:
        return ""
    if code == 1:
        return "" if failed else "pytest reported failures but none could be read from its report"
    return PYTEST_EXIT.get(code, f"pytest exited with code {code}")


def _text(b) -> str:
    if b is None:
        return ""
    return b.decode("utf-8", "replace") if isinstance(b, bytes) else str(b)


def _rm(p: str) -> None:
    try:
        os.remove(p)
    except OSError:
        pass


def _junit(xml: str) -> tuple[list[str], list[str]]:
    passed, failed = [], []
    try:
        root = ET.parse(xml).getroot()
    except (ET.ParseError, OSError):
        return passed, failed
    for case in root.iter("testcase"):
        cls = case.get("classname") or ""
        name = case.get("name") or ""
        # a file that failed to import is reported with no class and the module as its name
        tid = (cls.replace(".", "/") + ".py::" + name) if cls else name.replace(".", "/") + ".py"
        bad = any(child.tag in ("failure", "error", "skipped") for child in case)
        (failed if bad else passed).append(tid)
    return sorted(passed), sorted(failed)


# ---------------------------------------------------------------------------------------
# The catalog
# ---------------------------------------------------------------------------------------
