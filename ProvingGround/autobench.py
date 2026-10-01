"""The self-running scorecard (Phase 12-C).

A scorecard that waits for someone to press a button measures nothing. The
live mind benchmarks itself: when it has been quiet for a while, it starts one
due check as a separate process (so the mind carries on as usual), at most one
at a time. The cheap, model-free checks run daily; the smoke scenarios, which
need the cortex, run daily only on mains power and when the cortex answers, on
a fresh copy of the current mind that is deleted afterwards (the live state is
never touched). Every run is tagged `auto: <check>` in the results store."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass

from Core.config import setting
from Core.paths import ROOT

log = logging.getLogger("alpha.autobench")

ENABLED = setting("ALPHA_AUTOBENCH", True, "Whether the live mind benchmarks itself on its own.")
CHECK_S = setting("ALPHA_AUTOBENCH_CHECK_S", 600.0, "Seconds between checks for a due self-benchmark.")
QUIET_S = setting("ALPHA_AUTOBENCH_QUIET_S", 900.0, "Seconds without a message before a self-benchmark may start.")
EVERY_H = setting("ALPHA_AUTOBENCH_EVERY_H", 24.0, "Hours between runs of each self-benchmark.")


@dataclass(frozen=True)
class Check:
    name: str
    args: tuple
    needs_cortex: bool = False


CHECKS = (
    Check("pc", ("--tier", "pc")),                                         # the predictor's curricula
    Check("cog-organs", ("--tier", "cog", "--configs", "organs")),         # the cognitive battery, organs only
    Check("climb-C", ("--tier", "climb", "--configs", "predictive_organs")),  # the learning organ climbs
    Check("smoke", ("--tier", "smoke"), needs_cortex=True),                # the whole mind, on a copy of it
)


def on_mains() -> bool:
    """Plugged in (or no battery at all). Unknown counts as plugged in."""
    try:
        if os.name == "nt":
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                            ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                            ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
            s = _Status()
            if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
                return True
            return s.ACLineStatus != 0                      # 0 battery, 1 mains, 255 unknown
        base = "/sys/class/power_supply"
        if not os.path.isdir(base):
            return True
        mains = [d for d in os.listdir(base)
                 if open(os.path.join(base, d, "type")).read().strip() == "Mains"]
        return not mains or any(open(os.path.join(base, d, "online")).read().strip() == "1" for d in mains)
    except Exception:
        return True


def cortex_ok(timeout: float = 3.0) -> bool:
    """Whether the cortex answers (remote backend: its /health; local: the model file exists)."""
    try:
        from Language_Drive.LLMRunner.remote import BACKEND, URL
        if BACKEND != "remote":
            from Language_Drive.LLMRunner.config import find_model
            return bool(find_model(None))
        with urllib.request.urlopen(URL.rstrip("/") + "/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


class AutoBench:
    def __init__(self, path: str | None = None, checks=CHECKS, spawn=None, make_fork=None, drop_fork=None):
        self.path = path
        self.checks = tuple(checks)
        self.spawn = spawn or self._spawn
        self.make_fork = make_fork or self._make_fork
        self.drop_fork = drop_fork or self._drop_fork
        self.last: dict[str, float] = {}
        self.proc = None
        self.current: Check | None = None
        self.fork_name: str | None = None
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    self.last = {str(k): float(v) for k, v in json.load(f).get("last", {}).items()}
            except FileNotFoundError:
                pass
            except Exception as e:
                log.error("autobench state unreadable: %s", e)

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"last": self.last}, f)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("autobench save failed: %s", e)

    def due(self, now: float) -> list[Check]:
        return [c for c in self.checks if now - self.last.get(c.name, 0.0) >= float(EVERY_H) * 3600.0]

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _finish(self) -> None:
        if self.fork_name:
            try:
                self.drop_fork(self.fork_name)
            except Exception as e:
                log.error("autobench: deleting fork %s failed: %s", self.fork_name, e)
        self.proc, self.current, self.fork_name = None, None, None

    def tick(self, now: float, quiet: bool, mains: bool, cortex: bool) -> str | None:
        """Start one due check if the moment is right. Returns its name, or None."""
        if self.proc is not None:
            if self.running:
                return None
            self._finish()
        if not ENABLED or not quiet:
            return None
        for c in self.due(now):
            if c.needs_cortex and not (mains and cortex):
                continue
            args = list(c.args)
            if c.name == "smoke":                           # the whole mind: on a fresh copy of it
                self.fork_name = self.make_fork(f"auto-{int(now)}")
                args += ["--fork", self.fork_name]
            self.proc = self.spawn(args + ["--notes", f"auto: {c.name}"])
            self.current = c
            self.last[c.name] = now
            self.save()
            return c.name
        return None

    @staticmethod
    def _spawn(args):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        return subprocess.Popen([sys.executable, "-m", "ProvingGround", "run", *args], cwd=ROOT,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)

    @staticmethod
    def _make_fork(name: str) -> str:
        from ProvingGround.forks import fork
        fork(name)
        return name

    @staticmethod
    def _drop_fork(name: str) -> None:
        from ProvingGround.forks import delete_fork
        delete_fork(name)
