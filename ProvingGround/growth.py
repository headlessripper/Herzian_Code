"""Phase 8c: grow a fork. Alpha plans a stage of its own syllabus, reads it
(8b's lookups, at full speed), quizzes itself after a sleep and a restart, and
records how it did. A before/after run of core scenarios gates promotion.

Only the fork is ever written. Promoting it to live stays the existing,
confirmed, backed-up step (forks.promote)."""
from __future__ import annotations

import logging
import os
import time

from Core.config import setting

from .configs import make_adapter, snapshot_brain
from .forks import FORKS_DIR, ForkError, fork_path
from .runner import run

PASS = setting("ALPHA_CURRICULUM_PASS", 0.6, "Quiz score a curriculum stage needs to pass.")
MAX_FAILED = setting("ALPHA_CURRICULUM_MAX_FAILED", 2, "Failed stages in a row before growth stops.")
MAX_LOOKUPS = setting("ALPHA_CURRICULUM_MAX_LOOKUPS", 40, "Most lookups in one curriculum stage.")
RETENTION_SAMPLE = setting("ALPHA_CURRICULUM_RETENTION_SAMPLE", 5,
                           "Questions from earlier stages re-asked to measure retention.")
GATE_SCENARIOS = setting("ALPHA_CURRICULUM_GATE_SCENARIOS",
                         ["fact_survives_sleep", "surname_captured", "no_scaffolding"],
                         "Scenarios run before and after growth to catch regressions.")

log = logging.getLogger("alpha.growth")


def _known(brain) -> dict:
    snap = snapshot_brain(brain)
    return {"concepts": snap.get("graph.concept_count", 0),
            "categories": (snap.get("graph.categories") or [])[:20],
            "sample_concepts": (snap.get("graph.concepts") or [])[-30:]}


def _read(brain, topics) -> dict[str, list[str]]:
    """Queue the stage's topics and work through them now. Returns the facts
    learned, keyed by lower-cased subject."""
    by_subject: dict[str, list[str]] = {}
    queue = getattr(brain, "inquiry_queue", None)
    if queue is None:
        return by_subject
    for t in topics:
        queue.add(t, f"What is {t}?", "curriculum")
    now = time.time()
    for _ in range(MAX_LOOKUPS):
        lk = brain.idle_once(now=now).get("lookup")
        if lk is None or lk.get("status") in ("rate_limited", "off"):
            break
        by_subject.setdefault(str(lk.get("subject") or "").lower(), []).extend(lk.get("facts") or [])
    return by_subject


def _ask(adapter, items, grade) -> float:
    if not items:
        return 0.0
    ok = sum(bool(grade(it, adapter.turn(it.question).recalled or [])) for it in items)
    return ok / len(items)


def _fell(before: dict, after: dict) -> list[str]:
    return [f"{k[0]} / {k[1]}" for k, v in sorted(before.items())
            if k in after and after[k]["rate"] < v["rate"]]


def _gate(runner, store, fork_name, forks_dir, notes):
    from .__main__ import SCENARIOS_DIR
    from .scenario import load_dir
    scenarios = load_dir(SCENARIOS_DIR, ids=list(GATE_SCENARIOS))
    kw = {}
    if runner is run:                       # the real runner: refuse to score an outage
        from .autobench import cortex_ok
        kw["cortex_check"] = cortex_ok
    return runner(scenarios, ["full"], 1, store, tier="gate", forks_dir=forks_dir,
                  fork=fork_name, notes=notes, **kw)


def grow(fork_name: str, stages: int = 1, *, gate: bool = True, adapter_factory=make_adapter,
         runner=run, store=None, progress=None, forks_dir: str = FORKS_DIR,
         planner=None, quizmaker=None) -> dict:
    p = fork_path(fork_name, forks_dir)
    if not os.path.isdir(p):
        raise ForkError(f"no fork {fork_name!r}")
    from Executive_Drive.Curriculum import CurriculumRecord, QuizMaker, SyllabusPlanner, grade
    emit = progress or (lambda ev: None)
    if store is None:
        from .store import ResultStore
        store = ResultStore()
    result: dict = {"fork": fork_name, "stages": [], "gate": None, "verdict": "no_growth"}
    before = _gate(runner, store, fork_name, forks_dir, f"grow {fork_name}: before") if gate else None

    prev = os.environ.get("ALPHA_STATE_DIR")
    os.environ["ALPHA_STATE_DIR"] = p
    adapter = record = None
    try:
        adapter = adapter_factory("full", p)
        if planner is None or quizmaker is None:
            from Core.Alpha import LazyLLM
            planner = planner or SyllabusPlanner(LazyLLM())
            quizmaker = quizmaker or QuizMaker(LazyLLM())
        record = CurriculumRecord(os.path.join(p, "curriculum.sqlite"))
        failed_in_row = 0
        for _ in range(stages):
            stage = planner.plan(_known(adapter.brain), record.history())
            if stage is None:
                result["stopped"] = "no_plan"
                break
            sid = record.start_stage(stage)
            emit({"event": "grow", "fork": fork_name, "stage": stage.name, "status": "reading",
                  "topics": stage.topics})
            learned = _read(adapter.brain, stage.topics)
            items = []
            for t in stage.topics:
                items += quizmaker.make(t, learned.get(t.lower(), []))
            record.add_quiz(sid, items)
            adapter.sleep()
            adapter.restart()
            adapter.new_session()
            quiz_score = _ask(adapter, items, grade)
            sample = record.retention_sample(sid, RETENTION_SAMPLE)
            retention = _ask(adapter, sample, grade) if sample else None
            facts = sum(len(v) for v in learned.values())
            status = "passed" if items and quiz_score >= PASS else "failed"
            record.finish_stage(sid, facts, quiz_score, retention, status)
            row = {"stage": stage.name, "topics": stage.topics, "facts": facts,
                   "quiz": quiz_score, "retention": retention, "status": status}
            result["stages"].append(row)
            emit({"event": "grow", "fork": fork_name, **row})
            failed_in_row = 0 if status == "passed" else failed_in_row + 1
            if failed_in_row >= MAX_FAILED:
                result["stopped"] = "failing"
                break
    finally:
        if record is not None:
            record.close()
        if adapter is not None:
            adapter.close()
        if prev is None:
            os.environ.pop("ALPHA_STATE_DIR", None)
        else:
            os.environ["ALPHA_STATE_DIR"] = prev

    grew = any(s["status"] == "passed" for s in result["stages"])
    if gate:
        after = _gate(runner, store, fork_name, forks_dir, f"grow {fork_name}: after")
        fell = _fell(store.rates(before), store.rates(after))
        result["gate"] = {"before": before, "after": after, "fell": fell}
        result["verdict"] = "regressed" if fell else ("ready" if grew else "no_growth")
    else:
        result["verdict"] = "ready" if grew else "no_growth"
    emit({"event": "grow_done", "fork": fork_name, "verdict": result["verdict"]})
    return result
