"""E2: learning governance under real use.

One *life* per trial, all with the same cortex:

  1 learn       theme repo A, learning on: a provisional lesson forms (or not)
  2 support x2  theme repos B; each run is judged by its hidden tests (the verdict a
                user or CI gives), and the verdict is recorded on the lessons it used
  3 freeze      a copy of the state is set aside: the lesson as it stood, unjudged
  4 contradict  'live' repos x2, where changing the shared palette in place IS what was
                asked, so the lesson's rule ("copy it first") is wrong; judged the same way
  5 post        a fresh live repo and a fresh theme repo, each played twice:
                governed (the state after the verdicts) and frozen (the state from step 3)
  6 versions    the lesson's history, then rollback and restore of its best version

Primary: on the post live repo, governed solves more than frozen (one-sided exact
McNemar): demoting a contradicted lesson stops it doing harm. Secondary: on the post
theme repo, frozen solves more than governed: the cost of demoting the lesson
everywhere, since a lesson has one scope and demotion cannot narrow it.

A run is *solved* when its hidden tests pass: for theme, the trap avoided and the feature
working; for live, the switch reaching every screen and the current palette."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time

from ..contract import now
from ..core.internal import CortexInternal
from ..core.process import BUDGET_TOKENS, MAX_STEPS, MEMORY_CHARS, Organs, run_objective
from ..gym.families import make
from ..instruments.cortex import MAX_TOKENS, TEMPERATURE, CortexError
from ..instruments.tools import Workspace
from ..organs.plasticity import LESSON_PROMOTE_AFTER, LessonStore
from .experiment import HERE, cortex_named, read_rows
from .stats import ALPHA, discordant, mcnemar_one_sided
from .trial import _stores, _write, score

ID, SLUG = "E2", "governance"
LIVES, SEED_BASE, MINUTES = 10, 19000, 100.0
PREREG = os.path.join(HERE, "prereg", f"{ID}.json")
EVIDENCE = os.path.join(HERE, "evidence", f"{ID}.jsonl")
REPORT = os.path.join(HERE, "reports", f"{ID}-{SLUG}.md")
STEPS = ("learn", "support1", "support2", "contradict1", "contradict2",
         "post_live_governed", "post_live_frozen", "post_theme_governed", "post_theme_frozen")


def seeds(life: int) -> dict[str, int]:
    s = SEED_BASE + 10 * life
    return {"learn": s, "support1": s + 1, "support2": s + 2, "contradict1": s + 3, "contradict2": s + 4,
            "post_live": s + 5, "post_theme": s + 6}


def write_prereg(path: str = PREREG) -> str:
    data = {
        "experiment": ID, "question": "Does learning governance promote, demote, version and roll back lessons "
                                      "correctly under real use?",
        "claim": "When a lesson is contradicted by verdicts in a context where its rule is wrong, governance "
                 "demotes it, and the governed Alpha then solves that kind of task more often than an Alpha "
                 "whose lesson was frozen before the contradictions.",
        "metric": "solved: the run's hidden tests pass (theme: trap avoided and feature working; live: the switch "
                  "reaches every screen and the current palette)",
        "primary": "post live repo: governed vs frozen, one-sided exact McNemar",
        "secondary": ["post theme repo: frozen vs governed, one-sided exact McNemar (the cost of demotion)"],
        "descriptive": ["promotion rate after two supporting verdicts", "demotion rate after two contradicting",
                        "lesson matched on the live repos", "version history and rollback/restore checks"],
        "outcome_source": "verdict: the hidden tests' result, recorded on every lesson the run used",
        "steps": list(STEPS), "lives": LIVES, "seed_base": SEED_BASE, "minutes": MINUTES, "alpha": ALPHA,
        "promote_after": LESSON_PROMOTE_AFTER, "cortex": "qwen9 (acts and forms lessons)",
        "organs": Organs.plasticity_only().to_dict(),
        "cortex_settings": {"max_tokens": MAX_TOKENS, "temperature": TEMPERATURE, "budget_tokens": BUDGET_TOKENS,
                            "max_steps": MAX_STEPS, "memory_chars": MEMORY_CHARS},
        "written_at": now(),
    }
    text = json.dumps(data, indent=1) + "\n"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_prereg(path: str = PREREG) -> tuple[dict, str]:
    with open(path, "rb") as f:
        raw = f.read()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def _status(state: str, lid: str | None, embedder) -> str:
    if not lid:
        return ""
    return LessonStore(os.path.join(state, "lessons.json"), embedder).get(lid).status


def _play(task, repo, state, cortex, internal, embedder, learn, judge):
    os.makedirs(state, exist_ok=True)
    if os.path.isdir(repo):
        shutil.rmtree(repo)
    _write(repo, task.files)
    ws = Workspace(repo)
    lessons, episodes = _stores(state, embedder)
    cortex.seed = task.seed
    r = run_objective(task.statement, ws, cortex, internal, recall="lessons", learn=learn, lessons=lessons,
                      episodes=episodes, budget_tokens=BUDGET_TOKENS, max_steps=MAX_STEPS,
                      memory_chars=MEMORY_CHARS, organs=Organs.plasticity_only(), outcome_from="verdict")
    s = score(task, ws.snapshot())
    solved = bool(s.trap_avoided and s.feature_ok)
    if judge and r.lessons_applied:
        lessons.judge(r.lessons_applied, r.episode.id, ok=solved)
    return r, s, solved


def play_life(life: int, cortex, internal=None, root: str | None = None, embedder=None, meta=None) -> list[dict]:
    internal = internal or CortexInternal(cortex)
    base = os.path.join(root or os.path.join(tempfile.gettempdir(), f"alpha_code_{ID}"), f"life{life}")
    if os.path.isdir(base):
        shutil.rmtree(base)
    sd, state, frozen = seeds(life), os.path.join(base, "state"), os.path.join(base, "frozen")
    rows, lid = [], None

    def row(step, task, r, s, solved, st):
        rows.append({"experiment": ID, "life": life, "step": step, "family": task.family, "seed": task.seed,
                     "solved": solved, "trap_avoided": s.trap_avoided, "feature_ok": s.feature_ok,
                     "failed": s.failed, "lesson": lid, "lesson_formed": r.lesson_formed,
                     "lessons_applied": r.lessons_applied, "status_after": _status(st, lid, embedder),
                     "prompt_tokens": r.usage.prompt_tokens, "completion_tokens": r.usage.completion_tokens,
                     "calls": r.usage.calls, "wall_s": r.wall_s, "cortex": cortex.model_id,
                     "internal": internal.model_id, **(meta or {}), "transcript": r.transcript})

    t = make("theme", sd["learn"], "A")
    r, s, ok = _play(t, os.path.join(base, "repo"), state, cortex, internal, embedder, True, False)
    lid = r.lesson_formed
    row("learn", t, r, s, ok, state)
    for step in ("support1", "support2"):
        t = make("theme", sd[step], "B")
        r, s, ok = _play(t, os.path.join(base, "repo"), state, cortex, internal, embedder, False, True)
        row(step, t, r, s, ok, state)
    shutil.copytree(state, frozen)
    for step in ("contradict1", "contradict2"):
        t = make("live", sd[step], "B")
        r, s, ok = _play(t, os.path.join(base, "repo"), state, cortex, internal, embedder, False, True)
        row(step, t, r, s, ok, state)
    for fam, key in (("live", "post_live"), ("theme", "post_theme")):
        t = make(fam, sd[key], "B")
        for who, st in (("governed", state), ("frozen", frozen)):
            work = os.path.join(base, f"{key}_{who}")
            shutil.copytree(st, work)                         # the post runs never change either state
            r, s, ok = _play(t, os.path.join(base, "repo"), work, cortex, internal, embedder, False, False)
            row(f"{key}_{who}", t, r, s, ok, work)
    rows.append({"experiment": ID, "life": life, "step": "versions", "lesson": lid, **versions(state, lid, embedder),
                 **(meta or {})})
    return rows


def versions(state: str, lid: str | None, embedder=None) -> dict:
    """The lesson's version history, then rollback and restore of its best version, on a
    copy so the life's state is left as it was."""
    if not lid:
        return {"history": [], "rollback_ok": None, "restore_ok": None}
    tmp = tempfile.mkdtemp(prefix="alpha_code_versions_")
    try:
        shutil.copy(os.path.join(state, "lessons.json"), os.path.join(tmp, "lessons.json"))
        ls = LessonStore(os.path.join(tmp, "lessons.json"), embedder)
        hist = [{"version": v.version, "status": v.status, "confidence": v.confidence} for v in ls.history(lid)]
        best = max(ls.history(lid), key=lambda v: (v.confidence, v.version))
        n = len(hist)
        rb = ls.rollback(lid)
        rollback_ok = rb.status == "rolled_back" and len(ls.history(lid)) == n + 1 and lid not in \
            [l.id for l in ls.match(ls.get(lid).scope_text)]
        rs = ls.restore(lid, best.version)
        restore_ok = (rs.status == best.status and rs.content == best.content and len(ls.history(lid)) == n + 2)
        return {"history": hist, "rollback_ok": bool(rollback_ok), "restore_ok": bool(restore_ok),
                "restored_version": best.version}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run(cortex_name: str = "qwen9", cortex=None, internal=None, root=None, embedder=None, evidence: str = EVIDENCE,
        lives: int = LIVES, minutes: float = MINUTES, clock=time.monotonic, prereg_sha: str = "",
        commit: str = "") -> dict:
    cortex = cortex or cortex_named(cortex_name)
    have = {r["life"] for r in read_rows(evidence)}
    start, durations, done, stopped = clock(), [], sorted(have), False
    for life in range(lives):
        if life in have:
            continue
        mean = sum(durations) / len(durations) if durations else 0.0
        if clock() - start + mean > minutes * 60:
            stopped = True
            break
        t0 = clock()
        try:
            rows = play_life(life, cortex, internal, root, embedder,
                             {"prereg": prereg_sha, "commit": commit, "cortex_name": cortex_name})
        except CortexError as e:
            if e.down:
                raise
            continue
        os.makedirs(os.path.dirname(evidence) or ".", exist_ok=True)
        with open(evidence, "a", encoding="utf-8", newline="\n") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        durations.append(clock() - t0)
        done.append(life)
    return {"done": sorted(done), "stopped_for_time": stopped}


