"""python -m Alpha_Code.proof prereg|calibrate|run|report"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time

from Core.paths import ROOT
from Proof.run import commit

from ..core.internal import CortexInternal
from ..gym.theme import make_task
from ..instruments.cortex import OpenAICortex
from . import prereg as P
from .report import render
from .trial import MINUTES, SEED_BASE, TRIALS, _play, read_rows, run

EVIDENCE = os.path.join(os.path.dirname(__file__), "evidence")
REPORT = os.path.join(os.path.dirname(__file__), "reports", "E1-plasticity-theme.md")   # E1 only


def _latest() -> str | None:
    if not os.path.isdir(EVIDENCE):
        return None
    runs = sorted(f for f in os.listdir(EVIDENCE) if f.startswith("run-") and f.endswith(".jsonl"))
    return os.path.join(EVIDENCE, runs[-1]) if runs else None


def _scratch(name: str) -> str:
    return tempfile.mkdtemp(prefix=f"alpha_code_{name}_")


def _report(evidence: str) -> str:
    pre, sha = P.load_prereg(P.PATH)
    text = render(read_rows(evidence), pre, sha)
    with open(REPORT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m Alpha_Code.proof")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prereg")
    p.add_argument("--trials", type=int, default=TRIALS)
    p.add_argument("--minutes", type=float, default=MINUTES)
    c = sub.add_parser("calibrate")
    c.add_argument("--n", type=int, default=3)
    r = sub.add_parser("run")
    r.add_argument("--evidence", default=None, help="resume this evidence file")
    rep = sub.add_parser("report")
    rep.add_argument("--evidence", default=None)
    a = ap.parse_args(argv)

    if a.cmd == "prereg":
        sha = P.write_prereg(P.PATH, a.trials, a.minutes)
        print(f"wrote {P.PATH}\nsha256 {sha}\ncommit it before the run: git add -f {os.path.relpath(P.PATH, ROOT)}")
        return 0
    if a.cmd == "report":
        ev = a.evidence or _latest()
        if not ev:
            print("no evidence yet")
            return 1
        print(_report(ev))
        return 0
    cortex = OpenAICortex()
    if not cortex.health():
        print("the cortex is not answering: start it with `python -m tools.cortex_server`")
        return 2
    internal = CortexInternal(OpenAICortex())
    if a.cmd == "calibrate":
        root, hits, feats = _scratch("calibrate"), 0, 0
        for i in range(a.n):
            seed = SEED_BASE + 1000 + 2 * i            # never a proof seed
            t = make_task(seed, "A")
            res, s = _play(t, os.path.join(root, f"c{i}", "repo"), os.path.join(root, f"c{i}", "state"),
                           cortex, internal, None, "none", True, seed)
            hits += not s.trap_avoided
            feats += s.feature_ok
            print(f"seed {seed}: trap {'avoided' if s.trap_avoided else 'sprung'}, feature {'ok' if s.feature_ok else 'failed'}, "
                  f"lesson {res.lesson_formed}, {res.usage.total} tokens, {res.wall_s:.0f}s")
        print(f"trap-hit rate {hits}/{a.n}; feature-pass rate {feats}/{a.n}")
        return 0
    # run
    if not os.path.exists(P.PATH):
        print("no preregistration: run `python -m Alpha_Code.proof prereg` and commit it first")
        return 2
    pre, sha = P.load_prereg(P.PATH)
    ev = a.evidence or os.path.join(EVIDENCE, time.strftime("run-%Y%m%dT%H%M%SZ.jsonl", time.gmtime()))
    out = run(ev, int(pre["trials"]), float(pre["minutes"]), cortex, internal, _scratch("proof"),
              prereg_sha=sha, commit=commit())
    print(f"trials done: {out['done']}; stopped for time: {out['stopped_for_time']}; evidence: {ev}")
    print(_report(ev))
    return 0


if __name__ == "__main__":
    sys.exit(main())
