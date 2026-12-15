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
import time
from dataclasses import dataclass, field
from typing import Callable

from Core.config import setting

from .cortex import ToolCall
from .permissions import AskRequest, PermissionGate
from .procs import PYTHON, Missing, resolve_argv
from .workspace import (READ_MAX_CHARS, SKIP_DIRS, SNAPSHOT_MAX_BYTES, SNAPSHOT_MAX_FILES,  # noqa: F401  (re-exported)
                        TEST_TIMEOUT_S, OutsideWorkspace, TestRun, Workspace, _junit, _rm, _text)

CMD_TIMEOUT_S = setting("HERZIAN_CMD_TIMEOUT_S", 120.0, "Seconds a shell command may take before it is killed.")
OUTPUT_MAX_CHARS = setting("HERZIAN_OUTPUT_MAX_CHARS", 4000, "Characters of command output a tool returns.")
GREP_MAX_HITS = setting("HERZIAN_GREP_MAX_HITS", 80, "Matches a search returns at most.")
FETCH_MAX_CHARS = setting("HERZIAN_FETCH_MAX_CHARS", 12000, "Characters of a fetched web page a tool returns.")
SEARCH_RESULTS = setting("HERZIAN_TOOL_SEARCH_RESULTS", 8, "Tools tool_search returns at most.")
SEARCH_SEMANTIC_WEIGHT = setting("HERZIAN_TOOL_SEARCH_SEMANTIC_WEIGHT", 6.0,
                                 "Weight of meaning (embedding similarity) beside word matches in tool discovery.")
SEARCH_SEMANTIC_MIN = setting("HERZIAN_TOOL_SEARCH_SEMANTIC_MIN", 0.35, "Least embedding similarity for a tool to count as a match by meaning.")
STRICT_ARGS = setting("HERZIAN_TOOL_STRICT_ARGS", True, "Refuse a tool call with arguments the tool does not take or of the wrong type (off: drop them).")
FETCH_PRIVATE = setting("HERZIAN_FETCH_PRIVATE", False, "Let the web tools reach loopback, private, link-local and cloud-metadata addresses.")
FETCH_MAX_REDIRECTS = setting("HERZIAN_FETCH_MAX_REDIRECTS", 5, "Redirects a web fetch follows, each one checked again.")

log = __import__("logging").getLogger("alpha.code.tools")


class Output(str):
    """A tool's text for the model, carrying the harness's own record of how it went: whether it succeeded and the
    process exit code. The harness reads these fields; it never infers success from the text."""
    ok: bool = True
    exit_code: int | None = None
    timed_out: bool = False
    cancelled: bool = False

    def __new__(cls, text: str, ok: bool = True, exit_code: int | None = None, timed_out: bool = False,
                cancelled: bool = False):
        o = super().__new__(cls, text)
        o.ok, o.exit_code, o.timed_out, o.cancelled = ok, exit_code, timed_out, cancelled
        return o


_EXIT_RE = re.compile(r"^exit (-?\d+)\b")


def tool_ok(out) -> bool:
    """Whether a tool call succeeded: the structured field when the tool gave one, else an "error:" text or a
    non-zero "exit N" header (a tool that built its text from a command's output) is a failure."""
    if isinstance(out, Output):
        return out.ok
    s = str(out or "").lstrip()
    if s.startswith("error:"):
        return False
    m = _EXIT_RE.match(s)
    return not (m and int(m.group(1)) != 0)


@dataclass
class ToolResult:
    """One tool call, as the harness records it."""
    name: str
    success: bool
    output: str
    exit_code: int | None = None
    timed_out: bool = False
    cancelled: bool = False
    duration_ms: int = 0
    error: str | None = None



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
    cancel: object = None                                # a threading.Event: set, and running commands are killed


S = {"type": "string"}
I = {"type": "integer"}
B = {"type": "boolean"}


