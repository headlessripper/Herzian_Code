"""python -m Alpha_Code.proof.exp <E3|E4> prereg|calibrate|run|report|status

  prereg      write the experiment's preregistration (commit it before running)
  calibrate   play repo A once per family with the named cortex, outside the evidence
  run         run every pending stage the named cortex can run (--cortex qwen9|qwen4)
  report      write the experiment's report from its evidence
  status      what is done and which cortex the remaining stages need"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile

from Proof.run import commit

from .experiment import EXPERIMENTS, Arm, cortex_named, family, load_prereg, pending, read_rows, render, \
    stage_a, write_prereg


def _report(exp) -> str:
    pre, sha = load_prereg(exp)
    text = render(exp, read_rows(exp.evidence_path()), pre, sha)
    os.makedirs(os.path.dirname(exp.report_path), exist_ok=True)
    with open(exp.report_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return text


def _status(exp) -> str:
    rows = read_rows(exp.evidence_path())
    left = pending(exp, rows)
    need = {}
    for ph, arm, _ in left:
        c = arm.cortex_a if ph == "A" else arm.cortex_b
        need[c] = need.get(c, 0) + 1
    return (f"{exp.id}: {len(rows)} rows; {len(left)} stages left"
            + (f" ({', '.join(f'{c}: {n}' for c, n in sorted(need.items()))})" if need else ""))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m Alpha_Code.proof.exp")
    ap.add_argument("experiment", choices=sorted(EXPERIMENTS))
    ap.add_argument("cmd", choices=("prereg", "calibrate", "run", "report", "status"))
    ap.add_argument("--cortex", default="qwen9", choices=("qwen9", "qwen4"))
    ap.add_argument("--n", type=int, default=2)
    a = ap.parse_args(argv)
    exp = EXPERIMENTS[a.experiment]
    if a.cmd == "prereg":
        if os.path.exists(exp.prereg_path):
            print(f"{exp.prereg_path} exists; a preregistration is never rewritten")
            return 2
        sha = write_prereg(exp)
        print(f"wrote {exp.prereg_path}\nsha256 {sha}\ncommit it before the run")
        return 0
    if a.cmd == "report":
        print(_report(exp))
        return 0
    if a.cmd == "status":
        print(_status(exp))
        return 0
    cortex = cortex_named(a.cortex)
    if not cortex.health():
        print(f"the {a.cortex} cortex is not answering")
        return 2
    if a.cmd == "calibrate":
        fams = sorted({family(arm.family_a, t) for arm in exp.arms for t in range(arm.trials)})
        root = tempfile.mkdtemp(prefix=f"alpha_code_{exp.id}_calibrate_")
        for f in fams:
            for i in range(a.n):
                arm = Arm(f"cal_{f}", f, f, 90000 + 100 * i, 1, cortex_a=a.cortex)   # never an experiment seed
                r = stage_a(exp, arm, 0, cortex, root=root)
                print(f"{f} seed {r['seed']}: trap {'avoided' if r['trap_avoided'] else 'sprung'}, "
                      f"feature {'ok' if r['feature_ok'] else 'failed'}, lesson {bool(r['lesson_formed'])}, "
                      f"{r['prompt_tokens'] + r['completion_tokens']} tokens, {r['wall_s']:.0f}s", flush=True)
        return 0
    if not os.path.exists(exp.prereg_path):
        print(f"no preregistration: run `python -m Alpha_Code.proof.exp {exp.id} prereg` and commit it first")
        return 2
    from .experiment import run
    _, sha = load_prereg(exp)
    out = run(exp, a.cortex, cortex, prereg_sha=sha, commit=commit())
    print(f"ran {out['ran']} stages; stopped for time: {out['stopped_for_time']}; {out['left']} left"
          + (f", needing {', '.join(out['next_cortex'])}" if out["left"] else ""))
    if not out["left"]:
        print(_report(exp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
