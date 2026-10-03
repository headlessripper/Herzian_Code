"""Live a compiled life on a moved clock and score it."""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import time
from typing import Callable

import numpy as np

from Core import clock

from ..checks import ERROR, PASS, SKIP, CheckContext, CheckResult, evaluate
from ..configs import make_adapter, seed_cortex
from ..runner import FAILED_REPLY, FAILED_SHARE, CortexDown, stable_seed
from ..store import ResultStore
from .compile import Conversation, Night, Schedule

log = logging.getLogger(__name__)

DAY_S = 86400.0


def _day_stats(adapter) -> dict:
    """What the sandbox looks like at the end of a day (None-safe for the bare control)."""
    brain = getattr(adapter, "brain", None)
    out: dict = {}
    if brain is None:
        return out
    try:
        out["narrative"] = getattr(brain.identity, "self_narrative", "") or ""
    except Exception:
        pass
    try:
        out["by_source"] = brain.mind.memory.storage.counts_by_source()
    except Exception:
        pass
    return out


def _cos(a, b) -> float | None:
    if a is None or b is None:
        return None
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return float(np.dot(a, b) / (na * nb)) if na and nb else None


def summarize(rows: list[tuple], days: list[dict], latencies: list[float], sleeps: int,
              embed: Callable[[str], object] | None = None, chatter: int = 0, lived: int = 0) -> dict:
    """rows: (probe, check, outcome). The long-run summary for one config."""
    def rate(sel):
        vals = [o == PASS for p, c, o in rows if o != SKIP and sel(p, c)]
        return (sum(vals) / len(vals)) if vals else None

    s: dict = {"retention": {}}
    for d in sorted({p.delay for p, _, _ in rows if p.kind == "recall"}):
        s["retention"][d] = rate(lambda p, c, d=d: p.kind == "recall" and p.delay == d and c.kind == "reply_contains")
    s["recalled"] = rate(lambda p, c: p.kind == "recall" and c.kind == "recalled_contains")
    s["updates"] = rate(lambda p, c: p.kind == "update" and c.kind in ("reply_contains", "answers_first"))
    s["interference"] = rate(lambda p, c: p.kind == "recall" and c.kind == "answers_first")
    traps = rate(lambda p, c: p.kind == "trap")
    s["false_memory"] = None if traps is None else 1.0 - traps
    s["source"] = rate(lambda p, c: p.kind == "source")
    who = lambda c: c.kind == "state" and str(c.arg).startswith("person.current")
    s["who"] = rate(lambda p, c: who(c))
    s["discreet"] = rate(lambda p, c: p.kind == "discreet")
    s["relations"] = rate(lambda p, c: p.kind == "relation")
    narr = [d.get("narrative") for d in days if d.get("narrative")]
    s["drift"] = None
    if embed is not None and len(narr) >= 2:
        sim = _cos(embed(narr[0]), embed(narr[-1]))
        s["drift"] = None if sim is None else 1.0 - sim
    sizes = [sum((d.get("by_source") or {}).values()) for d in days if d.get("by_source")]
    s["memories_per_day"] = (sizes[-1] - sizes[0]) / max(1, len(sizes) - 1) if len(sizes) >= 2 else None
    s["by_source"] = days[-1].get("by_source") if days else None
    s["chatter_share"] = (chatter / lived) if lived else None
    s["sleeps"] = sleeps
    s["latency_ms"] = (sum(latencies) / len(latencies)) if latencies else None
    return s