def _p(**kw) -> dict:
    return {k: (dict(v) if isinstance(v, dict) else {"type": "string", "description": v}) for k, v in kw.items()}


def _run(ctx: ToolContext, argv, timeout: float = CMD_TIMEOUT_S, shell: bool = False) -> str:
    from .procs import run_cancellable
    try:
        if not shell:
            argv = resolve_argv(list(argv))
    except Missing as e:
        return Output(f"error: {e}", ok=False)
    try:
        code, so, se, timed_out, cancelled = run_cancellable(argv, cwd=ctx.ws.root, timeout=timeout, shell=shell,
                                                             env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                                                             cancel=getattr(ctx, "cancel", None))
    except FileNotFoundError as e:
        return Output(f"error: {e.filename or argv[0]} is not installed", ok=False)
    out = (so or "") + (("\n" + se) if se else "")
    out = out if len(out) <= OUTPUT_MAX_CHARS else "[... earlier output cut]\n" + out[-OUTPUT_MAX_CHARS:]
    if cancelled:
        return Output(f"error: stopped\n{out}".rstrip(), ok=False, exit_code=code, cancelled=True)
    if timed_out:
        return Output(f"error: timed out after {timeout:.0f}s (the process tree was killed)\n{out}".rstrip(), ok=False,
                      exit_code=code, timed_out=True)
    return Output(f"exit {code}\n{out}".rstrip(), ok=code == 0, exit_code=code)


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
    if folder and ctx.ws.outside(folder):              # a folder elsewhere on the computer
        return "\n".join(ctx.ws.list_dir(folder)) or "(no files)"
    files = ctx.ws.list_files()
    if folder:
        f = folder.strip("/").rstrip("/") + "/"
        files = [x for x in files if x.startswith(f)]
    return "\n".join(files) or "(no files)"


def t_glob(ctx, pattern):
    return "\n".join(r for r in ctx.ws.list_files() if fnmatch.fnmatch(r, pattern)) or "(no match)"


def t_grep(ctx, pattern, glob="*", ignore_case=False, folder=""):
    try:
        rx = re.compile(pattern, re.I if ignore_case else 0)
    except re.error as e:
        return f"error: bad pattern: {e}"
    hits = []
    if folder and ctx.ws.outside(folder):
        def _elsewhere():
            for f in ctx.ws.list_dir(folder):
                if fnmatch.fnmatch(os.path.basename(f), glob or "*"):
                    try:
                        with open(f, encoding="utf-8", errors="strict") as fh:
                            yield f, fh.read()
                    except (UnicodeDecodeError, OSError):
                        continue
        files = _elsewhere()
    else:
        files = _walk_text(ctx, glob)
    for rel, text in files:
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
    run = ctx.ws.run_tests(target=target or "tests", cancel=getattr(ctx, "cancel", None))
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
    """OS, Python and CPUs; with Settings > Capabilities > Bridge: read hardware on, also memory, disks and GPUs."""
    import platform
    out = {"os": platform.platform(), "python": sys.version.split()[0], "cpus": os.cpu_count()}
    if ctx.hooks.get("hardware", False):
        try:
            from ..server import sysinfo
            out.update({"cpu": sysinfo.cpu_name(), "memory": sysinfo.memory(), "disks": sysinfo.disks(), "gpus": sysinfo.gpus()})
        except Exception as e:                       # a probe failed: the basics still answer
            out["hardware_error"] = str(e)[:200]
    return json.dumps(out)


def t_bg_start(ctx, command, name="server"):
    import collections
    import threading
    from .procs import group_kwargs
    old = ctx.background.get(name)
    if old is not None and old.poll() is None:
        return f"error: a background process named {name} is already running (pid {old.pid}); stop it or pick another name"
    p = subprocess.Popen(command, cwd=ctx.ws.root, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, **group_kwargs())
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
    from .procs import kill_tree
    p = ctx.background.pop(name, None)
    if p is None:
        return f"error: no background process {name}"
    kill_tree(p)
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

