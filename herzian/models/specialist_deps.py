"""The specialist dependency scheduler: a capability the job needs is a prerequisite, not a hope.

A specialist call used to be "run it if a backend is up, else None", so a vision model still loading on the CPU, a
summarizer being downloaded, or a server that refused the request all looked the same as "nothing to add", and the
job carried on without the image or the summary. Here each call is a job with an explicit state:

    queued -> loading | waiting_for_resources -> running -> completed | failed | cancelled

and says whether it is mandatory. A mandatory call waits (up to SPECIALIST_WAIT_S) for a backend that serves its
role to come up, even a slow one on the CPU, then runs; a failed call is retried once and its failure is reported
with the server's own words. The caller is told exactly what happened, so "the specialist was unavailable" is never
mistaken for "the task succeeded". Optional calls never wait.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from Core.config import setting

from .registry import ModelRouter, NoBackend, error_text

SPECIALIST_WAIT_S = setting("HERZIAN_SPECIALIST_WAIT_S", 300.0,
                            "Seconds a job waits for a specialist it needs (vision, summarizer) to come up before it is told it failed.")
SPECIALIST_POLL_S = setting("HERZIAN_SPECIALIST_POLL_S", 2.0, "Seconds between looks at a specialist that is still loading.")
SPECIALIST_RETRIES = setting("HERZIAN_SPECIALIST_RETRIES", 1, "Times a failed mandatory specialist call is tried again.")
SPECIALIST_SLOTS = setting("HERZIAN_SPECIALIST_SLOTS", "vision=1,reason=1,summarize=2,review=2,extract=2,*=4",
                           "Calls that may run at once per specialist role (the resource scheduler); a call beyond waits its turn.")
SPECIALIST_JOBS_KEPT = setting("HERZIAN_SPECIALIST_JOBS_KEPT", 200, "Recent specialist jobs the scheduler keeps for the monitor.")

STATES = ("queued", "loading", "waiting_for_resources", "running", "completed", "failed", "cancelled")


class ResourceScheduler:
    """How many calls may use each specialist at once: a GPU specialist (vision, the reasoner) serves one request at
    a time, so a second call waits its turn ("waiting_for_resources") instead of fighting for the slot, timing out,
    or pushing the server out of memory. Shared by every job and agent in this process."""

    def __init__(self, spec: str | None = None):
        self.limits: dict[str, int] = {}
        for part in str(SPECIALIST_SLOTS if spec is None else spec).split(","):
            k, _, v = part.partition("=")
            if k.strip() and v.strip().isdigit():
                self.limits[k.strip()] = max(1, int(v))
        self._sems: dict[str, threading.BoundedSemaphore] = {}
        self._lock = threading.Lock()
        self.busy: dict[str, int] = {}

    def _sem(self, role: str) -> threading.BoundedSemaphore:
        with self._lock:
            s = self._sems.get(role)
            if s is None:
                s = self._sems[role] = threading.BoundedSemaphore(self.limits.get(role, self.limits.get("*", 4)))
            return s

    def acquire(self, role: str, cancel=None, timeout: float | None = None) -> bool:
        """A slot of `role`: at once when one is free; else wait up to `timeout` (None: no limit; 0: do not wait)."""
        s, t0 = self._sem(role), time.monotonic()
        got = s.acquire(blocking=False)
        while not got and timeout != 0:
            if (cancel is not None and cancel.is_set()) or (timeout is not None and time.monotonic() - t0 >= timeout):
                return False
            got = s.acquire(timeout=0.25)
        if not got:
            return False
        with self._lock:
            self.busy[role] = self.busy.get(role, 0) + 1
        return True

    def release(self, role: str) -> None:
        with self._lock:
            self.busy[role] = max(0, self.busy.get(role, 1) - 1)
        try:
            self._sem(role).release()
        except ValueError:
            pass

    def status(self) -> dict:
        with self._lock:
            return {r: {"busy": self.busy.get(r, 0), "slots": self.limits.get(r, self.limits.get("*", 4))}
                    for r in set(self.limits) | set(self.busy) if r != "*"}


RESOURCES = ResourceScheduler()


@dataclass
class SpecialistJob:
    id: str
    role: str
    mandatory: bool
    state: str = "queued"
    backend: str = ""
    error: str = ""
    queued_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    ended_at: float = 0.0
    waited_s: float = 0.0
    tries: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Outcome:
    """What a specialist call came to: the value only when `state` is completed."""
    state: str
    value: Any = None
    error: str = ""
    backend: str = ""
    job: str = ""

    @property
    def ok(self) -> bool:
        return self.state == "completed"


class SpecialistScheduler:
    def __init__(self, models: ModelRouter, emit: Callable[[dict], None] | None = None,
                 loading: Callable[[str], bool] | None = None):
        self.models = models
        self.emit = emit or (lambda d: None)
        # loading(role) -> True while the role's server is starting or its model downloading (bundled.py)
        self.loading = loading or (lambda role: False)
        self.jobs: deque[SpecialistJob] = deque(maxlen=int(SPECIALIST_JOBS_KEPT))
        self._lock = threading.Lock()
        models.scheduler = self

    def _set(self, job: SpecialistJob, state: str, **kw) -> None:
        job.state = state
        for k, v in kw.items():
            setattr(job, k, v)
        try:
            self.emit({"type": "specialist", "job": job.to_dict()})
        except Exception:
            pass

    def _wait_for_backend(self, job: SpecialistJob, wait_s: float, cancel=None) -> bool:
        """Until a backend serving the role is up: True, or False when the wait ran out or was cancelled."""
        t0 = time.monotonic()
        first = True
        while True:
            if self.models.candidates(job.role):
                job.waited_s = round(time.monotonic() - t0, 1)
                return True
            if not first and time.monotonic() - t0 >= wait_s:
                job.waited_s = round(time.monotonic() - t0, 1)
                return False
            if cancel is not None and cancel.is_set():
                return False
            try:
                loading = bool(self.loading(job.role))
            except Exception:
                loading = False
            state = "loading" if loading else "waiting_for_resources"
            if job.state != state:
                self._set(job, state)
            if wait_s <= 0:
                return False
            first = False
            time.sleep(min(float(SPECIALIST_POLL_S), max(0.05, wait_s - (time.monotonic() - t0))))
            self.models.refresh(job.role)

    def require(self, role: str, fn: Callable, request=None, mandatory: bool = True, wait_s: float | None = None,
                cancel=None) -> Outcome:
        """Run fn(backend) for `role`. Mandatory: wait for a backend, retry a failure, report exactly what happened."""
        job = SpecialistJob("sp-" + uuid.uuid4().hex[:8], role, bool(mandatory))
        with self._lock:
            self.jobs.append(job)
        self._set(job, "queued")
        wait = float(SPECIALIST_WAIT_S if wait_s is None else wait_s) if mandatory else 0.0
        if not self._wait_for_backend(job, wait, cancel):
            if cancel is not None and cancel.is_set():
                self._set(job, "cancelled", ended_at=time.time())
                return Outcome("cancelled", job=job.id)
            why = self.models.errors.get(role) or f"no backend for {role} came up"
            if wait:
                why += f" (waited {job.waited_s:.0f}s)"
            self._set(job, "failed", error=why, ended_at=time.time())
            return Outcome("failed", error=why, job=job.id)
        tries = 1 + (int(SPECIALIST_RETRIES) if mandatory else 0)
        last = ""
        for i in range(tries):
            if cancel is not None and cancel.is_set():
                self._set(job, "cancelled", ended_at=time.time())
                return Outcome("cancelled", job=job.id)
            job.tries = i + 1
            if not RESOURCES.acquire(role, None, timeout=0.0):      # every slot of this specialist is in use: wait a turn
                self._set(job, "waiting_for_resources")
                if not RESOURCES.acquire(role, cancel, timeout=max(wait, 30.0) if mandatory else 0.0):
                    if cancel is not None and cancel.is_set():
                        self._set(job, "cancelled", ended_at=time.time())
                        return Outcome("cancelled", job=job.id)
                    last = f"every {role} slot stayed busy"
                    break
            self._set(job, "running", started_at=job.started_at or time.time())
            try:
                out, _, name = self.models.run_judged(role, fn, request)
                self._set(job, "completed", backend=name, ended_at=time.time())
                return Outcome("completed", out, backend=name, job=job.id)
            except NoBackend as e:
                last = self.models.errors.get(role) or str(e)
            except Exception as e:                  # fn's own bug: a failed call, never a crashed job
                last = error_text(e)
            finally:
                RESOURCES.release(role)
            if i + 1 < tries:
                self.models.refresh(role)
                if not self._wait_for_backend(job, min(wait, 30.0), cancel):
                    break
        self._set(job, "failed", error=last[:500], ended_at=time.time())
        return Outcome("failed", error=last[:500], job=job.id)

    def status(self) -> dict:
        with self._lock:
            jobs = [j.to_dict() for j in self.jobs]
        live = [j for j in jobs if j["state"] not in ("completed", "failed", "cancelled")]
        by_role: dict[str, dict] = {}
        for j in jobs:
            r = by_role.setdefault(j["role"], {"completed": 0, "failed": 0, "cancelled": 0, "lastError": ""})
            if j["state"] in r:
                r[j["state"]] += 1
            if j["state"] == "failed":
                r["lastError"] = j["error"]
        return {"live": live, "recent": jobs[-30:], "byRole": by_role, "slots": RESOURCES.status()}


def call(models: ModelRouter | None, role: str, fn: Callable, request=None, mandatory: bool = False,
         cancel=None) -> Outcome:
    """A specialist call through the scheduler when there is one, else straight through the router."""
    if models is None:
        return Outcome("failed", error="no specialist models in this run")
    sch = getattr(models, "scheduler", None)
    if sch is not None:
        return sch.require(role, fn, request, mandatory, cancel=cancel)
    try:
        out, _, name = models.run_judged(role, fn, request)
        return Outcome("completed", out, backend=name)
    except NoBackend as e:
        return Outcome("failed", error=models.errors.get(role) or str(e))
    except Exception as e:
        return Outcome("failed", error=error_text(e))
