"""Start Alpha: boot the mind, serve the chat (/) and the Mind Console
(/console), and open the console in your browser.

    python Main.py

Ctrl+C stops everything; the mind flushes its memory on the way out. Settings
(in .env): ALPHA_WEB_HOST / ALPHA_WEB_PORT for the address, and the
ALPHA_MAIN_* keys below for what opens and whether Alpha listens for voice.
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from functools import partial

print = partial(print, flush=True)  # progress shows immediately, even when piped

# settings come from .env through Core.config, not Flask's own dotenv loader
os.environ.setdefault("FLASK_SKIP_DOTENV", "1")

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Core.config import setting  # noqa: E402

OPEN_BROWSER = setting("ALPHA_MAIN_OPEN_BROWSER", True, "Open the browser when Main.py starts.")
START_PAGE = setting("ALPHA_MAIN_START_PAGE", "/console", "Page Main.py opens (/console or / for the chat).")
VOICE = setting("ALPHA_MAIN_VOICE", False,
                "Also listen on the microphone for spoken commands (needs OpenVox speech).")
BOOT_WAIT_S = setting("ALPHA_MAIN_BOOT_WAIT_S", 30.0,
                      "Seconds Main.py waits for the web server before opening the browser anyway.")


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _open_when_ready(url: str, deadline_s: float) -> None:
    """Open `url` as soon as the server answers (or at the deadline)."""
    end = time.time() + deadline_s
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=1):
                break
        except Exception:
            time.sleep(0.25)
    print(f"Opening {url}")
    webbrowser.open(url)


def _boot_mind(server) -> None:
    """Build the mind (memory, organs, background loops) and, if enabled, the
    voice loop. Runs beside the web server, so the console is usable while the
    mind is still waking up."""
    t0 = time.time()
    print("Booting the mind...")
    brain = server.get_brain()
    if brain is None:
        print("The mind failed to boot; see logs/Alpha.log. The console still works.")
        return
    print(f"Mind online in {time.time() - t0:.1f}s.")
    if VOICE:
        import asyncio
        threading.Thread(target=lambda: asyncio.run(brain.run_assistant()),
                         name="alpha-voice", daemon=True).start()
        print("Listening for voice commands (start them with a wake word).")


def main() -> int:
    from Interface.WebUI import server

    host = server.HOST
    port = server.PORT
    browse_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{browse_host}:{port}{START_PAGE}"

    if _port_in_use(browse_host, port):
        print(f"Alpha already seems to be running on port {port}.")
        if OPEN_BROWSER:
            webbrowser.open(url)
        return 0

    threading.Thread(target=_boot_mind, args=(server,), name="alpha-boot", daemon=True).start()
    if OPEN_BROWSER:
        threading.Thread(target=_open_when_ready, args=(url, BOOT_WAIT_S),
                         name="alpha-browser", daemon=True).start()

    print(f"Alpha: chat at http://{browse_host}:{port}/  console at http://{browse_host}:{port}/console")
    print("Press Ctrl+C to stop.")
    try:
        server.app.run(host=host, port=port, threaded=True, debug=False, use_reloader=False)
    except KeyboardInterrupt:
        pass
    print("Alpha stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
