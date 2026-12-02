"""The person's profile: who uses this copy of Herzian Code, for the avatar, greetings and the first-run welcome.

Kept on this computer only (state/alpha_code/profile.json). Until the person fills it in, the name comes from the
operating system: the account's display name on Windows (GetUserNameExW), the GECOS name elsewhere, else the login.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import sys
import threading

FIELDS = ("name", "callMe", "email", "role", "color")


def system_name() -> str:
    """The signed-in account's full name, or its login name."""
    if sys.platform == "win32":
        try:
            import ctypes
            size = ctypes.c_ulong(0)
            ctypes.windll.secur32.GetUserNameExW(3, None, ctypes.byref(size))        # 3 = NameDisplay
            if size.value:
                buf = ctypes.create_unicode_buffer(size.value)
                if ctypes.windll.secur32.GetUserNameExW(3, buf, ctypes.byref(size)) and buf.value.strip():
                    return buf.value.strip()
        except Exception:
            pass
    else:
        try:
            import pwd
            full = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
            if full:
                return full
        except Exception:
            pass
    try:
        return getpass.getuser()
    except Exception:
        return ""


def initials(name: str) -> str:
    """The avatar's letters: the first letter of the first and last words, or one letter for one word."""
    words = [w for w in re.split(r"[\s._-]+", name or "") if w and w[0].isalnum()]
    if not words:
        return "?"
    return (words[0][0] + (words[-1][0] if len(words) > 1 else "")).upper()


class Profile:
    def __init__(self, path: str):
        self.path, self._lock = path, threading.Lock()
        self.data: dict = {}
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError):
                self.data = {}

    def view(self) -> dict:
        sysname = system_name()
        name = str(self.data.get("name") or "").strip() or sysname
        return {"name": name, "callMe": str(self.data.get("callMe") or "").strip() or (name.split()[0] if name else ""),
                "email": str(self.data.get("email") or ""), "role": str(self.data.get("role") or ""),
                "color": str(self.data.get("color") or ""), "initials": initials(name),
                "systemName": sysname, "onboarded": bool(self.data.get("onboarded"))}

    def update(self, patch: dict, onboarded: bool | None = None) -> dict:
        with self._lock:
            for k in FIELDS:
                if k in patch and patch[k] is not None:
                    self.data[k] = str(patch[k]).strip()[:120]
            if onboarded is not None:
                self.data["onboarded"] = bool(onboarded)
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(self.data, f, indent=1)
            os.replace(tmp, self.path)
        return self.view()
