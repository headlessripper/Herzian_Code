"""Agents and subagents: instruments Alpha hands work to.

Preset agents are profiles (a role, the tools it may use, a step budget) that Alpha
can give an objective to; empty agents are slots the person fills. Subagents are
deployed by Alpha for self-contained pieces of work, at most SUBAGENTS_MAX at once.
Organs never run inside an agent: an agent's result comes back to Alpha as an
observation, and Alpha decides what to do with it."""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from collections.abc import MutableMapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

from Core.config import setting

from .cortex import Cortex, Usage
from .tools import ToolBox, ToolContext

SUBAGENTS_MAX = setting("HERZIAN_SUBAGENTS_MAX", 6, "Subagents Alpha may run at once (5-10).")
SUBAGENTS_HARD_MAX = 10
AGENT_MAX_STEPS = setting("HERZIAN_AGENT_MAX_STEPS", 12, "Tool steps an agent or subagent may take per objective.")
EMPTY_AGENTS = setting("HERZIAN_EMPTY_AGENTS", 4, "Empty agent slots the person can configure.")
AGENT_SKIP_ON_FAILED_DEP = setting("HERZIAN_AGENT_SKIP_ON_FAILED_DEP", True, "An agent whose dependency failed or stopped is skipped instead of run.")
AGENT_VERIFY_MERGE = setting("HERZIAN_AGENT_VERIFY_MERGE", True, "Check an agent's change in its worktree (syntax, affected tests) before merging it back.")
AGENT_REDO_ON_CONFLICT = setting("HERZIAN_AGENT_REDO_ON_CONFLICT", 1, "Times an agent whose change conflicts is re-run on the lead's current files.")
AGENT_RESULT_CHARS = setting("HERZIAN_AGENT_RESULT_CHARS", 6000, "Characters of one tool result an agent's model reads.")
AGENT_RETRIES = setting("HERZIAN_AGENT_RETRIES", 1, "Times an agent retries a model call that failed for a passing reason before it gives up.")
AGENT_WRAP_UP = setting("HERZIAN_AGENT_WRAP_UP", True, "An agent out of steps is asked for its report (partial) instead of failing with nothing.")

# The lead's cognitive callbacks an agent may use: reading skills and knowledge. Never the ones that change the
# lead's own record or deploy more agents (note_decision, deploy_agent, start_job ...).
AGENT_HOOKS = ("use_skill", "read_skill_file", "hardware", "recall", "knowledge", "code_search")


class ScopedBackground(MutableMapping):
    """An agent's view of the session's background processes: its own names, stored in the shared registry under
    "<run id>/<name>" so the Tasks pane still sees and stops them, and never colliding with the lead's."""

    def __init__(self, parent: dict, prefix: str):
        self.parent, self.prefix = parent, prefix

    def __getitem__(self, k):
        return self.parent[self.prefix + k]

    def __setitem__(self, k, v):
        self.parent[self.prefix + k] = v

    def __delitem__(self, k):
        del self.parent[self.prefix + k]

    def __iter__(self):
        return (k[len(self.prefix):] for k in list(self.parent) if k.startswith(self.prefix))

    def __len__(self):
        return sum(1 for k in list(self.parent) if k.startswith(self.prefix))

    def stop_all(self) -> None:
        from .procs import kill_tree
        for k in list(self):
            kill_tree(self.pop(k, None))

READ = ["read_file", "list_files", "glob", "grep", "outline", "find_symbol", "find_references", "read_readme", "tree"]
EDIT = READ + ["write_file", "edit_file", "make_dir", "move_path"]
TEST = ["run_tests", "run_pytest_args", "run_npm_test", "run_cargo_test", "run_go_test"]
GIT_R = ["git_status", "git_diff", "git_log", "git_show", "git_blame"]


@dataclass
class AgentProfile:
    id: str
    role: str
    description: str
    tools: list[str]
    max_steps: int = AGENT_MAX_STEPS
    cortex: str | None = None          # None: Alpha's current cortex
    prompt: str = ""
    empty: bool = False


def _a(id, role, desc, tools, prompt=""):
    return AgentProfile(id, role, desc, tools, prompt=prompt or f"You are Alpha's {role}. {desc}")


