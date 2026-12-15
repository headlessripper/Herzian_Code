"""The persistent objective process (spec §4.3): one cognitive moment after another.

  1 perceive   baseline tests, snapshot, the repo's files, working memory
  2 remember   project knowledge, similar episodes, procedures, active lessons
  3 appraise   how novel and how risky this is (Risk, Health)
  4 predict    the WorldModel's model of the repo; Imagination before accepting work
  5 decide     Goals and their done-when criteria; the strategy Regulation picks
  6 act        through Agency, Identity and the permission gate
  7 observe    tool results into working memory; every test run is kept
  8 evaluate   one review pass, final tests, criteria, discrepancy, Reward
  9 regulate   Risk, Health and the learned strategy values
 10 learn      Plasticity (governed lessons), lesson outcomes, procedures, WorldModel
               calibration, the SelfModel ledger
 11 journal    every action is written before it runs, and the episode at the end

Organs can be switched off one at a time (`Organs`): a lesion study replaces one organ
with a neutral stand-in and leaves everything else equal.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

from Core.config import setting
from Core.system_msg import msg, render

from ..contract import Criterion, Event, Objective, new_id, now
from ..instruments.cortex import MAX_TOKENS as CORTEX_MAX_TOKENS, REPLY_CAP as CORTEX_REPLY_CAP, Cortex, CortexError, ToolCall, Usage
from ..instruments.permissions import Folder, PermissionGate
from ..instruments.tools import TOOL_SPECS, TestRun, ToolBox, ToolContext, Workspace
from ..journal import Journal
from ..organs.agency import Agency
from ..organs.signals import Health, Regulation, Risk, strategy_text
from ..organs.executive import Goals, Imagination, Inquiry
from ..organs.memory import Episode, EpisodeStore, ProceduralMemory, ProjectMemory, WorkingMemory, project_of
from ..organs.evaluation import Reward, RewardSignal
from ..organs.plasticity import LessonStore, Plasticity, discrepancy
from ..organs.self import Identity, SelfModel, task_type
from ..organs.world import WorldModel, mechanisms
from .checkpoint import CHECKPOINT_EVERY, ROLLOVER_AFTER, resume_messages, rollover_messages
from .internal import InternalModel
from .fabric import Fabric
from .verify import Verification, Verifier
from ..ontology import Ontology

BUDGET_TOKENS = setting("HERZIAN_BUDGET_TOKENS", 12000, "Tokens (prompt + completion) one objective may spend.")
MAX_STEPS = setting("HERZIAN_MAX_STEPS", 8, "Cortex calls one objective may make.")
PARALLEL_READS = setting("HERZIAN_PARALLEL_READS", 4, "Read-only tool calls of one reply run at once (1 = one after another).")
CUT_RETRIES = setting("HERZIAN_CUT_RETRIES", 2, "Times in a row a reply cut off mid tool call is retried with more room before the model is told.")
DELEGATE_WAIT_S = setting("HERZIAN_DELEGATE_WAIT_S", 120.0, "Seconds delegate/spawn_subagent wait for a helper before handing back its run id so the lead keeps working.")
REPEAT_FAIL_WARN = setting("HERZIAN_REPEAT_FAIL_WARN", 2, "Times one error may come back before Alpha is told to change approach.")
REPEAT_FAIL_LIMIT = setting("HERZIAN_REPEAT_FAIL_LIMIT", 4, "Times one error may come back before the run stops and says it is stuck.")
MEMORY_CHARS = setting("HERZIAN_MEMORY_CHARS", 4000, "Characters of recalled memory (lessons, project knowledge, procedures) a job starts with.")
AUTONOMY_NUDGES = setting("HERZIAN_AUTONOMY_NUDGES", 1,
                          "Times a job that stops to ask a question before doing anything is told to assume and carry on instead.")
JOB_CONTINUES = setting("HERZIAN_JOB_CONTINUES", 6,
                        "Times a job goes on by itself when the model stops with work left (failing checks, or it only said what it does next).")
VERIFY_MODES = ("full", "auto", "none")
_NEXT = re.compile(r"\b(?:I'll|I will|I'm going to|I am going to|Let me|Next,? I|Now I(?:'ll| will))\b", re.I)

PROOF_TOOLS = [s["function"]["name"] for s in TOOL_SPECS]


@dataclass
class Organs:
    """Which organs take part. A switched-off organ is replaced by a neutral stand-in."""
    project_memory: bool = True
    procedures: bool = True
    plasticity: bool = True
    world: bool = True
    imagination: bool = True
    inquiry: bool = True
    reward: bool = True
    signals: bool = True                # Risk, Health and Regulation
    self_model: bool = True
    identity: bool = True
    agency: bool = True

    @classmethod
    def plasticity_only(cls) -> "Organs":
        """The 30-minute proof's pinned configuration: memory recall (chosen per
        contestant) and Plasticity. Every other organ that could change behaviour is
        off for every contestant, so the only difference between them is the lesson."""
        return cls(project_memory=False, procedures=False, world=False, imagination=False, inquiry=False,
                   signals=False, identity=False)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Mind:
    """Alpha's persistent stores for one person, independent of the connected model."""
    lessons: LessonStore
    episodes: EpisodeStore
    project: ProjectMemory | None = None
    procedures: ProceduralMemory | None = None
    world: WorldModel | None = None
    self_model: SelfModel | None = None
    identity: Identity | None = None
    regulation: Regulation | None = None
    ontology: Ontology | None = None

    @classmethod
    def at(cls, state_dir: str, embedder=None) -> "Mind":
        os.makedirs(state_dir, exist_ok=True)
        p = lambda n: os.path.join(state_dir, n)
        if embedder is None:                           # one model for every store: loading it is most of boot
            from ..organs.store import default_embedder
            embedder = default_embedder()
        return cls(LessonStore(p("lessons.json"), embedder), EpisodeStore(p("episodes.jsonl"), embedder),
                   ProjectMemory(p("project_memory.json"), embedder), ProceduralMemory(p("procedures.json"), embedder),
                   WorldModel(p("world_predictions.json")), SelfModel(p("self_model.json")),
                   Identity(p("identity.json")), Regulation(p("regulation.json")), Ontology(p("ontology.sqlite")))


OUTCOME_SOURCES = ("run", "verdict")


@dataclass
class RunResult:
    episode: Episode
    usage: Usage
    tool_calls: int
    wall_s: float
    final: TestRun
    discrepancy: list[str]
    lessons_applied: list[str]
    lesson_formed: str | None
    transcript: list[dict]
    criteria: list[dict] = field(default_factory=list)
    reward: dict = field(default_factory=dict)
    strategy: str = "proceed"
    refused: list[dict] = field(default_factory=list)
    stuck: str = ""                     # why the run stopped early: the same failure kept coming back
    halt: str = ""                      # why a job stopped short of done: budget, a question for the person, no progress
    verification: dict = field(default_factory=dict)


def lesson_block(lessons) -> str:
    return "Lessons from your own past experience:\n" + "\n".join(
        f"- When {l.content.get('situation', '')}: {l.content.get('rule', '')} (check: {l.content.get('check', '')})"
        for l in lessons)


def unified(before: dict[str, str], after: dict[str, str]) -> str:
    out = []
    for path in sorted(set(before) | set(after)):
        a, b = before.get(path, ""), after.get(path, "")
        if a != b:
            out += difflib.unified_diff(a.splitlines(), b.splitlines(), f"a/{path}", f"b/{path}", lineterm="")
    return "\n".join(out)