def public_url(url: str) -> str | None:
    """Why a URL must not be fetched (None when it may): only http(s), and, unless HERZIAN_FETCH_PRIVATE, never a
    host that resolves to a loopback, private, link-local, reserved or cloud-metadata address (SSRF)."""
    import ipaddress
    import socket
    from urllib.parse import urlparse
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return "only http(s) URLs"
    host = urlparse(url).hostname
    if not host:
        return "the URL has no host"
    if FETCH_PRIVATE:
        return None
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, OSError) as e:
        return f"cannot resolve {host}: {e}"
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            continue
        if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return f"{host} is a local or private address ({ip}); the web tools only reach public sites"
    return None


def _get_public(url: str, timeout: float = 30):
    """GET that checks the address of the URL and of every redirect before following it."""
    import httpx
    from urllib.parse import urljoin
    for _ in range(int(FETCH_MAX_REDIRECTS) + 1):
        bad = public_url(url)
        if bad:
            raise ValueError(bad)
        r = httpx.get(url, timeout=timeout, follow_redirects=False)
        if r.is_redirect and r.headers.get("location"):
            url = urljoin(str(r.url), r.headers["location"])
            continue
        return r
    raise ValueError(f"more than {int(FETCH_MAX_REDIRECTS)} redirects")


def t_fetch(ctx, url):
    import httpx
    if not url.startswith(("http://", "https://")):
        return "error: only http(s) URLs"
    try:
        r = _get_public(url)
    except (httpx.HTTPError, ValueError) as e:
        return f"error: {e}"
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", r.text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return f"status {r.status_code}\n{text[:FETCH_MAX_CHARS]}"


def t_http_json(ctx, url):
    try:
        return json.dumps(_get_public(url).json(), indent=2)[:READ_MAX_CHARS]
    except Exception as e:
        return f"error: {e}"


