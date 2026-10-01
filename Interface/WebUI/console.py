"""The Mind Console (/console): Alpha's scorecard, its internal state, and the
training environment (runs, forks, curricula, promotion), served beside the chat.

Read-mostly. The only writes are launching a run, forking, training a fork,
and promoting one; each goes through ProvingGround, never around it. One job
runs at a time. While it runs it holds the chat's turn lock (the sandbox minds
share the cortex and the GPU with the live mind), so /send answers 409 busy.
Job progress streams to every browser as `pg_progress` events on /stream.
"""
from __future__ import annotations

import logging
import os
import threading
import time

from flask import Blueprint, jsonify, render_template, request

log = logging.getLogger("alpha.console")

bp = Blueprint("console", __name__)

from Core.config import setting  # noqa: E402

RUNS_LISTED = setting("ALPHA_CONSOLE_RUNS", 50, "Runs listed by the console by default.")
READ_PER_REQUEST = setting("ALPHA_READ_PER_REQUEST", 4,
                           "Passages read when the console asks Alpha to read now.")

_job_lock = threading.Lock()
_job: dict = {"kind": None, "running": False}


def _server():
    from Interface.WebUI import server
    return server


def _store():
    from ProvingGround.store import DEFAULT_PATH, ResultStore
    return ResultStore(os.environ.get("ALPHA_PG_RESULTS") or DEFAULT_PATH)


def _publish(ev: dict) -> None:
    try:
        _server()._publish("pg_progress", ev)
    except Exception:
        pass


# ---- scorecard ----------------------------------------------------------------
def _summary(store, run: dict) -> dict:
    from ProvingGround import report
    rates = store.rates(run["run_id"])
    mv, n = report.mind_value(rates)
    return {
        **run,
        "mind_value": mv, "mind_checks": n,
        "organ_value": {k: v for k, (v, _) in report.organ_value(rates).items()},
        "config_means": report.config_means(rates),
    }


@bp.route("/console")
def console():
    return render_template("console.html")


@bp.route("/api/console/runs")
def runs():
    store = _store()
    try:
        return jsonify([_summary(store, r) for r in store.runs(int(request.args.get("limit", RUNS_LISTED)))
                        if r and r["finished"]])
    finally:
        store.close()


@bp.route("/api/console/runs/<int:run_id>")
def run_detail(run_id: int):
    from ProvingGround import report
    store = _store()
    try:
        run = store.run(run_id)
        if run is None:
            return ("no such run", 404)
        rates = store.rates(run_id)
        prev_id = store.previous_run(run_id)
        prev = store.rates(prev_id) if prev_id is not None else None
        regs = report.regressions(rates, prev, run["trials"]) if prev is not None else []
        cells = [{"scenario": s, "check": c, "config": cfg, **r}
                 for (s, c, cfg), r in sorted(rates.items())]
        return jsonify({"run": _summary(store, run), "cells": cells,
                        "previous": prev_id,
                        "regressions": [{"scenario": s, "check": c, "was": p, "now": n}
                                        for s, c, p, n in regs]})
    finally:
        store.close()


@bp.route("/api/console/runs/<int:run_id>/trials")
def run_trials(run_id: int):
    store = _store()
    try:
        s, c, cfg = (request.args.get(k) for k in ("scenario", "check", "config"))
        rows = [r for r in store.results(run_id)
                if r["scenario"] == s and r["check_name"] == c and r["config"] == cfg]
        return jsonify(rows)
    finally:
        store.close()


@bp.route("/api/console/scenarios")
def scenarios():
    from ProvingGround.__main__ import SCENARIOS_DIR
    from ProvingGround.scenario import load_dir
    out = []
    for s in load_dir(SCENARIOS_DIR):
        out.append({"id": s.id, "tier": s.tier, "tests": s.tests,
                    "checks": len(s.checks()), "sessions": len(s.sessions)})
    return jsonify(out)


@bp.route("/api/console/curricula")
def curricula():
    from ProvingGround.scenario import load_dir
    d = _curricula_dir()
    if not os.path.isdir(d):
        return jsonify([])
    return jsonify([{"id": s.id, "tests": s.tests,
                     "turns": sum(len(x.turns) for x in s.sessions)} for s in load_dir(d)])


def _curricula_dir() -> str:
    from ProvingGround.__main__ import HERE
    return os.path.join(HERE, "curricula")


