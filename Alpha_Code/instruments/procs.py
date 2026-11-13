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
