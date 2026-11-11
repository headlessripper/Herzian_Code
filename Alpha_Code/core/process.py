"""The persistent objective process (spec §4.3): one cognitive moment after another.

  1 perceive   baseline tests, snapshot, the repo's files, working memory
  2 remember   project knowledge, similar episodes, procedures, active lessons
  3 appraise   how novel and how risky this is (Affect, Arousal)
  4 predict    the WorldModel's model of the repo; Imagination before accepting work
  5 decide     Goals and their done-when criteria; the strategy Regulation picks
  6 act        through Agency, Identity and the permission gate
  7 observe    tool results into working memory; every test run is kept
  8 evaluate   one review pass, final tests, criteria, discrepancy, Reward
  9 regulate   Affect, Arousal and the learned strategy values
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
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

from Core.config import setting
from Core.system_msg import msg, render

from ..contract import Criterion, Event, Objective, new_id, now
from ..instruments.cortex import Cortex, CortexError, ToolCall, Usage
from ..instruments.permissions import Folder, PermissionGate
from ..instruments.tools import TOOL_SPECS, TestRun, ToolBox, ToolContext, Workspace
from ..journal import Journal
from ..organs.agency import Agency
from ..organs.emotion import Affect, Arousal, Regulation, strategy_text
from ..organs.executive import Goals, Imagination, Inquiry
from ..organs.memory import Episode, EpisodeStore, ProceduralMemory, ProjectMemory, WorkingMemory, project_of
from ..organs.motivation import Drives, Reward, RewardSignal
from ..organs.plasticity import LessonStore, Plasticity, discrepancy
from ..organs.self import Identity, SelfModel, task_type
from ..organs.world import WorldModel, mechanisms
from .internal import InternalModel

BUDGET_TOKENS = setting("ALPHA_AC_BUDGET_TOKENS", 12000, "Tokens (prompt + completion) one objective may spend.")
MAX_STEPS = setting("ALPHA_AC_MAX_STEPS", 8, "Cortex calls one objective may make.")
REPEAT_FAIL_WARN = setting("ALPHA_AC_REPEAT_FAIL_WARN", 2, "Times one error may come back before Alpha is told to change approach.")
REPEAT_FAIL_LIMIT = setting("ALPHA_AC_REPEAT_FAIL_LIMIT", 4, "Times one error may come back before the run stops and says it is stuck.")
MEMORY_CHARS = setting("ALPHA_AC_MEMORY_CHARS", 1200, "Characters of recalled memory shown to the cortex.")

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
    drives: bool = True
    reward: bool = True
    emotion: bool = True
    self_model: bool = True
    identity: bool = True
    agency: bool = True

    @classmethod
    def plasticity_only(cls) -> "Organs":
        """The 30-minute proof's pinned configuration: memory recall (chosen per
        contestant) and Plasticity. Every other organ that could change behaviour is
        off for every contestant, so the only difference between them is the lesson."""
        return cls(project_memory=False, procedures=False, world=False, imagination=False, inquiry=False,
                   drives=False, emotion=False, identity=False)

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
                   Identity(p("identity.json")), Regulation(p("regulation.json")))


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


class ObjectiveProcess:
    def __init__(self, objective: Objective | str, ws: Workspace, cortex: Cortex, internal: InternalModel, mind: Mind,
                 *, recall: str = "lessons", learn: bool = True, organs: Organs | None = None,
                 budget_tokens: int = BUDGET_TOKENS, max_steps: int = MAX_STEPS, memory_chars: int = MEMORY_CHARS,
                 tools: list[str] | None = None, gate: PermissionGate | None = None, ask=None,
                 journal_path: str | None = None, emit: Callable[[Event], None] | None = None,
                 user: str = "", stop=None, ask_person: Callable[[str, str], str] | None = None,
                 outcome_from: str = "run", guidance: str = "", mood: tuple[float, float] | None = None):
        if recall not in ("lessons", "episodes", "none"):
            raise ValueError(f"unknown recall mode {recall}")
        if outcome_from not in OUTCOME_SOURCES:
            raise ValueError(f"unknown outcome source {outcome_from}")
        # "run": a lesson used in a run without regressions is supported, one with them contradicted.
        # "verdict": the run records nothing; the caller judges later (LessonStore.judge) when a
        # user or CI says whether the work was right.
        self.outcome_from = outcome_from
        self.guidance = guidance            # the person's standing instructions (enabled skills)
        self.objective = objective if isinstance(objective, Objective) else Objective(new_id("obj"), objective)
        self.ws, self.cortex, self.internal, self.mind = ws, cortex, internal, mind
        self.recall, self.learn, self.organs = recall, learn, organs or Organs()
        self.budget, self.max_steps, self.memory_chars = budget_tokens, max_steps, memory_chars
        if gate is None:
            gate = PermissionGate(mode="bypass")
            gate.set_folders([Folder(str(ws.root), "run")])
        self.ctx = ToolContext(ws, gate, ask)
        self.box = ToolBox(self.ctx, allowed=tools)
        self.journal = Journal(journal_path) if journal_path else None
        self.emit = emit or (lambda e: None)
        self.user, self.stop = user, stop
        self.usage, self.steps, self.transcript = Usage(), 0, []
        self.inbox: list[str] = []          # the person's messages while the objective runs
        self.paused = None                  # a threading.Event the session sets to pause
        self.project = project_of(str(ws.root))
        self.wm = WorkingMemory(objective=self.objective.statement)
        self.goals = Goals(self.objective)
        self.drives = Drives()
        self.affect, self.arousal = Affect(), Arousal()
        if mood is not None and self.organs.emotion:   # one feeling: the job starts from Alpha's own
            self.affect.valence, self.arousal.level = float(mood[0]), float(mood[1])
        self.regulation = mind.regulation if (self.organs.emotion and mind.regulation is not None) else None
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
        self._install_hooks()

    # ---- events and journal --------------------------------------------------------------
    def _event(self, kind: str, **body) -> None:
        self.emit(Event(kind, self.objective.id, body))

    def inner(self) -> tuple[float, float]:
        """The job's feeling now: (valence, arousal)."""
        return round(self.affect.valence, 3), round(self.arousal.level, 3)

    def _felt(self) -> None:
        v, a = self.inner()
        self._event("affect", valence=v, arousal=a)

    def _jot(self, action_id: str, kind: str, status: str, **detail) -> None:
        if self.journal is not None:
            self.journal.write(action_id, kind, status, **detail)

    # ---- cognitive tools ---------------------------------------------------------------
    def _install_hooks(self) -> None:
        m = self.mind
        h = self.ctx.hooks

        def ask_user(question, why=""):
            if self.inquiry is not None:
                return self.inquiry.handle(question, why)
            return "The person is not available; choose the safest option and record it."

        def recall(query):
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

        def check_criteria():
            cs = self.goals.check(self.ws)
            return "; ".join(f"{c.label}: {c.last}" for c in cs)

        def list_agents():
            from ..instruments.agents import PRESET_AGENTS
            return "\n".join(f"{a.id}: {a.description}" for a in PRESET_AGENTS)

        def delegate(agent, objective):
            from ..instruments.agents import PRESET_AGENTS, run_agent
            prof = next((a for a in PRESET_AGENTS if a.id == agent), None)
            if prof is None:
                return f"error: no agent {agent}"
            # Settings > Route specialists: the specialty goes to the cortex with the best record for it.
            routed = self.route(agent) if getattr(self, "route", None) else None
            cid, cortex = routed if routed else ("", self.cortex)
            r = run_agent(prof, objective, cortex, self.ctx)
            self.usage.add(r.usage)
            if self.self_model is not None:
                self.self_model.record("", "agent:" + agent, r.state == "done")
            if getattr(self, "on_specialist", None):
                self.on_specialist(agent, cid, r.state == "done")
            return f"{agent} {r.state}: {r.result}"

        def spawn_subagent(objective, tools=""):
            from ..instruments.agents import SubagentPool
            pool = getattr(self, "_pool", None) or SubagentPool()
            self._pool = pool
            names = [t.strip() for t in tools.split(",") if t.strip()] or None
            try:
                run, fut = pool.spawn(objective, self.cortex, self.ctx, names)
            except RuntimeError as e:
                return f"error: {e}"
            fut.result()
            self.usage.add(run.usage)
            return f"subagent {run.id} {run.state}: {run.result}"

        h.update(ask_user=ask_user, recall=recall, note_decision=note_decision, note_constraint=note_constraint,
                 predict_effects=predict_effects, check_criteria=check_criteria, list_agents=list_agents,
                 delegate=delegate, spawn_subagent=spawn_subagent)

    # ---- the tool loop ---------------------------------------------------------------
    def _loop(self, msgs: list[dict], step_cap: int) -> None:
        while self.steps < step_cap and self.usage.total < self.budget:
            if self.stop is not None and self.stop.is_set():
                return
            while self.paused is not None and self.paused.is_set() and not (self.stop is not None and self.stop.is_set()):
                time.sleep(0.2)
            while self.inbox:
                msgs.append({"role": "user", "content": self.inbox.pop(0)})
            reply = self.cortex.chat(msgs, self.box.specs())
            self.usage.add(reply.usage)
            self.steps += 1
            if self.organs.drives:
                self.drives.pressure(self.usage.total / max(1, self.budget))
            if not reply.tool_calls:
                msgs.append({"role": "assistant", "content": reply.content})
                self._event("note", text=reply.content)
                return
            msgs.append({"role": "assistant", "content": reply.content, "tool_calls": [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                for c in reply.tool_calls]})
            for c in reply.tool_calls:
                msgs.append({"role": "tool", "tool_call_id": c.id, "content": self._act(c)})
            if self.stuck:
                self._event("note", text=render("alpha_code/stuck", why=self.stuck))
                return

    def _act(self, call: ToolCall) -> str:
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
        out = self.agency.act(call)
        status = "failed" if out.startswith("error:") else "done"
        if status == "failed":
            out = self._repeat_check(call, out)
        self._jot(aid, call.name, status, key=key)
        self._event("observation", action_id=aid, tool=call.name, status=status, output=out[:2000])
        self.actions.append({"tool": call.name, "target": target, "status": status})
        self.wm.observe(f"{call.name}({target}): {out[:200]}")
        if call.name == "run_tests" and self.organs.emotion and self.ctx.test_runs:
            r = self.ctx.test_runs[-1]
            s = self.affect.register(True, not r.failed and not r.timed_out, 1.0)
            self.arousal.update(s)
            self._felt()
        return out

    def _repeat_check(self, call: ToolCall, out: str) -> str:
        """The same error coming back means the approach is wrong, not unlucky: say so to the
        cortex, and past the limit stop rather than spend the run repeating it."""
        sig = out.splitlines()[0][:200]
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

    # ---- the whole objective ---------------------------------------------------------
    def run(self) -> RunResult:
        t0 = time.monotonic()
        self._procs = []
        self._event("objective", statement=self.objective.statement)
        # 1 perceive
        baseline = self.ws.run_tests()
        before = self.ws.snapshot()
        files = self.ws.list_files()
        scope = self.objective.statement + "\n" + "\n".join(files)
        if self.world is not None:
            self.world.build(self.ws)
        # 2 remember
        block, matched = self._remember(scope)
        extra = self._context(scope)
        # 3 appraise
        novel = not self.mind.episodes.recall(scope, 1)
        if self.organs.drives:
            self.drives.on_novelty(novel)
        if self.organs.emotion and self.world is not None:
            risk = sum(len(self.world.predict(f).hazards) for f in files if f.endswith(".py") and not f.startswith("tests/"))
            self.arousal.update(min(1.0, 0.25 * risk))
            self._felt()
        # 5 decide
        strategy = self.regulation.choose(self.arousal, self.affect) if self.regulation is not None else "proceed"
        system = msg("alpha_code/coder")
        for part in (block, extra, self.guidance):
            if part:
                system += "\n\n" + part
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": self.objective.statement}]
        # 6-7 act and observe
        try:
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
            # the objective stays alive while it is not met and the drives say so
            if self.organs.drives and self.steps < self.max_steps and self.usage.total < self.budget and not self.stuck:
                self.goals.check(self.ws)
                if self.drives.keep_alive(self.goals.done(), self.budget - self.usage.total):
                    msgs.append({"role": "user", "content": "The objective is not met yet: "
                                 + "; ".join(self.goals.failing()) + ". Continue until it is."})
                    self._loop(msgs, self.max_steps)
        except CortexError as e:
            if e.down:
                raise
            msgs.append({"role": "user", "content": f"(the model refused: {e})"})
        final = self.ws.run_tests()
        self.ctx.test_runs.append(final)
        seen = list(self.ctx.test_runs)
        broken = discrepancy(baseline, seen)
        after = self.ws.snapshot()
        changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
        criteria = self.goals.check(self.ws, final, broken)
        # Reward, grounded in outcomes
        diff = unified(before, after)
        added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
        predicted_files = sorted({f for p in self.predictions for f in p.files + p.tests + [p.path]})
        hazards = sorted({h for p in self.predictions for h in p.hazards})
        rw = Reward().score(baseline, final, self.goals.done(), broken, changed, predicted_files, added,
                            hazards, not broken) if self.organs.reward else RewardSignal(0.0)
        # 9 regulate
        if self.regulation is not None:
            self.regulation.learn(self.arousal.bucket(), strategy, rw.value)
        if self.organs.drives and broken:
            self.drives.on_regression()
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
        self._jot(ep.id, "episode", "done", outcome=ep.outcome)
        self._event("outcome", episode=ep.id, outcome=ep.outcome, broken=broken,
                    criteria=[asdict(c) for c in criteria], reward=rw.value)
        self.transcript = msgs
        return RunResult(ep, self.usage, self.box.calls, round(time.monotonic() - t0, 3), final, broken,
                         [l.id for l in matched], formed, msgs, [asdict(c) for c in criteria],
                         {"value": rw.value, "parts": rw.parts, "decision": rw.decision}, strategy,
                         self.agency.refused, self.stuck)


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
                            outcome_from=outcome_from).run()
