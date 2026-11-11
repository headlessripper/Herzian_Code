"""This computer, as the Bridge and This PC panels show it: CPU, memory, GPU, disks, power,
processes and the tools Alpha works with. Standard library only (ctypes on Windows,
/proc on Linux) plus nvidia-smi when it is installed; anything unreadable is left out."""
from __future__ import annotations

import ctypes
import os
import platform
import shutil
import socket
import string
import subprocess
import sys
import time

from Core.config import setting

TOOLCHAIN_CACHE_S = setting("ALPHA_AC_TOOLCHAIN_CACHE_S", 600.0, "Seconds the Bridge keeps the tool versions it read.")
PROC_TOP = setting("ALPHA_AC_BRIDGE_TOP_PROCESSES", 6, "Processes the Bridge lists (largest memory first).")
PROC_CACHE_S = setting("ALPHA_AC_BRIDGE_PROC_CACHE_S", 6.0, "Seconds the Bridge reuses its list of programs (reading it takes ~0.5 s).")
CMD_TIMEOUT_S = setting("ALPHA_AC_BRIDGE_CMD_TIMEOUT_S", 4.0, "Seconds one probe command (nvidia-smi, --version) may take.")

WIN = sys.platform == "win32"
_cpu_prev: tuple[int, int] | None = None
_tool_cache: tuple[float, list] | None = None
_proc_cache: tuple[float, list] | None = None


def _run(*cmd: str) -> str:
    try:
        r = subprocess.run(list(cmd), capture_output=True, text=True, timeout=CMD_TIMEOUT_S,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ---- CPU --------------------------------------------------------------------------------------
def cpu_name() -> str:
    if WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _cpu_times() -> tuple[int, int] | None:
    """(idle, total) since boot."""
    if WIN:
        class FT(ctypes.Structure):
            _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]
        idle, kern, user = FT(), FT(), FT()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            return None
        v = lambda t: (t.hi << 32) | t.lo
        return v(idle), v(kern) + v(user)          # kernel time includes idle
    try:
        with open("/proc/stat", encoding="utf-8") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
        return parts[3] + parts[4], sum(parts)
    except (OSError, ValueError, IndexError):
        return None


def cpu_percent() -> float | None:
    """Busy share since the previous call (the first call measures a short window)."""
    global _cpu_prev
    now = _cpu_times()
    if now is None:
        return None
    if _cpu_prev is None:
        _cpu_prev = now
        time.sleep(0.15)
        now = _cpu_times() or now
    di, dt = now[0] - _cpu_prev[0], now[1] - _cpu_prev[1]
    _cpu_prev = now
    return round(100.0 * (1 - di / dt), 1) if dt > 0 else None


# ---- memory, power, uptime --------------------------------------------------------------------
def memory() -> dict:
    if WIN:
        class MS(ctypes.Structure):
            _fields_ = [("len", ctypes.c_uint32), ("load", ctypes.c_uint32), ("total", ctypes.c_uint64),
                        ("avail", ctypes.c_uint64), ("ptotal", ctypes.c_uint64), ("pavail", ctypes.c_uint64),
                        ("vtotal", ctypes.c_uint64), ("vavail", ctypes.c_uint64), ("ext", ctypes.c_uint64)]
        m = MS()
        m.len = ctypes.sizeof(MS)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return {"totalMb": m.total // 2**20, "usedMb": (m.total - m.avail) // 2**20,
                    "commitMb": (m.ptotal - m.pavail) // 2**20, "commitLimitMb": m.ptotal // 2**20}
        return {}
    try:
        info = {}
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0]) // 1024
        return {"totalMb": info["MemTotal"], "usedMb": info["MemTotal"] - info.get("MemAvailable", 0)}
    except (OSError, KeyError, ValueError):
        return {}


