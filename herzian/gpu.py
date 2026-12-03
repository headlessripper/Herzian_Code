"""The GPU broker: which of Herzian's helper models (the bundled specialists, OpenVox's speech recognition) sit on
the GPU, decided by demand and measured benefit.

How it decides
  * The cortex always comes first. The runner asks the broker to make room before a cortex loads, and helpers
    only share what is left: free VRAM, minus a margin.
  * Each helper has a demand rate (uses per minute, decayed so recent use counts most), the time a call takes on
    the CPU and on the GPU (measured as it runs, seeded with priors), and the time a move costs (measured too).
  * The value of a helper on the GPU is the time it would save over the next few minutes:
    rate x (cpu_ms - gpu_ms) x horizon. The broker picks the set of helpers that saves the most and fits the
    budget, searching every combination (there are only a handful of helpers, so the answer is exact).
  * A move happens only when what it saves beats what it costs (the reload), and a helper that just moved keeps
    its place for a while: no thrashing.
  * Intent warms ahead of use: opening voice mode hints speech recognition, attaching an image hints the vision
    specialist; a hint counts as demand for a short time.
  * Pressure: if another program takes VRAM so free memory falls under the margin, the least valuable helpers step
    off the GPU.
  * No GPU (or HERZIAN_FORCE_CPU): everything runs on the CPU and the broker never moves anything.
Moving a helper costs a few seconds (its server restarts, or its model reloads); requests during a move fall
through to the router's next backend."""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from itertools import combinations
from typing import Callable

from Core.config import setting

log = logging.getLogger(__name__)

BROKER = setting("HERZIAN_GPU_BROKER", True, "Move helper models between GPU and CPU by demand (off: they stay where they start).")
FORCE_CPU = setting("HERZIAN_FORCE_CPU", False, "Run every helper model on the CPU, as on a machine with no GPU.")
MARGIN_MB = setting("HERZIAN_GPU_BROKER_MARGIN_MB", 1024, "VRAM the broker always leaves free (for the cortex's context and the desktop).")
HALF_LIFE_S = setting("HERZIAN_GPU_DEMAND_HALF_LIFE_S", 240, "Half-life of a helper's demand: how fast past use stops counting, in seconds.")
HORIZON_S = setting("HERZIAN_GPU_HORIZON_S", 300, "How far ahead the broker weighs the time a GPU place would save, in seconds.")
MIN_STAY_S = setting("HERZIAN_GPU_MIN_STAY_S", 90, "Seconds a helper keeps its place after a move (no thrashing).")
SWITCH_FACTOR = setting("HERZIAN_GPU_SWITCH_FACTOR", 1.5, "A move must save this many times what it costs before it is made.")
HINT_S = setting("HERZIAN_GPU_HINT_S", 120, "Seconds an intent hint (voice mode opened, an image attached) counts as demand.")
TICK_S = setting("HERZIAN_GPU_TICK_S", 10, "How often the broker looks at demand and VRAM, in seconds.")
SMOOTH = setting("HERZIAN_GPU_LATENCY_SMOOTHING", 0.3, "Weight of the newest measured call time in a helper's running average.")

VOICE_VRAM_MB = {"hear": setting("HERZIAN_GPU_HEAR_MB", 900, "VRAM speech recognition (whisper small, float16) takes on the GPU."),
                 "speak": setting("HERZIAN_GPU_SPEAK_MB", 700, "VRAM the voice model (Kokoro) takes on the GPU.")}

# A typical call on the CPU and on the GPU (ms), and uses per minute expected before any are seen. Priors only:
# the broker replaces the times with what it measures and the rates with real use.
PRIORS = {
    "chat": (1500, 250, 1.0),            # the chat specialist: short replies, routing notes
    "embed": (120, 20, 3.0),             # code search and memory recall embed often
    "vision": (4000, 500, 0.1),          # images are occasional
    "reasoner": (20000, 3000, 0.2),      # long thinking, rare
    "voice-hear": (2500, 500, 0.0),      # only in use when someone talks
    "voice-speak": (900, 200, 0.0),
}