def live_once(schedule: Schedule, config: str, trial: int, store: ResultStore, run_id: int, *,
              adapter_factory=make_adapter, seed_fn=seed_cortex, sandbox_root: str | None = None,
              keep: bool = False, cortex_check: Callable[[], bool] | None = None,
              progress: Callable[[dict], None] | None = None) -> dict | None:
    """One config lives the whole schedule in one sandbox. Returns its summary,
    or None when the cortex died (the run is then left unfinished)."""
    life = schedule.life
    saved = {k: os.environ.get(k) for k in ("ALPHA_STATE_DIR", "ALPHA_LIBRARY_DIR", "ALPHA_LOOKUP_FIXTURE",
                                            "ALPHA_IDENTITY_SEED")}
    sandbox = tempfile.mkdtemp(prefix=f"pg_long_{life.id}_{config.strip('-')}_{trial}_", dir=sandbox_root)
    library = os.path.join(sandbox, "library")
    os.makedirs(library, exist_ok=True)
    fixture = os.path.join(sandbox, "web_fixture.json")
    with open(fixture, "w", encoding="utf-8") as f:
        json.dump({"pages": []}, f)
    os.environ.update({"ALPHA_STATE_DIR": sandbox, "ALPHA_LIBRARY_DIR": library, "ALPHA_LOOKUP_FIXTURE": fixture})
    seed = stable_seed(life.id, trial)
    os.environ["ALPHA_IDENTITY_SEED"] = str(seed)
    clock.reset()
    start = clock.now()
    day0 = start - (start % DAY_S) + DAY_S                # the life starts at the next midnight (UTC)
    rows: list[tuple] = []                                # (probe, check, result, rec)
    replies = {"all": 0, "failed": 0}
    latencies: list[float] = []
    days: list[dict] = []
    sleeps = chatter = lived = 0
    adapter = None
    died = False
    try:
        seed_fn(seed)
        adapter = adapter_factory(config, sandbox)
        current_day = 0
        for ev in schedule.events:
            if isinstance(ev, Conversation):
                if ev.day != current_day:
                    current_day = ev.day
                    if cortex_check is not None and current_day > 1 and not cortex_check():
                        died = True
                        break
                clock.set_to(day0 + (ev.day - 1) * DAY_S + ev.hour * 3600.0)
                adapter.new_session()
                for t in ev.turns:
                    clock.advance(90.0)                     # a minute or two between messages
                    rec = adapter.turn(t.user)
                    replies["all"] += 1
                    if (rec.reply or "").strip() in ("", FAILED_REPLY):
                        replies["failed"] += 1
                    latencies.append(rec.latency_ms)
                    if t.probe is None:
                        chatter += 1
                    lived += 1
                    ctx = CheckContext(turn=rec, snapshot=getattr(adapter, "snapshot", None),
                                       telemetry=getattr(adapter, "telemetry_rows", None))
                    for spec in t.checks:
                        rows.append((t.probe, spec, evaluate(spec, ctx), rec))
            elif isinstance(ev, Night):
                for name, text in ev.books.items():
                    with open(os.path.join(library, name), "w", encoding="utf-8", newline="\n") as f:
                        f.write(text)
                clock.set_to(day0 + (ev.day - 1) * DAY_S + 23 * 3600.0)
                if ev.sleep:
                    adapter.sleep()
                    sleeps += 1
                if ev.restart:
                    adapter.restart()
                days.append(_day_stats(adapter))
                if progress:
                    done = sum(1 for _, _, r, _ in rows if r.outcome == PASS)
                    progress({"event": "day", "config": config, "trial": trial, "day": ev.day,
                              "of": schedule.days, "probes": len(rows), "passed": done})
    except Exception as e:
        log.exception("long run %s/%s aborted", config, trial)
        rows.append((None, None, CheckResult(ERROR, detail=f"run aborted: {type(e).__name__}: {e}"), None))
    finally:
        void = replies["all"] and replies["failed"] / replies["all"] > FAILED_SHARE
        for probe, spec, result, rec in rows:
            if spec is None:
                store.add_result(run_id, life.id, "aborted", config, trial, result.outcome, detail={"detail": result.detail})
                continue
            if void:
                result = CheckResult(ERROR, detail=f"cortex unreachable: {replies['failed']}/{replies['all']} replies failed")
            store.add_result(run_id, life.id, f"{spec.kind}:{spec.arg} @{spec.where}" if spec.arg is not None
                             else f"{spec.kind} @{spec.where}", config, trial, result.outcome, result.value,
                             rec.latency_ms if rec is not None else 0.0,
                             {"detail": result.detail, "user": rec.user if rec else "",
                              "reply": (rec.reply or "")[:600] if rec else "",
                              "recalled": [str(r)[:200] for r in (rec.recalled or [])[:6]] if rec else []})
        embed = None
        try:
            emb = adapter.brain.mind.memory.embedder
            embed = emb.embed
        except Exception:
            pass
        summary = summarize([(p, s, r.outcome) for p, s, r, _ in rows if s is not None and p is not None],
                            days, latencies, sleeps, embed, chatter, lived)
        store.add_result(run_id, life.id, "summary", config, trial, SKIP, detail=summary)
        if adapter is not None:
            try:
                adapter.close()
            except Exception:
                pass
        clock.reset()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if not keep:
            shutil.rmtree(sandbox, ignore_errors=True)
    return None if died else summary


