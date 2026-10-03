"""CLI for the Proving Ground.

  python -m ProvingGround run --tier smoke [--configs full,bare_llm] [--trials 3]
                              [--scenario ID ...] [--keep] [--judge] [--notes TEXT]
  python -m ProvingGround run --tier grid [--envs empty,doorkey] [--episodes N] [--watch]
  python -m ProvingGround run --tier climb [--configs map_organs,predictive_organs] [--trials N] [--watch]
  python -m ProvingGround run --tier transfer [--configs predictive_organs,predictive_fused] [--trials N] [--watch]
  python -m ProvingGround run --tier long [--life month] [--days N] [--configs full,bare_llm] [--trials N]
  python -m ProvingGround fork NAME | promote NAME
  python -m ProvingGround practice --fork NAME [--days 30] [--people 3] [--turns 6] [--partner Alpha.gguf]
  python -m ProvingGround health [--fork NAME | --live]
  python -m ProvingGround report [--run ID]
  python -m ProvingGround list

`run` loads the local cortex (operator-run, never part of the fast suite) and
exits 1 when the run regressed against the previous comparable run.
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCENARIOS_DIR = os.path.join(HERE, "scenarios")
from Core.config import setting  # noqa: E402

DEFAULT_TRIALS = {
    "smoke": setting("ALPHA_PG_TRIALS_SMOKE", 3, "Trials per scenario x config in the smoke tier."),
    "full": setting("ALPHA_PG_TRIALS_FULL", 3, "Trials per scenario x config in the full tier."),
    "cog": setting("ALPHA_PG_TRIALS_COG", 3, "Seeds per cognitive task x contestant in the cog tier."),
    "pc": 1,
}


def _report(store, run_id) -> int:
    from .report import regressions, render
    run = store.run(run_id)
    if run is None:
        print(f"no run {run_id}")
        return 2
    rates = store.rates(run_id)
    prev_id = store.previous_run(run_id)
    prev = store.rates(prev_id) if prev_id is not None else None
    print(render(run, rates, prev))
    return 1 if prev is not None and regressions(rates, prev, run["trials"]) else 0


def main(argv=None) -> int:
    sys.path.insert(0, os.path.dirname(HERE))
    ap = argparse.ArgumentParser(prog="python -m ProvingGround")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a tier of scenarios across configs")
    r.add_argument("--tier", default="smoke", choices=["smoke", "full", "pc", "cog", "grid", "climb",
                                                                "transfer", "long"])
    r.add_argument("--configs", default=None, help="comma list (default: all)")
    r.add_argument("--trials", type=int, default=None)
    r.add_argument("--scenario", action="append", default=None)
    r.add_argument("--keep", action="store_true", help="keep sandboxes for debugging")
    r.add_argument("--judge", action="store_true", help="enable self-graded judge checks")
    r.add_argument("--notes", default="")
    r.add_argument("--fork", default=None, help="start every scenario from this fork (a copy of a mind)")
    r.add_argument("--envs", default=None, help="grid tier: comma list of empty,doorkey,multiroom")
    r.add_argument("--episodes", type=int, default=None, help="grid tier: episodes per environment")
    r.add_argument("--watch", action="store_true", help="grid tier: show MiniGrid's window while playing")
    r.add_argument("--life", default="month", help="long tier: the life script (ProvingGround/longrun/lives)")
    r.add_argument("--days", type=int, default=None, help="long tier: live only the first N days")
    p = sub.add_parser("report", help="print a run's scorecard")
    p.add_argument("--run", type=int, default=None)
    sub.add_parser("list", help="list scenarios and recent runs")
    g = sub.add_parser("grow", help="let a fork plan, read and quiz its own curriculum (Phase 8c)")
    g.add_argument("fork")
    g.add_argument("--stages", type=int, default=1)
    g.add_argument("--no-gate", action="store_true", help="skip the before/after scenario gate")
    f = sub.add_parser("fork", help="copy the live mind into ProvingGround/forks/NAME")
    f.add_argument("name")
    pr = sub.add_parser("promote", help="back up live state, then copy a fork over it (Alpha must be stopped)")
    pr.add_argument("name")
    pc = sub.add_parser("practice", help="a partner model plays people who talk with a fork (Phase 15-P)")
    pc.add_argument("--fork", required=True)
    pc.add_argument("--days", type=int, default=30)
    pc.add_argument("--people", type=int, default=3, help="how many of the personas take part")
    pc.add_argument("--turns", type=int, default=6, help="messages per conversation")
    pc.add_argument("--partner", default=None, help="the partner GGUF (default ALPHA_PARTNER_MODEL)")
    pc.add_argument("--url", default=None, help="a llama-server for the partner instead of the GGUF")
    h = sub.add_parser("health", help="are the organs' signals alive? (read-only)")
    hg = h.add_mutually_exclusive_group()
    hg.add_argument("--fork", default=None)
    hg.add_argument("--live", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "fork":
        from .forks import fork
        print(f"forked live state to {fork(args.name)}")
        return 0
    if args.cmd == "promote":
        from .forks import promote
        print(f"promoted {args.name}; the previous live state is backed up in {promote(args.name)}")
        return 0
    if args.cmd == "health":
        from Core.paths import state_dir
        from .forks import fork_path
        from .health import health, render
        where = fork_path(args.fork) if args.fork else state_dir()
        print(render(health(where), args.fork or "live"))
        return 0
    if args.cmd == "practice":
        from .autobench import cortex_ok
        from .practice import Partner, practice

        def practice_progress(ev):
            if ev["event"] == "day":
                rate = f"{ev['passed']}/{ev['probes']}" if ev["probes"] else "-"
                print(f"day {ev['day']}: {ev['turns']} messages so far, asked-back facts remembered {rate}",
                      flush=True)
            elif ev["event"] == "probe":
                print(f"  {ev['who']} asked back {ev['fact']}: {'remembered' if ev['ok'] else 'missed'}", flush=True)
        if not cortex_ok():
            print("not run: the cortex is unreachable (python -m tools.cortex_server)")
            return 2
        r = practice(args.fork, args.days, args.people, args.turns,
                     partner=Partner(model=args.partner, url=args.url), cortex_check=cortex_ok,
                     progress=practice_progress)
        print(f"\nfork {r['fork']}: {r['days']} days lived, {r['turns']} messages, "
              f"asked-back facts remembered {r['passed']}/{r['probes']}"
              + (f" (stopped: {r['stopped']})" if r["stopped"] else ""))
        print(f"next: python -m ProvingGround health --fork {r['fork']}")
        return 0 if not r["stopped"] else 2

    if args.cmd == "grow":
        from .growth import grow

        def grow_progress(ev):
            if ev.get("event") == "grow" and ev.get("status") == "reading":
                print(f"stage '{ev['stage']}': reading {', '.join(ev['topics'])}", flush=True)
            elif ev.get("event") == "grow":
                ret = "-" if ev["retention"] is None else f"{ev['retention']:.2f}"
                print(f"  {ev['status']}: {ev['facts']} facts, quiz {ev['quiz']:.2f}, "
                      f"retention {ret}", flush=True)
        from .autobench import cortex_ok
        if not cortex_ok():
            print("not run: the cortex is unreachable (python -m tools.cortex_server)")
            return 2
        r = grow(args.fork, args.stages, gate=not args.no_gate, progress=grow_progress)
        print(f"\nverdict: {r['verdict']}" + (f" (stopped: {r['stopped']})" if r.get("stopped") else ""))
        if r.get("gate") and r["gate"]["fell"]:
            print("fell: " + "; ".join(r["gate"]["fell"]))
        return 0 if r["verdict"] == "ready" else 1

    from .scenario import load_dir
    from .store import ResultStore
    store = ResultStore()

    if args.cmd == "list":
        for s in load_dir(SCENARIOS_DIR):
            print(f"{s.tier:<6} {s.id:<28} {len(s.checks())} checks  {s.tests}")
        print()
        for run in store.runs(10):
            print(f"run {run['run_id']}: {run['tier']} commit={run['git_commit']}"
                  f" cortex={run['model_id']} finished={bool(run['finished'])}")
        return 0

    if args.cmd == "report":
        run_id = args.run or store.latest_run()
        if run_id is None:
            print("no finished runs yet")
            return 2
        return _report(store, run_id)

    if args.tier == "long":
        # a month of simulated life (Phase 15-B)
        from .autobench import cortex_ok
        from .configs import cortex_model_id
        from .longrun import compile_life, load_life, run_long
        from .longrun.run import render_summary
        from .runner import CortexDown
        schedule = compile_life(load_life(args.life), args.days)
        configs = args.configs.split(",") if args.configs else ["full", "bare_llm"]
        print(f"life {schedule.life.id}: {schedule.days} days, {len(schedule.conversations())} conversations, "
              f"{len(schedule.probes())} probes; configs {', '.join(configs)}", flush=True)

        def long_progress(ev):
            if ev["event"] == "day":
                print(f"{ev['config']} t{ev['trial']}: day {ev['day']}/{ev['of']} "
                      f"({ev['passed']}/{ev['probes']} checks passed so far)", flush=True)
            elif ev["event"] == "aborted":
                print(f"ABORTED ({ev['config']} t{ev['trial']}): {ev['reason']} (run left unfinished)", flush=True)
        try:
            run_id, summaries = run_long(schedule, configs, args.trials or 1, store, keep=args.keep,
                                         cortex_check=cortex_ok, notes=args.notes, progress=long_progress,
                                         model_id_fn=cortex_model_id)
        except CortexDown as e:
            print(f"not run: {e}")
            return 2
        code = _report(store, run_id)
        print(render_summary(summaries))
        return code

    if args.tier == "cog":
        # classic cognitive tasks: organs vs bare model vs full mind (Phase 9a)
        from .cognition.tier import COG_CONFIGS, run_cog_tier

        def cog_progress(ev):
            print(f"[{ev['done']}/{ev['total']}] {ev['scenario']} {ev['config']} t{ev['trial']}: "
                  f"pass={ev['pass']} fail={ev['fail']} error={ev['error']}", flush=True)
        run_id = run_cog_tier(store, configs=args.configs.split(",") if args.configs else COG_CONFIGS,
                              trials=args.trials or DEFAULT_TRIALS["cog"],
                              progress=cog_progress, notes=args.notes)
        print()
        return _report(store, run_id)

    if args.tier == "climb":
        # the climbing curriculum: harder worlds, mazes, new physics on every rung (Phase 9b-D)
        from .embodied.climb import CLIMB_CONFIGS, LADDER, run_climb_tier

        def climb_progress(ev):
            print(f"{ev['config']} t{ev['trial']}: rung {ev['rung']}/{len(LADDER)} {ev['name']} [{ev['rules']}] "
                  f"{'promoted' if ev['promoted'] else 'PLATEAU'} after {ev['episodes']} episodes "
                  f"({ev['solved']} solved)", flush=True)
        run_id = run_climb_tier(store, configs=args.configs.split(",") if args.configs else CLIMB_CONFIGS,
                                trials=args.trials or 1, progress=climb_progress, notes=args.notes,
                                watch=args.watch)
        print()
        return _report(store, run_id)

    if args.tier == "transfer":
        # does one lesson carry to related things? (Phase 10-A)
        from .embodied.transfer import TRANSFER_CONFIGS, run_transfer_tier

        def transfer_progress(ev):
            if "error" in ev:
                print(f"{ev['scenario']} {ev['config']} t{ev['trial']}: ERROR {ev['error']}", flush=True)
                return
            t, n = ev["lesson"], ev["control"]
            print(f"{ev['scenario']} {ev['config']} t{ev['trial']}: zero-shot {'yes' if ev['zero_shot'] else 'no'}, "
                  f"lesson {t['solved']}/{t['episodes']} solved {t['deaths']} deaths {t['steps']} steps vs control "
                  f"{n['solved']}/{n['episodes']} solved {n['deaths']} deaths {n['steps']} steps "
                  f"-> savings {'yes' if ev['savings'] else 'no'}", flush=True)
        run_id = run_transfer_tier(store, configs=args.configs.split(",") if args.configs else TRANSFER_CONFIGS,
                                   trials=args.trials or 1, progress=transfer_progress, notes=args.notes,
                                   watch=args.watch)
        print()
        return _report(store, run_id)

    if args.tier == "grid":
        # MiniGrid gridworlds: the cognitive map vs raw organs vs random vs the models (Phase 9b)
        from .embodied.tier import GRID_CONFIGS, run_grid_tier

        def grid_progress(ev):
            print(f"[{ev['done']}/{ev['total']}] {ev['scenario']} {ev['config']}: "
                  f"pass={ev['pass']} fail={ev['fail']} error={ev['error']}", flush=True)
        run_id = run_grid_tier(store, configs=args.configs.split(",") if args.configs else GRID_CONFIGS,
                               envs=args.envs.split(",") if args.envs else None,
                               episodes=args.episodes, progress=grid_progress, notes=args.notes,
                               watch=args.watch)
        print()
        return _report(store, run_id)

    if args.tier == "pc":
        # the predictive organ's curricula: embeddings only, no cortex needed
        from Memory_Drive.GraphMemory.embeddings import get_default_embedder
        from .pc_curricula import PC_CONFIGS, run_pc_tier
        emb = get_default_embedder()

        def pc_progress(ev):
            print(f"[{ev['done']}/{ev['total']}] {ev['scenario']} {ev['config']}", flush=True)
        run_id = run_pc_tier(store, emb.embed, notes=args.notes, progress=pc_progress,
                             configs=args.configs.split(",") if args.configs else PC_CONFIGS)
        print()
        return _report(store, run_id)

    from .configs import DEFAULT_CONFIGS, local_judge
    from .runner import run as run_matrix
    configs = args.configs.split(",") if args.configs else DEFAULT_CONFIGS
    scenarios = load_dir(SCENARIOS_DIR, tier=args.tier, ids=args.scenario)
    if not scenarios:
        print("no scenarios matched")
        return 2
    trials = args.trials or DEFAULT_TRIALS.get(args.tier, 1)

    def progress(ev):
        if ev["event"] == "aborted":
            print(f"ABORTED after {ev['done']}/{ev['total']}: {ev['reason']} (run left unfinished)", flush=True)
        if ev["event"] == "done":
            print(f"[{ev['done']}/{ev['total']}] {ev['scenario']} {ev['config']} "
                  f"t{ev['trial']}: pass={ev['pass']} fail={ev['fail']} "
                  f"error={ev['error']} skip={ev['skip']}", flush=True)

    from .autobench import cortex_ok
    from .runner import CortexDown
    try:
        run_id = run_matrix(scenarios, configs, trials, store, tier=args.tier,
                            judge=local_judge if args.judge else None, keep=args.keep,
                            progress=progress, notes=args.notes, fork=args.fork, cortex_check=cortex_ok)
    except CortexDown as e:
        print(f"not run: {e}")
        return 2
    print()
    return _report(store, run_id)


if __name__ == "__main__":
    raise SystemExit(main())
