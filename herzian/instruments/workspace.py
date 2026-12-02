"""The workspace a job acts in: a project folder with paths confined to it, snapshots and change tracking, and test
runs (pytest with JUnit results). Split out of tools.py (spec P2); tools.py re-exports these names."""
from __future__ import annotations

import os
import re
import subprocess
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

    def to_dict(self) -> dict:
        return {"passed": self.passed, "failed": self.failed, "timed_out": self.timed_out,
                "output": self.output[-1500:]}

    def render(self) -> str:
        head = "timed out\n" if self.timed_out else ""
        fails = "".join(f"- {f}\n" for f in self.failed)
        return f"{head}passed: {len(self.passed)}\nfailed: {len(self.failed)}\n{fails}{self.output[-1500:]}"


class Workspace:
    """A repo folder Alpha works in. Paths outside it are refused."""

    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.touched: dict[str, str | None] = {}     # path -> its text before Alpha first changed it (None: new)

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

    def path(self, rel: str) -> Path:
        if not isinstance(rel, str) or not rel.strip():
            raise OutsideWorkspace("a path is required")
        if os.path.isabs(rel) or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
            raise OutsideWorkspace(f"{rel} is an absolute path; use a path inside the repo")
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise OutsideWorkspace(f"{rel} is outside the repo")
        return p

    def rel(self, p: Path) -> str:
        return p.resolve().relative_to(self.root).as_posix()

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

    def run_tests(self, timeout: float = TEST_TIMEOUT_S, target: str | list[str] = "tests") -> TestRun:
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
            return TestRun([], [], f"tests not run: {e}", False, target == "tests")
        cmd = [*py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--continue-on-collection-errors",
               "--junitxml", xml, *targets]
        try:
            r = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=timeout, env=env)
            out = (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired as e:
            _rm(xml)
            return TestRun([], [], f"tests timed out after {timeout:.0f}s\n" + _text(e.stdout), True, target == "tests")
        passed, failed = _junit(xml)
        _rm(xml)
        return TestRun(passed, failed, out, False, target == "tests")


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