@bp.route("/api/console/commands")
def commands():
    from Interface.WebUI.commands import library
    return jsonify(library())


# ---- mind ---------------------------------------------------------------------
@bp.route("/api/console/mind")
def mind():
    from Core.paths import state_dir
    from ProvingGround.forks import fork_path, ForkError
    from ProvingGround.mindview import inspect_state
    source = request.args.get("source", "live")
    if source == "live":
        sd = state_dir()
    else:
        try:
            sd = fork_path(source)
        except ForkError as e:
            return (str(e), 400)
        if not os.path.isdir(sd):
            return ("no such fork", 404)
    view = inspect_state(sd)
    view["source"] = source
    return jsonify(view)


@bp.route("/api/console/brain")
def brain():
    """Phase 12-B: what each organ did over time, for the Brain tab."""
    from Core.paths import state_dir
    from ProvingGround.forks import fork_path, ForkError
    from ProvingGround.mindview import BRAIN_HOURS, brain_view
    source = request.args.get("source", "live")
    if source == "live":
        sd = state_dir()
    else:
        try:
            sd = fork_path(source)
        except ForkError as e:
            return (str(e), 400)
        if not os.path.isdir(sd):
            return ("no such fork", 404)
    try:
        hours = max(1.0, min(24.0 * 30, float(request.args.get("hours", BRAIN_HOURS))))
    except ValueError:
        hours = float(BRAIN_HOURS)
    view = brain_view(sd, hours)
    view["source"] = source
    return jsonify(view)


# ---- reading (Phase 8a) ---------------------------------------------------------
@bp.route("/api/console/reading")
def reading_status():
    from Core.paths import state_path
    from Memory_Drive.Reading import ReadingLedger
    led = ReadingLedger(state_path("reading.sqlite"))
    brain = getattr(_server(), "_brain", None)
    try:
        return jsonify({"items": led.rows(), "session": bool(getattr(brain, "reading_session", False))})
    finally:
        led.close()


@bp.route("/api/console/inquiries")
def inquiries():
    from Core.paths import state_path
    from Executive_Drive.Inquiry import InquiryQueue
    q = InquiryQueue(state_path("inquiries.sqlite"))
    try:
        return jsonify({"items": q.rows()})
    finally:
        q.close()


@bp.route("/api/console/reading/read", methods=["POST"])
def read_now():
    brain = getattr(_server(), "_brain", None)
    organ = getattr(brain, "reading", None)
    if organ is None:
        return ("the mind is not reading (not running, or reading is off)", 503)

    # A switch, not a job: the mind's reading loop reads until the library is
    # done (pausing for conversation), so the console's job slot stays free.
    brain.reading_session = not getattr(brain, "reading_session", False)
    return jsonify({"session": brain.reading_session})


# ---- jobs ---------------------------------------------------------------------
@bp.route("/api/console/job")
def job_status():
    return jsonify(dict(_job))


def _start_job(kind: str, fn, **meta):
    """Run fn() on a worker thread holding the job slot and the chat turn lock."""
    if not _job_lock.acquire(blocking=False):
        return jsonify({"error": "a job is already running", "job": dict(_job)}), 409
    server = _server()
    if not server._turn_lock.acquire(blocking=False):
        _job_lock.release()
        return jsonify({"error": "a conversation turn is in flight; try again"}), 409
    _job.clear()
    _job.update({"kind": kind, "running": True, "started": time.time(),
                 "progress": None, "result": None, "error": None, **meta})
    brain = getattr(server, "_brain", None)

    def work():
        prev = getattr(brain, "suspended", None)
        if brain is not None:
            brain.suspended = True          # the live mind stays quiet meanwhile
        try:
            _job["result"] = fn()
        except Exception as e:
            log.exception("console job %s failed", kind)
            _job["error"] = f"{type(e).__name__}: {e}"
        finally:
            if brain is not None and prev is not None:
                brain.suspended = prev
            _job["running"] = False
            _job["finished"] = time.time()
            server._turn_lock.release()
            _job_lock.release()
            _publish({"event": "job_done", "kind": kind, "error": _job.get("error"),
                      "result": _job.get("result")})

    threading.Thread(target=work, daemon=True).start()
    return jsonify({"started": kind}), 202


def _progress(ev: dict) -> None:
    _job["progress"] = ev
    _publish(ev)


