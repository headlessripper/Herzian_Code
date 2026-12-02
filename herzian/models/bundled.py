"""The models that ship with Herzian Code, and the small servers that run them.

The installer carries (resources/models/):
    cactus/libcactus.dll, cactus/needle3.cact   Needle 3 for the chat-vs-work router (pinned engine + weights)
    LFM2.5-350M-Q8_0.gguf                        the chat specialist (summarize, review, extract)
    Qwen3-Embedding-0.6B-Q8_0.gguf               the embedding server (code search)

Needle 3 runs in-process through Cactus, pointed at the bundled files so nothing is fetched at run time.
The two GGUFs run on the bundled llama-server, on the CPU by default, so the GPU stays the cortex's.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
from urllib.parse import urlparse

from Core.config import setting
from Core.paths import MODELS_DIR

BUNDLED_DIR = setting("HERZIAN_BUNDLED_MODELS_DIR", "",
                      "Folder of the models that ship with Herzian ('' = the installer's resources/models, else the repo's models/).")
SPECIALISTS_AUTOSTART = setting("HERZIAN_SPECIALISTS_AUTOSTART", True,
                                "Start the bundled chat specialist and embedding servers with the backend when nothing answers on their ports.")
SPECIALIST_GPU_LAYERS = setting("HERZIAN_SPECIALIST_GPU_LAYERS", 0,
                                "Layers of the bundled specialist models put on the GPU (0 = CPU, leaving the GPU to the cortex).")
SPECIALIST_THREADS = setting("HERZIAN_SPECIALIST_THREADS", 4, "CPU threads each bundled specialist server may use.")

CACTUS_LIB = "libcactus.dll" if os.name == "nt" else "libcactus.dylib" if sys.platform == "darwin" else "libcactus.so"
NEEDLE = "needle3.cact"


def bundled_dir() -> str:
    if BUNDLED_DIR:
        return str(BUNDLED_DIR)
    if getattr(sys, "frozen", False):     # resources/sidecar/AlphaVectis/AlphaVectis.exe -> resources/models
        return os.path.normpath(os.path.join(os.path.dirname(sys.executable), "..", "..", "models"))
    return MODELS_DIR


def find(name: str) -> str:
    """A bundled model file by name: the bundle first, then the repo's models/. '' when absent."""
    if os.path.isabs(name):
        return name if os.path.isfile(name) else ""
    for d in (bundled_dir(), MODELS_DIR):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return ""


def use_bundled_cactus() -> bool:
    """Point Cactus at the bundled engine and Needle 3 weights (its own env overrides), so it never downloads.
    Settings the person made win. True when both files are bundled."""
    os.environ["CACTUS_TELEMETRY"] = "0"
    lib, weights = find(os.path.join("cactus", CACTUS_LIB)), find(os.path.join("cactus", NEEDLE))
    if lib:
        os.environ.setdefault("CACTUS_LIB_PATH", lib)
    if weights:
        os.environ.setdefault("CACTUS_NEEDLE_WEIGHTS", weights)
    return bool(lib and weights)


def _answers(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


class SpecialistServers:
    """The bundled chat specialist and embedding servers, started beside the backend and stopped with it."""

    def __init__(self, exe_candidates=None):
        self._exe = exe_candidates
        self.procs: dict[str, subprocess.Popen] = {}
        self.status: dict[str, str] = {}
        self._lock = threading.Lock()
        self._job = None

    def _exe_path(self) -> str:
        if self._exe is None:
            from ..server.runner import _bundled_exe
            self._exe = _bundled_exe()
        return next((p for p in self._exe if os.path.isfile(p)), "")

    def plan(self) -> list[tuple[str, list[str]]]:
        """(role, command) for each server that should start now."""
        from tools.specialist_server import EMBED_MODEL, SPECIALIST_MODEL, build_command
        from . import EMBED_URL, SPECIALIST_KEY, SPECIALIST_URL
        exe = self._exe_path()
        out = []
        for role, url, name in (("chat", SPECIALIST_URL, SPECIALIST_MODEL), ("embed", EMBED_URL, EMBED_MODEL)):
            u = urlparse(str(url or ""))
            if u.hostname not in ("127.0.0.1", "localhost") or not u.port:
                self.status[role] = "not local"
                continue
            if _answers(u.hostname, u.port):
                self.status[role] = f"already up on {u.port}"
                continue
            model = find(name)
            if not exe or not model:
                self.status[role] = "no llama-server" if not exe else f"no {name}"
                continue
            cmd = build_command(role, exe, model, int(SPECIALIST_GPU_LAYERS), SPECIALIST_KEY)
            cmd[cmd.index("--port") + 1] = str(u.port)
            out.append((role, cmd + ["-t", str(int(SPECIALIST_THREADS))]))
        return out

    def start(self) -> dict[str, str]:
        if not SPECIALISTS_AUTOSTART:
            return {"chat": "off", "embed": "off"}
        with self._lock:
            for role, cmd in self.plan():
                try:
                    flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
                    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
                    if self._job is None:
                        from ..server.runner import _Job
                        self._job = _Job()
                    self._job.add(p)                                   # they die with the backend, however it exits
                    self.procs[role] = p
                    self.status[role] = f"started (pid {p.pid})"
                except OSError as e:
                    self.status[role] = f"failed: {e}"
        return dict(self.status)

    def stop(self) -> None:
        with self._lock:
            for p in self.procs.values():
                try:
                    p.terminate()
                except OSError:
                    pass
            self.procs.clear()