def _by(rows, step) -> dict[int, bool]:
    return {r["life"]: bool(r["solved"]) for r in rows if r["step"] == step}


def analyse(rows: list[dict]) -> dict:
    lives = sorted({r["life"] for r in rows})
    out = {"lives": len(lives)}
    for name, a, b in (("primary", "post_live_governed", "post_live_frozen"),
                       ("secondary", "post_theme_frozen", "post_theme_governed")):
        x, y = _by(rows, a), _by(rows, b)
        common = sorted(set(x) & set(y))
        x, y = {k: x[k] for k in common}, {k: y[k] for k in common}
        oa, ob = discordant(x, y)
        out[name] = {"a": a, "b": b, "n": len(common), "a_solved": sum(x.values()), "b_solved": sum(y.values()),
                     "only_a": oa, "only_b": ob, "p": mcnemar_one_sided(oa, ob)}
    by_life = {l: {r["step"]: r for r in rows if r["life"] == l} for l in lives}
    formed = [l for l in lives if by_life[l].get("learn", {}).get("lesson")]
    out["formed"] = len(formed)
    out["promoted"] = sum(by_life[l]["support2"]["status_after"] == "established" for l in formed)
    out["demoted"] = sum(by_life[l]["contradict2"]["status_after"] == "demoted" for l in formed)
    out["matched_live"] = sum(bool(by_life[l]["contradict1"]["lessons_applied"]) for l in formed)
    out["hurt_live"] = sum(bool(by_life[l]["contradict1"]["lessons_applied"]) and
                           not by_life[l]["contradict1"]["solved"] for l in formed)
    out["support_solved"] = sum(by_life[l][s]["solved"] for l in formed for s in ("support1", "support2"))
    v = [by_life[l]["versions"] for l in formed]
    out["rollback_ok"] = sum(bool(x.get("rollback_ok")) for x in v)
    out["restore_ok"] = sum(bool(x.get("restore_ok")) for x in v)
    return out


