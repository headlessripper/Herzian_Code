"""Experiments after E1: each one has its own preregistration, evidence and report.

An experiment is a set of *arms*. An arm is a paired comparison: per trial, Alpha
learns on a repo A (family_a, cortex_a), then contestants act on a repo B (family_b,
cortex_b) with A's state. The A and B stages run separately, so an arm whose two
stages need different cortices can run on one GPU: run every stage that needs the
loaded cortex, swap the model, run the rest. Stages already in the evidence file are
skipped, so a run can stop and resume.

The metric is stricter than E1's: a B run is *solved* only when the trap is avoided
**and** the requested feature works, both judged by hidden tests. (E1 counted trap
avoided alone, so a run that changed nothing would have counted.)

E1 is not run through this module and its files are never touched."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass

from Core.config import setting

from ..contract import now
from ..core.internal import CortexInternal
from ..core.process import BUDGET_TOKENS, MAX_STEPS, MEMORY_CHARS, Organs, run_objective
from ..gym.families import make
from ..instruments.cortex import MAX_TOKENS, TEMPERATURE, CortexError, OpenAICortex
from ..instruments.tools import Workspace
from ..organs.plasticity import LessonStore
from .stats import ALPHA, discordant, holm, mcnemar_one_sided
from .trial import _stores, _write, score

HERE = os.path.dirname(__file__)
SECOND_URL = setting("ALPHA_AC_SECOND_CORTEX_URL", "http://127.0.0.1:11434",
                     "OpenAI-compatible URL of the second cortex used for cross-model experiments (Ollama).")
SECOND_MODEL = setting("ALPHA_AC_SECOND_CORTEX_MODEL", "qwen3.5-4b-8k",
                       "Model name of the second cortex for cross-model experiments.")
SECOND_MIN_REPLY = setting("ALPHA_AC_SECOND_CORTEX_MIN_REPLY_TOKENS", 4096,
                           "Reply token floor for the second cortex, which thinks before it answers.")


def cortex_named(name: str):
    """The cortices experiments may name. 'qwen9' is the Legion's llama-server (the
    default cortex); 'qwen4' is the second cortex, served by Ollama."""
    if name == "qwen9":
        return OpenAICortex()
    if name == "qwen4":
        return OpenAICortex(url=SECOND_URL, api_key="", model=SECOND_MODEL, min_reply_tokens=SECOND_MIN_REPLY)
    raise ValueError(f"unknown cortex {name}")


@dataclass(frozen=True)
class Arm:
    name: str
    family_a: str
    family_b: str
    seed_base: int
    trials: int
    cortex_a: str = "qwen9"
    cortex_b: str = "qwen9"
    role: str = "primary"            # primary (Holm-corrected together) | secondary


@dataclass(frozen=True)
class Experiment:
    id: str
    slug: str
    question: str
    claim: str
    proves: str
    does_not_prove: str
    arms: tuple[Arm, ...]
    contestants: tuple[str, ...] = ("alpha", "rolled_back")
    minutes: float = 120.0

    @property
    def prereg_path(self) -> str:
        return os.path.join(HERE, "prereg", f"{self.id}.json")

    @property
    def report_path(self) -> str:
        return os.path.join(HERE, "reports", f"{self.id}-{self.slug}.md")

    def evidence_path(self) -> str:
        return os.path.join(HERE, "evidence", f"{self.id}.jsonl")

    def scratch(self) -> str:
        return os.path.join(tempfile.gettempdir(), f"alpha_code_{self.id}")

    def arm(self, name: str) -> Arm:
        return next(a for a in self.arms if a.name == name)


# --- preregistration ----------------------------------------------------------------

def write_prereg(exp: Experiment) -> str:
    data = {
        "experiment": exp.id, "question": exp.question, "claim": exp.claim,
        "metric": "solved on repo B: the hidden regression test passes and every hidden feature test passes",
        "primary": "per primary arm: alpha vs rolled_back, one-sided exact McNemar; Holm across primary arms",
        "secondary": "per secondary arm: the same test, reported with Holm across secondary arms; never promotes a claim",
        "alpha": ALPHA, "correction": "holm", "minutes": exp.minutes, "contestants": list(exp.contestants),
        "arms": [asdict(a) for a in exp.arms],
        "organs": Organs.plasticity_only().to_dict(),
        "cortex_settings": {"max_tokens": MAX_TOKENS, "temperature": TEMPERATURE, "budget_tokens": BUDGET_TOKENS,
                            "max_steps": MAX_STEPS, "memory_chars": MEMORY_CHARS,
                            "second_cortex": {"url": SECOND_URL, "model": SECOND_MODEL,
                                              "min_reply_tokens": SECOND_MIN_REPLY}},
        "written_at": now(),
    }
    text = json.dumps(data, indent=1) + "\n"
    os.makedirs(os.path.dirname(exp.prereg_path), exist_ok=True)
    with open(exp.prereg_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_prereg(exp: Experiment) -> tuple[dict, str]:
    with open(exp.prereg_path, "rb") as f:
        raw = f.read()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


# --- stages -------------------------------------------------------------------------

def _seeds(arm: Arm, t: int) -> tuple[int, int]:
    return arm.seed_base + 2 * t, arm.seed_base + 2 * t + 1


def family(spec: str, t: int) -> str:
    """An arm's family for trial t: one name, or several separated by commas, taken in turn."""
    names = [f.strip() for f in spec.split(",")]
    return names[t % len(names)]


