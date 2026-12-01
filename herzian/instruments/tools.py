"""Tools: the workspace Alpha acts in, and the catalog of prebuilt tools.

A core set (CORE) is always offered to the cortex; the rest are found through the
`tool_search` tool and loaded on demand, so the cortex's context stays small. Every
call passes through the permission gate. Tool errors come back to the model as
"error: ..." text; a tool never raises into the objective process."""
from __future__ import annotations

import ast
import difflib
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from Core.config import setting

from .cortex import ToolCall
from .permissions import AskRequest, PermissionGate
from .procs import PYTHON, Missing, python_argv, resolve_argv

TEST_TIMEOUT_S = setting("ALPHA_AC_TEST_TIMEOUT_S", 60.0, "Seconds a test run may take before it is killed.")
CMD_TIMEOUT_S = setting("ALPHA_AC_CMD_TIMEOUT_S", 120.0, "Seconds a shell command may take before it is killed.")
READ_MAX_CHARS = setting("ALPHA_AC_READ_MAX_CHARS", 8000, "Characters a read returns before truncating.")
OUTPUT_MAX_CHARS = setting("ALPHA_AC_OUTPUT_MAX_CHARS", 4000, "Characters of command output a tool returns.")
GREP_MAX_HITS = setting("ALPHA_AC_GREP_MAX_HITS", 80, "Matches a search returns at most.")
FETCH_MAX_CHARS = setting("ALPHA_AC_FETCH_MAX_CHARS", 12000, "Characters of a fetched web page a tool returns.")
SNAPSHOT_MAX_FILES = setting("ALPHA_AC_SNAPSHOT_MAX_FILES", 4000, "Past this many files a folder is not snapshotted; changes are tracked from Alpha's own edits.")
SNAPSHOT_MAX_BYTES = setting("ALPHA_AC_SNAPSHOT_MAX_BYTES", 1000000, "Files bigger than this are left out of a snapshot.")
SEARCH_RESULTS = setting("ALPHA_AC_TOOL_SEARCH_RESULTS", 8, "Tools tool_search returns at most.")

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