def _pilot():
    from Core.paths import state_dir
    from .pilot import Pilot
    return Pilot.get(os.environ.get("HERZIAN_HOME") or os.path.join(state_dir(), "alpha_code"))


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
        T("read_file", "Read a file (optionally lines start..end): a path in the project, or an absolute path anywhere on this computer.", _p(path="path in the project, or an absolute path (C:/..., ~/...)", start=I, end=I), ["path"], "read", t_read, core=True, target="path"),
        T("write_file", "Create or overwrite a file: in the project, or anywhere by absolute path.", _p(path="path in the project, or an absolute path", content="the whole new file"), ["path", "content"], "edit", t_write, core=True, target="path"),
        T("edit_file", "Replace exact text in a file (old -> new).", _p(path="path", old="exact text to replace", new="replacement", all=B), ["path", "old", "new"], "edit", t_edit, core=True, target="path"),
        T("append_file", "Append text to the end of a file.", _p(path="path", content="text"), ["path", "content"], "edit", t_append, target="path"),
        T("list_files", "List the project's files, or any folder's (give an absolute path for one outside the project).", _p(folder="folder in the project, or an absolute path"), [], "read", t_list, core=True, target="folder"),
        T("glob", "List files matching a glob pattern, e.g. src/**/*.py.", _p(pattern="glob"), ["pattern"], "read", t_glob, core=True),
        T("grep", "Search file contents with a regular expression, in the project or in any folder.", _p(pattern="regex", glob="file glob", ignore_case=B, folder="an absolute folder to search instead of the project (optional)"), ["pattern"], "read", t_grep, core=True, target="folder"),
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
        T("system_info", "OS, Python version and CPU count (plus memory, disks and GPUs when the person allows reading hardware).", {}, [], "read", t_sysinfo, "shell"),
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
          "what depends on it, its tests, callers, callees, members; or list a type (Module, Class, Test, Dependency); "
          "who_can a capability (summarize, describe_image, 3d...) among Herzian's own models and tools; what it has learned.",
          _p(name="a file path, class or function name, a type for ask=list, or a capability for ask=who_can",
             ask="about | dependents | dependencies | tests | callers | callees | members | list | check | who_can | learned"),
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
        T("delegate", "Give an objective to one of Alpha's agents (see list_agents) and wait a while for its report; if it takes longer you get its run id and keep working.", _p(agent="agent id", objective="what to do"), ["agent", "objective"], "read", _hook("delegate"), "alpha"),
        T("spawn_subagent", "Deploy a subagent for a self-contained piece of work.", _p(objective="what to do", tools="comma-separated tool names"), ["objective"], "read", _hook("spawn_subagent"), "alpha"),
        T("deploy_agent", "Send one of your agents (see list_agents) to do a job in the background and keep working; returns its run id. "
          "An agent that edits works in its own git worktree and its change is merged back when it finishes. "
          "`after`: run ids it must wait for (build a task graph).",
          _p(agent="agent id or role", objective="the job", after="comma-separated run ids to wait for (optional)"), ["agent", "objective"], "read", _hook("deploy_agent"), "alpha", core=True),
        T("agent_status", "How your deployed agents are doing: state, step and latest output (all, or one run id).", _p(id="run id (blank: all)"), [], "read", _hook("agent_status"), "alpha"),
        T("wait_agent", "Wait for a deployed agent (or all running ones) to finish, up to some seconds, and read its report.", _p(id="run id (blank: all running)", seconds="most seconds to wait"), [], "read", _hook("wait_agent"), "alpha", core=True),
        T("stop_agent", "Stop a deployed agent by its run id.", _p(id="run id"), ["id"], "read", _hook("stop_agent"), "alpha"),
        T("list_agents", "Alpha's preset and custom agents with their track records; give the objective to rank them for that kind of job.", _p(objective="the job you want done (optional)"), [], "read", _hook("list_agents"), "alpha"),
        T("task_graph", "Every agent job this run: who, what it waits for, its state, and whether its change was checked and merged.", {}, [], "read", _hook("task_graph"), "alpha"),
    ]
    tools += [
        T("read_attachment", "Read one part of a large attached document (its message names the attachment id and outline).",
          _p(id="attachment id, e.g. a1b2c3", part=I), ["id"], "read", _hook("read_attachment"), "alpha"),
        T("search_attachment", "Find the parts of a large attached document that are about something.",
          _p(id="attachment id", query="what you are looking for"), ["id", "query"], "read", _hook("search_attachment"), "alpha"),
        T("describe_image", "Have the vision specialist look at an image file and describe it or answer a question about it "
          "(for when you cannot see images yourself).", _p(path="image file", question="what to look for (optional)"),
          ["path"], "read", t_describe_image, "alpha"),
        T("compare_images", "Compare two images (e.g. a screenshot of your page against a reference design): how much they "
          "differ, where, and a diff image you can view.", _p(a="first image path", b="second image path"),
          ["a", "b"], "read", t_compare_images, "files"),
        T("call_tool", "Call any tool by its exact name with its arguments as a JSON object: for tools tool_search found "
          "(MCP servers, environments, forged tools) that are not in your list.",
          _p(name="the tool's exact name", arguments="JSON object of its arguments"), ["name"], "read", lambda ctx, **a: "", "alpha", core=True),
    ]
    tools.append(T("capability_search", "Find capabilities by the outcome you need and load them. Your tool list is a "
                   "shortlist of what Herzian has; query 'all' lists everything by group with its state.",
                   _p(need="the outcome you need, or 'all'"), ["need"], "read", lambda ctx, need: "", "alpha", core=True))
    tools.append(T("capability", "Inspect a capability (its arguments, needs and limits), check its status, load it, request "
                   "it when it is not usable now (a disconnected server, a missing app, a permission), or create one nothing "
                   "provides (combines existing tools, else the Forge: tested in a sandbox, reviewed by the person).",
                   {"action": {"type": "string", "enum": ["inspect", "status", "load", "request", "create"]},
                    "name": {"type": "string", "description": "tool name, specialist:<role>, agent:<id> or mcp:<server>; "
                                                              "for create, what the new capability should do"},
                    "why": {"type": "string", "description": "what it is for (request and create)"}},
                   ["action"], "read", lambda ctx, **a: "", "alpha", core=True))
    # the earlier name of capability_search: a model that learned it still finds what it needs
    tools.append(T("tool_search", "Find more tools by what they do and load them (same as capability_search).",
                   _p(query="what you need, or 'all'"), ["query"], "read", lambda ctx, query: "", "alpha"))
    tools.append(T("transcribe_audio", "Turn speech in an audio file (mp3, wav, m4a, ...) into text with the speech "
                   "recognition model.", _p(path="audio file"), ["path"], "read", _hook("transcribe"), "alpha", target="path"))
    return tools


