"""Plays scenarios against configs in throwaway sandboxes and stores the results.

Every (scenario, config, trial) gets a fresh state directory (or a copy of a
fork), ALPHA_STATE_DIR pointed at it, and the cortex reseeded from
(scenario, trial) so each config faces the same sampling draw. The live
`state/` is never read or written.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import zlib
from typing import Callable

from .checks import ERROR, CheckContext, CheckResult, evaluate
from .configs import cortex_model_id, make_adapter, seed_cortex
from .scenario import Scenario
from .store import ResultStore

log = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORKS_DIR = os.path.join(ROOT, "ProvingGround", "forks")


def stable_seed(scenario_id: str, trial: int) -> int:
    return zlib.crc32(f"{scenario_id}:{trial}".encode()) & 0x7FFFFFFF


def _prepare_sandbox(scenario: Scenario, config: str, trial: int,
                     sandbox_root: str | None, forks_dir: str,
                     fork: str | None = None) -> str:
    safe = config.strip("-").replace("-", "_")
    d = tempfile.mkdtemp(prefix=f"pg_{scenario.id}_{safe}_{trial}_", dir=sandbox_root)
    base = fork or scenario.from_fork
    if base:
        src = os.path.join(forks_dir, base)
        if not os.path.isdir(src):
            raise FileNotFoundError(f"fork {base!r} not found in {forks_dir}")
        shutil.copytree(src, d, dirs_exist_ok=True)
    return d


def _detail(rec, result: CheckResult) -> dict:
    d = {"detail": result.detail}
    if rec is not None:
        d["user"] = rec.user
        d["reply"] = (rec.reply or "")[:1000]
        if rec.recalled is not None:
            d["recalled"] = [str(r)[:200] for r in rec.recalled[:5]]
    return d


def run_trial(scenario: Scenario, config: str, trial: int, store: ResultStore,
              run_id: int, *, adapter_factory=make_adapter, seed_fn=seed_cortex,
              judge=None, keep: bool = False, sandbox_root: str | None = None,
              forks_dir: str = FORKS_DIR, fork: str | None = None) -> dict:
    """One scenario, one config, one trial. Never raises: a broken build or turn
    records ERROR for every check it prevented."""
    counts = {"pass": 0, "fail": 0, "error": 0, "skip": 0}
    pending = scenario.checks()
    done = 0
    prev_env = os.environ.get("ALPHA_STATE_DIR")
    prev_seed = os.environ.get("ALPHA_IDENTITY_SEED")
    prev_lib = os.environ.get("ALPHA_LIBRARY_DIR")
    prev_fixture = os.environ.get("ALPHA_LOOKUP_FIXTURE")
    sandbox = None
    adapter = None

    def record(spec, result, rec):
        nonlocal done
        store.add_result(run_id, scenario.id, spec.name, config, trial,
                         result.outcome, result.value,
                         rec.latency_ms if rec is not None else 0.0,
                         _detail(rec, result))
        counts[result.outcome] = counts.get(result.outcome, 0) + 1
        done += 1

    try:
        sandbox = _prepare_sandbox(scenario, config, trial, sandbox_root, forks_dir, fork)
        os.environ["ALPHA_STATE_DIR"] = sandbox
        library = os.path.join(sandbox, "library")
        os.makedirs(library, exist_ok=True)
        for name, text in scenario.library.items():
            with open(os.path.join(library, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        os.environ["ALPHA_LIBRARY_DIR"] = library   # never the live library
        fixture = os.path.join(sandbox, "web_fixture.json")
        with open(fixture, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"pages": scenario.web}, f)
        os.environ["ALPHA_LOOKUP_FIXTURE"] = fixture   # a sandbox never reaches the network
        if scenario.web:
            with open(os.path.join(sandbox, "web_learning.json"), "w", encoding="utf-8") as f:
                json.dump({"enabled": True}, f)
        seed = stable_seed(scenario.id, trial)
        # A fresh sandbox is born with this genome: every config meets the same
        # personality, so a mood check never turns on a random temperament.
        os.environ["ALPHA_IDENTITY_SEED"] = str(seed)
        seed_fn(seed)
        adapter = adapter_factory(config, sandbox)
        for si, session in enumerate(scenario.sessions):
            if si > 0:
                adapter.new_session()
            wonder = getattr(adapter, "wonder", None)
            for subject in session.wonder:
                if wonder is not None:
                    wonder(subject)
            for action in session.between:
                if action == "sleep":
                    adapter.sleep()
                elif action == "restart":
                    adapter.restart()
                elif action == "idle":
                    idle = getattr(adapter, "idle", None)
                    if idle is not None:
                        idle()
            for turn in session.turns:
                rec = adapter.turn(turn.user)
                ctx = CheckContext(turn=rec,
                                   snapshot=getattr(adapter, "snapshot", None),
                                   telemetry=getattr(adapter, "telemetry_rows", None),
                                   judge=judge)
                for spec in turn.checks:
                    record(spec, evaluate(spec, ctx), rec)
    except Exception as e:
        log.exception("trial %s/%s/%s aborted", scenario.id, config, trial)
        why = CheckResult(ERROR, detail=f"trial aborted: {type(e).__name__}: {e}")
        for spec in pending[done:]:
            record(spec, why, None)
    finally:
        if adapter is not None:
            try:
                adapter.close()
            except Exception:
                pass
        for key, prev in (("ALPHA_STATE_DIR", prev_env), ("ALPHA_IDENTITY_SEED", prev_seed),
                          ("ALPHA_LIBRARY_DIR", prev_lib), ("ALPHA_LOOKUP_FIXTURE", prev_fixture)):
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        if sandbox and not keep:
            shutil.rmtree(sandbox, ignore_errors=True)
    return counts


def run(scenarios: list[Scenario], configs: list[str], trials: int,
        store: ResultStore, *, tier: str = "custom", adapter_factory=make_adapter,
        seed_fn=seed_cortex, judge=None, keep: bool = False,
        sandbox_root: str | None = None, forks_dir: str = FORKS_DIR,
        progress: Callable[[dict], None] | None = None,
        model_id_fn: Callable[[], str] = cortex_model_id, notes: str = "",
        fork: str | None = None) -> int:
    """Run the matrix; returns the run_id. `fork` starts every sandbox from a
    copy of that fork (evaluating a trained fork) instead of blank state."""
    run_id = store.start_run(tier, trials, configs, notes=notes, fork=fork)
    jobs = [(s, c, t) for s in scenarios for c in configs
            if c not in s.skip_configs for t in range(trials)]
    for i, (s, c, t) in enumerate(jobs):
        if progress:
            progress({"event": "start", "scenario": s.id, "config": c, "trial": t,
                      "done": i, "total": len(jobs), "run_id": run_id})
        counts = run_trial(s, c, t, store, run_id, adapter_factory=adapter_factory,
                           seed_fn=seed_fn, judge=judge, keep=keep,
                           sandbox_root=sandbox_root, forks_dir=forks_dir, fork=fork)
        if progress:
            progress({"event": "done", "scenario": s.id, "config": c, "trial": t,
                      "done": i + 1, "total": len(jobs), "run_id": run_id, **counts})
    try:
        store.set_model(run_id, model_id_fn())
    except Exception:
        pass
    store.finish_run(run_id)
    return run_id