PRESET_AGENTS: list[AgentProfile] = [
    _a("reviewer", "code reviewer", "Reads a change and reports bugs, risks and missed cases. Never edits.", READ + GIT_R),
    _a("tester", "test writer", "Writes and runs tests that pin the behaviour of a change.", EDIT + TEST),
    _a("debugger", "debugger", "Reproduces a failure, finds its cause, and proposes the smallest fix.", EDIT + TEST + ["run_command"]),
    _a("refactorer", "refactorer", "Restructures code without changing behaviour; tests must stay green.", EDIT + TEST),
    _a("docs", "documentation writer", "Writes and updates READMEs, docstrings and guides.", EDIT + ["list_docs", "markdown_outline"]),
    _a("security", "security auditor", "Looks for injection, secrets, unsafe defaults and permission gaps. Never edits.", READ + ["env_file_keys", "dependencies"]),
    _a("researcher", "researcher", "Finds facts on the web and in docs and reports them with sources.", READ + ["web_search", "browse", "browser_click", "browser_type", "browser_read", "web_fetch", "http_get_json"]),
    _a("planner", "planner", "Breaks an objective into ordered steps with done-when checks. Never edits.", READ + GIT_R),
    _a("migrator", "migration engineer", "Moves code between APIs or versions, file by file, keeping tests green.", EDIT + TEST),
    _a("performance", "performance engineer", "Measures, finds hot spots, and speeds them up with evidence.", EDIT + TEST + ["run_command"]),
    _a("frontend", "frontend engineer", "Builds and fixes UI code (React, CSS, TypeScript).", EDIT + ["run_npm_test", "tsc_check", "eslint_check", "npm_run"]),
    _a("backend", "backend engineer", "Builds and fixes services, APIs and data code.", EDIT + TEST + ["run_command"]),
    _a("data", "data engineer", "Reads, cleans and checks data files and schemas.", EDIT + ["json_read", "yaml_read", "csv_head", "toml_read"]),
    _a("devops", "devops engineer", "Works on build scripts, CI config and packaging.", EDIT + ["run_command", "make_target", "npm_build"]),
    _a("release", "release manager", "Prepares changelogs, versions and release notes.", EDIT + GIT_R + ["git_tags"]),
    _a("deps", "dependency keeper", "Checks and updates dependencies safely.", READ + ["dependencies", "pip_list", "npm_outdated", "npm_ls"] + TEST),
    _a("explainer", "explainer", "Explains how a part of the codebase works, in plain words. Never edits.", READ + GIT_R),
    _a("triage", "triage", "Reads an error or report and says where it comes from and how bad it is.", READ + TEST),
    _a("linter", "style keeper", "Runs linters and type checkers and fixes what they report.", EDIT + ["ruff_check", "mypy_check", "eslint_check", "tsc_check"]),
    _a("git", "git helper", "Branches, stages and commits work cleanly.", READ + GIT_R + ["git_add", "git_commit", "git_new_branch"]),
]


def empty_agents(n: int = EMPTY_AGENTS) -> list[AgentProfile]:
    return [AgentProfile(f"custom-{i + 1}", "empty agent", "An agent you configure.", READ, empty=True)
            for i in range(n)]


@dataclass
class Contract:
    """What an agent owes: its deliverable, when it counts as done, its budget, and how it reports."""
    objective: str
    deliverable: str = "report"        # report | change
    done_when: list = field(default_factory=list)
    max_steps: int = AGENT_MAX_STEPS

    def render(self) -> str:
        crit = "".join(f"\n- {c}" for c in self.done_when) or "\n- the objective is met, and you checked it"
        what = ("a change to the files (made with your tools, and checked)" if self.deliverable == "change"
                else "a report of what you found, with the evidence (files, lines, commands and their output)")
        return (f"Your contract. Deliverable: {what}. Done when:{crit}\nBudget: {self.max_steps} steps. Work until it is "
                "met, then reply WITHOUT a tool call, ending with these lines:\nRESULT: done | partial | blocked\n"
                "CHANGED: the files you changed (or none)\nEVIDENCE: what you ran or read that shows it\nLEFT: anything not done")

    def to_dict(self) -> dict:
        return {"objective": self.objective[:400], "deliverable": self.deliverable, "doneWhen": list(self.done_when),
                "maxSteps": self.max_steps}