def _image_path(ctx, path: str):
    import os as _os
    from pathlib import Path as _P
    try:
        p = ctx.ws.path(path)
    except Exception:
        p = None
    if (p is None or not p.is_file()) and _os.path.isabs(str(path)) and _os.path.isfile(str(path)):
        p = _P(str(path))
    if p is None or not p.is_file():
        raise FileNotFoundError(path)
    return p


def t_describe_image(ctx, path, question=""):
    """The vision specialist's description of an image file, or why there is none (never a guess)."""
    p = _image_path(ctx, path)
    see = ctx.hooks.get("see")
    if see is None:
        return "error: no vision specialist is set up in this session"
    from .attachments import image_part
    o = see(image_part(str(p))["image_url"]["url"], str(question or ""))
    if getattr(o, "ok", False):
        return f"{p.name}, as the vision specialist sees it: {o.value}"
    return f"error: the vision specialist could not look at {p.name}: {getattr(o, 'error', '') or 'no answer'}"


def t_compare_images(ctx, a, b):
    """How two images differ: share of pixels that differ, the mean difference, the region, and a diff image."""
    pa, pb = _image_path(ctx, a), _image_path(ctx, b)
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return "error: comparing images needs Pillow (pip install pillow)"
    ia, ib = Image.open(pa).convert("RGB"), Image.open(pb).convert("RGB")
    size = (min(ia.width, ib.width, 1600), min(ia.height, ib.height, 1600))
    if ia.size != ib.size:
        note = f"sizes differ ({ia.width}x{ia.height} vs {ib.width}x{ib.height}); both scaled to {size[0]}x{size[1]} to compare. "
    else:
        note = ""
    ia, ib = ia.resize(size), ib.resize(size)
    diff = ImageChops.difference(ia, ib)
    gray = diff.convert("L")
    hist = gray.histogram()
    total = max(1, size[0] * size[1])
    differ = sum(hist[24:]) / total                     # pixels visibly different
    mean = sum(i * n for i, n in enumerate(hist)) / total / 255
    box = gray.point(lambda v: 255 if v >= 24 else 0).getbbox()
    import tempfile, os as _os, time as _t
    out = _os.path.join(tempfile.gettempdir(), "alpha_code_shots", f"diff-{int(_t.time() * 1000)}.png")
    _os.makedirs(_os.path.dirname(out), exist_ok=True)
    Image.blend(ib, diff.point(lambda v: min(255, v * 4)), 0.6).save(out)
    where = f"the differences lie within x {box[0]}-{box[2]}, y {box[1]}-{box[3]}" if box else "no visible differences"
    return (f"{note}{differ:.1%} of pixels differ visibly (mean difference {mean:.1%}); {where}. "
            f"Diff image (view_image it): {out}")


_STOP = {"a", "an", "the", "to", "of", "in", "on", "for", "and", "or", "my", "i", "me", "is", "it", "this", "that",
         "with", "what", "why", "how", "need", "want", "can", "do", "does", "find", "tool", "tools", "use", "some"}
