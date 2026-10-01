"""The live-mind lock: a live (background=True) Brain marks its state directory
as in use, so nothing (e.g. promoting a Proving Ground fork) overwrites the
files under a running mind."""
from __future__ import annotations

import os

LOCK_NAME = ".alpha.lock"


def write_lock(state_dir: str) -> None:
    """Called by a live (background=True) Brain: marks state_dir as in use."""
    try:
        with open(os.path.join(state_dir, LOCK_NAME), "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass


def clear_lock(state_dir: str) -> None:
    try:
        path = os.path.join(state_dir, LOCK_NAME)
        with open(path, "r", encoding="utf-8") as f:
            pid = int(f.read().strip() or 0)
        if pid == os.getpid():
            os.remove(path)
    except Exception:
        pass


def _alive(pid: int) -> bool:
    """Whether a process exists: psutil when installed, else the OS directly
    (not every machine has psutil)."""
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        pass
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5                  # access denied: it exists
        try:
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259                             # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_holder(state_dir: str) -> int | None:
    """PID of a live mind using state_dir, or None. A lock whose process is
    gone (a mind that crashed or was killed) is stale: it is removed, so it
    stops looking held."""
    path = os.path.join(state_dir, LOCK_NAME)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            pid = int(f.read().strip() or 0)
    except Exception:
        return -1
    if pid and _alive(pid):
        return pid
    try:
        os.remove(path)                              # stale: its process is gone
    except OSError:
        pass
    return None
