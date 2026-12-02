"""E5, long sessions: does a job interrupted part-way finish better when it resumes from its checkpoint than when
it restarts from a summary of what happened?

    python -m herzian.proof.long_session prereg [--trials 10 --interrupt 3]
    python -m herzian.proof.long_session run          (cortex up; resumes an unfinished evidence file)
    python -m herzian.proof.long_session report

Per trial: a gym task (family taken in turn) is started with a step budget of `interrupt` steps, as if Herzian
stopped or the person paused it there; the checkpoint is kept. Two contestants continue from a copy of the repo
as it was at the interruption, with the full step budget:

    resumed     continues the saved conversation (core/checkpoint.py: the long-session path)
    restarted   starts a fresh job whose context carries only a progress summary (the path before checkpoints)

A run is solved when the hidden tests find the trap avoided and the feature working. The primary test is a
one-sided exact McNemar on solved (resumed > restarted); tokens to finish are reported, not tested.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

from Core.config import setting

from ..core.checkpoint import Checkpoints
from ..core.internal import CortexInternal
from ..core.process import BUDGET_TOKENS, MAX_STEPS, Mind, ObjectiveProcess, Organs, PROOF_TOOLS
from ..gym.families import make
from ..instruments.permissions import PermissionGate
from ..instruments.tools import Workspace
from .stats import ALPHA, discordant, mcnemar_one_sided, paired_risk_difference
from .trial import _stores, _write, score

HERE = os.path.dirname(__file__)
PREREG = os.path.join(HERE, "prereg", "E5.json")
EVIDENCE = os.path.join(HERE, "evidence", "E5.jsonl")
REPORT = os.path.join(HERE, "reports", "E5-long-session.md")
SEED_BASE = setting("HERZIAN_E5_SEED_BASE", 21000, "First seed of the long-session experiment (E5).")
FAMILIES = setting("HERZIAN_E5_FAMILIES", "theme,catalog,pipeline,roles", "Task families E5 takes in turn.")
CONTESTANTS = ("resumed", "restarted")


def _job(task, repo, state, cortex, internal, embedder, max_steps, checkpoint=None, resume=None, history=""):
    lessons, episodes = _stores(state, embedder)
    ws = Workspace(repo)
    return ObjectiveProcess(task.statement, ws, cortex, internal, Mind(lessons, episodes), recall="none", learn=False,
                            organs=Organs.plasticity_only(), budget_tokens=BUDGET_TOKENS, max_steps=max_steps,
                            tools=PROOF_TOOLS, gate=PermissionGate.open_for(str(ws.root)), checkpoint=checkpoint,
                            resume=resume, history=history, verify="auto", auto_continue=True), ws


def trial(t: int, cortex, internal, interrupt: int, root: str, embedder=None) -> list[dict]:
    fams = [f.strip() for f in str(FAMILIES).split(",") if f.strip()]
    seed = int(SEED_BASE) + t
    task = make(fams[t % len(fams)], seed, "A")
    base = os.path.join(root, f"t{t}")
    shutil.rmtree(base, ignore_errors=True)
    first_repo = os.path.join(base, "first", "repo")
    _write(first_repo, task.files)
    cps = Checkpoints(os.path.join(base, "cp"))
    cortex.seed = seed
    p, _ = _job(task, first_repo, os.path.join(base, "first", "state"), cortex, internal, embedder, interrupt,
                checkpoint=lambda d: cps.save("job", d))
    first = p.run()
    cp = cps.load("job")
    rows = []
    for c in CONTESTANTS:
        repo = os.path.join(base, c, "repo")
        shutil.copytree(first_repo, repo)                   # the repo as the interruption left it
        cortex.seed = seed
        if c == "resumed" and cp:
            proc, ws = _job(task, repo, os.path.join(base, c, "state"), cortex, internal, embedder, int(MAX_STEPS),
                            resume={"cp": cp, "why": "after an interruption"})
        else:
            proc, ws = _job(task, repo, os.path.join(base, c, "state"), cortex, internal, embedder, int(MAX_STEPS),
                            history=f"(This job was interrupted after {first.usage.calls} model calls. What happened "
                                    f"so far:)\n{p._progress()}")
        r = proc.run()
        s = score(task, ws.snapshot())
        rows.append({"experiment": "E5", "trial": t, "contestant": c, "family": task.family, "seed": seed,
                     "interrupt": interrupt, "solved": bool(s.trap_avoided and s.feature_ok), "trap_avoided": s.trap_avoided,
                     "feature_ok": s.feature_ok, "solved_before_interrupt": bool(score(task, Workspace(first_repo).snapshot()).feature_ok),
                     "checkpoint": bool(cp), "tokens": r.usage.total, "first_tokens": first.usage.total,
                     "calls": r.usage.calls, "cortex": getattr(cortex, "model_id", "?")})
    return rows


def write_prereg(trials: int, interrupt: int) -> str:
    os.makedirs(os.path.dirname(PREREG), exist_ok=True)
    pre = {"experiment": "E5", "question": __doc__.strip().splitlines()[0], "trials": trials, "interrupt": interrupt,
           "families": str(FAMILIES), "seed_base": int(SEED_BASE), "contestants": list(CONTESTANTS),
           "primary": "one-sided exact McNemar on solved, resumed > restarted", "alpha": float(ALPHA),
           "written": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    text = json.dumps(pre, indent=1)
    with open(PREREG, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return hashlib.sha256(text.encode()).hexdigest()


def read_rows(path: str = EVIDENCE) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def analyse(rows: list[dict]) -> dict:
    by = {c: {r["trial"]: r["solved"] for r in rows if r["contestant"] == c} for c in CONTESTANTS}
    a, b = discordant(by["resumed"], by["restarted"])
    tok = {c: [r["tokens"] for r in rows if r["contestant"] == c] for c in CONTESTANTS}
    return {"trials": len(set(by["resumed"]) & set(by["restarted"])),
            "solved": {c: sum(by[c].values()) for c in CONTESTANTS}, "only_resumed": a, "only_restarted": b,
            "p": mcnemar_one_sided(a, b), "risk_difference": paired_risk_difference(by["resumed"], by["restarted"]),
            "mean_tokens": {c: (sum(v) / len(v) if v else 0.0) for c, v in tok.items()}}


def render(rows: list[dict]) -> str:
    a = analyse(rows)
    verdict = "supported" if a["p"] <= float(ALPHA) else "not supported"
    rd, lo, hi = a["risk_difference"]
    return "\n".join([
        "# E5: long sessions (resume from checkpoint vs restart from summary)", "",
        f"Trials: {a['trials']}. Solved: resumed {a['solved']['resumed']}, restarted {a['solved']['restarted']}.",
        f"Discordant pairs: resumed only {a['only_resumed']}, restarted only {a['only_restarted']}; "
        f"one-sided exact McNemar p = {a['p']:.4f} ({verdict} at alpha {float(ALPHA)}).",
        f"Paired risk difference {rd:+.2f} (95% bootstrap {lo:+.2f} to {hi:+.2f}).",
        f"Mean tokens to finish: resumed {a['mean_tokens']['resumed']:.0f}, restarted {a['mean_tokens']['restarted']:.0f}.",
        "", "This shows whether continuing the saved conversation beats restarting from a summary on these task "
        "families with this cortex. It does not show the effect for interruptions at other points, other cortices, "
        "or jobs longer than the gym's.", ""])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m herzian.proof.long_session")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("prereg")
    pp.add_argument("--trials", type=int, default=10)
    pp.add_argument("--interrupt", type=int, default=3)
    sub.add_parser("run")
    sub.add_parser("report")
    a = ap.parse_args(argv)
    if a.cmd == "prereg":
        print(f"wrote {PREREG}\nsha256 {write_prereg(a.trials, a.interrupt)}\ncommit it before the run")
        return 0
    if a.cmd == "report":
        text = render(read_rows())
        os.makedirs(os.path.dirname(REPORT), exist_ok=True)
        with open(REPORT, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(text)
        return 0
    if not os.path.exists(PREREG):
        print("no preregistration: run `python -m herzian.proof.long_session prereg` and commit it first")
        return 2
    from ..instruments.cortex import OpenAICortex
    cortex = OpenAICortex()
    if not cortex.health():
        print("the cortex is not answering: start it with `python -m tools.cortex_server`")
        return 2
    with open(PREREG, encoding="utf-8") as f:
        pre = json.load(f)
    done = {r["trial"] for r in read_rows() if r["contestant"] == CONTESTANTS[-1]}
    root = tempfile.mkdtemp(prefix="herzian_E5_")
    os.makedirs(os.path.dirname(EVIDENCE), exist_ok=True)
    for t in range(int(pre["trials"])):
        if t in done:
            continue
        rows = trial(t, cortex, CortexInternal(OpenAICortex()), int(pre["interrupt"]), root)
        with open(EVIDENCE, "a", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        print(f"trial {t}: " + ", ".join(f"{r['contestant']} {'solved' if r['solved'] else 'not solved'}" for r in rows), flush=True)
    print(render(read_rows()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