@dataclass
class Helper:
    name: str
    need_mb: int                          # VRAM it takes on the GPU
    apply: Callable[[str], None]          # move it: "gpu" or "cpu"
    cpu_ms: float                         # a typical call on each device (priors, then measured)
    gpu_ms: float
    move_ms: float = 4000.0               # what a move costs (prior, then measured)
    prior_rate: float = 0.0               # uses per minute assumed before any are seen (boot placement)
    device: str = "cpu"
    moved: float = -1e9
    rate: float = 0.0                     # decayed uses per minute
    rate_at: float = 0.0
    hint_until: float = 0.0
    hint_rate: float = 0.0
    uses: int = 0
    measured: dict = field(default_factory=lambda: {"cpu": 0, "gpu": 0})

    def demand(self, now: float) -> float:
        """Uses per minute now: decayed history, any live intent hint, and the prior until real use is seen."""
        r = self.rate * math.pow(0.5, max(0.0, now - self.rate_at) / float(HALF_LIFE_S))
        if now < self.hint_until:
            r = max(r, self.hint_rate)
        return r if self.uses else max(r, self.prior_rate)

    def value(self, now: float) -> float:
        """ms the GPU would save over the horizon."""
        return self.demand(now) / 60.0 * max(0.0, self.cpu_ms - self.gpu_ms) * float(HORIZON_S)


def nvidia_probe() -> dict | None:
    """{"total": MB, "free": MB} over the NVIDIA GPUs, or None when there is none."""
    try:
        from .server import sysinfo
        g = sysinfo.gpus()
    except Exception:
        return None
    if not g:
        return None
    total = sum(int(x.get("vramMb") or 0) for x in g)
    used = sum(int(x.get("usedMb") or 0) for x in g)
    return {"name": " + ".join(str(x.get("name") or "GPU") for x in g), "total": total, "free": max(0, total - used)} if total else None


