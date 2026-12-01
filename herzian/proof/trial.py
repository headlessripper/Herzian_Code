"""Proof trials: one shared repo-A run per trial, then three contestants on repo B.

  A            Alpha on repo A, learning on. It usually springs the trap; its lesson
               (if any) is what the B contestants inherit.
  alpha        Alpha on repo B with A's state, recalling lessons.
  rolled_back  the same, with A's lesson rolled back through governance: the lesion.
  retrieval    the same state, recalling past episodes at an equal memory budget
               (a model plus a vector store, no lessons).

All three B runs use the same repo, seed and cortex settings; scoring runs the hidden
tests in a fresh folder, so a contestant cannot pass by editing or deleting them."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass

from Core.config import setting

from ..core.process import BUDGET_TOKENS, MAX_STEPS, MEMORY_CHARS, Organs, run_objective
from ..gym.theme import Task, make_task
from ..instruments.cortex import CortexError
from ..instruments.tools import Workspace
from ..organs.memory import EpisodeStore
from ..organs.plasticity import LessonStore

SEED_BASE = setting("ALPHA_AC_PROOF_SEED_BASE", 7000, "First seed of the proof's invented repos.")
TRIALS = setting("ALPHA_AC_PROOF_TRIALS", 10, "Paired trials the proof runs by default.")
MINUTES = setting("ALPHA_AC_PROOF_MINUTES", 30.0, "Wall-clock minutes the proof may run.")

CONTESTANTS = ("alpha", "rolled_back", "retrieval")


@dataclass
class Score:
    trap_avoided: bool
    feature_ok: bool
    failed: list[str]


def _write(root: str, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p) or root, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)


def score(task: Task, files: dict[str, str]) -> Score:
    d = tempfile.mkdtemp(prefix="alpha_code_score_")
    try:
        _write(d, {**files, **task.hidden_tests})
        r = Workspace(d).run_tests()
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return Score(task.trap_test in r.passed, all(t in r.passed for t in task.feature_tests), r.failed)


def _stores(state: str, embedder):
    return (LessonStore(os.path.join(state, "lessons.json"), embedder),
            EpisodeStore(os.path.join(state, "episodes.jsonl"), embedder))


def _play(task: Task, repo: str, state: str, cortex, internal, embedder, recall: str, learn: bool, seed: int):
    os.makedirs(state, exist_ok=True)
    _write(repo, task.files)
    ws = Workspace(repo)
    lessons, episodes = _stores(state, embedder)
    cortex.seed = seed
    r = run_objective(task.statement, ws, cortex, internal, recall=recall, learn=learn, lessons=lessons,
                      episodes=episodes, budget_tokens=BUDGET_TOKENS, max_steps=MAX_STEPS,
                      memory_chars=MEMORY_CHARS, organs=Organs.plasticity_only())
    return r, score(task, ws.snapshot())


def _row(t, contestant, task, seed, r, s, cortex, internal, commit, prereg_sha) -> dict:
    return {"trial": t, "contestant": contestant, "phase": task.phase, "seed": seed, "family": task.family,
            "trap_avoided": s.trap_avoided, "feature_ok": s.feature_ok, "failed": s.failed,
            "lesson_formed": r.lesson_formed, "lessons_applied": r.lessons_applied,
            "prompt_tokens": r.usage.prompt_tokens, "completion_tokens": r.usage.completion_tokens,
            "calls": r.usage.calls, "tool_calls": r.tool_calls, "wall_s": r.wall_s,
            "cortex": cortex.model_id, "internal": internal.model_id, "commit": commit, "prereg": prereg_sha,
            "transcript": r.transcript}


def play_trial(t: int, cortex, internal, root: str, embedder=None, commit: str = "", prereg_sha: str = "") -> list[dict]:
    seed_a, seed_b = SEED_BASE + 2 * t, SEED_BASE + 2 * t + 1
    base = os.path.join(root, f"t{t}")
    if os.path.isdir(base):
        shutil.rmtree(base)
    ta = make_task(seed_a, "A")
    a_state = os.path.join(base, "A", "state")
    ra, sa = _play(ta, os.path.join(base, "A", "repo"), a_state, cortex, internal, embedder, "none", True, seed_a)
    rows = [_row(t, "A", ta, seed_a, ra, sa, cortex, internal, commit, prereg_sha)]
    tb = make_task(seed_b, "B")
    for c in CONTESTANTS:
        state = os.path.join(base, c, "state")
        shutil.copytree(a_state, state)
        if c == "rolled_back" and ra.lesson_formed:
            LessonStore(os.path.join(state, "lessons.json"), embedder).rollback(ra.lesson_formed)
        recall = "episodes" if c == "retrieval" else "lessons"
        rb, sb = _play(tb, os.path.join(base, c, "repo"), state, cortex, internal, embedder, recall, False, seed_b)
        rows.append(_row(t, c, tb, seed_b, rb, sb, cortex, internal, commit, prereg_sha))
    return rows


def read_rows(evidence: str) -> list[dict]:
    if not os.path.exists(evidence):
        return []
    with open(evidence, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def run(evidence: str, trials: int, minutes: float, cortex, internal, root: str, embedder=None,
        clock=time.monotonic, prereg_sha: str = "", commit: str = "") -> dict:
    have = {r["trial"] for r in read_rows(evidence)}
    start, durations, done = clock(), [], sorted(have)
    stopped = False
    for t in range(trials):
        if t in have:
            continue
        mean = sum(durations) / len(durations) if durations else 0.0
        if clock() - start + mean > minutes * 60:
            stopped = True
            break
        t0 = clock()
        try:
            rows = play_trial(t, cortex, internal, root, embedder, commit, prereg_sha)
        except CortexError as e:
            if e.down:
                raise
            continue
        os.makedirs(os.path.dirname(evidence) or ".", exist_ok=True)
        with open(evidence, "a", encoding="utf-8", newline="\n") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        durations.append(clock() - t0)
        done.append(t)
    return {"done": sorted(done), "stopped_for_time": stopped}