def contract_for(profile: "AgentProfile", objective: str) -> Contract:
    edits = any(t in profile.tools for t in ("write_file", "edit_file", "append_file", "move_path"))
    done = []
    m = re.search(r"(?is)(?:done when|acceptance|criteria)\s*:\s*(.+)", objective)
    if m:
        done = [x.strip(" -*") for x in re.split(r"\n|;", m.group(1)) if x.strip(" -*")][:8]
    wants_change = edits and bool(re.search(r"(?i)\b(?:fix|implement|add|write|create|change|update|refactor|rename|"
                                            r"remove|delete|migrate|build|make)\b", objective))
    return Contract(objective, "change" if wants_change else "report", done, profile.max_steps)


def parse_report(text: str) -> dict:
    """The RESULT / CHANGED / EVIDENCE / LEFT lines of an agent's final reply."""
    out = {}
    for key in ("RESULT", "CHANGED", "EVIDENCE", "LEFT"):
        m = re.search(rf"(?im)^\s*\**{key}\**\s*:\s*(.+)$", text or "")
        if m:
            out[key.lower()] = m.group(1).strip()
    return out


@dataclass
class AgentRun:
    id: str
    profile: AgentProfile
    objective: str
    state: str = "running"             # running | done | partial | failed | stopped | skipped
    step: int = 0
    result: str = ""
    usage: Usage = field(default_factory=Usage)
    spawned_by: str = "alpha"
    last: str = ""
    log: list = field(default_factory=list)
    worktree: str = ""                 # its own git worktree, when it edits a git repo
    merge: str = ""                    # how its change came back: "merged ...", "conflict ...", ""
    after: list = field(default_factory=list)      # run ids it waited for
    verified: str = ""                 # what the check of its change found before merging
    redo: int = 0                      # times it was re-run after a conflict
    contract: dict = field(default_factory=dict)
    report: dict = field(default_factory=dict)     # RESULT / CHANGED / EVIDENCE / LEFT of its final reply
    why: str = ""                      # why it ended as it did (a failed contract check, the model's error ...)
    started: float = 0.0
    ended: float = 0.0


# Claude Code tool names (in plugin agents) -> Alpha's
CLAUDE_TOOLS = {"Read": READ, "Glob": ["glob"], "Grep": ["grep"], "LS": ["list_files"], "Write": ["write_file"],
                "Edit": ["edit_file"], "MultiEdit": ["edit_file"], "Bash": ["run_command"], "WebFetch": ["web_fetch", "browse"],
                "WebSearch": ["web_search", "browse"], "NotebookEdit": ["edit_file"], "TodoWrite": ["note_decision"]}


def tools_from(names: list[str]) -> list[str]:
    """A plugin agent's tool list in Alpha's names; no list means the usual working set."""
    if not names:
        return EDIT + TEST + ["run_command", "web_fetch", "use_skill"]
    out: list[str] = []
    for n in names:
        for t in CLAUDE_TOOLS.get(n.strip(), [n.strip()]):
            if t not in out:
                out.append(t)
    return out + [t for t in ("use_skill",) if t not in out]