@bp.route("/api/console/run", methods=["POST"])
def launch_run():
    from ProvingGround.__main__ import DEFAULT_TRIALS, SCENARIOS_DIR
    from ProvingGround.configs import CONFIGS, DEFAULT_CONFIGS
    from ProvingGround.runner import run as run_matrix
    from ProvingGround.scenario import load_dir
    data = request.get_json(silent=True) or {}
    tier = data.get("tier", "smoke")
    if tier not in ("smoke", "full", "pc", "cog", "grid", "climb", "transfer"):
        return ("unknown tier", 400)
    if tier == "pc":
        return _launch_pc(data)
    if tier == "cog":
        return _launch_cog(data)
    if tier == "grid":
        return _launch_grid(data)
    if tier == "climb":
        return _launch_climb(data)
    if tier == "transfer":
        return _launch_transfer(data)
    configs = data.get("configs") or DEFAULT_CONFIGS
    bad = [c for c in configs if c not in CONFIGS]
    if bad:
        return (f"unknown configs: {bad}", 400)
    ids = data.get("scenarios") or None
    scen = load_dir(SCENARIOS_DIR, tier=tier, ids=ids)
    if not scen:
        return ("no scenarios matched", 400)
    trials = int(data.get("trials") or DEFAULT_TRIALS.get(tier, 1))
    fork = data.get("fork") or None
    notes = str(data.get("notes") or "")[:200]

    def fn():
        store = _store()
        try:
            rid = run_matrix(scen, configs, trials, store, tier=tier,
                             progress=_progress, notes=notes, fork=fork)
            return {"run_id": rid}
        finally:
            store.close()

    return _start_job("run", fn, tier=tier, configs=configs, trials=trials, fork=fork)


def _launch_pc(data):
    """The predictive organ's curricula (embeddings only; no sandbox minds)."""
    from ProvingGround.pc_curricula import PC_CONFIGS, run_pc_tier
    configs = [c for c in (data.get("configs") or []) if c in PC_CONFIGS] or PC_CONFIGS
    notes = str(data.get("notes") or "")[:200]

    def fn():
        from Memory_Drive.GraphMemory.embeddings import get_default_embedder
        store = _store()
        try:
            rid = run_pc_tier(store, get_default_embedder().embed, configs=configs,
                              progress=_progress, notes=notes)
            return {"run_id": rid}
        finally:
            store.close()

    return _start_job("run", fn, tier="pc", configs=configs, trials=1, fork=None)


def _launch_cog(data):
    """Phase 9a: classic cognitive tasks, organs vs bare model vs full mind."""
    from ProvingGround.__main__ import DEFAULT_TRIALS
    from ProvingGround.cognition.tier import COG_CONFIGS, run_cog_tier
    configs = [c for c in (data.get("configs") or []) if c in COG_CONFIGS] or COG_CONFIGS
    notes = str(data.get("notes") or "")[:200]
    trials = int(data.get("trials") or DEFAULT_TRIALS["cog"])

    def fn():
        store = _store()
        try:
            return {"run_id": run_cog_tier(store, configs=configs, trials=trials,
                                           progress=_progress, notes=notes)}
        finally:
            store.close()

    return _start_job("run", fn, tier="cog", configs=configs, trials=trials, fork=None)


def _launch_grid(data):
    """Phase 9b: MiniGrid, the cognitive map vs raw organs vs random vs the models."""
    from ProvingGround.embodied.grid import ENVS
    from ProvingGround.embodied.tier import GRID_CONFIGS, run_grid_tier
    configs = [c for c in (data.get("configs") or []) if c in GRID_CONFIGS] or GRID_CONFIGS
    envs = [e for e in (data.get("envs") or []) if e in ENVS] or None
    episodes = int(data["episodes"]) if data.get("episodes") else None
    notes = str(data.get("notes") or "")[:200]

    def fn():
        store = _store()
        try:
            return {"run_id": run_grid_tier(store, configs=configs, envs=envs, episodes=episodes,
                                            progress=_progress, notes=notes)}
        finally:
            store.close()

    return _start_job("run", fn, tier="grid", configs=configs, trials=1, fork=None)


def _launch_climb(data):
    """Phase 9b-D: the climbing curriculum (organs only, no window)."""
    from ProvingGround.embodied.climb import CLIMB_CONFIGS, run_climb_tier
    configs = [c for c in (data.get("configs") or []) if c in CLIMB_CONFIGS] or CLIMB_CONFIGS
    notes = str(data.get("notes") or "")[:200]

    def fn():
        store = _store()
        try:
            return {"run_id": run_climb_tier(store, configs=configs, progress=_progress, notes=notes)}
        finally:
            store.close()

    return _start_job("run", fn, tier="climb", configs=configs, trials=1, fork=None)


