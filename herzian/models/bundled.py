"""The models Herzian Code runs itself, and the small servers that run them.

The installer carries (resources/models/):
    cactus/libcactus.dll, cactus/needle3.cact   Needle 3 for the chat-vs-work router (pinned engine + weights)
The first launch downloads, once, into the person's models folder (kept, reused, listed on the Models page):
    LFM2.5-350M-Q8_0.gguf                        the chat specialist (summarize, review, extract)
    Qwen3-Embedding-0.6B-Q8_0.gguf               the embedding server (code search)
    LFM2-VL-450M-Q8_0.gguf + its mmproj          the vision specialist (screenshots, photos, attached images)
    LFM2.5-1.2B-Thinking-Q4_K_M.gguf             the reasoning specialist (second opinions on hard questions)
Each download is pinned to a Hugging Face revision and checked against its sha256 before it is kept; an
interrupted one resumes. The boot screen shows the progress; Herzian boots when they are in place.

Needle 3 runs in-process through Cactus, pointed at the bundled files so nothing is fetched at run time.
The GGUFs run on the bundled llama-server, on the CPU by default, so the GPU stays the cortex's.
"""
from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

from Core.config import setting
from Core.paths import MODELS_DIR

BUNDLED_DIR = setting("HERZIAN_BUNDLED_MODELS_DIR", "",
                      "Folder of the models that ship with Herzian ('' = the installer's resources/models, else the repo's models/).")
SPECIALISTS_AUTOSTART = setting("HERZIAN_SPECIALISTS_AUTOSTART", True,
                                "Start the bundled chat specialist and embedding servers with the backend when nothing answers on their ports.")
SPECIALIST_GPU_LAYERS = setting("HERZIAN_SPECIALIST_GPU_LAYERS", 0,
                                "Layers of the bundled specialist models put on the GPU (0 = CPU, leaving the GPU to the cortex).")
SPECIALISTS_FETCH = setting("HERZIAN_SPECIALISTS_FETCH", True,
                             "Download a missing specialist model (pinned, checksummed) in the background and start it when it lands.")
SPECIALIST_THREADS = setting("HERZIAN_SPECIALIST_THREADS", 4, "CPU threads each bundled specialist server may use.")

FIRST_RUN_DOWNLOAD = setting("HERZIAN_FIRST_RUN_DOWNLOAD", "auto",
                             "Download the specialist models before the first boot: auto (installed app only), on, or off.")
MODEL_BASE_URL = setting("HERZIAN_MODEL_BASE_URL", "https://huggingface.co", "Where the first-run models are downloaded from.")
DOWNLOAD_TIMEOUT_S = setting("HERZIAN_DOWNLOAD_TIMEOUT_S", 30.0, "Seconds a first-run model download may wait on the network.")
DOWNLOAD_RETRIES = setting("HERZIAN_DOWNLOAD_RETRIES", 5, "Times a first-run model download resumes after the connection drops.")
DOWNLOAD_CHUNK_KB = setting("HERZIAN_DOWNLOAD_CHUNK_KB", 1024, "KiB read at a time while downloading a model.")


@dataclass(frozen=True)
class Pinned:
    repo: str
    revision: str
    file: str
    sha256: str
    size: int
    role: str
    url: str = ""          # where to fetch it, when not from MODEL_BASE_URL (Hugging Face)


