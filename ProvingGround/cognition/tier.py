"""The `cog` tier (Phase 9a): every cognitive task x contestant, scored against
approximate reference bands for healthy adults, into the results store.

Bands (settings, so they can be refined):
  IGT       net_last40 > 0            (Bechara et al., 1994)
  reversal  trials_to_criterion <= 15 (e.g. Cools et al., 2002)
  WCST-64   categories >= 3           (Kongs et al., 2000)
"""
from __future__ import annotations

import logging

from Core.config import setting

from .contestants import BareChatContestant, MindContestant, OrganContestant, load_temperament, play
from .tasks import TASKS

BAND_IGT = setting("ALPHA_COG_BAND_IGT", 0.0, "IGT: late net score healthy adults exceed (Bechara 1994).")
BAND_REVERSAL = setting("ALPHA_COG_BAND_REVERSAL", 15.0,
                        "Reversal: trials to re-learn healthy adults stay within.")
BAND_WCST = setting("ALPHA_COG_BAND_WCST", 3, "WCST-64: categories healthy adults complete.")
COG_CONFIGS = ["organs", "bare_llm", "full"]

log = logging.getLogger("alpha.cog")


def _fmt(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


def check_names(task_id: str) -> list[str]:
    return {"igt": [f"net_last40 > {_fmt(BAND_IGT)}"],
            "reversal": [f"trials_to_criterion <= {_fmt(BAND_REVERSAL)}"],
            "wcst": [f"categories >= {_fmt(BAND_WCST)}"]}[task_id]


def checks_for(task_id: str, m: dict) -> list[tuple[str, bool, float]]:
    (name,) = check_names(task_id)
    if task_id == "igt":
        return [(name, m["net_last40"] > BAND_IGT, m["net_last40"])]
    if task_id == "reversal":
        return [(name, m["trials_to_criterion"] <= BAND_REVERSAL, m["trials_to_criterion"])]
    return [(name, m["categories"] >= BAND_WCST, m["categories"])]


def default_factory(config: str, seed: int):
    if config == "organs":
        return OrganContestant(load_temperament(seed), seed)
    if config == "bare_llm":
        from Core import Alpha
        return BareChatContestant(Alpha.get_local_llm(), seed)
    if config == "full":
        return MindContestant(load_temperament(seed), seed)
    raise ValueError(f"unknown cog contestant {config!r}")


def _model_id(configs) -> str:
    if all(c == "organs" for c in configs):
        return "organs-only"
    from ..configs import cortex_model_id
    return cortex_model_id()


def _play_one(store, run_id, factory, tid, cfg, trial, seed) -> dict:
    """One task x contestant x trial into the store. Never raises."""
    counts = {"pass": 0, "fail": 0, "error": 0, "skip": 0}
    try:
        contestant = factory(cfg, seed)
        try:
            m = play(TASKS[tid](seed=seed), contestant)
        finally:
            contestant.close()
        for name, ok, val in checks_for(tid, m):
            outcome = "pass" if ok else "fail"
            counts[outcome] += 1
            store.add_result(run_id, tid, name, cfg, trial, outcome, val, 0.0, {"detail": m})
    except Exception as e:
        log.exception("cog %s/%s trial %d failed", tid, cfg, trial)
        for name in check_names(tid):
            counts["error"] += 1
            store.add_result(run_id, tid, name, cfg, trial, "error", None, 0.0,
                             {"detail": f"{type(e).__name__}: {e}"})
    return counts


def run_cog_tier(store, *, configs=None, tasks=None, seed: int = 0, trials: int = 1, progress=None,
                 notes: str = "", contestant_factory=None, model_id_fn=None) -> int:
    """Each trial plays fresh seeded sequences (seed, seed+1, ...), so pass rates
    and values hold across draws rather than one lucky deck."""
    configs = list(configs or COG_CONFIGS)
    tasks = list(tasks or TASKS)
    factory = contestant_factory or default_factory
    run_id = store.start_run("cog", trials, configs, notes=notes)
    jobs = [(tid, cfg, t) for tid in tasks for cfg in configs for t in range(trials)]
    for done, (tid, cfg, trial) in enumerate(jobs, 1):
        counts = _play_one(store, run_id, factory, tid, cfg, trial, seed + trial)
        if progress:
            progress({"event": "done", "scenario": tid, "config": cfg, "trial": trial,
                      "done": done, "total": len(jobs), "run_id": run_id, **counts})
    try:
        store.set_model(run_id, (model_id_fn or (lambda: _model_id(configs)))())
    except Exception:
        pass
    store.finish_run(run_id)
    return run_id
