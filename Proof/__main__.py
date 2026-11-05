"""python -m Proof run [--trials N] [--claims remembers,updates,people,reads]
                      [--contestants alpha,bare,rag] [--resume EVIDENCE.jsonl]
python -m Proof report [EVIDENCE.jsonl]     re-render PROOF.md (default: the latest run)
"""
from __future__ import annotations

import argparse
import glob
import logging
import os
import sys
from functools import partial

print = partial(print, flush=True)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def main(argv=None) -> int:
    from Proof.claims import CLAIMS
    from Proof.contestants import CONTESTANTS
    from Proof.run import EVIDENCE_DIR, CortexDown, run, write_report

    ap = argparse.ArgumentParser(prog="python -m Proof")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--trials", type=int, default=10)
    r.add_argument("--claims", default=",".join(CLAIMS))
    r.add_argument("--contestants", default=",".join(CONTESTANTS))
    r.add_argument("--resume", default=None)
    p = sub.add_parser("report")
    p.add_argument("evidence", nargs="?", default=None)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    if args.cmd == "run":
        try:
            ev = run(args.claims.split(","), args.contestants.split(","), args.trials, evidence=args.resume)
        except CortexDown as e:
            print(f"not run: {e}")
            return 2
    else:
        ev = args.evidence
        if ev is None:
            runs = sorted(glob.glob(os.path.join(EVIDENCE_DIR, "run-*.jsonl")))
            if not runs:
                print("no runs yet: python -m Proof run")
                return 2
            ev = runs[-1]
    path = write_report(ev)
    print(open(path, encoding="utf-8").read().split("## One trial")[0])
    print(f"written: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