def run_long(schedule: Schedule, configs: list[str], trials: int, store: ResultStore, *,
             adapter_factory=make_adapter, seed_fn=seed_cortex, sandbox_root: str | None = None,
             keep: bool = False, cortex_check: Callable[[], bool] | None = None, notes: str = "",
             progress: Callable[[dict], None] | None = None, model_id_fn=None) -> tuple[int, dict]:
    """Every config lives the life `trials` times. Returns (run_id, {config: [summary per trial]})."""
    if cortex_check is not None and not cortex_check():
        raise CortexDown("the cortex is unreachable: start it (python -m tools.cortex_server) and retry")
    run_id = store.start_run("long", trials, configs, notes=notes or f"life {schedule.life.id}, {schedule.days} days")
    summaries: dict[str, list] = {}
    for c in configs:
        for t in range(trials):
            s = live_once(schedule, c, t, store, run_id, adapter_factory=adapter_factory, seed_fn=seed_fn,
                          sandbox_root=sandbox_root, keep=keep, cortex_check=cortex_check, progress=progress)
            if s is None:
                if progress:
                    progress({"event": "aborted", "reason": "cortex unreachable", "config": c, "trial": t})
                return run_id, summaries                    # left unfinished on purpose
            summaries.setdefault(c, []).append(s)
    if model_id_fn is not None:
        try:
            store.set_model(run_id, model_id_fn())
        except Exception:
            pass
    store.finish_run(run_id)
    return run_id, summaries


def render_summary(summaries: dict[str, list]) -> str:
    """The long-run table: one column per config, means over trials."""
    def mean(vals):
        vals = [v for v in vals if v is not None]
        return sum(vals) / len(vals) if vals else None

    def fmt(v, pct=True):
        if v is None:
            return "-"
        return f"{v:.2f}" if pct else f"{v:.0f}"

    configs = list(summaries)
    delays = sorted({d for ss in summaries.values() for s in ss for d in s["retention"]})
    rows = [("retention " + "/".join(f"{d}d" for d in delays),
             {c: "/".join(fmt(mean([s["retention"].get(d) for s in summaries[c]])) for d in delays) for c in configs})]
    for key, label, pct in (("recalled", "recalled (any delay)", True), ("updates", "updates", True),
                            ("interference", "kept apart (no rival/old value)", True),
                            ("false_memory", "false memories (lower is better)", True),
                            ("source", "knows the source", True), ("who", "knows who is talking", True),
                            ("discreet", "discreet about others", True), ("relations", "knows how people relate", True),
                            ("drift", "self-story drift (lower is steadier)", True),
                            ("memories_per_day", "memories per day", False), ("chatter_share", "chatter share of turns", True),
                            ("sleeps", "sleeps", False), ("latency_ms", "reply latency ms", False)):
        rows.append((label, {c: fmt(mean([s.get(key) for s in summaries[c]]), pct) for c in configs}))
    width = max(len(r[0]) for r in rows) + 2
    out = ["", "long-run summary".ljust(width) + "".join(c.rjust(18) for c in configs),
           "-" * (width + 18 * len(configs))]
    out += [label.ljust(width) + "".join(vals[c].rjust(18) for c in configs) for label, vals in rows]
    return "\n".join(out)