# Pinned so every install runs the same bytes; tools/get_models.py fetches the same files for a source checkout.
FIRST_RUN = [
    Pinned("LiquidAI/LFM2.5-350M-GGUF", "657e078c94084481950a2d555a941481f715536b", "LFM2.5-350M-Q8_0.gguf",
           "be036a757295e550098b85e13f6af2735d0fa73b41e1156a40c7d8e8e32a5766", 379217632, "the chat specialist"),
    Pinned("Qwen/Qwen3-Embedding-0.6B-GGUF", "370f27d7550e0def9b39c1f16d3fbaa13aa67728", "Qwen3-Embedding-0.6B-Q8_0.gguf",
           "06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439", 639150592, "the code-search embedder"),
    Pinned("LiquidAI/LFM2-VL-450M-GGUF", "7cf9679aa137039135e342aa77014f7b5f2bef73", "LFM2-VL-450M-Q8_0.gguf",
           "e97704a0cf0a1d00ca604b4c672c82f4234318dba9d43a7f7a4c0d2df6747844", 379215264, "the vision specialist"),
    Pinned("LiquidAI/LFM2-VL-450M-GGUF", "7cf9679aa137039135e342aa77014f7b5f2bef73", "mmproj-LFM2-VL-450M-Q8_0.gguf",
           "a6a813fae4ba3f90852a990fdd4786a017dba0e80e599a366853ba539ee2b5ef", 103890016, "the vision specialist's image encoder"),
    Pinned("LiquidAI/LFM2.5-1.2B-Thinking-GGUF", "b71945805f7d4d87dabd73e26098d44bcad6c35f", "LFM2.5-1.2B-Thinking-Q4_K_M.gguf",
           "4a1e1824f71091f368137b6966094461019f6af3a5aadd96033bee59fc9eaeea", 730899072, "the reasoning specialist"),
]

CACTUS_LIB = "libcactus.dll" if os.name == "nt" else "libcactus.dylib" if sys.platform == "darwin" else "libcactus.so"
NEEDLE = "needle3.cact"


def bundled_dir() -> str:
    if BUNDLED_DIR:
        return str(BUNDLED_DIR)
    if getattr(sys, "frozen", False):
        here = os.path.dirname(sys.executable)
        mine = os.path.normpath(os.path.join(here, "..", "models"))      # <data>/backend/<ver>/AlphaVectis/ -> <ver>/models
        if os.path.isdir(mine):
            return mine
        return os.path.normpath(os.path.join(here, "..", "..", "models"))  # an older install: resources/sidecar/AlphaVectis/
    return MODELS_DIR


def user_models_dir() -> str:
    """The person's models folder (the Models page's own folder): first-run downloads live here and stay."""
    from ..server.backend import _home
    return os.path.join(_home(), "models")


def find(name: str) -> str:
    """A model file by name: the bundle, the person's models folder, then the repo's models/. '' when absent."""
    if os.path.isabs(name):
        return name if os.path.isfile(name) else ""
    for d in (bundled_dir(), user_models_dir(), MODELS_DIR):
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


def first_run_due() -> bool:
    mode = str(FIRST_RUN_DOWNLOAD).lower()
    return mode in ("on", "true", "1") or (mode == "auto" and bool(getattr(sys, "frozen", False)))


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(p: Pinned, dest_dir: str, on_bytes=None, stop: threading.Event | None = None) -> str:
    """Download one pinned file into dest_dir, resuming a .part left by an earlier try; verified before it is kept."""
    os.makedirs(dest_dir, exist_ok=True)
    out = os.path.join(dest_dir, p.file)
    part = out + ".part"
    url = p.url or f"{str(MODEL_BASE_URL).rstrip('/')}/{p.repo}/resolve/{p.revision}/{p.file}"
    tries = 0
    while True:
        have = os.path.getsize(part) if os.path.isfile(part) else 0
        if have > p.size:
            os.remove(part)
            have = 0
        if have == p.size:
            break
        req = urllib.request.Request(url, headers={"User-Agent": "HerzianCode", **({"Range": f"bytes={have}-"} if have else {})})
        try:
            with urllib.request.urlopen(req, timeout=float(DOWNLOAD_TIMEOUT_S)) as r:
                if have and r.status != 206:              # the server ignored the range: start over
                    have = 0
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        if stop is not None and stop.is_set():
                            raise InterruptedError("stopped")
                        chunk = r.read(int(DOWNLOAD_CHUNK_KB) * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        if on_bytes:
                            on_bytes(have)
            if have < p.size:
                raise ConnectionError(f"the connection closed at {have} of {p.size} bytes")
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404):
                raise RuntimeError(f"{p.file}: {e.code} from {urlparse(url).hostname}") from e
            tries += 1
            if tries > int(DOWNLOAD_RETRIES):
                raise RuntimeError(f"{p.file}: {e}") from e
            time.sleep(min(2 ** tries, 30))
    if _sha256(part) != p.sha256:
        os.remove(part)
        raise RuntimeError(f"{p.file} did not match its checksum; it was discarded")
    os.replace(part, out)
    return out