def run_agent(profile: AgentProfile, objective: str, cortex: Cortex, ctx: ToolContext,
              run: AgentRun | None = None, stop: threading.Event | None = None, on_step=None) -> AgentRun:
    """One agent working one objective under a contract: cortex + its allowed tools, its context kept inside the
    window, repeated reads served from memory, a strategy change when it stalls; "done" only when the contract's
    deliverable is there (a change agent that changed nothing did not finish), and a report even when out of steps."""
    import time as _t
    from ..core.context import ContextKeeper
    from ..core.progress import ProgressEngine
    from .cortex import CortexError
    from .tools import tool_ok
    run = run or AgentRun("ag-" + uuid.uuid4().hex[:8], profile, objective)
    run.started = run.started or _t.time()
    tick = on_step or (lambda r: None)
    box = ToolBox(ctx, allowed=profile.tools)
    con = contract_for(profile, objective)
    run.contract = con.to_dict()
    msgs = [{"role": "system", "content": profile.prompt + "\n\n" + con.render()}, {"role": "user", "content": objective}]
    try:
        keeper = ContextKeeper(int(cortex.context_window()))
    except Exception:
        keeper = ContextKeeper(32768)
    prog = ProgressEngine()
    ran_cmd = False

    def ask(tools):
        for attempt in range(1 + int(AGENT_RETRIES)):
            try:
                keeper.fit(msgs, lambda: "Actions so far: " + "; ".join(run.log[-30:]))
                return cortex.chat(msgs, tools, max_tokens=keeper.reply_budget(msgs, 0))
            except CortexError as e:                  # unreachable for a moment: wait and try again; a refusal is final
                if not getattr(e, "down", False) or attempt >= int(AGENT_RETRIES):
                    raise
                _t.sleep(1.5 * (attempt + 1))

    def finish(text: str) -> AgentRun:
        run.result = text or ""
        run.report = parse_report(run.result)
        verdict = run.report.get("result", "").lower()
        changed = bool(ctx.ws.changes()) or ran_cmd
        if verdict.startswith("blocked"):
            run.state, run.why = "failed", "the agent reported it was blocked: " + (run.report.get("left") or "")[:200]
        elif con.deliverable == "change" and not changed:
            run.state, run.why = "failed", "its contract asked for a change and it changed no file"
        elif not run.result.strip():
            run.state, run.why = "failed", "it ended without a report"
        elif verdict.startswith("partial"):
            run.state, run.why = "partial", (run.report.get("left") or "work left")[:200]
        else:
            run.state = "done"
        return run

    try:
        while run.step < profile.max_steps:
            if stop is not None and stop.is_set():
                run.state = "stopped"
                return run
            reply = ask(box.specs())
            run.usage.add(reply.usage)
            run.step += 1
            run.last = (reply.content or "")[-300:]
            tick(run)
            if not reply.tool_calls:
                finish(reply.content or "")
                tick(run)
                return run
            msgs.append({"role": "assistant", "content": reply.content, "tool_calls": [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": _json(c.arguments)}}
                for c in reply.tool_calls]})
            for c in reply.tool_calls:
                again = prog.before(c.name, c.arguments)
                out = again if again is not None else box.dispatch(c)
                ok = tool_ok(out)
                ran_cmd = ran_cmd or (ok and c.name in ("run_command", "make_target", "npm_run"))
                out = str(out) + prog.after(c.name, c.arguments, str(out), ok, repeated=again is not None)
                run.log.append(f"{c.name} {str(c.arguments.get('path') or c.arguments.get('command') or '')[:80]}".strip())
                if stop is not None and stop.is_set():
                    run.state = "stopped"
                    return run
                cap = int(AGENT_RESULT_CHARS)
                msgs.append({"role": "tool", "tool_call_id": c.id, "content": out if len(out) <= cap else out[:cap] + "\n[... cut]"})
            level, why = prog.check()
            if level == 1:
                msgs.append({"role": "user", "content": why})
            elif level == 2:
                run.why = why
                break
            tick(run)
        if AGENT_WRAP_UP and not (stop is not None and stop.is_set()):
            msgs.append({"role": "user", "content": "You are out of steps. Do not call tools. Report now: what you did, "
                         "what you found, what is left, ending with the RESULT / CHANGED / EVIDENCE / LEFT lines "
                         "(RESULT: partial unless it is all done)."})
            reply = ask(None)
            run.usage.add(reply.usage)
            finish(reply.content or "")
            if run.state == "done":                       # out of steps: never more than partial
                run.state = "partial"
            run.why = run.why or "ran out of steps"
        else:
            run.result, run.state = "ran out of steps", "failed"
    except Exception as e:                     # an agent failing is an observation, not a crash
        run.result, run.state, run.why = f"failed: {e}", "failed", f"{type(e).__name__}: {e}"[:300]
    run.ended = _t.time()
    tick(run)
    return run


def _json(v) -> str:
    return json.dumps(v)


def _check(ws, changed: list[str]):
    """The lead's verification, run in the agent's worktree: syntax, then the tests the change touches."""
    from ..core.verify import Verifier
    try:
        return Verifier(ws).verify(changed)
    except Exception:
        return None


def kind_of(objective: str) -> str:
    """What kind of job: its first real word (fix, review, write ...), so records group like with like."""
    for w in re.findall(r"[a-z]+", (objective or "").lower()):
        if w not in ("please", "the", "a", "an", "to", "and", "then", "now", "can", "you", "go", "i", "we"):
            return w
    return "other"


