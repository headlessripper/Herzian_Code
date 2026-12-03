"""Windows privacy permissions Herzian Code needs: what Windows allows now, and the Settings page that changes it.

Windows keeps each privacy switch under CapabilityAccessManager\\ConsentStore: the device-wide switch (HKLM), the
person's own switch (HKCU), and "Let desktop apps access ..." (HKCU ...\\NonPackaged), which a desktop app like this
one needs. Herzian never flips these itself: it reads them, asks through the app (the webview's own prompt), and
opens the exact Settings page when Windows says no.
"""
from __future__ import annotations

import os
import subprocess
import sys

_STORE = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"

# id -> (ConsentStore key, Settings page, label, why Herzian needs it)
KINDS = {
    "microphone": ("microphone", "ms-settings:privacy-microphone", "Microphone",
                   "Voice mode and dictation hear you through it."),
    "camera": ("webcam", "ms-settings:privacy-webcam", "Camera", "Take a photo, in the composer's + menu, uses it."),
    "notifications": ("", "ms-settings:notifications", "Notifications",
                      "Herzian tells you when a long task finishes or needs you."),
}


def _read(root, path: str, name: str = "Value"):
    import winreg
    try:
        with winreg.OpenKey(root, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _consent(key: str) -> tuple[str, str]:
    import winreg
    base = _STORE + "\\" + key
    if _read(winreg.HKEY_LOCAL_MACHINE, base) == "Deny":
        return "off-for-device", "Turned off for everyone on this PC (an administrator's switch)."
    if _read(winreg.HKEY_CURRENT_USER, base) == "Deny":
        return "denied", f"Off in Windows: Settings > Privacy & security > {key.title() if key != 'webcam' else 'Camera'}."
    if _read(winreg.HKEY_CURRENT_USER, base + "\\NonPackaged") == "Deny":
        return "off-for-desktop-apps", "On, but \"Let desktop apps access\" it is off, and Herzian is a desktop app."
    return "allowed", "Windows allows it."


def _toasts() -> tuple[str, str]:
    import winreg
    on = _read(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled")
    if on == 0:
        return "denied", "Notifications are off in Windows."
    return "allowed", "Windows shows notifications."


def status() -> dict:
    if sys.platform != "win32":
        return {"platform": sys.platform, "items": []}
    items = []
    for pid, (key, page, label, why) in KINDS.items():
        try:
            state, detail = _consent(key) if key else _toasts()
        except Exception as e:                       # a registry Herzian cannot read: say so, never guess
            state, detail = "unknown", f"Could not read it: {e}"
        items.append({"id": pid, "label": label, "why": why, "state": state, "detail": detail, "settings": page})
    return {"platform": "win32", "items": items}


def open_settings(pid: str) -> dict:
    """Open the Windows Settings page for one permission."""
    if pid not in KINDS:
        raise ValueError(f"no permission {pid!r}")
    page = KINDS[pid][1]
    if sys.platform == "win32":
        os.startfile(page)                           # noqa: S606 - a fixed ms-settings: page
    else:
        subprocess.Popen(["xdg-open" if sys.platform.startswith("linux") else "open", page])
    return {"ok": True, "opened": page}