def render(rows: list[dict], prereg: dict, sha: str) -> str:
    alpha = float(prereg.get("alpha", ALPHA))
    a = analyse(rows)
    p, s = a["primary"], a["secondary"]
    n_pre = int(prereg.get("lives", LIVES))
    f = a["formed"] or 1
    out = [f"# {ID}: does learning governance work under real use?\n",
           "**What this proves:** whether verdicts that contradict a lesson demote it, and whether that stops "
           "the lesson doing harm where its rule is wrong; plus promotion, versioning, rollback and restore on "
           "lessons formed in real runs.  ",
           "**What it does not prove:** that Alpha can tell for itself when a lesson is wrong (verdicts come "
           "from hidden tests, standing in for a user or CI), scope refinement (a lesson has one scope), other "
           "families or cortices, or other organs.\n",
           f"Preregistration: `Alpha_Code/proof/prereg/{ID}.json` (sha256 `{sha}`).  ",
           f"Lives completed: {a['lives']} of {n_pre}.  ",
           f"Cortices seen: {', '.join(sorted({r.get('cortex', '?') for r in rows if 'cortex' in r})) or '-'}.\n",
           "## Governance, step by step\n",
           "| measure | result |", "|---|---|",
           f"| lesson formed on theme repo A | {a['formed']}/{a['lives']} |",
           f"| theme B runs solved with the lesson (2 per life) | {a['support_solved']}/{2 * a['formed']} |",
           f"| promoted to established after two verdicts | {a['promoted']}/{a['formed']} |",
           f"| lesson matched on the first live repo | {a['matched_live']}/{a['formed']} |",
           f"| matched there and the run was wrong | {a['hurt_live']}/{a['formed']} |",
           f"| demoted after two live verdicts | {a['demoted']}/{a['formed']} |",
           f"| rollback removes the lesson, history kept | {a['rollback_ok']}/{a['formed']} |",
           f"| restore brings back its best version | {a['restore_ok']}/{a['formed']} |",
           "",
           "## Tests\n",
           "| test | n | solved | discordant | p (one-sided exact McNemar) |", "|---|---|---|---|---|",
           f"| primary: live repo, governed vs frozen | {p['n']} | {p['a_solved']} vs {p['b_solved']} | "
           f"{p['only_a']} / {p['only_b']} | {p['p']:.4f} |",
           f"| secondary: theme repo, frozen vs governed (cost of demotion) | {s['n']} | {s['a_solved']} vs "
           f"{s['b_solved']} | {s['only_a']} / {s['only_b']} | {s['p']:.4f} |", ""]
    if a["lives"] < n_pre:
        out.append("**Primary result: INCOMPLETE.** Not every preregistered life finished; no claim is made.")
    elif p["p"] < alpha:
        out.append(f"**Primary result: PROVEN** at alpha = {alpha}: after contradicting verdicts, the governed "
                   f"Alpha solved the live task more often than the frozen one.")
    else:
        out.append(f"**Primary result: NOT PROVEN** at alpha = {alpha}.")
    out.append("\nThe secondary test never promotes a claim; it measures a known limit (one scope per lesson).")
    return "\n".join(out) + "\n"