class Record:
    """How each agent did on each kind of job, kept on disk so delegation improves over time."""

    def __init__(self, path: str | None = None):
        self.path, self._lock = path, threading.Lock()
        self.data: dict[str, dict[str, dict[str, int]]] = {}
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError):
                self.data = {}

    def add(self, agent: str, objective: str, ok: bool) -> None:
        with self._lock:
            row = self.data.setdefault(agent, {}).setdefault(kind_of(objective), {"done": 0, "failed": 0})
            row["done" if ok else "failed"] += 1
            if self.path:
                os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
                with open(self.path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                    json.dump(self.data, f, indent=1)
                os.replace(self.path + ".tmp", self.path)

    def rate(self, agent: str, objective: str = "") -> tuple[int, int]:
        """(done, total) for this agent on this kind of job, or on everything when no objective is given."""
        rows = self.data.get(agent, {})
        pick = [rows[kind_of(objective)]] if objective and kind_of(objective) in rows else ([] if objective else list(rows.values()))
        done = sum(r["done"] for r in pick)
        return done, done + sum(r["failed"] for r in pick)


class SubagentPool:
    """Runs subagents in parallel, never more than the cap. Each editing agent works in its own worktree; its change
    is checked there and merged back one at a time; a conflicting change is re-run on the lead's current files."""

    def __init__(self, cap: int = SUBAGENTS_MAX, record: Record | None = None, on_finish=None):
        self.cap = max(1, min(int(cap), SUBAGENTS_HARD_MAX))
        self._pool = ThreadPoolExecutor(max_workers=self.cap)
        self.runs: dict[str, AgentRun] = {}
        self._stops: dict[str, threading.Event] = {}
        self._futs: dict[str, Future] = {}
        self._merge = threading.Lock()                    # merges into the lead's files happen one at a time
        self._inplace = threading.Lock()                  # editing agents without a worktree take turns, never overlap
        self.record = record
        self.on_finish = on_finish                        # on_finish(run): the lead learns how it went

    def active(self) -> int:
        return sum(1 for r in self.runs.values() if r.state == "running")

    def finished(self) -> int:
        return sum(1 for r in self.runs.values() if r.state != "running")

    def spawn(self, objective: str, cortex: Cortex, ctx: ToolContext, tools: list[str] | None = None,
              profile: AgentProfile | None = None, on_step=None, spawned_by: str = "alpha",
              after: list[str] | None = None) -> tuple[AgentRun, Future]:
        """Start an agent. `after`: run ids it waits for first (a task graph). An agent that edits a git
        repo works in its own worktree and its change is merged back when it finishes."""
        if self.active() >= self.cap:
            raise RuntimeError(f"already running {self.cap} subagents")
        prof = profile or AgentProfile("subagent", "subagent", "A subagent Alpha deployed.", tools or EDIT + TEST)
        run = AgentRun(("sub-" if profile is None else prof.id + "-") + uuid.uuid4().hex[:6], prof, objective,
                       spawned_by=spawned_by)
        self.runs[run.id] = run
        stop = threading.Event()
        self._stops[run.id] = stop
        # Its own context: its own test runs and hooks, so its work never counts as the lead's (background
        # processes stay shared so the Tasks pane can see and stop them). Its own worktree comes in P1.
        run.after = [a for a in (after or []) if a in self._futs]
        waits = [self._futs[a] for a in run.after]
        fut = self._pool.submit(self._run, prof, objective, cortex, ctx, run, stop, on_step, waits)
        self._futs[run.id] = fut
        return run, fut

    def _run(self, prof, objective, cortex, ctx, run, stop, on_step, waits) -> AgentRun:
        for w in waits:                                   # its dependencies first
            try:
                w.result()
            except Exception:
                pass
        bad = [a for a in run.after if self.runs.get(a) and self.runs[a].state in ("failed", "stopped", "skipped")]
        import time as _t
        run.started = _t.time()
        if bad and AGENT_SKIP_ON_FAILED_DEP:
            run.state, run.result = "skipped", f"skipped: {', '.join(bad)} did not finish, so its result is missing"
        else:
            self._work(prof, objective, cortex, ctx, run, stop, on_step)
            while run.merge.startswith("conflict") and run.redo < int(AGENT_REDO_ON_CONFLICT) and run.state == "done" \
                    and not stop.is_set():
                run.redo += 1                             # its change no longer fits: redo it on the lead's current files
                note = run.merge
                run.step, run.merge, run.worktree, run.verified = 0, "", "", ""
                again = (f"{objective}\n\nYour earlier change could not be merged ({note[:300]}). The files have changed "
                         "since; do the job again on them.")
                run.state = "running"
                self._work(prof, again, cortex, ctx, run, stop, on_step)
        if self.record is not None and run.state in ("done", "partial", "failed"):
            self.record.add(prof.id, objective, run.state == "done" and not run.merge.startswith(("conflict", "held")))
        run.ended = run.ended or __import__("time").time()
        if self.on_finish:
            try:
                self.on_finish(run)
            except Exception:
                pass
        if on_step:
            on_step(run)
        return run

    def _work(self, prof, objective, cortex, ctx, run, stop, on_step) -> None:
        from . import worktrees as W
        from .tools import Workspace
        from .permissions import Folder
        edits = any(t in prof.tools for t in ("write_file", "edit_file", "move_path", "make_dir", "append_file",
                                               "copy_path", "run_command"))
        root = str(ctx.ws.root)
        ws, base = ctx.ws, ""
        if edits and W.AGENT_WORKTREES and W.is_repo(root):
            try:
                path, base = W.make(root, run.id + (f"-r{run.redo}" if run.redo else ""))
                ws, run.worktree = Workspace(path), path
            except Exception as e:                        # no isolation: it takes its turn in place (below)
                run.log.append(f"(no worktree: {e}; working in place, one editing agent at a time)")
        # Everything of its own: a gate (the worktree is granted there, never on the lead's gate; the lead's folders
        # are readable only), the hooks that only read, a scoped view of background processes, and its stop event,
        # which kills the command it is running.
        lead = getattr(ctx.gate, "folders", [])
        if run.worktree:
            gate = ctx.gate.fork([Folder(run.worktree, "run")] + [Folder(f.path, "read") for f in lead], [run.worktree])
        else:
            gate = ctx.gate.fork()
        bg = ScopedBackground(ctx.background, run.id + "/")
        own = ToolContext(ws, gate, ctx.ask, hooks={k: v for k, v in ctx.hooks.items() if k in AGENT_HOOKS},
                          background=bg, cancel=stop)
        shared = edits and not run.worktree
        if shared:
            self._inplace.acquire()
        try:
            run_agent(prof, objective, cortex, own, run, stop, on_step)
        finally:
            bg.stop_all()                                 # an agent's servers never outlive it
            if shared:
                self._inplace.release()
        if not run.worktree:
            return
        try:
            changed = W.changed(run.worktree, base)
            if changed and AGENT_VERIFY_MERGE and run.state in ("done", "partial"):
                v = _check(ws, changed)
                run.verified = v.render() if v is not None else ""
                if v is not None and not v.ok:            # a broken deliverable never reaches the lead's files
                    patch = W.patch_of(run.worktree, base)
                    keep = run.worktree + ".patch"
                    with open(keep, "w", encoding="utf-8", newline="\n") as f:
                        f.write(patch)
                    run.merge = f"held: its change failed the check ({', '.join(v.failing()[:4]) or 'see verification'}); patch kept at {keep}"
                    W.remove(root, run.worktree)
                    run.result = (run.result or "") + f"\n[{run.merge}]"
                    return
            with self._merge:
                ok, msg, patch = W.merge_back(root, run.worktree, base)
            run.merge = msg
            if ok:
                W.remove(root, run.worktree)
            else:                                         # keep the patch; a redo or the lead decides
                keep = run.worktree + ".patch"
                with open(keep, "w", encoding="utf-8", newline="\n") as f:
                    f.write(patch)
                run.merge += f" (patch kept at {keep})"
                W.remove(root, run.worktree)
        except Exception as e:
            run.merge = f"merge failed: {e}"
        run.result = (run.result or "") + f"\n[{run.merge}]"
        if on_step:
            on_step(run)

    def graph(self) -> list[dict]:
        """The task graph: every run with what it waits for, its state, its check and how its change came back."""
        return [{"id": r.id, "agent": r.profile.id, "role": r.profile.role, "objective": r.objective[:200],
                 "state": r.state, "after": list(r.after), "step": r.step, "maxSteps": r.profile.max_steps,
                 "verified": r.verified, "merge": r.merge, "redo": r.redo, "result": (r.result or "")[:600],
                 "contract": r.contract, "report": r.report, "why": r.why, "worktree": r.worktree,
                 "tokens": r.usage.total, "started": r.started, "ended": r.ended, "log": list(r.log[-8:])}
                for r in self.runs.values()]

    def stop(self, run_id: str) -> None:
        if run_id in self._stops:
            self._stops[run_id].set()
