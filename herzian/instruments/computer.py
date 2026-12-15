"""Computer use (Settings > Capabilities > Computer use): Alpha sees which windows are open, brings
one to the front, looks at the screen (or one window), clicks, types and presses keys. Windows only
(user32 through ctypes; screenshots through Pillow). Acting is a "run" action, so the permission
gate asks first; a screenshot is a read. A screenshot reaches a model without vision through the
vision specialist, like any image, so every model can see what it is driving."""
from __future__ import annotations

import ctypes
import sys
import time

from Core.config import setting

from .tools import Tool

TYPE_DELAY_S = setting("HERZIAN_COMPUTER_TYPE_DELAY_S", 0.004, "Pause between characters Alpha types into another app.")
TYPE_MAX_CHARS = setting("HERZIAN_COMPUTER_TYPE_MAX_CHARS", 4000, "Most characters one type_text call may type.")

WIN = sys.platform == "win32"
KEYS = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "delete": 0x2E, "space": 0x20,
        "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
        "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
        **{f"f{i}": 0x6F + i for i in range(1, 13)}, **{chr(c): c for c in range(0x41, 0x5B)}, **{str(d): 0x30 + d for d in range(10)}}


def _need_windows() -> str | None:
    return None if WIN else "error: computer use works on Windows only"


def windows() -> list[tuple[int, str]]:
    """Visible top-level windows with a title: (handle, title)."""
    u = ctypes.windll.user32
    out: list[tuple[int, str]] = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def each(h, _):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                out.append((int(h), b.value))
        return True
    u.EnumWindows(proto(each), 0)
    return out


def t_list_windows(ctx):
    if (e := _need_windows()):
        return e
    return "\n".join(t for _, t in windows()) or "(no windows)"


def t_focus_window(ctx, title):
    if (e := _need_windows()):
        return e
    want = title.lower()
    hit = next(((h, t) for h, t in windows() if want in t.lower()), None)
    if hit is None:
        return f"error: no open window titled like {title!r}"
    u = ctypes.windll.user32
    u.ShowWindow(hit[0], 9)                     # SW_RESTORE
    u.SetForegroundWindow(hit[0])
    return f"in front: {hit[1]}"


class _KI(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _IN(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


def _send(vk: int = 0, scan: int = 0, flags: int = 0) -> None:
    i = _IN(type=1)
    i.ki = _KI(vk, scan, flags, 0, 0)
    ctypes.windll.user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(_IN))


def t_type_text(ctx, text):
    if (e := _need_windows()):
        return e
    text = text[:TYPE_MAX_CHARS]
    for ch in text:
        raw = ch.encode("utf-16-le")                     # one unit, or a surrogate pair past the BMP
        for unit in (int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)):
            _send(scan=unit, flags=0x0004)               # KEYEVENTF_UNICODE
            _send(scan=unit, flags=0x0004 | 0x0002)      # + KEYUP
        time.sleep(TYPE_DELAY_S)
    return f"typed {len(text)} characters"


def t_press_keys(ctx, keys):
    """'ctrl+s', 'enter', 'alt+tab': held together, released in reverse."""
    if (e := _need_windows()):
        return e
    names = [k.strip().lower() for k in keys.split("+") if k.strip()]
    codes = [KEYS.get(n) for n in names]
    if not codes or None in codes:
        return f"error: unknown key in {keys!r}; use names like ctrl, shift, alt, enter, tab, f5, a..z, 0..9"
    for c in codes:
        _send(vk=c)
    for c in reversed(codes):
        _send(vk=c, flags=0x0002)
    return f"pressed {keys}"


def _shot_path(tag: str) -> str:
    import os
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "alpha_code_shots")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{tag}-{int(time.time() * 1000)}.png")


def _window_rect(title: str):
    u = ctypes.windll.user32
    for h, t in windows():
        if title.lower() in t.lower():
            from ctypes import wintypes
            r = wintypes.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            return (r.left, r.top, r.right, r.bottom), t
    return None, ""


def t_screenshot(ctx, window=""):
    """The whole screen, or one window (title contains `window`), as an image the model sees on its next step."""
    if (e := _need_windows()):
        return e
    try:
        from PIL import ImageGrab
    except ImportError:
        return "error: screenshots need Pillow (pip install pillow)"
    box, title = (None, "")
    if window:
        box, title = _window_rect(str(window))
        if box is None:
            return f"error: no window titled like {window!r} (list_windows shows them)"
    im = ImageGrab.grab(bbox=box, all_screens=box is None)
    path = _shot_path("screen")
    im.save(path)
    where = f"window {title!r} at {box}" if box else f"the screen ({im.width}x{im.height})"
    return f"[[image:{path}]] screenshot of {where}; click_at takes screen coordinates" + (
        f" (this window's top-left is {box[0]},{box[1]})" if box else "")


def t_click_at(ctx, x, y, button="left", double=False):
    """Move the mouse to screen coordinates and click."""
    if (e := _need_windows()):
        return e
    u = ctypes.windll.user32
    u.SetCursorPos(int(x), int(y))
    down, up = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}.get(
        str(button).lower(), (0x0002, 0x0004))
    for _ in range(2 if double else 1):
        u.mouse_event(down, 0, 0, 0, 0)
        u.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.05)
    return f"{'double-' if double else ''}clicked {button} at {int(x)},{int(y)}"


def t_scroll_at(ctx, x, y, amount=-3):
    """Scroll the mouse wheel at screen coordinates (negative = down)."""
    if (e := _need_windows()):
        return e
    u = ctypes.windll.user32
    u.SetCursorPos(int(x), int(y))
    u.mouse_event(0x0800, 0, 0, int(amount) * 120, 0)
    return f"scrolled {amount} at {int(x)},{int(y)}"


COMPUTER_TOOLS = [
    Tool("screenshot", "See the screen (or one window): you get the picture on your next step.",
         {"window": {"type": "string", "description": "part of a window title (blank: the whole screen)"}}, [], "read",
         t_screenshot, "computer"),
    Tool("click_at", "Click at screen coordinates (from a screenshot).",
         {"x": {"type": "integer"}, "y": {"type": "integer"},
          "button": {"type": "string", "enum": ["left", "right", "middle"]}, "double": {"type": "boolean"}},
         ["x", "y"], "run", t_click_at, "computer"),
    Tool("scroll_at", "Scroll the mouse wheel at screen coordinates (negative scrolls down).",
         {"x": {"type": "integer"}, "y": {"type": "integer"}, "amount": {"type": "integer"}}, ["x", "y"], "run",
         t_scroll_at, "computer"),
    Tool("list_windows", "The titles of the windows open on this computer.", {}, [], "run", t_list_windows, "computer"),
    Tool("focus_window", "Bring the window whose title contains this text to the front.",
         {"title": {"type": "string", "description": "part of the window title"}}, ["title"], "run", t_focus_window, "computer"),
    Tool("type_text", "Type text into the window in front.", {"text": {"type": "string", "description": "what to type"}},
         ["text"], "run", t_type_text, "computer"),
    Tool("press_keys", "Press a key or a chord (ctrl+s, enter, alt+tab) in the window in front.",
         {"keys": {"type": "string", "description": "keys joined by +"}}, ["keys"], "run", t_press_keys, "computer"),
]