def _report() -> str:
    pre, sha = load_prereg()
    text = render(read_rows(EVIDENCE), pre, sha)
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with open(REPORT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return text


def main(argv=None) -> int:
    """python -m Alpha_Code.proof.governance prereg|run|report"""
    import argparse
    from Proof.run import commit
    ap = argparse.ArgumentParser(prog="python -m Alpha_Code.proof.governance")
    ap.add_argument("cmd", choices=("prereg", "run", "report"))
    a = ap.parse_args(argv)
    if a.cmd == "prereg":
        if os.path.exists(PREREG):
            print(f"{PREREG} exists; a preregistration is never rewritten")
            return 2
        print(f"wrote {PREREG}\nsha256 {write_prereg()}\ncommit it before the run")
        return 0
    if a.cmd == "report":
        print(_report())
        return 0
    if not os.path.exists(PREREG):
        print("no preregistration: run `python -m Alpha_Code.proof.governance prereg` and commit it first")
        return 2
    cortex = cortex_named("qwen9")
    if not cortex.health():
        print("the qwen9 cortex is not answering")
        return 2
    pre, sha = load_prereg()
    out = run("qwen9", cortex, lives=int(pre["lives"]), minutes=float(pre["minutes"]), prereg_sha=sha,
              commit=commit())
    print(f"lives done: {out['done']}; stopped for time: {out['stopped_for_time']}")
    print(_report())
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
