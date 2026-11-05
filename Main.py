"""Start Alpha and talk to it in this terminal.

    python Main.py

Type to talk; `exit` or Ctrl+C ends, and the mind flushes its memory on the way
out. Whether Alpha is more than its model is not shown here but measured:
`python -m Proof run` writes the verdict to PROOF.md.
"""
from __future__ import annotations

import os
import sys
import threading
from functools import partial

print = partial(print, flush=True)

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from Core.config import setting  # noqa: E402

VOICE = setting("ALPHA_MAIN_VOICE", False,
                "Also listen on the microphone for spoken commands (needs OpenVox speech).")


def _narrate(name, value) -> None:
    """Lines Alpha says on its own, between turns (a musing, a reminder)."""
    if name == "said" and value:
        print(f"\nalpha (unprompted)> {value}\nyou> ", end="")


def main() -> int:
    from Core import Alpha
    print("Booting the mind...")
    Alpha.set_event_sink(_narrate)
    brain = Alpha.Brain(background=True)
    if VOICE:
        import asyncio
        threading.Thread(target=lambda: asyncio.run(brain.run_assistant()),
                         name="alpha-voice", daemon=True).start()
        print("Listening for voice commands too.")
    print("Alpha is awake. Type to talk; 'exit' to stop.")
    try:
        while True:
            text = input("you> ").strip()
            if text.lower() in ("exit", "quit"):
                break
            if text:
                print(f"alpha> {brain.think_and_reply(text) or '...'}")
    except (KeyboardInterrupt, EOFError):
        pass
    print("Alpha stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