def power() -> dict | None:
    if not WIN:
        return None

    class PS(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("saver", ctypes.c_ubyte),
                    ("life", ctypes.c_uint32), ("full", ctypes.c_uint32)]
    p = PS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p)) or p.flag == 128:
        return None                                   # 128: no system battery
    return {"pluggedIn": p.ac == 1, "percent": None if p.pct == 255 else int(p.pct),
            "minutesLeft": None if p.life in (0xFFFFFFFF, 0) else p.life // 60, "saver": bool(p.saver)}


def uptime_s() -> int | None:
    if WIN:
        f = ctypes.windll.kernel32.GetTickCount64
        f.restype = ctypes.c_uint64
        return int(f() // 1000)
    try:
        with open("/proc/uptime", encoding="utf-8") as fh:
            return int(float(fh.read().split()[0]))
    except (OSError, ValueError):
        return None


# ---- disks, GPU, processes --------------------------------------------------------------------
def disks() -> list[dict]:
    roots = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")] if WIN else ["/"]
    out = []
    for r in roots:
        try:
            u = shutil.disk_usage(r)
        except OSError:
            continue
        out.append({"mount": r, "totalMb": u.total // 2**20, "freeMb": u.free // 2**20})
    return out


def gpus() -> list[dict]:
    if not shutil.which("nvidia-smi"):
        return []
    q = _run("nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu,power.draw,driver_version",
             "--format=csv,noheader,nounits")
    procs = _run("nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits")
    apps = []
    for line in procs.splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) == 3 and p[2].isdigit():
            apps.append({"pid": int(p[0]) if p[0].isdigit() else 0, "name": os.path.basename(p[1]), "memMb": int(p[2])})
    out = []
    num = lambda s: float(s) if s.replace(".", "", 1).isdigit() else None
    for line in q.splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) < 7:
            continue
        out.append({"name": p[0], "vramMb": int(num(p[1]) or 0), "usedMb": int(num(p[2]) or 0), "util": num(p[3]),
                    "tempC": num(p[4]), "watts": num(p[5]), "driver": p[6],
                    "apps": sorted(apps, key=lambda a: -a["memMb"])[:5]})
    return out


def processes() -> list[dict]:
    global _proc_cache
    if _proc_cache and time.time() - _proc_cache[0] < PROC_CACHE_S:
        return _proc_cache[1]
    _proc_cache = (time.time(), _processes())
    return _proc_cache[1]


def _processes() -> list[dict]:
    rows = []
    if WIN:
        for line in _run("tasklist", "/fo", "csv", "/nh").splitlines():
            p = [x.strip('"') for x in line.split('","')]
            if len(p) >= 5:
                kb = "".join(ch for ch in p[4] if ch.isdigit())
                if kb:
                    rows.append({"name": p[0], "pid": int(p[1]) if p[1].isdigit() else 0, "memMb": int(kb) // 1024})
    else:
        for line in _run("ps", "-eo", "pid,rss,comm", "--no-headers").splitlines():
            p = line.split(None, 2)
            if len(p) == 3 and p[1].isdigit():
                rows.append({"name": p[2], "pid": int(p[0]), "memMb": int(p[1]) // 1024})
    merged: dict[str, dict] = {}
    for r in rows:                                   # one row per program: browsers run many processes
        m = merged.setdefault(r["name"], {"name": r["name"], "memMb": 0, "count": 0})
        m["memMb"] += r["memMb"]
        m["count"] += 1
    return sorted(merged.values(), key=lambda r: -r["memMb"])[:PROC_TOP]


def toolchain() -> list[dict]:
    global _tool_cache
    if _tool_cache and time.time() - _tool_cache[0] < TOOLCHAIN_CACHE_S:
        return _tool_cache[1]
    out = [{"name": "python", "version": platform.python_version(), "path": sys.executable}]
    for name, args in (("git", ["--version"]), ("node", ["--version"]), ("npm", ["--version"]), ("uv", ["--version"]),
                       ("gh", ["--version"]), ("cargo", ["--version"]), ("go", ["version"]), ("docker", ["--version"])):
        path = shutil.which(name)
        if not path:
            continue
        line = _run(path, *args).splitlines()
        ver = next((tok.strip("v,") for tok in (line[0].split() if line else []) if tok[:1].isdigit() or tok[:2] in ("v1", "v2")), "")
        out.append({"name": name, "version": ver or (line[0] if line else "?"), "path": path})
    _tool_cache = (time.time(), out)
    return out


def lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def own_memory_mb() -> int | None:
    if WIN:
        class PMC(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_uint32), ("faults", ctypes.c_uint32), ("peak", ctypes.c_size_t), ("ws", ctypes.c_size_t),
                        ("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t),
                        ("pagefile", ctypes.c_size_t), ("peakpf", ctypes.c_size_t)]
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        try:
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), ctypes.c_uint32]
            if k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return c.ws // 2**20
        except (AttributeError, OSError):
            return None
        return None
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    except (ImportError, OSError):
        return None


def snapshot() -> dict:
    return {"host": socket.gethostname(), "os": f"{platform.system()} {platform.release()} ({platform.version()})",
            "uptimeS": uptime_s(), "lanIp": lan_ip(),
            "cpu": {"name": cpu_name(), "cores": os.cpu_count() or 0, "percent": cpu_percent()},
            "memory": memory(), "gpus": gpus(), "disks": disks(), "power": power(), "processes": processes(),
            "alphaMb": own_memory_mb(), "at": time.time()}