def _launch_transfer(data):
    """Phase 10-A: the transfer test (organs only, no window)."""
    from ProvingGround.embodied.transfer import TRANSFER_CONFIGS, run_transfer_tier
    configs = [c for c in (data.get("configs") or []) if c in TRANSFER_CONFIGS] or TRANSFER_CONFIGS
    notes = str(data.get("notes") or "")[:200]

    def fn():
        store = _store()
        try:
            return {"run_id": run_transfer_tier(store, configs=configs, progress=_progress, notes=notes)}
        finally:
            store.close()

    return _start_job("run", fn, tier="transfer", configs=configs, trials=1, fork=None)


# ---- forks --------------------------------------------------------------------
@bp.route("/api/console/forks")
def forks():
    from ProvingGround.forks import list_forks
    from Core.paths import state_dir
    from Core.statelock import lock_holder
    return jsonify({"forks": list_forks(), "live_locked_by": lock_holder(state_dir())})


@bp.route("/api/console/forks", methods=["POST"])
def make_fork():
    from ProvingGround.forks import ForkError, fork
    name = (request.get_json(silent=True) or {}).get("name", "")
    try:
        fork(name)
    except ForkError as e:
        return (str(e), 400)
    return jsonify({"forked": name}), 201


@bp.route("/api/console/forks/<name>", methods=["DELETE"])
def remove_fork(name: str):
    from ProvingGround.forks import ForkError, delete_fork
    try:
        delete_fork(name)
    except ForkError as e:
        return (str(e), 400)
    return ("", 204)


@bp.route("/api/console/forks/<name>/train", methods=["POST"])
def train_fork(name: str):
    from ProvingGround.forks import ForkError, fork_path, train
    cid = (request.get_json(silent=True) or {}).get("curriculum", "")
    try:
        if not os.path.isdir(fork_path(name)):
            return ("no such fork", 404)
    except ForkError as e:
        return (str(e), 400)
    path = os.path.join(_curricula_dir(), f"{cid}.yaml")
    if not cid or not os.path.isfile(path):
        return ("no such curriculum", 404)
    return _start_job("train", lambda: train(name, path, progress=_progress),
                      fork=name, curriculum=cid)


@bp.route("/api/console/forks/<name>/grow", methods=["POST"])
def grow_fork(name: str):
    """Phase 8c: the fork plans, reads and quizzes its own curriculum."""
    from ProvingGround import forks as F
    from ProvingGround.growth import grow
    data = request.get_json(silent=True) or {}
    try:
        if not os.path.isdir(F.fork_path(name, F.FORKS_DIR)):
            return ("no such fork", 404)
    except F.ForkError as e:
        return (str(e), 400)
    stages = data.get("stages", 1)
    if not isinstance(stages, int) or not 1 <= stages <= 20:
        return ("stages must be 1-20", 400)
    gate = data.get("gate", True) is not False
    return _start_job("grow", lambda: grow(name, stages, gate=gate, progress=_progress,
                                           forks_dir=F.FORKS_DIR),
                      fork=name, stages=stages)


@bp.route("/api/console/forks/<name>/curriculum")
def fork_curriculum(name: str):
    from ProvingGround import forks as F
    from Executive_Drive.Curriculum import CurriculumRecord
    try:
        path = os.path.join(F.fork_path(name, F.FORKS_DIR), "curriculum.sqlite")
    except F.ForkError as e:
        return (str(e), 400)
    if not os.path.isfile(path):
        return jsonify({"stages": []})
    rec = CurriculumRecord(path)
    try:
        return jsonify({"stages": rec.stages()})
    finally:
        rec.close()


@bp.route("/api/console/forks/<name>/promote", methods=["POST"])
def promote_fork(name: str):
    from ProvingGround.forks import ForkError, promote
    data = request.get_json(silent=True) or {}
    if data.get("confirm") != name:
        return ("type the fork's name to confirm promotion", 400)
    server = _server()
    if getattr(server, "_brain", None) is not None:
        return ("the live mind is running in this server; restart the server "
                "without chatting, then promote", 409)
    try:
        backup = promote(name)
    except ForkError as e:
        return (str(e), 409)
    return jsonify({"promoted": name, "backup": backup})
