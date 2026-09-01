"""actions.py — Alpha's real capabilities, as small fail-soft functions.

Each side-effecting dependency (app launcher, browser opener, timer) is injected so
the functions are unit-testable without launching anything. Brain wires the real
stdlib defaults. `open_app` deliberately takes an app NAME, never an arbitrary path.
"""

from __future__ import annotations

import logging
import re
import urllib.parse

log = logging.getLogger("alpha.actions")


def open_app(name: str, launcher=None) -> str:
    name = (name or "").strip()
    if not name:
        return "open_app_error"
    if launcher is None:
        import subprocess
        launcher = lambda n: subprocess.Popen([n])  # noqa: E731  (name on PATH; no shell)
    try:
        launcher(name)
        return "opened_app"
    except Exception as e:
        log.error("open_app failed for %r: %s", name, e)
        return "open_app_error"


def web_search(query: str, opener=None) -> str:
    query = (query or "").strip()
    if not query:
        return "web_search_error"
    if opener is None:
        import webbrowser
        opener = webbrowser.open
    try:
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
        opener(url)
        return "searched"
    except Exception as e:
        log.error("web_search failed: %s", e)
        return "web_search_error"


_REL = re.compile(r"in\s+(\d+)\s*(second|sec|minute|min|hour|hr)s?", re.I)
_UNIT = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}


def parse_delay(when: str, now=None) -> "float | None":
    """Return seconds-from-now for 'in N sec/min/hour', or None if unparseable."""
    if not when or not isinstance(when, str):
        return None
    m = _REL.search(when)
    if m:
        return float(int(m.group(1)) * _UNIT[m.group(2).lower()])
    return None


def schedule_reminder(task: str, when: str, speak, timer_factory=None, now=None) -> str:
    delay = parse_delay(when, now=now)
    if delay is None:
        return "reminder_time_unclear"
    if timer_factory is None:
        import threading
        timer_factory = threading.Timer
    try:
        t = timer_factory(delay, lambda: speak(f"Reminder: {task}"))
        # daemon so a pending reminder never blocks shutdown (real threading.Timer only)
        try:
            t.daemon = True
        except Exception:
            pass
        t.start()
        return "reminder_set"
    except Exception as e:
        log.error("schedule_reminder failed: %s", e)
        return "reminder_error"