class GpuBroker:
    def __init__(self, probe: Callable[[], dict | None] = nvidia_probe, clock: Callable[[], float] = time.monotonic):
        self.probe = probe
        self.clock = clock
        self.helpers: dict[str, Helper] = {}
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.gpu: dict | None = None
        self.log: deque = deque(maxlen=60)

    # ---- what it manages, and the signals it hears -----------------------------------------------
    def register(self, name: str, need_mb: int, apply: Callable[[str], None], cpu_ms: float, gpu_ms: float,
                 prior_rate: float = 0.0, move_ms: float = 4000.0, device: str = "cpu") -> None:
        with self._lock:
            self.helpers[name] = Helper(name, int(need_mb), apply, float(cpu_ms), float(gpu_ms), float(move_ms),
                                        float(prior_rate), device)

    def touch(self, name: str, ms: float | None = None) -> None:
        """A helper was used (and took `ms`): the demand and latency signals."""
        h = self.helpers.get(name)
        if h is None:
            return
        now = self.clock()
        with self._lock:
            h.rate = h.rate * math.pow(0.5, max(0.0, now - h.rate_at) / float(HALF_LIFE_S)) + 60.0 / float(HALF_LIFE_S) * math.log(2)
            h.rate_at = now
            h.uses += 1
            if ms is not None and ms > 0:
                key = "gpu" if h.device == "gpu" else "cpu"
                a = float(SMOOTH) if h.measured[key] else 1.0
                setattr(h, f"{key}_ms", (1 - a) * getattr(h, f"{key}_ms") + a * float(ms))
                h.measured[key] += 1

    def hint(self, name: str, per_minute: float = 6.0) -> None:
        """Intent ahead of use (voice mode opened, an image attached): counts as demand for a short while."""
        h = self.helpers.get(name)
        if h is not None:
            h.hint_until, h.hint_rate = self.clock() + float(HINT_S), max(h.hint_rate if self.clock() < h.hint_until else 0, per_minute)

    def has_gpu(self) -> bool:
        if FORCE_CPU:
            self.gpu = None
            return False
        self.gpu = self.probe()
        return bool(self.gpu)

    # ---- deciding --------------------------------------------------------------------------------
    def _budget(self) -> int:
        """VRAM helpers may hold: what is free now plus what they already hold, minus the margin."""
        held = sum(h.need_mb for h in self.helpers.values() if h.device == "gpu")
        return int((self.gpu or {}).get("free", 0)) + held - int(MARGIN_MB)

    def best(self, budget: int, now: float, boot: bool = False) -> set[str]:
        """The helpers to have on the GPU: the most time saved within the budget, minus what moves cost. Helpers
        that moved lately keep their place. Exact: every combination is tried."""
        hs = list(self.helpers.values())
        pinned = {h.name for h in hs if not boot and now - h.moved < float(MIN_STAY_S)}
        must = {h.name for h in hs if h.name in pinned and h.device == "gpu"}
        never = {h.name for h in hs if h.name in pinned and h.device == "cpu"}
        free = [h for h in hs if h.name not in pinned]
        best_set, best_score = None, -math.inf
        base_mb = sum(self.helpers[n].need_mb for n in must)
        for k in range(len(free) + 1):
            for combo in combinations(free, k):
                mb = base_mb + sum(h.need_mb for h in combo)
                if mb > budget:
                    continue
                on = must | {h.name for h in combo}
                score = 0.0
                for h in hs:
                    if h.name in never:
                        continue
                    if h.name in on:
                        score += h.value(now)
                    if not boot and (h.name in on) != (h.device == "gpu"):
                        score -= float(SWITCH_FACTOR) * h.move_ms      # a move must earn its cost
                score -= mb * 1e-6                                         # ties: hold less VRAM
                if score > best_score:
                    best_set, best_score = on, score
        return best_set if best_set is not None else set(must)

    def _move(self, h: Helper, device: str, why: str) -> None:
        if h.device == device:
            return
        t = self.clock()
        try:
            h.apply(device)
        except Exception as e:
            log.warning("could not move %s to %s: %s", h.name, device, e)
            self.log.append({"at": time.time(), "helper": h.name, "to": device, "why": f"failed: {e}"})
            h.moved = self.clock()                 # do not retry at once
            return
        took = (self.clock() - t) * 1000
        if took > 50:
            h.move_ms = 0.5 * h.move_ms + 0.5 * took
        h.device, h.moved = device, self.clock()
        self.log.append({"at": time.time(), "helper": h.name, "to": device, "why": why})
        log.info("GPU broker: %s -> %s (%s)", h.name, device, why)

    def _apply(self, want: set[str], why_up: str, why_down: str) -> None:
        for h in self.helpers.values():                       # make room first
            if h.device == "gpu" and h.name not in want:
                self._move(h, "cpu", why_down)
        for h in self.helpers.values():
            if h.device == "cpu" and h.name in want:
                self._move(h, "gpu", why_up)

    def place(self) -> dict[str, str]:
        """At boot: the best set by the priors (expected use), no switch costs."""
        with self._lock:
            if not BROKER:
                return self.devices()
            if not self.has_gpu():
                for h in self.helpers.values():
                    self._move(h, "cpu", "HERZIAN_FORCE_CPU" if FORCE_CPU else "no GPU")
                return self.devices()
            self._apply(self.best(self._budget(), self.clock(), boot=True), "fits at boot", "no room at boot")
            return self.devices()

    def admit(self, name: str) -> str:
        """A helper that just arrived (its model finished downloading): onto the GPU when it fits in what is free now
        and is worth something; nothing else moves."""
        with self._lock:
            h = self.helpers.get(name)
            if h is None or not BROKER or not self.has_gpu():
                return h.device if h else "cpu"
            if h.device == "cpu" and h.need_mb <= int(self.gpu.get("free", 0)) - int(MARGIN_MB) and h.value(self.clock()) > 0:
                self._move(h, "gpu", "fits now")
            return h.device

    def rebalance(self) -> dict[str, str]:
        """Re-decide from demand, latency and VRAM now."""
        with self._lock:
            if not BROKER or not self.has_gpu():
                return self.devices()
            now = self.clock()
            free = int(self.gpu.get("free", 0))
            pressure = free < int(MARGIN_MB) // 2
            self._apply(self.best(self._budget(), now), "in demand",
                        "VRAM is short (another program took it)" if pressure else "worth less than another helper now")
            return self.devices()

    def make_room(self, need_mb: int) -> int:
        """Before the cortex loads: helpers leave the GPU, least valuable first, until `need_mb` fits.
        Returns the MB freed."""
        with self._lock:
            if not self.has_gpu():
                return 0
            free, freed, now = int(self.gpu.get("free", 0)), 0, self.clock()
            for h in sorted((g for g in self.helpers.values() if g.device == "gpu"), key=lambda g: g.value(now)):
                if free + freed >= int(need_mb):
                    break
                self._move(h, "cpu", "the cortex needs the room")
                freed += h.need_mb
            return freed

    def devices(self) -> dict[str, str]:
        return {n: h.device for n, h in self.helpers.items()}

    def status(self) -> dict:
        now = self.clock()
        return {"gpu": self.gpu, "forceCpu": bool(FORCE_CPU), "on": bool(BROKER),
                "budgetMb": self._budget() if self.gpu else 0,
                "helpers": [{"name": h.name, "device": h.device, "needMb": h.need_mb, "perMin": round(h.demand(now), 2),
                             "cpuMs": round(h.cpu_ms), "gpuMs": round(h.gpu_ms), "moveMs": round(h.move_ms),
                             "savesMs": round(h.value(now))} for h in self.helpers.values()],
                "moves": list(self.log)[-12:]}

    # ---- running ---------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None or not BROKER:
            return

        def loop():
            while not self._stop.wait(float(TICK_S)):
                try:
                    self.rebalance()
                except Exception as e:
                    log.warning("GPU broker: %s", e)
        self._thread = threading.Thread(target=loop, name="gpu-broker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