def _key(call: ToolCall) -> str:
    return hashlib.sha256((call.name + json.dumps(call.arguments, sort_keys=True)).encode()).hexdigest()[:16]


IMAGES_KEEP = setting("HERZIAN_IMAGES_KEEP", 2, "Images (screenshots, viewed files) kept in the cortex's context at once.")
_IMAGE_RE = re.compile(r"\[\[image:(.+?)\]\]")


class ObjectiveProcess:
    def __init__(self, objective: Objective | str, ws: Workspace, cortex: Cortex, internal: InternalModel, mind: Mind,
                 *, recall: str = "lessons", learn: bool = True, organs: Organs | None = None,
                 budget_tokens: int = BUDGET_TOKENS, max_steps: int = MAX_STEPS, memory_chars: int = MEMORY_CHARS,
                 tools: list[str] | None = None, gate: PermissionGate | None = None, ask=None,
                 journal_path: str | None = None, emit: Callable[[Event], None] | None = None,
                 user: str = "", stop=None, ask_person: Callable[[str, str], str] | None = None,
                 outcome_from: str = "run", guidance: str = "", mood: tuple[float, float] | None = None,
                 history: str = "", skills: dict | None = None, skill_dirs: dict | None = None,
                 outputs_dir: str | None = None, tests: bool | None = None, verify: str = "full",
                 auto_continue: bool = False, system_key: str = "coder",
                 checkpoint: Callable[[dict], None] | None = None, resume: dict | None = None):
        if recall not in ("lessons", "episodes", "none"):
            raise ValueError(f"unknown recall mode {recall}")
        if outcome_from not in OUTCOME_SOURCES:
            raise ValueError(f"unknown outcome source {outcome_from}")
        # "run": a lesson used in a run without regressions is supported, one with them contradicted.
        # "verdict": the run records nothing; the caller judges later (LessonStore.judge) when a
        # user or CI says whether the work was right.
        if verify not in VERIFY_MODES:
            raise ValueError(f"unknown verify mode {verify}")
        # "full": the whole suite before and after (the proof's measure of what broke).
        # "auto": verification sized to the change (core/verify.py); "none": no checks.
        self.verify_mode, self.auto_continue, self.system_key = verify, auto_continue, system_key
        self.verifier: Verifier | None = None
        self.last_verification: Verification | None = None
        self.halt = ""                      # why a job stopped short of done (budget, a question, no progress)
        self._cut_retries, self._grow = 0, 1  # a reply cut off mid tool call is retried with more room
        self.checkpoint = checkpoint        # saves the job's conversation (long sessions: core/checkpoint.py)
        self.resume = resume                # {"cp": saved checkpoint, "why": ..., "unconfirmed": [...]} to continue from
        self.rollovers = 0
        self.calibration = None             # verification calibration (core/verify.py); the session sets it
        self.fabric = Fabric()              # typed events and numeric signals shared by the job's parts
        self.models = None                  # the specialist model router (herzian/models); the session sets it
        self._before: dict | None = None
        self.outcome_from = outcome_from
        self.guidance = guidance            # the person's standing instructions (enabled skills)
        self.history = history              # the session's conversation so far, compact
        self.skills = skills or {}          # skill name -> full text loader (use_skill)
        self.skill_dirs = skill_dirs or {}  # skill name -> its folder (read_skill_file)
        self.tests = tests                  # run the test suite around the objective (None: when it has tests)
        self.objective = objective if isinstance(objective, Objective) else Objective(new_id("obj"), objective)
        self.ws, self.cortex, self.internal, self.mind = ws, cortex, internal, mind
        self.recall, self.learn, self.organs = recall, learn, organs or Organs()
        self.budget, self.max_steps, self.memory_chars = budget_tokens, max_steps, memory_chars
        if gate is None:                    # no implicit privilege: a caller who wants writes passes a gate
            gate = PermissionGate.read_only(str(ws.root))
        self.ctx = ToolContext(ws, gate, ask)
        self.box = ToolBox(self.ctx, allowed=tools)
        self.journal = Journal(journal_path) if journal_path else None
        self.emit = emit or (lambda e: None)
        self.user, self.stop = user, stop
        self.ctx.cancel = stop                       # stopping the job kills the command it is running
        self.usage, self.steps, self.transcript = Usage(), 0, []
        self.inbox: list = []               # the person's messages while the objective runs (text, or parts with images)
        self.images: list[dict] = []        # images attached to the objective, shown with its first message
        self.paused = None                  # a threading.Event the session sets to pause
        self.ask_picture = None             # (kind, why) -> path of the picture the person gave, or "" (the session sets it)
        self.project = project_of(str(ws.root))
        self.wm = WorkingMemory(objective=self.objective.statement)
        self.goals = Goals(self.objective, default_tests=verify == "full")
        self.health, self.risk = Health(), Risk()
        if mood is not None and self.organs.signals:   # a caller may start the job from known signals
            self.health.valence, self.risk.level = float(mood[0]), float(mood[1])
        self.regulation = mind.regulation if (self.organs.signals and mind.regulation is not None) else None
        self.world = mind.world if self.organs.world else None
        self.imagination = Imagination(self.world, self.organs.imagination and self.world is not None)
        self.inquiry = Inquiry(ask_person) if self.organs.inquiry else None
        self.self_model = mind.self_model if self.organs.self_model else None
        self.identity = mind.identity if self.organs.identity else None
        self.agency = Agency(self.box, self.self_model, self.identity)
        self.predictions: list = []
        self.actions: list[dict] = []
        self._fails: dict[str, int] = {}    # error -> how many times it came back
        self.stuck = ""
        from .context import ContextKeeper
        window = getattr(cortex, "context_window", lambda: 32768)()
        self.keeper = ContextKeeper(window, outputs_dir, emit=lambda d: self._event("context", **d))
        self.keeper.summarize = self._summarize
        from .progress import ProgressEngine
        self.progress = ProgressEngine()      # repetition and stagnation: change strategy, then stop (progress.py)
        from .memory_runtime import MemoryRuntime
        # One memory: Alpha's graph (the session sets .engine), project memory, episodes, procedures, lessons.
        self.memory = MemoryRuntime(mind, None, self.project, user=user)
        self.keeper.on_compact = lambda note: self.memory.task_note(self.objective.statement, note, getattr(self, "session_id", ""))
        from .artifacts import ArtifactStore
        self.artifacts = ArtifactStore(os.path.join(outputs_dir, "artifacts") if outputs_dir else None)
        self._install_hooks()

    # ---- events and journal --------------------------------------------------------------
    def _event(self, kind: str, **body) -> None:
        self.fabric.publish(kind, **body)              # typed, in-process; the UI stream is one subscriber
        self.emit(Event(kind, self.objective.id, body))

    def inner(self) -> tuple[float, float]:
        """The job's signals now: (health, risk)."""
        return round(self.health.valence, 3), round(self.risk.level, 3)

    def _felt(self) -> None:
        v, a = self.inner()
        self.fabric.signal("health", v)
        self.fabric.signal("risk", a)
        self._event("signals", health=v, risk=a)

    def _jot(self, action_id: str, kind: str, status: str, **detail) -> None:
        if self.journal is not None:
            self.journal.write(action_id, kind, status, **detail)

    # ---- cognitive tools ---------------------------------------------------------------
    def _install_hooks(self) -> None:
        m = self.mind
        h = self.ctx.hooks
        if m.ontology is not None:                   # environments keep the typed picture current (Blender scenes)
            from ..ontology.cad import index_scene
            h["index_scene"] = lambda file, scene: index_scene(m.ontology, self.project, file, scene)

        def ask_user(question, why=""):
            if self.inquiry is not None:
                return self.inquiry.handle(question, why)
            return "The person is not available; choose the safest option and record it."

        def recall(query):
            if self.recall != "none" and self.organs.project_memory:
                return self.memory.answer(str(query))        # every store at once, ranked, with provenance
            parts = []
            if m.project is not None and self.organs.project_memory:
                parts += [f"[{r.kind}, {r.status}] {r.text}" for r in m.project.recall(query, self.project)]
            if self.recall == "episodes":
                parts.append(m.episodes.similar(query, self.memory_chars))
            return "\n".join(p for p in parts if p) or "(nothing relevant)"

        def note_decision(decision, why=""):
            if m.project is None:
                return "noted"
            r = m.project.add("decision", decision + (f" (why: {why})" if why else ""), "alpha", self.steps, self.project, "lived")
            return f"recorded {r.id}"

        def note_constraint(constraint):
            if m.project is None:
                return "noted"
            r = m.project.add("constraint", constraint, "alpha", self.steps, self.project, "inferred")
            self.wm.constraints.append(constraint)
            self.agency.constraints.append(constraint)
            return f"recorded {r.id}"

        def predict_effects(path):
            if self.world is None:
                return "no prediction available"
            p = self.world.predict(path)
            self.predictions.append(p)
            return (f"files: {', '.join(p.files) or 'none'}; tests: {', '.join(p.tests) or 'none'}; "
                    f"hazards: {'; '.join(p.hazards) or 'none'}; confidence {p.confidence:.2f}")

        def knowledge(name, ask="about"):
            if m.ontology is None:
                return "no knowledge store in this run"
            from ..ontology.query import answer
            return answer(m.ontology, self.project, str(name), str(ask or "about"))

        def code_search(query):
            if m.ontology is None:
                return "no knowledge store in this run"
            from ..models.specialists import embed
            from ..ontology.search import search
            return search(m.ontology, self.project, str(query), lambda texts: embed(self.models, texts))

        def check_criteria():
            if self.verify_mode != "full":
                return self._verify().render()
            cs = self.goals.check(self.ws)
            return "; ".join(f"{c.label}: {c.last}" for c in cs)

        def _profiles():
            from ..instruments.agents import PRESET_AGENTS
            return list(getattr(self, "agent_profiles", None) or PRESET_AGENTS)

        def _pool():
            from ..instruments.agents import SubagentPool
            pool = getattr(self, "_pool", None) or SubagentPool()
            self._pool = pool
            return pool

        futs = self.__dict__.setdefault("_agent_futs", {})

        def _record():
            return getattr(_pool(), "record", None)

        def list_agents(objective=""):
            rec = _record()
            rows = []
            for a in _profiles():
                if a.empty:
                    continue
                done, total = rec.rate(a.id, objective) if rec is not None else (0, 0)
                rows.append(((done + 1) / (total + 2), f"{a.id}: {a.role} - {a.description}" + (f" [{done}/{total} done" + (" on jobs like this]" if objective else "]") if total else "")))
            if objective:                                 # the best record on this kind of job first
                rows.sort(key=lambda r: -r[0])
            return "\n".join(r[1] for r in rows)

        def _finish(r, label):
            self.usage.add(r.usage)
            futs.pop(r.id, None)
            return f"{label} {r.state}" + (f" ({r.why})" if getattr(r, "why", "") else "") + f": {r.result}"

        def _await(r, fut, label):
            """Wait a while for a helper; if it is still going, hand back its run id so the lead keeps working."""
            try:
                fut.result(timeout=max(0.0, float(DELEGATE_WAIT_S)))
            except Exception:
                pass
            if fut.done():
                return _finish(r, label)
            futs[r.id] = fut
            return (f"{label} is still working as {r.id}. Keep working; agent_status shows how it is doing and "
                    f"wait_agent {r.id} collects its report.")

        def delegate(agent, objective):
            prof = next((a for a in _profiles() if a.id == agent or a.role == agent), None)
            if prof is None or prof.empty:
                return f"error: no agent {agent} (see list_agents)"
            # Settings > Route specialists: the specialty goes to the cortex with the best record for it.
            routed = self.route(agent) if getattr(self, "route", None) else None
            cid, cortex = routed if routed else ("", self.cortex)
            try:
                r, fut = _pool().spawn(objective, cortex, self.ctx, profile=prof, on_step=getattr(self, "on_agent_step", None))
            except RuntimeError as e:
                return f"error: {e}"

            def _learn(f, r=r):
                if self.self_model is not None:
                    self.self_model.record("", "agent:" + agent, r.state == "done")
                self.specialist_calls = getattr(self, "specialist_calls", 0) + 1
                if getattr(self, "on_specialist", None):
                    self.on_specialist(agent, cid, r.state == "done")
            fut.add_done_callback(_learn)
            return _await(r, fut, agent)

        def spawn_subagent(objective, tools=""):
            names = [t.strip() for t in tools.split(",") if t.strip()] or None
            try:
                run, fut = _pool().spawn(objective, self.cortex, self.ctx, names, on_step=getattr(self, "on_agent_step", None))
            except RuntimeError as e:
                return f"error: {e}"
            return _await(run, fut, f"subagent {run.id}")

        def task_graph():
            g = _pool().graph()
            if not g:
                return "No agent jobs yet."
            out = []
            for t in g:
                line = f"{t['id']} ({t['role']}) {t['state']}" + (f", after {', '.join(t['after'])}" if t["after"] else "")
                line += f": {t['objective'][:120]}"
                if t["merge"]:
                    line += f"\n  change: {t['merge'][:200]}"
                if t["redo"]:
                    line += f"\n  re-run {t['redo']}x after a conflict"
                out.append(line)
            return "\n".join(out)

        # Alpha's hands on its team: deploy an agent and keep working, look in on it, wait for its report, stop it.

        def _run_line(r):
            last = (r.result or r.last or "").strip().replace("\n", " ")
            return f"{r.id} ({r.profile.role}) {r.state}, step {r.step}" + (f": {last[:300]}" if last else "")

        def deploy_agent(agent, objective, after=""):
            prof = next((a for a in _profiles() if a.id == agent or a.role == agent), None)
            if prof is None or prof.empty:
                return f"error: no agent {agent} (see list_agents)"
            routed = self.route(agent) if getattr(self, "route", None) else None
            cortex = routed[1] if routed else self.cortex
            try:
                deps = [a.strip() for a in str(after or "").split(",") if a.strip()]
                r, fut = _pool().spawn(objective, cortex, self.ctx, profile=prof, on_step=getattr(self, "on_agent_step", None),
                                       after=deps)
            except RuntimeError as e:
                return f"error: {e}"
            futs[r.id] = fut
            return f"deployed {r.id} ({prof.role}). Keep working; agent_status shows how it is doing and wait_agent collects its report."

        def agent_status(id=""):
            runs = list(_pool().runs.values())
            if id:
                runs = [r for r in runs if r.id == id]
                if not runs:
                    return f"error: no agent run {id}"
            return "\n".join(_run_line(r) for r in runs) or "No agents deployed yet (list_agents shows who you can send)."

        def wait_agent(id="", seconds=120):
            runs = _pool().runs
            pick = [runs[id]] if id in runs else [r for r in runs.values() if r.state == "running"] if not id else []
            if id and not pick:
                return f"error: no agent run {id}"
            out = []
            for r in pick or [r for r in runs.values() if r.id in futs]:
                fut = futs.get(r.id)
                if fut is not None:
                    try:
                        fut.result(timeout=max(1.0, float(seconds or 120)))
                    except Exception:
                        pass
                    if fut.done():
                        self.usage.add(r.usage)
                        futs.pop(r.id, None)
                out.append(_run_line(r) if r.state == "running" else f"{r.id} ({r.profile.role}) {r.state}"
                           + (f" ({r.why})" if getattr(r, "why", "") else "") + f": {r.result}")
            return "\n".join(out) or "No agents to wait for."

        def stop_agent(id):
            if id not in _pool().runs:
                return f"error: no agent run {id}"
            _pool().stop(id)
            return f"asked {id} to stop"

        def recall_output(id):
            return self.keeper.recall(id)

        def read_attachment(id, part=1):
            return self.artifacts.read(str(id), part)

        def search_attachment(id, query):
            return self.artifacts.search(str(id), str(query))

        def see(url, question=""):
            from ..models.specialists import see as _see
            return _see(self.models, url, question, cancel=self.stop)

        def ask_for_picture(why, kind="screenshot"):
            kind = "camera" if "cam" in str(kind).lower() or "photo" in str(kind).lower() else "screenshot"
            if self.ask_picture is None:
                return "No one is here to take a picture; carry on without it."
            path = self.ask_picture(kind, str(why))
            if not path:
                return f"The person did not send a {kind}. Carry on without it, or ask in words."
            return f"[[image:{path}]] the {kind} the person sent"

        def use_skill(name):
            load = self.skills.get(name) or self.skills.get(str(name).split(":")[-1])
            if load is None:
                have = ", ".join(sorted(k for k in self.skills if ":" not in k)) or "none"
                return f"error: no skill {name}. Skills: {have}"
            self.wm.observe(f"using skill {name}")
            if getattr(self, "skill_engine", None) is not None:
                self.skill_engine.note_used(str(name))
            return load()

        def read_skill_file(skill, file):
            base = self.skill_dirs.get(skill) or self.skill_dirs.get(str(skill).split(":")[-1])
            if not base:
                return f"error: no skill {skill}"
            import os as _os
            p = _os.path.realpath(_os.path.join(base, file))
            if not p.startswith(_os.path.realpath(base) + _os.sep) or not _os.path.isfile(p):
                return f"error: {skill} has no file {file}"
            return open(p, encoding="utf-8", errors="replace").read()[:24000]

        h.update(read_attachment=read_attachment, search_attachment=search_attachment, see=see)
        h.update(recall_output=recall_output, ask_for_picture=ask_for_picture, deploy_agent=deploy_agent,
                 agent_status=agent_status, wait_agent=wait_agent, stop_agent=stop_agent, use_skill=use_skill, read_skill_file=read_skill_file)
        h.update(ask_user=ask_user, recall=recall, note_decision=note_decision, note_constraint=note_constraint,
                 predict_effects=predict_effects, check_criteria=check_criteria, knowledge=knowledge, code_search=code_search, list_agents=list_agents,
                 delegate=delegate, spawn_subagent=spawn_subagent, task_graph=task_graph)

    # ---- the tool loop ---------------------------------------------------------------
    def _loop(self, msgs: list[dict], step_cap: int) -> None:
        while self.steps < step_cap and self.usage.total < self.budget:
            if self.stop is not None and self.stop.is_set():
                return
            while self.paused is not None and self.paused.is_set() and not (self.stop is not None and self.stop.is_set()):
                time.sleep(0.2)
            while self.inbox:
                msgs.append({"role": "user", "content": self.inbox.pop(0)})      # a str, or text + image parts
            self.keeper.fit(msgs, self._progress)
            if self.keeper.cramped(msgs):              # not even REPLY_FLOOR left: make room before the call
                self.keeper.compact(msgs, self._progress())
            self._maybe_rollover(msgs)
            from ..instruments.cortex import streaming
            want = int(CORTEX_MAX_TOKENS) if int(CORTEX_MAX_TOKENS) > 0 else int(CORTEX_REPLY_CAP)
            with streaming(getattr(self, "on_live", None)):          # the reply shows as it is written
                reply = self.cortex.chat(msgs, self.box.specs(), max_tokens=self.keeper.reply_budget(msgs, want * self._grow))
            self.usage.add(reply.usage)
            self.keeper.calibrate(msgs, reply.usage.prompt_tokens)
            if self._cut_short(reply, msgs):         # out of room mid tool call: room made, asked again
                continue
            self._event("context", **self.keeper.state(msgs), prompt=reply.usage.prompt_tokens,
                        spent=self.usage.total)
            self.steps += 1
            if not reply.tool_calls and self.auto_continue:
                calls = self._intent_calls(reply.content or "")
                if calls:                                # it said what it does next and stopped: do that step
                    reply.tool_calls = calls
                    self._event("note", text="", thinking="(Needle 3 turned the stated next step into a tool call: "
                                + ", ".join(c.name for c in calls) + ")")
            self._phase_of(reply)
            if not reply.tool_calls:
                msgs.append({"role": "assistant", "content": reply.content})
                self._event("note", text=reply.content, thinking=reply.thinking)
                return
            if reply.thinking:                       # what it thought before these tool calls, for the person to read
                self._event("note", text="", thinking=reply.thinking)
            msgs.append({"role": "assistant", "content": reply.content, "tool_calls": [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                for c in reply.tool_calls]})
            seen: list[tuple[str, str]] = []
            pre = self._prefetch(reply.tool_calls)
            for c in reply.tool_calls:
                out = self._act(c, pre.get(c.id))
                target = c.arguments.get("path") or c.arguments.get("command") or c.arguments.get("url") or c.arguments.get("query") or ""
                self.keeper.stash(c.id, f"{c.name}({str(target)[:80]})", out)
                msgs.append({"role": "tool", "tool_call_id": c.id, "content": out})
                seen += [(c.name, p) for p in _IMAGE_RE.findall(out or "")]
            if seen:
                self._show_images(msgs, seen)
            level, why = self.progress.check()
            if level == 1:                            # the strategy-change protocol
                msgs.append({"role": "user", "content": why})
                self._event("progress", level=level, **self.progress.state())
            elif level == 2:
                self.stuck = why
                self._event("progress", level=level, **self.progress.state())
            if self.steps % max(1, int(CHECKPOINT_EVERY)) == 0:
                self._save_checkpoint(msgs)
            if self.stuck:
                self._event("note", text=render("alpha_code/stuck", why=self.stuck))
                return

    def _intent_calls(self, text: str) -> list:
        """A reply that names its next step ("Let me read app.py") but calls nothing: the tool call it describes, by
        Needle 3 (models/needle_tools.py); [] when it states no next step or Needle is not there."""
        if not text or not _NEXT.search(text[-300:]):
            return []
        fn = getattr(self, "intent_to_calls", None)
        try:
            if fn is None:
                from ..models.needle_tools import NeedleToolCaller, relevant
                fn = lambda t, specs: NeedleToolCaller.get().call(t, relevant(specs, t))
            found = fn(text[-1200:], self.box.specs())
        except Exception:
            return []
        out = []
        for c in found or []:
            name, args = (c.get("name"), c.get("arguments") or {}) if isinstance(c, dict) else (c.name, c.arguments)
            if name and self.box._ok(name):
                out.append(ToolCall("n" + new_id("c")[-8:], name, dict(args)))
        return out[:3]

    PHASES = ("understand", "plan", "act", "verify", "complete")

    def _phase_of(self, reply) -> None:
        """The agentic runtime's state: understand (reading), plan (decisions), act (edits, commands), verify (checks),
        complete (an answer with no call). Shown to the person; the job is nudged out of a long understand phase."""
        names = [c.name for c in reply.tool_calls or []]
        reads = {"read_file", "list_files", "grep", "glob", "outline", "find_symbol", "recall", "knowledge", "code_search",
                 "read_attachment", "search_attachment", "view_image", "describe_image", "web_search", "web_fetch", "browse"}
        if not names:
            phase = "complete"
        elif any(n in ("run_tests", "check_criteria", "compare_images") or n.startswith("run_") and "test" in n for n in names):
            phase = "verify"
        elif any(n in ("note_decision", "predict_effects", "list_agents", "task_graph") for n in names):
            phase = "plan"
        elif all(n in reads for n in names):
            phase = "understand"
        else:
            phase = "act"
        prev = getattr(self, "phase", "")
        self.phase = phase
        self.phase_steps = getattr(self, "phase_steps", 0) + 1 if phase == prev else 1
        if phase != prev:
            self._event("phase", phase=phase, step=self.steps)

    def _team(self) -> str:
        """The roster and when to deploy, for a job that has deploy_agent."""
        if self.box is None or "deploy_agent" not in getattr(self.box, "loaded", []):
            return ""
        from ..instruments.agents import PRESET_AGENTS
        team = [a for a in (getattr(self, "agent_profiles", None) or PRESET_AGENTS) if not a.empty]
        if not team:
            return ""
        return render("alpha_code/team", agents="\n".join(f"- {a.id}: {a.description}" for a in team))

    def _cut_short(self, reply, msgs: list[dict]) -> bool:
        """A reply that ran out of tokens in the middle of a tool call did nothing. Instead of handing the model an
        error (it only tries again smaller, or gives up), make room in the window, give the reply more, and ask
        again, up to CUT_RETRIES times in a row."""
        cut = getattr(reply, "cut", False) and any(c.error and ("cut off" in c.error or "not valid JSON" in c.error)
                                                   for c in reply.tool_calls)
        if not cut or self._cut_retries >= int(CUT_RETRIES):
            self._cut_retries, self._grow = 0, 1
            return False
        self._cut_retries += 1
        self._grow = min(8, self._grow * 2)
        self.keeper.compact(msgs, self._progress())
        self._event("context", **self.keeper.state(msgs), retried=self._cut_retries)
        return True

    def _save_checkpoint(self, msgs: list[dict]) -> None:
        if self.checkpoint is None:
            return
        try:
            self.checkpoint({"messages": msgs, "steps": self.steps, "model": getattr(self.cortex, "model_id", "?"),
                             "statement": self.objective.statement, "spent": self.usage.total,
                             "rollovers": self.rollovers})
        except Exception as e:                       # a checkpoint that cannot be written never stops the job
            self._event("note", text=f"(checkpoint not saved: {e})")

    def _maybe_rollover(self, msgs: list[dict]) -> None:
        """Compacted again and again: continue in a fresh context (the old one is checkpointed first)."""
        if self.keeper.compactions < int(ROLLOVER_AFTER) * (self.rollovers + 1):
            return
        self._save_checkpoint(msgs)
        self.rollovers += 1
        summary = self._summarize(self._progress()) if self.models is not None else None
        msgs[:] = rollover_messages(msgs, self.objective.statement, self._progress(), summary, self.rollovers)
        self._event("rollover", n=self.rollovers)

    def _show_images(self, msgs: list[dict], seen: list[tuple[str, str]]) -> None:
        """Images a tool produced, put in front of the cortex (tool results are text only), keeping the newest few."""
        from ..instruments.attachments import image_part
        parts: list = [{"type": "text", "text": "The image" + ("s" if len(seen) > 1 else "") + " you asked to see: "
                        + ", ".join(f"{os.path.basename(p)} (from {t})" for t, p in seen)}]
        for _, p in seen[:int(IMAGES_KEEP)]:
            try:
                parts.append(image_part(p))
            except Exception as e:
                parts[0]["text"] += f" [could not read {os.path.basename(p)}: {e}]"
        msgs.append({"role": "user", "content": parts})
        shown = [m for m in msgs if isinstance(m.get("content"), list) and any(x.get("type") == "image_url" for x in m["content"])]
        for m in shown[:-int(IMAGES_KEEP)]:            # older images become a note; their files stay on disk
            n = sum(1 for x in m["content"] if x.get("type") == "image_url")
            m["content"] = [x for x in m["content"] if x.get("type") != "image_url"] +                 [{"type": "text", "text": f"({n} earlier image{'s' if n > 1 else ''} dropped to save context; view_image shows it again)"}]

    def _progress(self) -> str:
        """What happened so far, from Alpha's own record (for compaction; no model call)."""
        lines = [f"- {a['tool']} {a['target']}: {a['status']}" for a in self.actions[-40:]]
        changed = sorted(self.ws.touched)
        notes = [o for o in self.wm.observations if o.startswith("using skill")][-6:]
        out = "Actions so far:\n" + ("\n".join(lines) or "- none")
        if changed:
            out += "\nFiles changed: " + ", ".join(changed[:40])
        if notes:
            out += "\nNotes: " + " | ".join(str(n)[:200] for n in notes)
        if self.goals.failing():
            out += "\nStill failing: " + "; ".join(self.goals.failing())
        return out

    def _prefetch(self, calls: list[ToolCall]) -> dict:
        """Independent reads of one reply (read_file, grep, list_files ...), run at once instead of one by one.
        Only when every call is a read: anything that edits, runs or asks keeps the model's order. The results are
        then recorded in order by _act, exactly as if they had run one after another."""
        n = int(PARALLEL_READS)
        box = self.box
        if n <= 1 or len(calls) < 2 or box is None:
            return {}
        for c in calls:
            t = box.tools.get(c.name)
            if c.error or t is None or t.perm != "read" or t.group == "alpha" or c.name == "tool_search" or not box._ok(c.name):
                return {}
            if self.progress.before(c.name, c.arguments, peek=True) is not None:
                return {}                               # a repeat: _act serves it from the progress engine
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(n, len(calls)), thread_name_prefix="read") as ex:
            futs = {c.id: ex.submit(box.dispatch, c) for c in calls}
        return {k: f.result() for k, f in futs.items()}

    def _act(self, call: ToolCall, done: str | None = None) -> str:
        aid, key = new_id("act"), _key(call)
        target = str(call.arguments.get("path", ""))
        if self.journal is not None and call.name in ("write_file", "edit_file", "append_file") and \
                any(e.detail.get("key") == key for e in self.journal.done()):
            return "note: this exact action already happened (journal); not repeating it."
        if self.world is not None and target.endswith(".py") and call.name in ("write_file", "edit_file"):
            self.predictions.append(self.world.predict(target))
        self._jot(aid, call.name, "planned", key=key, arguments=call.arguments)
        self._event("action", id=aid, tool=call.name, arguments=call.arguments)
        self._jot(aid, call.name, "started", key=key)
        again = self.progress.before(call.name, call.arguments) if done is None else None
        if again is not None:                         # an identical read with nothing changed: not run again
            out = again
        else:
            out = self.agency.act(call, done) if done is not None else self.agency.act(call)
        cb = getattr(self, "on_tool_call", None)          # the model's tool-use record (instruments/profiles.py)
        if cb is not None:
            from ..instruments.profiles import is_valid_call
            ok, err = is_valid_call(call, out)
            cb(call.name, ok, err)
        from ..instruments.tools import tool_ok
        status = "done" if tool_ok(out) else "failed"
        note = self.progress.after(call.name, call.arguments, str(out), status == "done", repeated=again is not None)
        if note:
            out = str(out) + note
        if status == "failed":
            out = self._repeat_check(call, out)
        self._jot(aid, call.name, status, key=key)
        self._event("observation", action_id=aid, tool=call.name, status=status, output=out[:2000])
        self.actions.append({"tool": call.name, "target": target or str(call.arguments.get("command", ""))[:200],
                             "status": status})
        self.wm.observe(f"{call.name}({target}): {out[:200]}")
        if call.name == "run_tests" and self.organs.signals and self.ctx.test_runs:
            r = self.ctx.test_runs[-1]
            s = self.health.register(True, r.ok, 1.0)
            self.risk.update(s)
            self._felt()
        out += self._caution(call, target, status)
        return out

    def _caution(self, call: ToolCall, target: str, status: str) -> str:
        """AlphaMind speaks only when a signal crosses its threshold: a structured one-liner on the tool
        result, once per file, instead of standing prose in every prompt (spec §3.5)."""
        if status != "done" or call.name not in ("write_file", "edit_file") or not self.predictions:
            return ""
        p = self.predictions[-1]
        if p.path != target or not p.hazards:
            return ""
        level = min(1.0, 0.35 * len(p.hazards) + (0.3 if self.health.negative_run >= 2 else 0.0) + 0.2 * self.risk.level)
        self.fabric.signal("hazard:" + target, level)
        tests = (" Affected tests: " + ", ".join(p.tests[:5]) + ".") if p.tests else ""
        return self.fabric.note_for("hazard:" + target, f"caution on {target}: {p.hazards[0][:300]}{tests}", level)

    def _repeat_check(self, call: ToolCall, out: str) -> str:
        """The same error coming back means the approach is wrong, not unlucky: say so to the
        cortex, and past the limit stop rather than spend the run repeating it."""
        lines = [x for x in str(out).splitlines() if x.strip()]
        sig = lines[0][:200] if lines else ""
        if not str(out).startswith("error:"):         # a command that exited non-zero: the same command, the same ending
            sig = f"{call.name} {json.dumps(call.arguments, sort_keys=True)[:200]} -> {sig} … {lines[-1][:120] if lines else ''}"
        n = self._fails[sig] = self._fails.get(sig, 0) + 1
        if n >= REPEAT_FAIL_LIMIT:
            self.stuck = f"the same action kept failing ({n} times): {sig}"
        elif n >= REPEAT_FAIL_WARN:
            out += "\n\n" + render("alpha_code/repeat_failure", n=str(n), tool=call.name)
        return out

    # ---- remembering ---------------------------------------------------------------------
    def _cues(self) -> set[str]:
        """Mechanisms the repo's code shows: Plasticity's cues for lessons learned elsewhere."""
        try:
            return mechanisms(self.ws)
        except Exception:
            return set()

    def _evidence(self, broken: list[str]) -> str:
        """The source of the test files that broke, for forming the lesson."""
        out = []
        for f in sorted({t.split("::")[0] for t in broken}):
            try:
                out.append(f"# {f}" + chr(10) + (self.ws.root / f).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
        return (chr(10) * 2).join(out)

    def _remember(self, scope: str) -> tuple[str, list]:
        matched, block = [], ""
        if self.recall == "lessons" and self.organs.plasticity:
            matched = self.mind.lessons.match(scope, user=self.user, cues=self._cues())
            if matched:
                block = lesson_block(matched)
        elif self.recall == "episodes":
            past = self.mind.episodes.similar(scope, self.memory_chars)
            if past:
                block = "Past episodes:\n" + past
        return block[:self.memory_chars], matched

    def _context(self, scope: str) -> str:
        parts = []
        if self.mind.project is not None and self.organs.project_memory:
            cons = [r.text for r in self.mind.project.constraints(self.project)] + list(self.objective.constraints)
            self.wm.constraints = cons
            self.agency.constraints = list(cons)
            if cons:
                parts.append("Constraints you must keep:\n" + "\n".join(f"- {c}" for c in cons))
            known = [r for r in self.mind.project.recall(scope, self.project) if r.kind != "constraint"]
            if known:
                parts.append("What you know about this project:\n" + "\n".join(f"- {r.text}" for r in known))
        elif self.objective.constraints:
            self.agency.constraints = list(self.objective.constraints)
        if self.mind.procedures is not None and self.organs.procedures:
            self._procs = self.mind.procedures.match(scope)
            if self._procs:
                parts.append("Procedures that worked before:\n" + "\n".join(
                    f"- {p.situation[:80]}: " + " -> ".join(p.steps) for p in self._procs))
        return "\n\n".join(parts)[:self.memory_chars]

    # ---- verification and continuation (jobs) ------------------------------------------
    def _changed(self) -> list[str]:
        """Files changed since the job began: Alpha's own edits, plus anything a command changed."""
        out = set(self.ws.changes())
        if self._before is not None:
            now = self.ws.snapshot()
            out |= {p for p in set(self._before) | set(now) if self._before.get(p) != now.get(p)}
        return sorted(out)

    def _verify(self) -> Verification:
        if self.verifier is None:
            self.verifier = Verifier(self.ws, self.world, self.tests, self.mind.ontology, self.project,
                                     getattr(self, "calibration", None))
        v = self.verifier.verify(self._changed())
        if v.run is not None and not v.cached:
            self.ctx.test_runs.append(v.run)
        self.last_verification = v
        self._event("verification", tier=v.tier, targets=v.targets, ok=v.ok, cached=v.cached, failing=v.failing())
        return v

    def _criteria_from(self, ver: Verification, broken: list[str]) -> list[Criterion]:
        """A job's done-when checks are what verification ran: nothing for talk, tests for code."""
        cs = [c for c in self.objective.criteria if c.command not in ("pytest", "tests", "", "syntax")
              and not c.command.startswith("check:")]
        if ver.syntax:
            cs.append(Criterion("syntax", "the changed code parses", "syntax", "fail"))
        if ver.ran_tests:
            cs.append(Criterion("tests", "the affected tests pass" if ver.tier == "targeted" else "the tests pass",
                                "pytest", "pass" if ver.ok else "fail"))
        for c in getattr(ver, "checks", []):
            if not c.skipped:
                cs.append(Criterion(c.name, f"{c.name} passes", "check:" + c.name, "pass" if c.ok else "fail"))
        if broken:
            cs.append(Criterion("no-regressions", "existing behaviour still works", "", "fail"))
        self.objective.criteria = cs
        return cs

    def _digest(self, paths: list[str]) -> str:
        h = hashlib.sha256()
        for p in paths:
            try:
                h.update(p.encode() + (self.ws.root / p).read_bytes())
            except OSError:
                h.update(p.encode())
        return h.hexdigest()

    def _last_text(self, msgs: list[dict]) -> str:
        for m in reversed(msgs):
            if m.get("role") == "assistant":
                c = m.get("content")
                return c if isinstance(c, str) else ""
        return ""

    def _out_of_budget(self) -> str:
        if self.stop is not None and self.stop.is_set():
            return "stopped"
        if self.stuck:
            return "stuck: " + self.stuck
        if self.usage.total >= self.budget:
            return f"token budget reached ({self.usage.total:,} tokens)"
        if self.steps >= self.max_steps:
            return f"step limit reached ({self.steps} model calls)"
        return ""

    def _summarize(self, text: str) -> str | None:
        """Compaction's summary of the work so far, by a specialist model (never the primary LLM)."""
        from ..models.specialists import summarize
        return summarize(self.models, text, self.objective.statement)

    def _specialist_review(self, changed: list[str]) -> str:
        """An independent read of the diff by a specialist model: findings only, as structured lines."""
        if self.models is None or self._before is None:
            return ""
        from ..models.specialists import review_diff
        now = {p: t for p, t in self.ws.snapshot().items() if p in changed}
        diff = unified({p: self._before.get(p, "") for p in changed}, {p: now.get(p, "") for p in changed})
        found = review_diff(self.models, self.objective.statement, diff)
        if found is None:
            return ""
        self._event("review", findings=[f.__dict__ for f in found])
        if not found:
            return "Independent review by a specialist model: no defects found."
        return "Independent review by a specialist model (check each; it can be wrong):" + "".join(
            chr(10) + f.render() for f in found)

    def _review_prompt(self, changed: list[str], matched: list, strategy: str, ver: Verification) -> str:
        checks = [l.content.get("check", "") for l in matched if l.content.get("check")]
        fore = self.imagination.foresee(changed, [], [s for p in self._procs for s in p.steps])
        review = render("alpha_code/review_lessons", checks="; ".join(checks)) if checks else msg("alpha_code/review")
        tail = [fore.render() if self.organs.imagination else "", strategy_text(strategy), self._specialist_review(changed),
                "Verification of your change so far:\n" + ver.render()[-2000:]]
        return review + "".join("\n" + t for t in tail if t)

    def _work(self, msgs: list[dict], matched: list, strategy: str) -> None:
        """A job runs until it is done. When the model stops calling tools: a question waits for the
        person; changed code gets one review pass with its verification; failing checks send it back
        to work while it makes progress; "I'll do X next" with no action is nudged on. Only a budget,
        a question, a stop, or no progress ends it short of done, and `halt` says which."""
        reviewed, continues, last, nudged = False, 0, None, 0
        while True:
            self._loop(msgs, self.max_steps)
            why = self._out_of_budget()
            if why:
                self.halt = why
                return
            text = self._last_text(msgs).strip()
            if text.endswith("?"):
                # Fully agentic: a job that has not changed anything yet and stops to ask is told to make the most
                # reasonable assumption and carry on (once); a question after real work, or asked again, waits.
                if not self._changed() and nudged < int(AUTONOMY_NUDGES) and self.steps < self.max_steps:
                    nudged += 1
                    msgs.append({"role": "user", "content": msg("alpha_code/autonomy")})
                    continue
                self.halt = "waiting for your answer"
                return
            changed = self._changed()
            if changed:
                v = self._verify()
                if not reviewed:
                    reviewed = True
                    msgs.append({"role": "user", "content": self._review_prompt(changed, matched, strategy, v)})
                    continue
                if v.ok:
                    if self._skills_unmet(msgs, True, v):
                        continue
                    return
                sig = (self._digest(changed), tuple(v.failing()))
                if sig == last:
                    self.halt = "no progress on: " + "; ".join(v.failing()[:3])
                    return
                if continues >= int(JOB_CONTINUES):
                    self.halt = f"still failing after {continues} continuations: " + "; ".join(v.failing()[:3])
                    return
                continues, last = continues + 1, sig
                msgs.append({"role": "user", "content": render("alpha_code/continue_failing", checks=v.render()[-2000:])})
                continue
            if _NEXT.search(text[-300:]) and continues < int(JOB_CONTINUES):
                continues += 1
                msgs.append({"role": "user", "content": msg("alpha_code/continue")})
                continue
            return

    def _skills_unmet(self, msgs: list[dict], changed: bool, ver=None) -> bool:
        """An active skill's required steps not done: send the job back once to do them. True when it was sent."""
        se = getattr(self, "skill_engine", None)
        if se is None:
            return False
        ran = bool(ver is not None and getattr(ver, "ran_tests", False))
        missing = se.unmet(self.actions, ran, changed)
        if not missing:
            return False
        for name, steps in missing:
            msgs.append({"role": "user", "content": render("alpha_code/skill_unmet", skill=name,
                                                           steps="\n".join(f"- {x}" for x in steps))})
            self._event("skills", enforced=name, missing=steps)
        return True

    # ---- the whole objective ---------------------------------------------------------
    def run(self) -> RunResult:
        t0 = time.monotonic()
        self._procs = []
        self._event("objective", statement=self.objective.statement)
        # 1 perceive (tests only where there are tests; a big folder is not read whole)
        if self.tests is None:
            self.tests = self.ws.has_tests()
        full = self.verify_mode == "full"
        baseline = self.ws.run_tests() if (self.tests and full) else \
            TestRun([], [], "no tests here" if full else "no baseline: verification is sized to the change", False, full)
        before = self.ws.snapshot()
        self._before = before
        files = self.ws.list_files(2000)
        scope = self.objective.statement + "\n" + "\n".join(files)
        if self.world is not None:
            self.world.build(self.ws)
        if self.mind.ontology is not None:            # typed knowledge of the code, refreshed where files changed
            try:
                from ..ontology.code import CodeIndexer
                st = CodeIndexer(self.mind.ontology).index(str(self.ws.root), self.project)
                self._event("knowledge", files=st["files"], reindexed=st["reindexed"], entities=st["entities"])
            except Exception as e:
                self._event("note", text=f"(code knowledge not refreshed: {e})")
        # 2 remember
        block, matched = self._remember(scope)
        extra = self._context(scope)
        # 3 appraise
        novel = not self.mind.episodes.recall(scope, 1)
        if self.organs.signals and self.world is not None:
            risk = sum(len(self.world.predict(f).hazards) for f in files if f.endswith(".py") and not f.startswith("tests/"))
            self.risk.update(min(1.0, 0.25 * risk))
            self._felt()
        # 5 decide
        strategy = self.regulation.choose(self.risk, self.health) if self.regulation is not None else "proceed"
        system = msg("alpha_code/job") if self.system_key == "job" else msg("alpha_code/coder")
        if self.memory.engine is not None and self.recall != "none" and self.organs.project_memory:
            lived = [h for h in self.memory.recall(self.objective.statement, 8) if h.store in ("graph", "episode")]
            shown = self.memory.render(lived, self.memory_chars // 2)
            if shown:
                extra = (extra + "\n\n" if extra else "") + shown
            if not self.resume:                          # memory-backed reconstruction of work already done on this
                rebuilt = self.memory.reconstruct(self.objective.statement)
                if rebuilt:
                    extra += "\n\nEarlier progress on this same objective (from memory; verify the files before relying on it):\n" + rebuilt
        if self.history:
            extra = (extra + "\n\n" if extra else "") + "This session so far (earlier messages, compact):\n" + self.history
        for part in (block, extra, self._team(), self.guidance):
            if part:
                system += "\n\n" + part
        roots = getattr(self.ws, "roots", [self.ws.root])
        if len(roots) > 1:                                # a multi-root workspace: say where else the job may work
            system += ("\n\nFolders you can work in: the project " + str(self.ws.root) + " (relative paths), and "
                       + "; ".join(f"{r.name} ({r})" for r in roots[1:])
                       + ". Reach those with absolute paths or <folder name>:<path>.")
        se = getattr(self, "skill_engine", None)
        if se is not None and self.system_key == "job":   # the skills that fit this task, active and enforced (skills.py)
            active = se.activate(self.objective.statement)
            if active:
                system += "\n\n" + active
                self._event("skills", active=list(se.active))
        first = [{"type": "text", "text": self.objective.statement}, *self.images] if self.images else self.objective.statement
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": first}]
        if self.resume and self.resume.get("cp"):    # a long session: continue the saved conversation
            cp = self.resume["cp"]
            msgs = resume_messages(cp, system, getattr(self.cortex, "model_id", "?"), self.resume.get("why", ""),
                                   self.resume.get("unconfirmed"))
            if self.objective.statement.strip() != str(cp.get("statement", "")).strip():
                msgs.append({"role": "user", "content": first})
            self.rollovers = int(cp.get("rollovers", 0))
            self._event("resumed", steps=int(cp.get("steps", 0)), model=cp.get("model", ""))
        # 6-7 act and observe
        try:
            if self.auto_continue:
                self._work(msgs, matched, strategy)
            else:
                self._loop(msgs, self.max_steps)
                # 8 evaluate: exactly one review pass, shaped by foresight and lessons
                if self.usage.total < self.budget and self.steps < self.max_steps and not self.stuck:
                    changed = sorted(p for p, t in self.ws.snapshot().items() if before.get(p) != t)
                    checks = [l.content.get("check", "") for l in matched if l.content.get("check")]
                    fore = self.imagination.foresee(changed, [], [s for p in self._procs for s in p.steps])
                    review = render("alpha_code/review_lessons", checks="; ".join(checks)) if checks else msg("alpha_code/review")
                    tail = [fore.render() if self.organs.imagination else "", strategy_text(strategy)]
                    review += "".join("\n" + t for t in tail if t)
                    msgs.append({"role": "user", "content": review})
                    self._loop(msgs, self.max_steps)
        except CortexError as e:
            if e.down:
                self._save_checkpoint(msgs)
                raise
            msgs.append({"role": "user", "content": f"(the model refused: {e})"})
        self._save_checkpoint(msgs)
        if full:
            final = self.ws.run_tests() if self.tests else TestRun([], [], "no tests here", False, True)
            self.ctx.test_runs.append(final)
            ver = None
        else:
            ver = self._verify() if self.verify_mode == "auto" else Verification("none")
            final = ver.run or TestRun([], [], ver.render(), False, False)
        seen = list(self.ctx.test_runs)
        broken = discrepancy(baseline, seen)
        after = self.ws.snapshot()
        for p, (old, new) in self.ws.changes().items():      # a folder too big to snapshot: Alpha's own edits
            if p not in before and p not in after:
                if old is not None:
                    before[p] = old
                if new is not None:
                    after[p] = new
        changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
        criteria = self.goals.check(self.ws, final, broken) if full else self._criteria_from(ver, broken)
        # Reward, grounded in outcomes
        diff = unified(before, after)
        added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
        predicted_files = sorted({f for p in self.predictions for f in p.files + p.tests + [p.path]})
        hazards = sorted({h for p in self.predictions for h in p.hazards})
        rw = Reward().score(baseline, final, self.goals.done(), broken, changed, predicted_files, added,
                            hazards, not broken) if self.organs.reward else RewardSignal(0.0)
        # 9 regulate
        if self.regulation is not None:
            self.regulation.learn(self.risk.bucket(), strategy, rw.value)
        # 10 learn
        ep = Episode(new_id("ep"), self.objective.statement, "\n".join(files), self.actions, baseline.to_dict(),
                     [r.to_dict() for r in seen], broken, "regressed" if broken else "clean", self.usage.to_dict(),
                     now(), self.project, [asdict(p) for p in self.predictions],
                     f"broke {', '.join(broken)}" if broken else "")
        formed = None
        if self.learn and broken and self.organs.plasticity:
            lesson, u = Plasticity(self.mind.lessons, self.internal, self.user).learn(
                self.objective.statement, scope, diff, broken, ep.id, self.cortex.model_id,
                self._evidence(broken))
            self.usage.add(u)
            formed = lesson.id if lesson else None
            if lesson:
                self._event("learned", lesson=lesson.id, content=lesson.content)
        if self.outcome_from == "run":
            for l in matched:
                self.mind.lessons.record_outcome(l.id, ep.id, supported=not broken)
        if self.mind.procedures is not None and self.organs.procedures:
            for p in self._procs:
                self.mind.procedures.record(p.id, scope, not broken and self.goals.done())
            if not broken and self.goals.done() and self.actions:
                self.mind.procedures.learn(scope, [a["tool"] for a in self.actions][:10], ep.id)
        if self.world is not None:
            for p in self.predictions:
                self.world.record(p, broken)
        if self.self_model is not None:
            self.self_model.record(task_type(self.objective.statement), "cortex:" + self.cortex.model_id,
                                   self.goals.done() and not broken)
        if self.mind.identity is not None:
            self.mind.identity.worked_through(self.cortex.model_id)
        # 11 journal
        self.mind.episodes.add(ep)
        if self.mind.ontology is not None:            # memory meets knowledge: the episode and its lesson, typed and linked
            try:
                from ..ontology.learn import infer_types, link
                o = self.mind.ontology
                link(o, "episode", ep.id, f"{self.objective.statement}\n{' '.join(changed)}", self.project,
                     {"outcome": ep.outcome})
                if formed:
                    lz = self.mind.lessons.get(formed) if hasattr(self.mind.lessons, "get") else None
                    text = json.dumps(getattr(lz, "content", "") or "") if lz is not None else self.objective.statement
                    link(o, "lesson", formed, text + " " + " ".join(changed), self.project)
                    o.relate(formed, "concerns", ep.id, self.project, source="memory", strict=False)
                infer_types(o, self.project)
                o.commit()
            except Exception as e:
                self._event("note", text=f"(knowledge not linked: {e})")
        self._jot(ep.id, "episode", "done", outcome=ep.outcome)
        self._event("outcome", episode=ep.id, outcome=ep.outcome, broken=broken,
                    criteria=[asdict(c) for c in criteria], reward=rw.value)
        self.transcript = msgs
        return RunResult(ep, self.usage, self.box.calls, round(time.monotonic() - t0, 3), final, broken,
                         [l.id for l in matched], formed, msgs, [asdict(c) for c in criteria],
                         {"value": rw.value, "parts": rw.parts, "decision": rw.decision}, strategy,
                         self.agency.refused, self.stuck, self.halt,
                         asdict(ver) if ver is not None and ver.tier != "none" else {})


def run_objective(statement: str, ws: Workspace, cortex: Cortex, internal: InternalModel, *, recall: str,
                  learn: bool, lessons: LessonStore, episodes: EpisodeStore, budget_tokens: int = BUDGET_TOKENS,
                  max_steps: int = MAX_STEPS, memory_chars: int = MEMORY_CHARS, organs: Organs | None = None,
                  tools: list[str] | None = PROOF_TOOLS, mind: Mind | None = None,
                  outcome_from: str = "run") -> RunResult:
    """One objective, start to finish. With the defaults this is the proof's pinned
    configuration: the four proof tools and Organs.plasticity_only()."""
    mind = mind or Mind(lessons, episodes)
    mind.lessons, mind.episodes = lessons, episodes
    return ObjectiveProcess(statement, ws, cortex, internal, mind, recall=recall, learn=learn,
                            organs=organs or Organs.plasticity_only(), budget_tokens=budget_tokens,
                            max_steps=max_steps, memory_chars=memory_chars, tools=tools,
                            outcome_from=outcome_from, gate=PermissionGate.open_for(str(ws.root))).run()