def ensure_first_run(progress=None, dest_dir: str | None = None, pins: list[Pinned] | None = None) -> dict:
    """Make sure the first-run models are on disk; progress(dict) hears how it goes. Never raises: a failed
    download is reported, the boot goes on without that model, and the next launch tries again."""
    pins = FIRST_RUN if pins is None else pins
    dest = dest_dir or user_models_dir()
    missing = [p for p in pins if not find(p.file) and not os.path.isfile(os.path.join(dest, p.file))]
    total = sum(p.size for p in missing)
    report = progress or (lambda d: None)
    if not missing:
        return {"downloaded": [], "failed": []}
    done_before, last = 0, [0.0]
    out = {"downloaded": [], "failed": []}
    for i, p in enumerate(missing):
        def tick(n, p=p, i=i):
            t = time.time()
            if t - last[0] >= 0.25 or n >= p.size:
                last[0] = t
                report({"message": f"Downloading {p.role} ({i + 1} of {len(missing)})", "file": p.file,
                        "done": done_before + n, "total": total, "error": ""})
        tick(0)
        try:
            fetch(p, dest, tick)
            out["downloaded"].append(p.file)
        except Exception as e:
            out["failed"].append(f"{p.file}: {e}")
            report({"message": f"Could not download {p.role}; Herzian will try again next time", "file": p.file,
                    "done": done_before, "total": total, "error": str(e)[:300]})
        done_before += p.size
    return out