_SUFFIXES = ("ations", "ation", "ings", "ing", "ies", "ers", "er", "ed", "es", "s")
# What a need usually takes, in the words tools are described with.
_SYNONYMS = {
    "slow": ["profil", "benchmark", "perform", "time"], "fast": ["profil", "benchmark", "perform"],
    "memory": ["profil", "process", "perform"], "leak": ["profil", "memory", "process"], "cpu": ["profil", "process", "sysinfo"],
    "perform": ["profil", "benchmark"], "speed": ["profil", "benchmark"],
    "search": ["grep", "find", "glob"], "look": ["grep", "find", "read"], "where": ["grep", "find", "symbol", "referenc"],
    "defin": ["symbol", "outline"], "call": ["referenc", "symbol"], "usag": ["referenc", "grep"],
    "depend": ["requirement", "package", "pip", "npm"], "packag": ["depend", "pip", "npm", "install"],
    "lint": ["ruff", "eslint", "mypy", "style"], "type": ["mypy", "tsc"], "format": ["ruff", "black", "prettier", "style"],
    "test": ["pytest", "run"], "fail": ["test", "log", "error"], "error": ["log", "test", "fail"], "crash": ["log", "error"],
    "commit": ["git"], "branch": ["git"], "histori": ["git", "log", "blame"], "chang": ["diff", "git"],
    "web": ["fetch", "brows", "http"], "internet": ["fetch", "brows", "web"], "url": ["fetch", "http", "brows"],
    "server": ["background", "process", "start"], "process": ["background", "server"],
    "json": ["data"], "yaml": ["data"], "csv": ["data"], "config": ["json", "yaml", "toml", "env"],
    "doc": ["readme", "markdown"], "image": ["view", "screenshot"], "screen": ["screenshot", "view"],
}


def _stem(w: str) -> str:
    for suf in _SUFFIXES:
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _expand(words: set[str]) -> set[str]:
    out = set(words)
    for w in words:
        out.update(_SYNONYMS.get(w, ()))
    return out


CATALOG: list[Tool] = _catalog()
BY_NAME: dict[str, Tool] = {t.name: t for t in CATALOG}
CORE = [t.name for t in CATALOG if t.core]
_META = ("capability_search", "capability", "tool_search", "call_tool")   # the way to everything else: always reachable
TOOL_SPECS = [BY_NAME[n].spec() for n in ("read_file", "write_file", "list_files", "run_tests")]


