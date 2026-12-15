"""Starting programs the same way on every machine.

Two things break process launches in the packaged app on Windows:
- `sys.executable` is the sidecar itself (AlphaVectis.exe), not a Python, so `[sys.executable, "-m", "pytest"]`
  starts a second Alpha instead of pytest.
- `npx`, `npm`, `uvx` and friends are `.cmd` shims, which `subprocess` cannot find by bare name ([WinError 2]).

`python_argv()` gives a real Python and `resolve_argv()` turns a bare program name into the file to run, or raises
`Missing` with how to install it."""
from __future__ import annotations

import os
import shutil
import sys

PYTHON = "python"          # write this as argv[0]; resolve_argv swaps in a real interpreter

INSTALL_HINTS = {
    "npx": "Node.js (https://nodejs.org) — it brings npm and npx",
    "npm": "Node.js (https://nodejs.org)",
    "node": "Node.js (https://nodejs.org)",
    "uvx": "uv (https://docs.astral.sh/uv/ — `pip install uv` or `winget install astral-sh.uv`)",
    "uv": "uv (https://docs.astral.sh/uv/)",
    "git": "Git (https://git-scm.com)",
    "gh": "the GitHub CLI (https://cli.github.com)",
    "docker": "Docker Desktop (https://www.docker.com/products/docker-desktop)",
    "python": "Python 3 (https://www.python.org/downloads/) — tick 'Add python.exe to PATH'",
    "cargo": "Rust (https://rustup.rs)",
    "go": "Go (https://go.dev/dl/)",
}


class Missing(FileNotFoundError):
    """A program is not installed (or not on PATH)."""

    def __init__(self, name: str):
        self.name = name
        hint = INSTALL_HINTS.get(name.lower().removesuffix(".exe").removesuffix(".cmd"))
        super().__init__(f"{name} is not installed or not on PATH" + (f"; install {hint}" if hint else ""))


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def python_argv() -> list[str]:
    """A Python interpreter to run tools with. In development that is this one; in the packaged app it is the
    person's own Python (python, python3, or the py launcher)."""
    if not frozen():
        return [sys.executable]
    for name in ("python", "python3"):
        p = shutil.which(name)
        if p and "WindowsApps" not in p:              # the Store stub opens the Store instead of running
            return [p]
    p = shutil.which("py")
    if p:
        return [p, "-3"]
    raise Missing("python")


def resolve_argv(argv: list[str]) -> list[str]:
    """argv with its program resolved: PYTHON becomes a real interpreter, and a bare name (npx) becomes the
    full path of what PATH finds (npx.cmd), so Windows can start it."""
    if not argv:
        return argv
    head, rest = argv[0], list(argv[1:])
    if head in (PYTHON, sys.executable) and (head == PYTHON or frozen()):
        return python_argv() + rest
    if os.path.isabs(head) or os.sep in head or (os.altsep and os.altsep in head):
        return [head, *rest]
    found = shutil.which(head)
    if found is None:
        raise Missing(head)
    return [found, *rest]


# ---- process trees ------------------------------------------------------------------------------------------
# A shell command, a dev server or an MCP server usually starts children of its own (cmd.exe -> npm -> node).
# Killing only the direct child leaves those running, so every launch here starts a new process group and every
# stop takes the whole tree down.

def group_kwargs() -> dict:
    """Popen keyword arguments that put the child in its own process group (killable as a tree)."""
    import subprocess
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {"start_new_session": True}


def kill_tree(proc, timeout: float = 5.0) -> None:
    """Stop a process and everything it started. Never raises."""
    import signal
    import subprocess
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
    except Exception:
        pass
    try:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=timeout)
    except Exception:
        pass


def run_cancellable(argv, cwd=None, timeout: float = 120.0, env=None, shell: bool = False, cancel=None):
    """subprocess.run that also stops when `cancel` (a threading.Event) is set, and kills the whole process tree on
    a timeout or a cancel. Returns (returncode, stdout, stderr, timed_out, cancelled)."""
    import subprocess
    import time
    p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace", env=env, shell=shell, **group_kwargs())
    end = time.monotonic() + float(timeout)
    out_parts: list[str] = []
    err_parts: list[str] = []
    while True:
        try:
            o, e = p.communicate(timeout=0.25)
            out_parts.append(o or "")
            err_parts.append(e or "")
            return p.returncode, "".join(out_parts), "".join(err_parts), False, False
        except subprocess.TimeoutExpired:
            pass
        stopped = cancel is not None and cancel.is_set()
        if stopped or time.monotonic() > end:
            kill_tree(p)
            try:
                o, e = p.communicate(timeout=2)
            except Exception:
                o, e = "", ""
            return p.returncode, (o or ""), (e or ""), not stopped, stopped