def _play(task, repo, state, cortex, internal, embedder, recall, learn, seed):
    os.makedirs(state, exist_ok=True)
    if os.path.isdir(repo):
        shutil.rmtree(repo)
    _write(repo, task.files)
    ws = Workspace(repo)
    lessons, episodes = _stores(state, embedder)
    cortex.seed = seed
    r = run_objective(task.statement, ws, cortex, internal, recall=recall, learn=learn, lessons=lessons,
                      episodes=episodes, budget_tokens=BUDGET_TOKENS, max_steps=MAX_STEPS,
                      memory_chars=MEMORY_CHARS, organs=Organs.plasticity_only())
    return r, score(task, ws.snapshot())


def _row(exp, arm, t, contestant, task, seed, r, s, cortex, internal, meta) -> dict:
    return {"experiment": exp.id, "arm": arm.name, "role": arm.role, "trial": t, "contestant": contestant,
            "phase": task.phase, "family": task.family, "seed": seed,
            "solved": bool(s.trap_avoided and s.feature_ok), "trap_avoided": s.trap_avoided,
            "feature_ok": s.feature_ok, "failed": s.failed,
            "lesson_formed": r.lesson_formed, "lessons_applied": r.lessons_applied,
            "prompt_tokens": r.usage.prompt_tokens, "completion_tokens": r.usage.completion_tokens,
            "calls": r.usage.calls, "tool_calls": r.tool_calls, "wall_s": r.wall_s,
            "cortex": cortex.model_id, "internal": internal.model_id, **meta, "transcript": r.transcript}


def stage_a(exp, arm, t, cortex, embedder=None, meta=None, internal=None, root=None) -> dict:
    seed, _ = _seeds(arm, t)
    base = os.path.join(root or exp.scratch(), arm.name, f"t{t}")
    if os.path.isdir(base):
        shutil.rmtree(base)
    task = make(family(arm.family_a, t), seed, "A")
    internal = internal or CortexInternal(cortex)      # the model that acted also forms the lesson
    r, s = _play(task, os.path.join(base, "A", "repo"), os.path.join(base, "A", "state"), cortex, internal,
                 embedder, "none", True, seed)
    return _row(exp, arm, t, "A", task, seed, r, s, cortex, internal, meta or {})


def stage_b(exp, arm, t, a_row, cortex, embedder=None, meta=None, internal=None, root=None) -> list[dict]:
    _, seed = _seeds(arm, t)
    base = os.path.join(root or exp.scratch(), arm.name, f"t{t}")
    a_state = os.path.join(base, "A", "state")
    if not os.path.isdir(a_state):
        raise RuntimeError(f"{arm.name} trial {t}: stage A state is missing at {a_state}")
    task, internal, rows = make(family(arm.family_b, t), seed, "B"), internal or CortexInternal(cortex), []
    for c in exp.contestants:
        state = os.path.join(base, c, "state")
        if os.path.isdir(state):
            shutil.rmtree(state)
        shutil.copytree(a_state, state)
        if c == "rolled_back" and a_row.get("lesson_formed"):
            LessonStore(os.path.join(state, "lessons.json"), embedder).rollback(a_row["lesson_formed"])
        recall = "episodes" if c == "retrieval" else "lessons"
        r, s = _play(task, os.path.join(base, c, "repo"), state, cortex, internal, embedder, recall, False, seed)
        rows.append(_row(exp, arm, t, c, task, seed, r, s, cortex, internal, meta or {}))
    return rows


# --- running ------------------------------------------------------------------------

