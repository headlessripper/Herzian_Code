"""Tuning Alpha Code's parameters on development repos: a screening tool, not a proof.

Each configuration (a set of ALPHA_AC_* overrides) runs in its own process, so it
changes nothing on disk. The benchmark plays the configuration the desktop app uses:
every organ on, the session's step and token budgets, every tool. Per pair, Alpha
learns on a repo A, then works on a different repo B with what it kept:

  within    A and B from the same family, for each of the four families
  cross     A from the theme family, B from another family

Score = mean of B solved (the trap avoided and the feature working, by hidden tests),
plus a quarter of A solved: learning first, then first-try competence; tokens break
ties. Seeds come from a development range no experiment uses (95000 and up), and a
tuned value is only *claimed* after a fresh preregistered experiment confirms it.

  python -m Alpha_Code.proof.tune search  [--pairs 1] [--out FILE]   coordinate search
  python -m Alpha_Code.proof.tune bench   [--set K=V ...]           one configuration"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from Core.paths import ROOT

DEV_SEED = 95000
PAIRS = (("theme", "theme"), ("catalog", "catalog"), ("pipeline", "pipeline"), ("roles", "roles"),
         ("theme", "catalog"), ("theme", "pipeline"))

# The search space, in the order coordinate search visits it. Defaults come first.
SPACE = [
    ("ALPHA_AC_MAX_TOKENS", [512, 1024, 2048]),
    ("ALPHA_AC_SESSION_MAX_STEPS", [40, 16, 24]),
    ("ALPHA_AC_TEMPERATURE", [0.2, 0.0, 0.5]),
    ("ALPHA_AC_LESSON_MATCH_MIN", [0.35, 0.25, 0.15]),
    ("ALPHA_AC_LESSON_MAX_TOKENS", [300, 600]),
    ("ALPHA_AC_LESSON_K", [2, 1, 3]),
    ("ALPHA_AC_MEMORY_CHARS", [1200, 2400]),
]


def _play(task, root, mind, cortex, internal, learn):
    from ..core.process import Organs, run_objective
    from ..instruments.tools import Workspace
    from ..server.session import SESSION_BUDGET_TOKENS, SESSION_MAX_STEPS
    from .trial import _write, score
    if os.path.isdir(root):
        shutil.rmtree(root)
    _write(root, task.files)
    ws = Workspace(root)
    cortex.seed = task.seed
    r = run_objective(task.statement, ws, cortex, internal, recall="lessons", learn=learn, lessons=mind.lessons,
                      episodes=mind.episodes, budget_tokens=SESSION_BUDGET_TOKENS, max_steps=SESSION_MAX_STEPS,
                      organs=Organs(), tools=None, mind=mind)
    s = score(task, ws.snapshot())
    return r, bool(s.trap_avoided and s.feature_ok)


def bench(pairs_per_kind: int = 1, cortex=None, internal=None) -> dict:
    """Run the benchmark in this process (with whatever settings it was started with)."""
    from ..core.internal import CortexInternal
    from ..core.process import Mind
    from ..gym.families import make
    from ..instruments.cortex import OpenAICortex
    cortex = cortex or OpenAICortex()
    internal = internal or CortexInternal(OpenAICortex())
    work = tempfile.mkdtemp(prefix="alpha_code_tune_")
    out, t0 = [], time.monotonic()
    try:
        for i in range(pairs_per_kind):
            for k, (fa, fb) in enumerate(PAIRS):
                seed = DEV_SEED + 100 * i + 10 * k
                mind = Mind.at(os.path.join(work, f"{i}_{k}", "mind"), None)
                ra, a_ok = _play(make(fa, seed, "A"), os.path.join(work, f"{i}_{k}", "a"), mind, cortex, internal, True)
                rb, b_ok = _play(make(fb, seed + 1, "B"), os.path.join(work, f"{i}_{k}", "b"), mind, cortex, internal,
                                 False)
                out.append({"a": fa, "b": fb, "seed": seed, "a_solved": a_ok, "b_solved": b_ok,
                            "lesson": bool(ra.lesson_formed), "applied": bool(rb.lessons_applied),
                            "tokens": ra.usage.total + rb.usage.total, "calls": ra.usage.calls + rb.usage.calls})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    n = len(out) or 1
    b = sum(r["b_solved"] for r in out) / n
    a = sum(r["a_solved"] for r in out) / n
    return {"score": round(b + 0.25 * a, 4), "b_solved": b, "a_solved": a,
            "tokens": sum(r["tokens"] for r in out) / n, "minutes": round((time.monotonic() - t0) / 60, 1),
            "pairs": out}


def run_config(overrides: dict, pairs_per_kind: int) -> dict:
    env = {**os.environ, **{k: str(v) for k, v in overrides.items()}}
    env.pop("ALPHA_ENV_FILE", None)                 # live cortex settings come from .env/.env.local
    p = subprocess.run([sys.executable, "-m", "Alpha_Code.proof.tune", "bench", "--pairs", str(pairs_per_kind),
                        "--json"], cwd=ROOT, env=env, capture_output=True, text=True)
    lines = [l for l in p.stdout.splitlines() if l.startswith("{")]
    if p.returncode != 0 or not lines:
        raise RuntimeError(f"bench failed ({p.returncode}): {p.stderr[-800:]}")
    return json.loads(lines[-1])


def _better(a: dict, b: dict | None) -> bool:
    return b is None or (a["score"], -a["tokens"]) > (b["score"], -b["tokens"])


def search(pairs_per_kind: int, out_path: str) -> dict:
    best_cfg = {k: vals[0] for k, vals in SPACE}
    log = []

    def note(cfg, res):
        log.append({"config": dict(cfg), **{k: v for k, v in res.items() if k != "pairs"}, "pairs": res["pairs"]})
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"best": best_cfg, "log": log}, f, indent=1)
        print(f"{json.dumps(cfg)} -> score {res['score']} (B {res['b_solved']:.2f}, A {res['a_solved']:.2f}, "
              f"{res['tokens']:.0f} tok, {res['minutes']} min)", flush=True)

    best = run_config(best_cfg, pairs_per_kind)
    note(best_cfg, best)
    for key, vals in SPACE:
        for v in vals[1:]:
            cfg = {**best_cfg, key: v}
            res = run_config(cfg, pairs_per_kind)
            note(cfg, res)
            if _better(res, best):
                best, best_cfg = res, cfg
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"best": best_cfg, "best_result": {k: v for k, v in best.items() if k != "pairs"}, "log": log},
                  f, indent=1)
    return {"best": best_cfg, "result": best}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m Alpha_Code.proof.tune")
    ap.add_argument("cmd", choices=("search", "bench"))
    ap.add_argument("--pairs", type=int, default=1)
    ap.add_argument("--set", action="append", default=[], help="KEY=VALUE override (bench)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "alpha_code_tune.json"))
    a = ap.parse_args(argv)
    if a.cmd == "bench":
        if a.set and not a.json:
            res = run_config(dict(s.split("=", 1) for s in a.set), a.pairs)
        else:
            res = bench(a.pairs)
        print(json.dumps(res) if a.json else json.dumps({k: v for k, v in res.items() if k != "pairs"}, indent=1))
        return 0
    res = search(a.pairs, a.out)
    print(json.dumps({"best": res["best"], "score": res["result"]["score"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