def _answers(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _drain(role: str, p: subprocess.Popen) -> None:
    """A specialist server's output, line by line, into the Models page's specialist log."""
    from .. import logbook
    logbook.add("specialists", f"[{role}] started: pid {p.pid}")
    try:
        for line in p.stdout:
            if line.strip():
                logbook.add("specialists", f"[{role}] {line.rstrip()}")
    except Exception:
        pass
    logbook.add("specialists", f"[{role}] exited ({p.poll()})")


class SpecialistServers:
    """The bundled chat specialist and embedding servers, started beside the backend and stopped with it."""

    def __init__(self, exe_candidates=None):
        self._exe = exe_candidates
        self.procs: dict[str, subprocess.Popen] = {}
        self.status: dict[str, str] = {}
        self._lock = threading.RLock()
        self._job = None
        self.ngl: dict[str, int] = {}              # per role, set by the GPU broker (else HERZIAN_SPECIALIST_GPU_LAYERS)
        self.models: dict[str, str] = {}           # role -> the model file it runs (for the broker's VRAM estimate)

    def _exe_path(self) -> str:
        if self._exe is None:
            from ..server.runner import _bundled_exe
            self._exe = _bundled_exe()
        found = next((p for p in self._exe if os.path.isfile(p)), "")
        if not found and getattr(self, "engine_exe", None) is not None:   # the llama.cpp an engine update installed
            try:
                found = self.engine_exe() or ""
            except Exception:
                found = ""
        return found if found and os.path.isfile(found) else ""

    def plan(self, roles=None) -> list[tuple[str, list[str]]]:
        """(role, command) for each server that should start now (only `roles`, when given)."""
        from tools.specialist_server import (EMBED_MODEL, REASONER_MODEL, SPECIALIST_MODEL, VISION_MMPROJ, VISION_MODEL,
                                             build_command)
        from . import EMBED_URL, REASONER_URL, SPECIALIST_KEY, SPECIALIST_URL, VISION_URL
        exe = self._exe_path()
        out = []
        for role, url, name in (("chat", SPECIALIST_URL, SPECIALIST_MODEL), ("embed", EMBED_URL, EMBED_MODEL),
                                ("vision", VISION_URL, VISION_MODEL), ("reasoner", REASONER_URL, REASONER_MODEL)):
            if roles is not None and role not in roles:
                continue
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
            mmproj = find(str(VISION_MMPROJ)) if role == "vision" else ""
            if role == "vision" and not mmproj:
                self.status[role] = f"no {VISION_MMPROJ}"
                continue
            self.models[role] = model + ("|" + mmproj if mmproj else "")
            cmd = build_command(role, exe, model, int(self.ngl.get(role, SPECIALIST_GPU_LAYERS)), SPECIALIST_KEY, mmproj)
            cmd[cmd.index("--port") + 1] = str(u.port)
            out.append((role, cmd + ["-t", str(int(SPECIALIST_THREADS))]))
        return out

    def wanted_files(self) -> dict[str, list[str]]:
        """role -> the model files it needs."""
        from tools.specialist_server import EMBED_MODEL, REASONER_MODEL, SPECIALIST_MODEL, VISION_MMPROJ, VISION_MODEL
        return {"chat": [str(SPECIALIST_MODEL)], "embed": [str(EMBED_MODEL)], "vision": [str(VISION_MODEL), str(VISION_MMPROJ)],
                "reasoner": [str(REASONER_MODEL)]}

    def fetch_missing(self, on_ready=None, pins: list[Pinned] | None = None) -> list[str]:
        """Download the pinned models a local specialist still lacks (a source checkout, or one added in an update),
        one role at a time; `on_ready(role)` once its files are in. The status says how far each has got."""
        if not SPECIALISTS_AUTOSTART or not SPECIALISTS_FETCH:
            return []
        pins = FIRST_RUN if pins is None else pins
        ready = []
        for role, files in self.wanted_files().items():
            if not str(self.status.get(role, "")).startswith("no "):
                continue                                   # running, up elsewhere, or not local
            need = [p for p in pins if p.file in files and not find(p.file)]
            if not need or len(need) < len([f for f in files if not find(f)]):
                continue                                   # not a file Herzian pins: the person picked it
            total, done = sum(p.size for p in need), 0
            try:
                for p in need:
                    def tick(n, base=done, role=role):
                        self.status[role] = f"downloading {int((base + n) * 100 / max(total, 1))}%"
                    fetch(p, user_models_dir(), tick)
                    done += p.size
            except Exception as e:
                self.status[role] = f"download failed: {str(e)[:160]}"
                continue
            self.status[role] = "downloaded"
            ready.append(role)
            if on_ready is not None:
                on_ready(role)
        return ready

    def owned(self) -> list[str]:
        """The roles this process will run itself (the broker may move only these)."""
        if not SPECIALISTS_AUTOSTART:
            return []
        with self._lock:
            planned = [r for r, _ in self.plan()]
            return planned + [r for r in self.procs if r not in planned]

    def need_mb(self, role: str) -> int:
        """VRAM a role takes fully on the GPU: its weights (and image encoder) plus room for its cache."""
        total = 0
        for f in self.models.get(role, "").split("|"):
            if f and os.path.isfile(f):
                total += os.path.getsize(f) // 2**20
        return int(total * 1.15) + 300 if total else 0

    def set_device(self, role: str, device: str) -> None:
        """Run `role` on the GPU (every layer) or the CPU: its server restarts with the new layer count."""
        ngl = 99 if device == "gpu" else 0
        with self._lock:
            if self.ngl.get(role, int(SPECIALIST_GPU_LAYERS)) == ngl and role in self.procs:
                return
            self.ngl[role] = ngl
            p = self.procs.pop(role, None)
            if p is None:
                return                                  # not started yet: it starts on that device
            try:
                p.terminate()
                p.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                pass
            deadline = time.time() + 5
            from . import EMBED_URL, REASONER_URL, SPECIALIST_URL, VISION_URL
            port = urlparse(str({"chat": SPECIALIST_URL, "embed": EMBED_URL, "vision": VISION_URL,
                                 "reasoner": REASONER_URL}[role])).port
            while port and _answers("127.0.0.1", port) and time.time() < deadline:
                time.sleep(0.1)
            self.start([role])
            if self.status.get(role, "").startswith("failed") or role not in self.procs:
                raise RuntimeError(self.status.get(role) or f"{role} did not restart")

    def start(self, roles=None) -> dict[str, str]:
        if not SPECIALISTS_AUTOSTART:
            return {"chat": "off", "embed": "off", "vision": "off", "reasoner": "off"}
        with self._lock:
            for role, cmd in self.plan(roles):
                try:
                    flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
                    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         creationflags=flags, text=True, encoding="utf-8", errors="replace", bufsize=1)
                    threading.Thread(target=_drain, args=(role, p), name=f"log-{role}", daemon=True).start()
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