RUNNING: dict[str, int] = {}                  # tool name -> calls in flight right now, across every job (the Tool Board)
_TOOL_VECS: dict[tuple, list[float]] = {}     # (embedder, tool name, description) -> vector, shared by every ToolBox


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
        self.last: ToolResult | None = None
        self.embed = None                                 # text -> vector: tool discovery by meaning (the session sets it)
        self.hci = None                                   # capabilities.CapabilityIntelligence (the session sets it)
        import threading
        self._count = threading.Lock()                    # reads of one reply may run at once

    def _ok(self, name: str) -> bool:
        return name in self.tools and (self.allowed is None or name in self.allowed or name in _META)

    def specs(self) -> list[dict]:
        out = []
        for n in self.loaded:
            s = self.tools[n].spec()
            if n in ("capability_search", "tool_search"):   # the live count: the list is a shortlist, never all of Herzian
                try:
                    s["function"]["description"] = self.capabilities().note()
                except Exception:
                    pass
            out.append(s)
        return out

    def capabilities(self):
        """The capability layer of this task (the session's, with every provider; else one over this box alone)."""
        if self.hci is None:
            from .capabilities import CapabilityIntelligence
            self.hci = CapabilityIntelligence(self)
        return self.hci

    def search(self, query: str, include_held: bool = False) -> list[Tool]:
        """Tools for what the query needs: words reduced to their stems and widened with what they usually mean
        (slow -> profile, benchmark; memory -> profile ...), a hit in a tool's name weighing more than one in its
        description, and words that appear in many tools weighing less than rare ones."""
        words = _expand({_stem(w) for w in re.findall(r"[a-z]+", query.lower()) if w not in _STOP})
        if not words:
            return []
        docs = {}
        for t in self.tools.values():
            if (not include_held and not self._ok(t.name)) or t.name in _META:
                continue
            name = {_stem(w) for w in re.findall(r"[a-z]+", t.name.replace("_", " ").lower())}
            body = {_stem(w) for w in re.findall(r"[a-z]+", (t.description + " " + t.group).lower())}
            docs[t.name] = (name, body)
        import math

        def hit(w: str, ws: set[str]) -> bool:          # profil ~ profile ~ profiling, perform ~ performance
            return w in ws or any(len(min(w, d, key=len)) >= 4 and (d.startswith(w) or w.startswith(d)) for d in ws)
        total = max(1, len(docs))
        df = {w: sum(1 for name, body in docs.values() if hit(w, name) or hit(w, body)) for w in words}
        sims = self._semantic(query, list(docs)) if self.embed is not None else {}
        scored = []
        for n, (name, body) in docs.items():
            s = 0.0
            for w in words:
                if df[w] and (hit(w, name) or hit(w, body)):
                    s += (3.0 if hit(w, name) else 1.0) * math.log(1 + total / df[w])
            sim = sims.get(n, 0.0)
            if sim >= float(SEARCH_SEMANTIC_MIN):
                s += float(SEARCH_SEMANTIC_WEIGHT) * sim
            if s > 0:
                scored.append((round(s, 6), n))
        return [self.tools[n] for _, n in sorted(scored, key=lambda x: (-x[0], x[1]))[:SEARCH_RESULTS]]

    def _semantic(self, query: str, names: list[str]) -> dict[str, float]:
        """Cosine of the query's meaning against each tool's (name and description), vectors cached per tool."""
        import math
        try:
            q = [float(x) for x in self.embed(query)]
        except Exception:
            return {}
        qn = math.sqrt(sum(x * x for x in q)) or 1.0
        out = {}
        for n in names:
            t = self.tools[n]
            key = (getattr(self.embed, "__qualname__", ""), t.name, t.description)
            v = _TOOL_VECS.get(key)
            if v is None:
                try:
                    v = [float(x) for x in self.embed(f"{t.name.replace('_', ' ')}: {t.description}")]
                except Exception:
                    return out
                _TOOL_VECS[key] = v
            if len(v) != len(q):
                continue
            vn = math.sqrt(sum(x * x for x in v)) or 1.0
            out[n] = sum(a * b for a, b in zip(q, v)) / (qn * vn)
        return out

    def dispatch(self, call: ToolCall) -> str:
        return self.run(call).output

    def run(self, call: ToolCall) -> ToolResult:
        """One call, recorded with its real outcome (success, exit code, timing) next to the text the model reads."""
        t0 = time.monotonic()
        with self._count:
            self.calls += 1
            RUNNING[call.name] = RUNNING.get(call.name, 0) + 1
        try:
            out = self._dispatch(call)
        finally:
            with self._count:
                RUNNING[call.name] = max(0, RUNNING.get(call.name, 1) - 1)
        ok = tool_ok(out)
        if not ok:
            with self._count:
                self.errors += 1
        res = ToolResult(call.name, ok, out if isinstance(out, Output) else Output(str(out), ok=ok),
                         getattr(out, "exit_code", None), getattr(out, "timed_out", False), getattr(out, "cancelled", False),
                         int((time.monotonic() - t0) * 1000), None if ok else str(out).splitlines()[0][:300] if out else "failed")
        self.last = res
        return res

    def _check_args(self, tool: Tool, args: dict) -> tuple[dict, str | None]:
        """The call's arguments checked against the tool's schema: unknown names, wrong types (an integer given as
        "5" is taken). Returns (clean args, error)."""
        if not isinstance(args, dict):
            return {}, "arguments must be an object"
        clean, unknown = {}, []
        for k, v in args.items():
            spec = tool.params.get(k)
            if spec is None:
                unknown.append(k)
                continue
            want = spec.get("type") if isinstance(spec, dict) else None
            if v is None:
                continue
            if want == "integer" and not isinstance(v, bool):
                if isinstance(v, str) and re.fullmatch(r"\s*-?\d+\s*", v):
                    v = int(v)
                elif isinstance(v, float) and v.is_integer():
                    v = int(v)
                elif not isinstance(v, int):
                    return {}, f"{k} must be an integer"
            elif want == "boolean" and not isinstance(v, bool):
                if isinstance(v, str) and v.strip().lower() in ("true", "false"):
                    v = v.strip().lower() == "true"
                else:
                    return {}, f"{k} must be true or false"
            elif want == "string" and not isinstance(v, str):
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    v = str(v)
                else:
                    return {}, f"{k} must be a string"
            if isinstance(spec, dict) and spec.get("enum") and v not in spec["enum"]:
                return {}, f"{k} must be one of {', '.join(map(str, spec['enum']))}"
            clean[k] = v
        if unknown and STRICT_ARGS:
            return {}, (f"{tool.name} does not take {', '.join(unknown)}; it takes "
                        f"{', '.join(tool.params) or 'no arguments'}")
        return clean, None

    def _dispatch(self, call: ToolCall) -> str:
        if call.error:
            return f"error: {call.error}"
        tool = self.tools.get(call.name)
        if tool is None or not self._ok(call.name):
            if tool is not None:                      # it exists: say why it cannot run here, not that it is unknown
                return f"error: {call.name} is held back in this mode; it opens when the work runs as a job (start_job)"
            near = ", ".join(t.name for t in self.search(call.name.replace("_", " "))[:4])
            return f"error: unknown tool {call.name}" + (f"; closest: {near}" if near else "") + \
                "; capability_search finds what Herzian has for the outcome you need"
        if call.name == "call_tool":                  # the tool adapter: any tool by name, for models with a short list
            inner = str(call.arguments.get("name", "")).strip()
            raw = call.arguments.get("arguments") or {}
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw) if raw.strip() else {}
                except ValueError:
                    return "error: arguments must be a JSON object"
            if inner in ("call_tool", "") or not isinstance(raw, dict):
                return "error: give a tool name and its arguments as a JSON object"
            if inner not in self.tools or not self._ok(inner):
                near = ", ".join(t.name for t in self.search(inner.replace("_", " "))[:5])
                return f"error: no tool {inner}" + (f"; did you mean: {near}" if near else "; use capability_search to find one")
            return self._dispatch(ToolCall(call.id, inner, raw))
        if call.name in ("capability_search", "tool_search"):
            return self.capabilities().search(str(call.arguments.get("need", call.arguments.get("query", ""))))
        if call.name == "capability":
            a = call.arguments
            return self.capabilities().act(str(a.get("action", "")), str(a.get("name", "")), str(a.get("why", "")))
        missing = [r for r in tool.required if r not in call.arguments]
        if missing:
            return f"error: missing {', '.join(missing)}"
        args, bad = self._check_args(tool, call.arguments)
        if bad:
            return f"error: bad arguments: {bad}"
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
            out = tool.fn(self.ctx, **args)
            return out if isinstance(out, Output) else str(out)
        except OutsideWorkspace as e:
            return f"error: {e}"
        except FileNotFoundError:
            return "error: no such file"
        except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
            return f"error: {e}"
        except Exception as e:                       # an instrument's bug is a failed call, never a crashed job
            log.exception("tool %s raised", call.name)
            why = str(e).strip().splitlines()[0][:300] if str(e).strip() else ""
            return f"error: {call.name} failed unexpectedly ({type(e).__name__}" + (f": {why})" if why else ")")