@dataclass
class Tool:
    name: str
    description: str
    params: dict                     # JSON-schema properties
    required: list[str]
    perm: str                        # read | edit | run | network
    fn: Callable[..., str]
    group: str = "files"
    core: bool = False
    target: str = ""                 # name of the param that holds the path, if any

    def spec(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": self.params, "required": self.required}}}


@dataclass
class ToolContext:
    ws: Workspace
    gate: PermissionGate
    ask: Callable[[AskRequest], str] | None = None       # blocks for the person's answer
    hooks: dict = field(default_factory=dict)            # cognitive tools call back into the process
    test_runs: list[TestRun] = field(default_factory=list)
    background: dict = field(default_factory=dict)


S = {"type": "string"}
I = {"type": "integer"}
B = {"type": "boolean"}


def _p(**kw) -> dict:
    return {k: (dict(v) if isinstance(v, dict) else {"type": "string", "description": v}) for k, v in kw.items()}


def _run(ctx: ToolContext, argv, timeout: float = CMD_TIMEOUT_S, shell: bool = False) -> str:
    try:
        if not shell:
            argv = resolve_argv(list(argv))
    except Missing as e:
        return f"error: {e}"
    try:
        r = subprocess.run(argv, cwd=ctx.ws.root, capture_output=True, text=True, timeout=timeout, shell=shell,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except FileNotFoundError as e:
        return f"error: {e.filename or argv[0]} is not installed"
    except subprocess.TimeoutExpired:
        return f"error: timed out after {timeout:.0f}s"
    out = (r.stdout or "") + (("\n" + r.stderr) if r.stderr else "")
    out = out if len(out) <= OUTPUT_MAX_CHARS else "[... earlier output cut]\n" + out[-OUTPUT_MAX_CHARS:]
    return f"exit {r.returncode}\n{out}".rstrip()


def _cmd_tool(name, desc, argv, group, perm="run", params=None, required=None, build=None, core=False):
    """A tool that runs a fixed command (argv) in the repo, optionally extended by `build(args)`."""
    def fn(ctx, **a):
        extra = build(a) if build else []
        return _run(ctx, list(argv) + extra)
    return Tool(name, desc, params or {}, required or [], perm, fn, group, core)


def _walk_text(ctx: ToolContext, pattern: str = "*"):
    for rel in ctx.ws.list_files():
        if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(os.path.basename(rel), pattern):
            try:
                yield rel, (ctx.ws.root / rel).read_text(encoding="utf-8", errors="strict")
            except (UnicodeDecodeError, OSError):
                continue


# ---- files -------------------------------------------------------------------------------

def t_read(ctx, path, start=None, end=None):
    text = ctx.ws.read_file(path)
    if start or end:
        lines = text.splitlines()
        s, e = max(1, int(start or 1)), int(end or len(lines))
        return "\n".join(f"{i}: {lines[i - 1]}" for i in range(s, min(e, len(lines)) + 1))
    return text


def t_write(ctx, path, content):
    return ctx.ws.write_file(path, content)


def t_edit(ctx, path, old, new, all=False):
    p = ctx.ws.path(path)
    if not p.is_file():
        return f"error: {path} does not exist; use write_file to create it"
    text = p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    n = text.count(old)
    if n == 0:
        return "error: the text to replace was not found"
    if n > 1 and not all:
        return f"error: the text appears {n} times; give more context or set all=true"
    return ctx.ws.write_file(path, text.replace(old, new) if all else text.replace(old, new, 1))


def t_append(ctx, path, content):
    p = ctx.ws.path(path)
    old = p.read_text(encoding="utf-8") if p.exists() else ""
    return ctx.ws.write_file(path, old + content)


def t_list(ctx, folder=""):
    files = ctx.ws.list_files()
    if folder:
        f = folder.strip("/").rstrip("/") + "/"
        files = [x for x in files if x.startswith(f)]
    return "\n".join(files) or "(no files)"


def t_glob(ctx, pattern):
    return "\n".join(r for r in ctx.ws.list_files() if fnmatch.fnmatch(r, pattern)) or "(no match)"


def t_grep(ctx, pattern, glob="*", ignore_case=False):
    try:
        rx = re.compile(pattern, re.I if ignore_case else 0)
    except re.error as e:
        return f"error: bad pattern: {e}"
    hits = []
    for rel, text in _walk_text(ctx, glob):
        for i, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                hits.append(f"{rel}:{i}: {line.strip()[:200]}")
                if len(hits) >= GREP_MAX_HITS:
                    return "\n".join(hits) + "\n[... more]"
    return "\n".join(hits) or "(no match)"


def t_info(ctx, path):
    p = ctx.ws.path(path)
    if not p.exists():
        return "error: no such path"
    st = p.stat()
    return json.dumps({"path": ctx.ws.rel(p), "dir": p.is_dir(), "bytes": st.st_size,
                       "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})


def t_mkdir(ctx, path):
    ctx.ws.path(path).mkdir(parents=True, exist_ok=True)
    return f"made {path}"


def t_move(ctx, src, dst):
    a, b = ctx.ws.path(src), ctx.ws.path(dst)
    if a.is_file():
        ctx.ws.remember(ctx.ws.rel(a))
        ctx.ws.remember(ctx.ws.rel(b))
    b.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(a), str(b))
    return f"moved {src} -> {dst}"


def t_copy(ctx, src, dst):
    a, b = ctx.ws.path(src), ctx.ws.path(dst)
    b.parent.mkdir(parents=True, exist_ok=True)
    (shutil.copytree if a.is_dir() else shutil.copy2)(str(a), str(b))
    return f"copied {src} -> {dst}"


def t_delete(ctx, path):
    p = ctx.ws.path(path)
    if p == ctx.ws.root:
        return "error: will not delete the repo root"
    if p.is_dir():
        shutil.rmtree(p)
    elif p.exists():
        ctx.ws.remember(ctx.ws.rel(p))
        p.unlink()
    else:
        return "error: no such path"
    return f"deleted {path}"


def t_diff_files(ctx, a, b):
    x = ctx.ws.read_file(a).splitlines()
    y = ctx.ws.read_file(b).splitlines()
    return "\n".join(difflib.unified_diff(x, y, a, b, lineterm="")) or "(identical)"


def t_tree(ctx, depth=3):
    depth = int(depth)
    lines = set()
    for rel in ctx.ws.list_files():
        parts = rel.split("/")
        for i in range(1, min(len(parts), depth) + 1):
            lines.add("/".join(parts[:i]) + ("/" if i < len(parts) else ""))
    return "\n".join(sorted(lines))


def t_largest(ctx, n=10):
    sizes = sorted(((ctx.ws.root / r).stat().st_size, r) for r in ctx.ws.list_files())[::-1]
    return "\n".join(f"{s:>9}  {r}" for s, r in sizes[: int(n)])


def t_count_lines(ctx, glob="*"):
    total, rows = 0, []
    for rel, text in _walk_text(ctx, glob):
        n = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        total += n
        rows.append(f"{n:>7}  {rel}")
    return "\n".join(rows[-50:] + [f"{total:>7}  total"])


# ---- code ---------------------------------------------------------------------------------

def t_outline(ctx, path):
    text = ctx.ws.read_file(path)
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            return f"error: syntax error: {e}"
        out = []
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append(f"{n.lineno}: def {n.name}({', '.join(a.arg for a in n.args.args)})")
            elif isinstance(n, ast.ClassDef):
                out.append(f"{n.lineno}: class {n.name}")
                out += [f"{m.lineno}:   def {m.name}" for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            elif isinstance(n, ast.Assign):
                out += [f"{n.lineno}: {t.id} =" for t in n.targets if isinstance(t, ast.Name)]
        return "\n".join(out) or "(empty)"
    rx = re.compile(r"^\s*(export\s+)?(async\s+)?(function|class|const|let|interface|type|fn|pub fn|struct|impl)\s+\w+")
    return "\n".join(f"{i}: {l.strip()[:120]}" for i, l in enumerate(text.splitlines(), 1) if rx.match(l)) or "(none)"


def t_find_symbol(ctx, name):
    rx = re.compile(rf"^\s*(def|class|function|const|let|var|interface|type|fn|struct)\s+{re.escape(name)}\b")
    hits = [f"{rel}:{i}: {l.strip()}" for rel, text in _walk_text(ctx)
            for i, l in enumerate(text.splitlines(), 1) if rx.search(l)]
    return "\n".join(hits) or "(not found)"


def t_references(ctx, name):
    return t_grep(ctx, rf"\b{re.escape(name)}\b")


def t_imports(ctx, path):
    try:
        tree = ast.parse(ctx.ws.read_file(path))
    except SyntaxError as e:
        return f"error: {e}"
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            out.append(("." * n.level) + (n.module or ""))
    return "\n".join(sorted(set(out))) or "(no imports)"


def t_importers(ctx, module):
    return t_grep(ctx, rf"^\s*(from\s+[\w.]*{re.escape(module)}[\w.]*\s+import|import\s+[\w.]*{re.escape(module)})", "*.py")


def t_todos(ctx):
    return t_grep(ctx, r"\b(TODO|FIXME|XXX|HACK)\b")


def t_syntax(ctx, path):
    try:
        ast.parse(ctx.ws.read_file(path))
        return "ok"
    except SyntaxError as e:
        return f"syntax error at line {e.lineno}: {e.msg}"


# ---- tests ---------------------------------------------------------------------------------

def t_tests(ctx, target="tests"):
    run = ctx.ws.run_tests(target=target or "tests")
    ctx.test_runs.append(run)
    return run.render()


# ---- shell ----------------------------------------------------------------------------------

def t_shell(ctx, command, timeout=None):
    return _run(ctx, command, float(timeout or CMD_TIMEOUT_S), shell=True)


def t_python(ctx, path, args=""):
    ctx.ws.path(path)
    return _run(ctx, [PYTHON, path] + (args.split() if args else []))


def t_which(ctx, name):
    return shutil.which(name) or f"{name} is not on PATH"


def t_env_names(ctx):
    return "\n".join(sorted(os.environ))       # names only, never values


def t_sysinfo(ctx):
    import platform
    return json.dumps({"os": platform.platform(), "python": sys.version.split()[0], "cpus": os.cpu_count()})


def t_bg_start(ctx, command, name="server"):
    import collections
    import threading
    p = subprocess.Popen(command, cwd=ctx.ws.root, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    p._alpha_tail = collections.deque(maxlen=200)          # read always, or the process blocks on a full pipe

    def drain():
        for line in p.stdout:
            p._alpha_tail.append(line.rstrip()[:400])
    threading.Thread(target=drain, daemon=True, name=f"bg-{name}").start()
    ctx.background[name] = p
    time.sleep(1.5)
    first = "\n".join(list(p._alpha_tail)[-15:])
    state = "running" if p.poll() is None else f"exited with code {p.returncode}"
    return f"started {name} (pid {p.pid}), {state}" + (f"\nfirst output:\n{first}" if first else "")


def t_bg_stop(ctx, name):
    p = ctx.background.pop(name, None)
    if p is None:
        return f"error: no background process {name}"
    p.kill()
    return f"stopped {name}"


def t_bg_list(ctx):
    return "\n".join(f"{n}: pid {p.pid} {'running' if p.poll() is None else 'exited ' + str(p.returncode)}"
                     for n, p in ctx.background.items()) or "(none)"


def t_bg_logs(ctx, name, lines=40):
    p = ctx.background.get(name)
    if p is None:
        return f"error: no background process {name}"
    tail = list(getattr(p, "_alpha_tail", []))[-int(lines or 40):]
    return "\n".join(tail) or "(no output yet)"


# ---- data files -------------------------------------------------------------------------------

def t_json(ctx, path, query=""):
    try:
        v = json.loads(ctx.ws.path(path).read_text(encoding="utf-8"))
    except ValueError as e:
        return f"error: not valid JSON: {e}"
    for part in [q for q in query.split(".") if q]:
        v = v[int(part)] if isinstance(v, list) else (v or {}).get(part)
    return json.dumps(v, indent=2)[:READ_MAX_CHARS]


def t_json_validate(ctx, path):
    try:
        json.loads(ctx.ws.path(path).read_text(encoding="utf-8"))
        return "valid JSON"
    except ValueError as e:
        return f"invalid JSON: {e}"


def t_yaml(ctx, path):
    import yaml
    try:
        return json.dumps(yaml.safe_load(ctx.ws.path(path).read_text(encoding="utf-8")), indent=2, default=str)[:READ_MAX_CHARS]
    except yaml.YAMLError as e:
        return f"error: not valid YAML: {e}"


def t_toml(ctx, path):
    import tomllib
    try:
        return json.dumps(tomllib.loads(ctx.ws.path(path).read_text(encoding="utf-8")), indent=2, default=str)[:READ_MAX_CHARS]
    except tomllib.TOMLDecodeError as e:
        return f"error: not valid TOML: {e}"


def t_csv(ctx, path, rows=10):
    return "\n".join(ctx.ws.path(path).read_text(encoding="utf-8", errors="replace").splitlines()[: int(rows) + 1])


def t_env_keys(ctx, path=".env"):
    keys = [l.split("=", 1)[0].strip() for l in ctx.ws.path(path).read_text(encoding="utf-8").splitlines()
            if "=" in l and not l.lstrip().startswith("#")]
    return "\n".join(keys) or "(none)"          # names only: values may be secrets


def t_requirements(ctx):
    for name in ("requirements.txt", "pyproject.toml", "package.json", "Cargo.toml", "go.mod"):
        p = ctx.ws.root / name
        if p.exists():
            return f"{name}:\n" + p.read_text(encoding="utf-8")[:READ_MAX_CHARS]
    return "(no dependency manifest found)"


# ---- docs -------------------------------------------------------------------------------------

def t_readme(ctx):
    for name in ("README.md", "README.rst", "README.txt", "README"):
        if (ctx.ws.root / name).exists():
            return ctx.ws.read_file(name)
    return "(no README)"


def t_docs(ctx):
    return "\n".join(r for r in ctx.ws.list_files() if r.lower().endswith((".md", ".rst", ".txt"))) or "(no docs)"


def t_md_outline(ctx, path):
    return "\n".join(l for l in ctx.ws.read_file(path).splitlines() if l.startswith("#")) or "(no headings)"


# ---- web -------------------------------------------------------------------------------------

def t_fetch(ctx, url):
    import httpx
    if not url.startswith(("http://", "https://")):
        return "error: only http(s) URLs"
    try:
        r = httpx.get(url, timeout=30, follow_redirects=True)
    except httpx.HTTPError as e:
        return f"error: {e}"
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", r.text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return f"status {r.status_code}\n{text[:FETCH_MAX_CHARS]}"


def t_http_json(ctx, url):
    import httpx
    try:
        return json.dumps(httpx.get(url, timeout=30).json(), indent=2)[:READ_MAX_CHARS]
    except Exception as e:
        return f"error: {e}"


def _pilot():
    from Core.paths import state_dir
    from .pilot import Pilot
    return Pilot.get(os.environ.get("ALPHA_CODE_HOME") or os.path.join(state_dir(), "alpha_code"))


def _piloted(fn):
    def run(*a, **k):
        from .pilot import PilotError
        try:
            return fn(*a, **k)
        except PilotError as e:
            return f"error: {e}"
        except Exception as e:                 # the browser was closed: start it again next time
            from .pilot import Pilot
            if Pilot._inst is not None:
                Pilot._inst.stop()
            return f"error: the browser stopped ({e}); try again"
    return run


@_piloted
def t_pilot_open(ctx, url):
    return _pilot().open(url)


@_piloted
def t_pilot_search(ctx, query):
    from .pilot import Pilot, http_search
    rows = http_search(query)                    # no browser needed for a search
    return Pilot._render(query, rows) if rows else _pilot().search(query)


@_piloted
def t_pilot_click(ctx, target):
    return _pilot().click(target)


@_piloted
def t_pilot_type(ctx, target, text, submit=False):
    return _pilot().type(target, text, bool(submit))


@_piloted
def t_pilot_js(ctx, expression):
    v = _pilot().js(expression)
    return json.dumps(v, indent=1, default=str)[:READ_MAX_CHARS] if not isinstance(v, str) else v[:READ_MAX_CHARS]


IMAGE_MARK = "[[image:"          # a tool result carrying this shows the image to the cortex (process.py turns it into one)
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")


def t_view_image(ctx, path):
    """Look at an image file: the cortex sees it on its next step (a vision model is needed)."""
    import os as _os
    try:
        p = ctx.ws.path(path)
    except Exception:
        p = None
    if (p is None or not p.is_file()) and _os.path.isabs(str(path)) and _os.path.isfile(str(path)):
        from pathlib import Path as _P
        p = _P(str(path))
    if p is None or not p.is_file():
        return f"error: no image at {path}"
    if p.suffix.lower() not in IMAGE_EXT:
        return f"error: {path} is not an image ({', '.join(IMAGE_EXT)})"
    return f"{IMAGE_MARK}{p}]] showing {p.name} ({p.stat().st_size // 1024} KB)"


@_piloted
def t_pilot_look(ctx):
    import tempfile, time as _t
    from pathlib import Path as _P
    d = _P(tempfile.gettempdir()) / "alpha_code_shots"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"page-{int(_t.time() * 1000)}.png"
    _pilot().screenshot(str(p))
    return f"{IMAGE_MARK}{p}]] a screenshot of the page in Alpha's browser"


@_piloted
def t_pilot_shot(ctx, path):
    p = ctx.ws.path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ctx.ws.remember(ctx.ws.rel(p))
    _pilot().screenshot(str(p))
    return f"saved {ctx.ws.rel(p)}"


def t_wiki(ctx, query):
    try:
        from Memory_Drive.Reading.web import WikipediaSearcher
        hits = WikipediaSearcher().search(query)
        return "\n".join(f"{h.title}: {getattr(h, 'url', '')}" for h in hits[:8]) or "(no results)"
    except Exception as e:
        return f"error: {e}"


# ---- cognitive tools (call back into the objective process) ---------------------------------

def _hook(name):
    def fn(ctx, **a):
        h = ctx.hooks.get(name)
        return "error: not available in this session" if h is None else str(h(**a))
    return fn


def _git(name, desc, args, perm="read", params=None, required=None, build=None, core=False):
    return _cmd_tool(name, desc, ["git"] + args, "git", perm, params, required, build, core)


def _catalog() -> list[Tool]:
    T = Tool
    tools = [
        # files
        T("read_file", "Read a file in the repo (optionally lines start..end).", _p(path="path in the repo", start=I, end=I), ["path"], "read", t_read, core=True, target="path"),
        T("write_file", "Create or overwrite a file in the repo.", _p(path="path in the repo", content="the whole new file"), ["path", "content"], "edit", t_write, core=True, target="path"),
        T("edit_file", "Replace exact text in a file (old -> new).", _p(path="path", old="exact text to replace", new="replacement", all=B), ["path", "old", "new"], "edit", t_edit, core=True, target="path"),
        T("append_file", "Append text to the end of a file.", _p(path="path", content="text"), ["path", "content"], "edit", t_append, target="path"),
        T("list_files", "List the repo's files (optionally under a folder).", _p(folder="folder"), [], "read", t_list, core=True),
        T("glob", "List files matching a glob pattern, e.g. src/**/*.py.", _p(pattern="glob"), ["pattern"], "read", t_glob, core=True),
        T("grep", "Search file contents with a regular expression.", _p(pattern="regex", glob="file glob", ignore_case=B), ["pattern"], "read", t_grep, core=True),
        T("file_info", "Size and modified time of a path.", _p(path="path"), ["path"], "read", t_info, target="path"),
        T("make_dir", "Create a folder.", _p(path="path"), ["path"], "edit", t_mkdir, target="path"),
        T("move_path", "Move or rename a file or folder.", _p(src="from", dst="to"), ["src", "dst"], "edit", t_move, target="src"),
        T("copy_path", "Copy a file or folder.", _p(src="from", dst="to"), ["src", "dst"], "edit", t_copy, target="src"),
        T("delete_path", "Delete a file or folder.", _p(path="path"), ["path"], "edit", t_delete, target="path"),
        T("diff_files", "Unified diff of two files.", _p(a="file", b="file"), ["a", "b"], "read", t_diff_files),
        T("tree", "The repo's folder tree.", _p(depth=I), [], "read", t_tree),
        T("largest_files", "The largest files in the repo.", _p(n=I), [], "read", t_largest),
        T("count_lines", "Line counts per file.", _p(glob="file glob"), [], "read", t_count_lines),
        # code
        T("outline", "Functions, classes and top-level names in a source file.", _p(path="path"), ["path"], "read", t_outline, "code", core=True, target="path"),
        T("find_symbol", "Where a function, class or variable is defined.", _p(name="symbol"), ["name"], "read", t_find_symbol, "code", core=True),
        T("find_references", "Every place a name is used.", _p(name="symbol"), ["name"], "read", t_references, "code", core=True),
        T("imports_of", "What a Python file imports.", _p(path="path"), ["path"], "read", t_imports, "code", target="path"),
        T("importers_of", "Which Python files import a module.", _p(module="module name"), ["module"], "read", t_importers, "code"),
        T("todo_list", "TODO / FIXME / HACK notes in the repo.", {}, [], "read", t_todos, "code"),
        T("check_syntax", "Whether a Python file parses.", _p(path="path"), ["path"], "read", t_syntax, "code", target="path"),
        # tests
        T("run_tests", "Run the repo's Python tests (pytest) and report each pass and failure.", _p(target="tests folder or file"), [], "run", t_tests, "tests", core=True),
        _cmd_tool("run_pytest_args", "Run pytest with extra arguments.", [PYTHON, "-m", "pytest", "-q"], "tests",
                  params=_p(args="pytest arguments"), required=["args"], build=lambda a: a["args"].split()),
        _cmd_tool("run_npm_test", "Run `npm test`.", ["npm", "test", "--silent"], "tests"),
        _cmd_tool("run_jest", "Run jest through npx.", ["npx", "jest"], "tests"),
        _cmd_tool("run_vitest", "Run vitest once.", ["npx", "vitest", "run"], "tests"),
        _cmd_tool("run_cargo_test", "Run `cargo test`.", ["cargo", "test"], "tests"),
        _cmd_tool("run_go_test", "Run `go test ./...`.", ["go", "test", "./..."], "tests"),
        _cmd_tool("coverage_py", "Python test coverage (needs pytest-cov).", [PYTHON, "-m", "pytest", "-q", "--cov"], "tests"),
        # shell and processes
        T("run_command", "Run a shell command in the repo.", _p(command="the command", timeout=I), ["command"], "run", t_shell, "shell", core=True),
        T("run_python", "Run a Python script in the repo.", _p(path="script", args="arguments"), ["path"], "run", t_python, "shell", target="path"),
        T("which", "Where an executable is on PATH.", _p(name="program"), ["name"], "read", t_which, "shell"),
        T("env_var_names", "Names (never values) of environment variables.", {}, [], "read", t_env_names, "shell"),
        T("system_info", "OS, Python version and CPU count.", {}, [], "read", t_sysinfo, "shell"),
        T("start_background", "Start a long-running command (e.g. a dev server).", _p(command="command", name="label"), ["command"], "run", t_bg_start, "shell"),
        T("stop_background", "Stop a background command.", _p(name="label"), ["name"], "run", t_bg_stop, "shell"),
        T("list_background", "Background commands and their state.", {}, [], "read", t_bg_list, "shell"),
        T("background_logs", "The latest output of a background command.", _p(name="label", lines=I), ["name"], "read", t_bg_logs, "shell"),
        # git
        _git("git_status", "Working-tree status.", ["status", "--short", "--branch"], core=True),
        _git("git_diff", "Unstaged changes (optionally one path).", ["diff"], params=_p(path="path"), build=lambda a: [a["path"]] if a.get("path") else [], core=True),
        _git("git_diff_staged", "Staged changes.", ["diff", "--cached"]),
        _git("git_log", "Recent commits.", ["log", "--oneline", "-n"], params=_p(n=I), build=lambda a: [str(a.get("n") or 20)]),
        _git("git_show", "One commit in full.", ["show", "--stat", "-p"], params=_p(ref="commit"), required=["ref"], build=lambda a: [a["ref"]]),
        _git("git_blame", "Who changed each line of a file.", ["blame", "--date=short"], params=_p(path="path"), required=["path"], build=lambda a: [a["path"]]),
        _git("git_branches", "Local branches.", ["branch", "-vv"]),
        _git("git_current_branch", "The current branch.", ["rev-parse", "--abbrev-ref", "HEAD"]),
        _git("git_remotes", "Remotes.", ["remote", "-v"]),
        _git("git_tags", "Tags.", ["tag", "--list"]),
        _git("git_grep", "Search tracked files.", ["grep", "-n"], params=_p(pattern="pattern"), required=["pattern"], build=lambda a: [a["pattern"]]),
        _git("git_changed_files", "Files changed since a ref.", ["diff", "--name-only"], params=_p(ref="ref"), build=lambda a: [a.get("ref") or "HEAD"]),
        _git("git_add", "Stage files.", ["add", "--"], "edit", _p(paths="space-separated paths"), ["paths"], lambda a: a["paths"].split()),
        _git("git_commit", "Commit the staged changes.", ["commit", "-m"], "edit", _p(message="message"), ["message"], lambda a: [a["message"]]),
        _git("git_new_branch", "Create and switch to a new branch.", ["switch", "-c"], "edit", _p(name="branch"), ["name"], lambda a: [a["name"]]),
        _git("git_switch", "Switch to an existing branch.", ["switch"], "edit", _p(name="branch"), ["name"], lambda a: [a["name"]]),
        _git("git_restore", "Discard unstaged changes to a path.", ["restore", "--"], "edit", _p(path="path"), ["path"], lambda a: [a["path"]]),
        # packages
        _cmd_tool("pip_list", "Installed Python packages.", [PYTHON, "-m", "pip", "list"], "packages", "read"),
        _cmd_tool("pip_show", "Details of one Python package.", [PYTHON, "-m", "pip", "show"], "packages", "read", _p(name="package"), ["name"], lambda a: [a["name"]]),
        _cmd_tool("pip_install", "Install a Python package.", [PYTHON, "-m", "pip", "install"], "packages", "network", _p(name="package"), ["name"], lambda a: [a["name"]]),
        _cmd_tool("npm_ls", "Installed npm packages.", ["npm", "ls", "--depth=0"], "packages", "read"),
        _cmd_tool("npm_outdated", "Outdated npm packages.", ["npm", "outdated"], "packages", "network"),
        _cmd_tool("npm_install", "Install npm dependencies.", ["npm", "install"], "packages", "network"),
        _cmd_tool("cargo_tree", "Rust dependency tree.", ["cargo", "tree", "--depth", "1"], "packages", "read"),
        T("dependencies", "The repo's dependency manifest.", {}, [], "read", t_requirements, "packages"),
        # build and lint
        _cmd_tool("npm_run", "Run an npm script.", ["npm", "run"], "build", params=_p(script="script name"), required=["script"], build=lambda a: [a["script"]]),
        _cmd_tool("npm_build", "Run `npm run build`.", ["npm", "run", "build"], "build"),
        _cmd_tool("tsc_check", "TypeScript type check.", ["npx", "tsc", "--noEmit"], "build"),
        _cmd_tool("eslint_check", "Lint with eslint.", ["npx", "eslint", "."], "build"),
        _cmd_tool("ruff_check", "Lint Python with ruff.", [PYTHON, "-m", "ruff", "check", "."], "build"),
        _cmd_tool("mypy_check", "Type-check Python with mypy.", [PYTHON, "-m", "mypy", "."], "build"),
        _cmd_tool("compile_python", "Byte-compile every Python file (syntax check).", [PYTHON, "-m", "compileall", "-q", "."], "build"),
        _cmd_tool("cargo_build", "Build a Rust crate.", ["cargo", "build"], "build"),
        _cmd_tool("cargo_check", "Check a Rust crate.", ["cargo", "check"], "build"),
        _cmd_tool("go_build", "Build Go packages.", ["go", "build", "./..."], "build"),
        _cmd_tool("go_vet", "Vet Go packages.", ["go", "vet", "./..."], "build"),
        _cmd_tool("make_target", "Run a make target.", ["make"], "build", params=_p(target="target"), required=["target"], build=lambda a: [a["target"]]),
        # data
        T("json_read", "Read a JSON file (optionally a dotted path inside it).", _p(path="path", query="a.b.0"), ["path"], "read", t_json, "data", target="path"),
        T("json_validate", "Whether a file is valid JSON.", _p(path="path"), ["path"], "read", t_json_validate, "data", target="path"),
        T("yaml_read", "Read a YAML file.", _p(path="path"), ["path"], "read", t_yaml, "data", target="path"),
        T("toml_read", "Read a TOML file.", _p(path="path"), ["path"], "read", t_toml, "data", target="path"),
        T("csv_head", "The first rows of a CSV file.", _p(path="path", rows=I), ["path"], "read", t_csv, "data", target="path"),
        T("env_file_keys", "Names (never values) set in a .env file.", _p(path="path"), [], "read", t_env_keys, "data"),
        # docs
        T("read_readme", "The repo's README.", {}, [], "read", t_readme, "docs", core=True),
        T("list_docs", "Documentation files in the repo.", {}, [], "read", t_docs, "docs"),
        T("markdown_outline", "Headings of a markdown file.", _p(path="path"), ["path"], "read", t_md_outline, "docs", target="path"),
        # web
        T("web_fetch", "Fetch a web page as plain text.", _p(url="http(s) URL"), ["url"], "network", t_fetch, "web"),
        T("http_get_json", "GET a URL and return its JSON.", _p(url="URL"), ["url"], "network", t_http_json, "web"),
        T("wiki_search", "Search Wikipedia only (prefer web_search).", _p(query="query"), ["query"], "network", t_wiki, "web"),
        # Alpha's own browser (a real Edge/Chrome it drives; the person can watch it)
        T("web_search", "Search the web in Alpha's browser; returns titles, links and snippets.", _p(query="what to search for"), ["query"], "network", t_pilot_search, "web", core=True),
        T("browse", "Open a page in Alpha's browser and read it (links and fields are numbered for browser_click / browser_type).", _p(url="URL, or words to search"), ["url"], "network", t_pilot_open, "web", core=True),
        T("browser_click", "Click a link or button in Alpha's browser: its [number] from the page, its text, or a CSS selector.", _p(target="number, text or selector"), ["target"], "network", t_pilot_click, "web", core=True),
        T("browser_type", "Type into a field in Alpha's browser (its [number] or a selector); submit=true presses Enter.", _p(target="number or selector", text="what to type", submit=B), ["target", "text"], "network", t_pilot_type, "web", core=True),
        T("browser_read", "Read the page Alpha's browser has open now.", {}, [], "network", lambda ctx: _pilot().read(), "web"),
        T("browser_scroll", "Scroll the page in Alpha's browser down (or up) and read it.", _p(up=B), [], "network", lambda ctx, up=False: _pilot().scroll(not up), "web"),
        T("browser_back", "Go back a page in Alpha's browser.", {}, [], "network", lambda ctx: _pilot().back(), "web"),
        T("browser_js", "Run a JavaScript expression in the page Alpha's browser has open; returns its value.", _p(expression="JS expression"), ["expression"], "network", t_pilot_js, "web"),
        T("view_image", "Look at an image file (a screenshot, a diagram, a UI mockup, a photo). You see it on your next step.",
          _p(path="the image file, in the repo or an absolute path"), ["path"], "read", t_view_image, "files", target="path"),
        T("browser_look", "Look at the page in Alpha's browser as an image (layout, charts, what text extraction misses).",
          {}, [], "read", t_pilot_look, "web"),
        T("browser_screenshot", "Save a screenshot of Alpha's browser into the repo.", _p(path="where to save the .png"), ["path"], "edit", t_pilot_shot, "web", target="path"),
        # Alpha's own instruments (cognitive tools)
        T("ask_user", "Ask the person a question. Use only when the answer changes what you do and you cannot find it in the repo.", _p(question="the question", why="why it matters"), ["question"], "read", _hook("ask_user"), "alpha", core=True),
        T("recall", "Recall what Alpha knows about this project (decisions, constraints, past episodes).", _p(query="what to recall"), ["query"], "read", _hook("recall"), "alpha", core=True),
        T("note_decision", "Record a decision and why, so Alpha keeps it.", _p(decision="the decision", why="why"), ["decision"], "read", _hook("note_decision"), "alpha"),
        T("note_constraint", "Record a project constraint Alpha must keep.", _p(constraint="the constraint"), ["constraint"], "read", _hook("note_constraint"), "alpha"),
        T("knowledge", "Ask the project's typed knowledge (no model call): what a module/class/function is and where, "
          "what depends on it, its tests, callers, callees, members; or list a type (Module, Class, Test, Dependency).",
          _p(name="a file path, class or function name, or a type for ask=list",
             ask="about | dependents | dependencies | tests | callers | callees | members | list | check"),
          ["name"], "read", _hook("knowledge"), "alpha", core=True),
        T("code_search", "Find code by meaning, not by exact text: 'where do we retry failed requests'. Ranks the project's "
          "classes and functions by similarity (an embedding model, no LLM call).", _p(query="what the code does"),
          ["query"], "read", _hook("code_search"), "alpha", core=True),
        T("predict_effects", "Predict which files and tests a change to a file will affect.", _p(path="file you will change"), ["path"], "read", _hook("predict_effects"), "alpha", core=True),
        T("ask_for_picture", "Ask the person for a picture you need to see: a screenshot of their screen or a window, or a camera photo (a whiteboard, a device, a sketch). They choose what to send; you see it on your next step.",
          _p(kind="screenshot or camera", why="what you need to see and why"), ["why"], "read", _hook("ask_for_picture"), "alpha"),
        T("recall_output", "Read again a tool result that was saved to keep the context small (its stub names the id).", _p(id="the saved id, e.g. o12"), ["id"], "read", _hook("recall_output"), "alpha", core=True),
        T("use_skill", "Load a skill's full instructions (see the skills list) and follow them.", _p(name="skill name"), ["name"], "read", _hook("use_skill"), "alpha", core=True),
        T("read_skill_file", "Read a supporting file that a skill names.", _p(skill="skill name", file="file path inside the skill"), ["skill", "file"], "read", _hook("read_skill_file"), "alpha"),
        T("check_criteria", "Run the objective's done-when checks.", {}, [], "run", _hook("check_criteria"), "alpha"),
        T("start_job", "Start real work on the person's project (changing files, running commands, installing). Use it when "
          "the person asks for a change; answer questions yourself without it.", _p(objective="the work, in one or two sentences"),
          ["objective"], "read", _hook("start_job"), "alpha"),
        T("delegate", "Give an objective to one of Alpha's agents (see list_agents).", _p(agent="agent id", objective="what to do"), ["agent", "objective"], "read", _hook("delegate"), "alpha"),
        T("spawn_subagent", "Deploy a subagent for a self-contained piece of work.", _p(objective="what to do", tools="comma-separated tool names"), ["objective"], "read", _hook("spawn_subagent"), "alpha"),
        T("deploy_agent", "Send one of your agents (see list_agents) to do a job in the background and keep working; returns its run id. "
          "An agent that edits works in its own git worktree and its change is merged back when it finishes. "
          "`after`: run ids it must wait for (build a task graph).",
          _p(agent="agent id or role", objective="the job", after="comma-separated run ids to wait for (optional)"), ["agent", "objective"], "read", _hook("deploy_agent"), "alpha"),
        T("agent_status", "How your deployed agents are doing: state, step and latest output (all, or one run id).", _p(id="run id (blank: all)"), [], "read", _hook("agent_status"), "alpha"),
        T("wait_agent", "Wait for a deployed agent (or all running ones) to finish, up to some seconds, and read its report.", _p(id="run id (blank: all running)", seconds="most seconds to wait"), [], "read", _hook("wait_agent"), "alpha"),
        T("stop_agent", "Stop a deployed agent by its run id.", _p(id="run id"), ["id"], "read", _hook("stop_agent"), "alpha"),
        T("list_agents", "Alpha's preset and custom agents.", {}, [], "read", _hook("list_agents"), "alpha"),
    ]
    tools.append(T("tool_search", "Find more tools by what they do and load them for this task.", _p(query="what you need"),
                   ["query"], "read", lambda ctx, query: "", "alpha", core=True))
    return tools


CATALOG: list[Tool] = _catalog()
BY_NAME: dict[str, Tool] = {t.name: t for t in CATALOG}
CORE = [t.name for t in CATALOG if t.core]
TOOL_SPECS = [BY_NAME[n].spec() for n in ("read_file", "write_file", "list_files", "run_tests")]


class ToolBox:
    """The tools a task can use: the core set plus whatever tool_search loaded,
    plus any MCP tools registered for the session."""

    def __init__(self, ctx: ToolContext, allowed: list[str] | None = None, extra: list[Tool] | None = None):
        self.ctx = ctx
        self.tools = dict(BY_NAME)
        for t in extra or []:
            self.tools[t.name] = t
        self.allowed = set(allowed) if allowed is not None else None
        self.loaded = [n for n in CORE if self._ok(n)]
        self.calls = 0
        self.errors = 0

    def _ok(self, name: str) -> bool:
        return name in self.tools and (self.allowed is None or name in self.allowed or name == "tool_search")

    def specs(self) -> list[dict]:
        return [self.tools[n].spec() for n in self.loaded]

    def search(self, query: str) -> list[Tool]:
        words = set(re.findall(r"[a-z]+", query.lower()))
        scored = []
        for t in self.tools.values():
            if not self._ok(t.name):
                continue
            hay = set(re.findall(r"[a-z]+", (t.name.replace("_", " ") + " " + t.description + " " + t.group).lower()))
            s = len(words & hay)
            if s:
                scored.append((s, t.name))
        return [self.tools[n] for _, n in sorted(scored, reverse=True)[:SEARCH_RESULTS]]

    def dispatch(self, call: ToolCall) -> str:
        self.calls += 1
        out = self._dispatch(call)
        if out.startswith("error:"):
            self.errors += 1
        return out

    def _dispatch(self, call: ToolCall) -> str:
        if call.error:
            return f"error: {call.error}"
        tool = self.tools.get(call.name)
        if tool is None or not self._ok(call.name):
            return f"error: unknown tool {call.name}"
        if call.name == "tool_search":
            found = self.search(str(call.arguments.get("query", "")))
            for t in found:
                if t.name not in self.loaded:
                    self.loaded.append(t.name)
            return ("loaded: " + ", ".join(f"{t.name} ({t.description})" for t in found)) if found else "no matching tools"
        missing = [r for r in tool.required if r not in call.arguments]
        if missing:
            return f"error: missing {', '.join(missing)}"
        try:
            target = ""
            if tool.target and call.arguments.get(tool.target):
                target = str(self.ctx.ws.path(str(call.arguments[tool.target])))
            elif tool.perm in ("edit", "run", "read") and tool.group not in ("alpha", "web"):
                target = str(self.ctx.ws.root)
            command = str(call.arguments.get("command", "") or call.arguments.get("url", "")) or call.name
            d = self.ctx.gate.check(call.name, tool.perm, target, command)
            if d.verdict == "deny":
                return f"error: not allowed: {d.reason}"
            if d.verdict == "ask":
                req = self.ctx.gate.pending.get(d.ask_id)
                if self.ctx.ask is None or req is None:
                    return f"error: needs the person's permission ({d.ask_id})"
                if not self.ctx.gate.answer(d.ask_id, self.ctx.ask(req)):
                    return "error: the person said no"
            args = {k: v for k, v in call.arguments.items() if k in tool.params}
            return str(tool.fn(self.ctx, **args))
        except OutsideWorkspace as e:
            return f"error: {e}"
        except FileNotFoundError:
            return "error: no such file"
        except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
            return f"error: {e}"