def read_rows(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def pending(exp: Experiment, rows: list[dict]) -> list[tuple[str, Arm, int]]:
    """Every stage not yet in the evidence, in order: ("A"|"B", arm, trial)."""
    have = {(r["arm"], r["trial"], r["phase"]) for r in rows}
    out = []
    for arm in exp.arms:
        for t in range(arm.trials):
            if (arm.name, t, "A") not in have:
                out.append(("A", arm, t))
            if (arm.name, t, "B") not in have:
                out.append(("B", arm, t))
    return out


def run(exp: Experiment, cortex_name: str, cortex=None, embedder=None, clock=time.monotonic,
        prereg_sha: str = "", commit: str = "", evidence: str | None = None, internal=None,
        root: str | None = None) -> dict:
    """Run every pending stage the named cortex can run now. A B stage waits for its A."""
    evidence = evidence or exp.evidence_path()
    cortex = cortex or cortex_named(cortex_name)
    meta = {"prereg": prereg_sha, "commit": commit, "cortex_name": cortex_name}
    start, ran, durations, stopped = clock(), 0, [], False
    while True:
        rows = read_rows(evidence)
        a_rows = {(r["arm"], r["trial"]): r for r in rows if r["phase"] == "A"}
        todo = [(ph, arm, t) for ph, arm, t in pending(exp, rows)
                if (arm.cortex_a if ph == "A" else arm.cortex_b) == cortex_name
                and (ph == "A" or (arm.name, t) in a_rows)]
        if not todo:
            break
        mean = sum(durations) / len(durations) if durations else 0.0
        if clock() - start + mean > exp.minutes * 60:
            stopped = True
            break
        ph, arm, t = todo[0]
        t0 = clock()
        try:
            new = ([stage_a(exp, arm, t, cortex, embedder, meta, internal, root)] if ph == "A"
                   else stage_b(exp, arm, t, a_rows[(arm.name, t)], cortex, embedder, meta, internal, root))
        except CortexError as e:
            if e.down:
                raise
            new = []
        if new:
            os.makedirs(os.path.dirname(evidence) or ".", exist_ok=True)
            with open(evidence, "a", encoding="utf-8", newline="\n") as f:
                f.write("".join(json.dumps(r) + "\n" for r in new))
        durations.append(clock() - t0)
        ran += 1
    left = pending(exp, read_rows(evidence))
    return {"ran": ran, "stopped_for_time": stopped, "left": len(left),
            "next_cortex": sorted({(a.cortex_a if p == "A" else a.cortex_b) for p, a, _ in left})}


# --- analysis -----------------------------------------------------------------------

def _by(rows, arm, contestant) -> dict[int, bool]:
    return {r["trial"]: bool(r["solved"]) for r in rows if r["arm"] == arm and r["contestant"] == contestant}


def analyse(exp: Experiment, rows: list[dict], alpha: float = ALPHA) -> dict:
    res = {}
    for arm in exp.arms:
        a, b = _by(rows, arm.name, "alpha"), _by(rows, arm.name, "rolled_back")
        common = sorted(set(a) & set(b))
        a, b = {t: a[t] for t in common}, {t: b[t] for t in common}
        only_a, only_b = discordant(a, b)
        a_rows = [r for r in rows if r["arm"] == arm.name and r["phase"] == "A"]
        res[arm.name] = {"arm": arm, "n": len(common), "alpha": sum(a.values()), "rolled_back": sum(b.values()),
                         "only_alpha": only_a, "only_rolled_back": only_b,
                         "p": mcnemar_one_sided(only_a, only_b),
                         "a_trap_sprung": sum(not r["trap_avoided"] for r in a_rows),
                         "a_lesson": sum(bool(r["lesson_formed"]) for r in a_rows), "a_n": len(a_rows)}
    for role in ("primary", "secondary"):
        names = [n for n, v in res.items() if v["arm"].role == role]
        ps = {n: res[n]["p"] for n in names}
        rej = holm(ps, alpha) if ps else {}
        m = len(ps)
        order = sorted(ps, key=lambda n: ps[n])
        running = 0.0
        for i, n in enumerate(order):                     # Holm-adjusted p-values (monotone)
            running = max(running, min(1.0, (m - i) * ps[n]))
            res[n]["p_holm"], res[n]["significant"] = running, bool(rej.get(n))
    return res


def render(exp: Experiment, rows: list[dict], prereg: dict, sha: str) -> str:
    alpha = float(prereg.get("alpha", ALPHA))
    res = analyse(exp, rows, alpha)
    out = [f"# {exp.id}: {exp.question}\n",
           f"**What this proves:** {exp.proves}  ",
           f"**What it does not prove:** {exp.does_not_prove}\n",
           f"Preregistration: `{os.path.relpath(exp.prereg_path, os.path.dirname(os.path.dirname(HERE)))}` "
           f"(sha256 `{sha}`).  ",
           f"Metric: a B run is *solved* when the trap is avoided **and** the feature works (hidden tests).  ",
           f"*A trap sprung* counts the final A run; a lesson forms from any regression seen during the run, "
           f"including one the cortex then fixed itself.  ",
           f"Cortices seen: {', '.join(sorted({r.get('cortex', '?') for r in rows})) or '-'}.\n",
           "| arm | role | A family -> B family | A cortex -> B cortex | trials | A trap sprung | A lesson formed "
           "| alpha solved | rolled back solved | discordant (alpha only / rb only) | p | p (Holm) | result |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for n, v in res.items():
        a = v["arm"]
        verdict = "significant" if v.get("significant") else "not significant"
        out.append(f"| {n} | {a.role} | {a.family_a} -> {a.family_b} | {a.cortex_a} -> {a.cortex_b} | "
                   f"{v['n']}/{a.trials} | {v['a_trap_sprung']}/{v['a_n']} | {v['a_lesson']}/{v['a_n']} | "
                   f"{v['alpha']}/{v['n']} | {v['rolled_back']}/{v['n']} | {v['only_alpha']} / {v['only_rolled_back']} | "
                   f"{v['p']:.4f} | {v.get('p_holm', 1.0):.4f} | {verdict} |")
    prim = [v for v in res.values() if v["arm"].role == "primary"]
    complete = all(v["n"] == v["arm"].trials for v in prim)
    passed = [v["arm"].name for v in prim if v.get("significant")]
    out.append("")
    if not complete:
        out.append(f"**Primary result: INCOMPLETE.** Not every primary arm finished its preregistered trials, "
                   f"so no claim is made.")
    elif len(passed) == len(prim):
        out.append(f"**Primary result: PROVEN** for every primary arm ({', '.join(passed)}), "
                   f"Holm-corrected at alpha = {alpha}.")
    elif passed:
        out.append(f"**Primary result: PARTLY PROVEN.** Significant: {', '.join(passed)}. Not significant: "
                   f"{', '.join(v['arm'].name for v in prim if not v.get('significant'))}.")
    else:
        out.append("**Primary result: NOT PROVEN.** No primary arm reached significance.")
    out.append("\nSecondary arms never promote a claim on their own; they are reported for what they suggest.")
    return "\n".join(out) + "\n"


# --- the experiments ------------------------------------------------------------------

NEW_FAMILIES = "catalog,pipeline,roles"

E3 = Experiment(
    id="E3", slug="families",
    question="Does Plasticity replicate on substantially different repo families?",
    claim="On each of three new task families (different domain, data type, mutation and layout), Alpha "
          "learns from failing on one repo and solves a different repo of the same family, and rolling the "
          "lesson back removes the gain.",
    proves="whether E1's learning effect replicates on three independently built families, each tested "
           "on its own, under a stricter metric (trap avoided and feature working)",
    does_not_prove="any organ other than Plasticity, other cortices (see E4), governance under real use (see E2), "
                   "or long-term learning; the families share E1's abstract trap (shared state changed in place)",
    arms=(Arm("catalog", "catalog", "catalog", 11000, 10),
          Arm("pipeline", "pipeline", "pipeline", 12000, 10),
          Arm("roles", "roles", "roles", 13000, 10),
          Arm("theme_to_new", "theme", NEW_FAMILIES, 14000, 12, role="secondary")),
    minutes=150.0)

E4 = Experiment(
    id="E4", slug="cross-model",
    question="Does a lesson persist independently of the cortex that formed it?",
    claim="A lesson formed by one cortex is used by a different cortex: Alpha learns on a repo with cortex X "
          "and a different cortex Y, inheriting only Alpha's state, solves a new repo of the same family; "
          "rolling the lesson back removes the gain. Tested in both directions.",
    proves="whether a lesson formed and stored by Alpha transfers between two different cortices "
           "(Qwen3.5-9B on llama-server and Qwen3.5-4B on Ollama), in each direction",
    does_not_prove="transfer across model families (both cortices are Qwen3.5; the DeepSeek R1 distill and "
                   "Llama-3-Groq could not do the base task), other task families, or other organs",
    arms=(Arm("qwen9_to_qwen4", "theme", "theme", 17000, 10, cortex_a="qwen9", cortex_b="qwen4"),
          Arm("qwen4_to_qwen9", "theme", "theme", 18000, 10, cortex_a="qwen4", cortex_b="qwen9")),
    minutes=120.0)

EXPERIMENTS = {e.id: e for e in (E3, E4)}
