"""One session: an objective process running in its own thread, mapped onto the
desktop contract's shapes (SessionSummary, Mission, Turn, RecordEntry)."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import traceback

from Core.config import setting
from Core.system_msg import msg, render

from ..contract import Objective, Criterion, new_id, now
from ..core.internal import CortexInternal, NoInternal
from ..core.process import Mind, ObjectiveProcess, Organs
from ..core.router import Route
from ..core.shortlist import shortlist
from ..instruments.cortex import Cortex, CortexError, OpenAICortex, streaming
from ..instruments.permissions import Folder, PermissionGate
from ..instruments.profiles import SMALL_WINDOW, is_valid_call
from ..instruments.tools import BY_NAME, ToolBox, ToolContext, Workspace
from ..organs.self import PRINCIPLES
from .policy import guard_web_copies, session_options

log = logging.getLogger(__name__)

LIVE_FLUSH_MS = setting("HERZIAN_LIVE_FLUSH_MS", 60, "How often (ms) a reply being written is pushed to the app while it streams.")
SESSION_MAX_STEPS = setting("HERZIAN_SESSION_MAX_STEPS", 200, "Model calls one job may make before it pauses and says so.")
SESSION_BUDGET_TOKENS = setting("HERZIAN_SESSION_BUDGET_TOKENS", 2000000, "Tokens one job may spend before it pauses and says so.")
SESSION_MAX_MINUTES = setting("HERZIAN_SESSION_MAX_MINUTES", 240, "Minutes one job may run before it pauses and says so.")
COST_IN_PER_MTOK = setting("HERZIAN_COST_IN_PER_MTOK", 0.0, "Price (USD) per million prompt tokens of the session's model, for the cost shown (0: a local model).")
COST_OUT_PER_MTOK = setting("HERZIAN_COST_OUT_PER_MTOK", 0.0, "Price (USD) per million reply tokens of the session's model, for the cost shown.")
TERM_HISTORY = setting("HERZIAN_TERM_HISTORY", 200, "Alpha's commands one session's Terminal pane keeps (oldest drop first).")
TERM_OUTPUT_CHARS = setting("HERZIAN_TERM_OUTPUT_CHARS", 20000, "Characters of one command's output the Terminal pane keeps.")
TERM_TOOLS = ("run_command", "run_tests")
HISTORY_CHARS = setting("HERZIAN_HISTORY_CHARS", 2500, "Characters of the session's earlier conversation a new job starts with (older turns: recall).")
ASK_TIMEOUT_S = setting("HERZIAN_ASK_TIMEOUT_S", 3600.0, "Seconds Alpha waits for the person to answer a permission ask.")
GUIDANCE_CHARS = setting("HERZIAN_GUIDANCE_CHARS", 8000,
                         "Characters of guidance (the person's instructions, skills, recalled memory, app guide) a job's prompt carries.")
CONVERSE_STEPS = setting("HERZIAN_CONVERSE_STEPS", 12, "Model calls one conversation turn may make (read-only tools).")
CONVERSE_TURNS = setting("HERZIAN_CONVERSE_TURNS", 12, "Earlier messages a conversation turn sees, as real messages.")
CONVERSE_TOOL_CHARS = setting("HERZIAN_CONVERSE_TOOL_CHARS", 6000, "Characters of one tool result a conversation turn shows the model.")

# What a conversation turn may use: reading the project, recalling, and handing work to a job.
CONVERSE_TOOLS = ("read_file", "list_files", "glob", "grep", "outline", "find_symbol", "find_references", "read_readme",
                  "tree", "file_info", "imports_of", "importers_of", "markdown_outline", "view_image", "recall", "knowledge",
                  "code_search", "start_job")
CONVERSE_MODES = {"chat": "a conversation", "investigate": "a question about the project",
                  "plan": "planning: propose an approach and its steps, change nothing"}


LINE_CHARS = 160


def budgeted(parts: list, limit: int) -> str:
    """Parts in priority order, each `text` or `(text, own cap)`, each cut to what is left of the budget.
    Long lines are shortened first, so a list keeps all its entries before any is dropped."""
    out, left = [], int(limit)
    for p in parts:
        text, cap = (p if isinstance(p, tuple) else (p, limit))
        if not text or left <= 0:
            continue
        if len(text) > cap:
            text = "\n".join(l if len(l) <= LINE_CHARS else l[:LINE_CHARS - 1] + "…" for l in text.splitlines())
        room = min(int(cap), left)
        piece = text if len(text) <= room else text[:max(0, room - 1)] + "…"
        out.append(piece)
        left -= len(piece) + 2
    return "\n\n".join(out)


STYLES = ("auto", "chat", "work")


def styled(route: Route, style: str) -> Route:
    """The person's pin on a session overrides the router: Chat never starts a job, Work always does."""
    if style == "work" and route.mode != "execute":
        return Route("execute", 1.0, "person", "the session is set to Work")
    if style == "chat" and route.mode == "execute":
        return Route("chat", 1.0, "person", "the session is set to Chat")
    return route


def _elapsed(start: float, end: float | None = None) -> str:
    s = int((end or time.time()) - start)
    return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


def _group(stamp: float) -> str:
    age = time.time() - stamp
    return "Today" if age < 86400 else "This week" if age < 7 * 86400 else "Older"



def outcome(res, halt: str, failing: list[str]) -> tuple[str, str]:
    """How a finished run ends: failed (it broke tests), idle (paused, with the reason; a message resumes it),
    or done."""
    if res.discrepancy:
        return "failed", f"broke {len(res.discrepancy)} test(s)"
    if halt:
        return "idle", halt
    if failing:
        return "idle", "checks failing: " + ", ".join(failing)
    return "done", f"{res.usage.total} tokens, {res.tool_calls} tool calls" + (
        f", verified ({res.verification.get('tier')})" if res.verification else "")

class Session:
    def __init__(self, backend, objective: str, project: str, cortex_id: str, mode: str,
                 constraints: list[str] | None = None, sid: str | None = None):
        self.b = backend
        self.id = sid or new_id("s")
        self.project = project
        self.workdir = project                  # its own git worktree when Settings ask for one
        self.person = ""                        # who drives it: "" here, or a Remote Control device
        self.landed: float | None = None
        self.cortex_id = cortex_id
        self.title = objective.strip().splitlines()[0][:80] if objective.strip() else "New session"
        self.objective_text = objective
        self.constraints = list(constraints or [])
        self.pinned = self.archived = False
        self.status = "idle"
        self.started = self.updated = time.time()
        self.ended: float | None = None
        self.turns: list[dict] = []
        self.record: list[dict] = []
        self.side: list[dict] = []
        self.step = 0
        self.gate = PermissionGate(mode=mode)
        backend.grant(self.gate, project)
        self.mode = mode
        self.asks: dict[str, tuple[threading.Event, list]] = {}
        self.proc: ObjectiveProcess | None = None
        self.thread: threading.Thread | None = None
        self.stop_ev, self.pause_ev = threading.Event(), threading.Event()
        self.queue: list = []                   # messages waiting for the thread: {"text", "attachments"} (older files: str)
        self._tool_start: dict[str, float] = {}
        self.criteria: list[dict] = []
        self.detail = ""
        self.limits = {"max_steps": SESSION_MAX_STEPS, "max_minutes": SESSION_MAX_MINUTES}
        self.term: list[dict] = []              # Alpha's commands and their output, for the Terminal pane
        self.attachments: list[str] = []       # files, images and folders attached to the objective
        self.context: dict = {}                 # the context meter: used / window / compactions / saved tokens
        self.usage_total = 0                    # tokens this session has spent, all runs
        self._spent_before = 0
        self.touched: dict = {}                 # files Alpha changed: path -> text before (Changes without git)
        self.pool = None                        # this session's agents and subagents (SubagentPool)
        self.running = ""                       # what the live thread is doing: "job" | "converse" | ""
        self.route: dict = {}                   # how the router read the last message
        self._timed_out = False
        self._resume_why = "after a pause"        # why the next run continues from the checkpoint
        self._unconfirmed: list[str] = []
        self.style = "auto"                     # chat | work | auto: the person's pin; auto lets the router read each message
        self.worked = False                     # a job has run here: the app shows the work layout

    # ---- persistence ----------------------------------------------------------------------
    SAVED = ("id", "project", "cortex_id", "title", "objective_text", "constraints", "pinned", "archived",
             "status", "started", "updated", "ended", "turns", "record", "side", "step", "mode", "criteria",
             "detail", "queue")
    OPTIONAL = {"term": list, "workdir": str, "landed": lambda: None, "person": str, "attachments": list,
                "context": dict, "usage_total": int, "touched": dict, "style": lambda: "auto",
                "worked": lambda: True}                   # added later: older session files lack them

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in (*self.SAVED, *self.OPTIONAL)}

    @classmethod
    def from_dict(cls, backend, d: dict) -> "Session":
        missing = [k for k in cls.SAVED if k not in d]
        if missing:
            raise ValueError(f"session file lacks {', '.join(missing)}")
        s = cls(backend, d["objective_text"], d["project"], d["cortex_id"], d["mode"], d["constraints"], d["id"])
        for k in cls.SAVED:
            setattr(s, k, d[k])
        for k, make in cls.OPTIONAL.items():
            setattr(s, k, d.get(k, make()))
        s.workdir = s.workdir or s.project
        backend.grant(s.gate, s.project, s.workdir)
        if s.status in ("running", "waiting"):
            s._interrupted()
        return s

    def _interrupted(self) -> None:
        """Herzian Code stopped while this session ran: say so, expire open asks, and list
        what the journal shows as started but never finished."""
        from ..journal import Journal
        for i, t in enumerate(self.turns):
            if t.get("askId") and "answered" not in t:
                self.turns[i] = {**t, "answered": "expired"}
        jp = self.b.journal_path(self.id)
        open_ = Journal(jp).unfinished() if os.path.exists(jp) else []
        what = "".join(f"\n- {e.kind} {e.detail.get('path') or e.detail.get('command') or ''}".rstrip()
                       for e in open_)
        cps = getattr(self.b, "checkpoints", None)
        cp = cps.load(self.id) if cps is not None else None
        if cp:                                   # a long session: it carries on from where it was
            self._resume_why = "after Herzian Code restarted"
            self._unconfirmed = [f"{e.kind} {e.detail.get('path') or e.detail.get('command') or ''}".strip() for e in open_]
            self.turns.append({"kind": "alpha", "id": new_id("t"), "step": self.step, "text":
                               "Herzian Code stopped while this session was running. I saved my place at step "
                               f"{cp.get('steps', 0)}; send a message and I will continue from there" +
                               (f" (checking these unconfirmed actions first:{what})" if open_ else "") + "."})
            self.status, self.detail = "idle", f"interrupted: resumes from step {cp.get('steps', 0)}"
            self.ended = self.ended or self.updated
            self.queue = []
            return
        text = ("Herzian Code stopped while this session was running, so the run ended early." +
                (f" These actions started and were never confirmed:{what}\nI will check the files before "
                 f"repeating any of them." if open_ else " No action was left half done.") +
                " Send a message to continue.")
        self.turns.append({"kind": "alpha", "id": new_id("t"), "step": self.step, "text": text})
        self.status, self.detail = "failed", "interrupted: Herzian Code stopped during the run"
        self.ended = self.ended or self.updated
        self.queue = []

    def save(self) -> None:
        self.b.save_session(self)

    # ---- contract shapes -----------------------------------------------------------------
    def summary(self) -> dict:
        return {"id": self.id, "title": self.title, "project": self.project, "status": self.status,
                "pinned": self.pinned, "archived": self.archived, "scratch": bool(getattr(self.b, "is_scratch", lambda p: False)(self.project)),
                "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self.updated)),
                "elapsed": _elapsed(self.started, self.ended), "group": _group(self.updated),
                **({"detail": self.detail} if self.detail else {})}

    def telemetry(self) -> dict:
        """What the run actually spent, measured: tokens in and out, model calls, tool calls and failures, specialist
        and agent use, and the cost those tokens come to at the configured prices."""
        proc = self.proc
        u = getattr(proc, "usage", None)
        box = getattr(proc, "box", None)
        pool = self.pool
        prompt, completion = int(getattr(u, "prompt_tokens", 0)), int(getattr(u, "completion_tokens", 0))
        cost = (prompt * float(COST_IN_PER_MTOK) + completion * float(COST_OUT_PER_MTOK)) / 1e6
        return {"promptTokens": prompt, "completionTokens": completion, "modelCalls": int(getattr(u, "calls", 0)),
                "toolCalls": int(getattr(box, "calls", 0)), "toolErrors": int(getattr(box, "errors", 0)),
                "specialistCalls": int(getattr(proc, "specialist_calls", 0)),
                "agents": len(pool.runs) if pool is not None else 0, "tokensAllRuns": int(self.usage_total),
                "costUsd": round(cost, 6)}

    def mission(self) -> dict:
        rec = self.record
        t = self.telemetry()
        crit = [c for c in self.criteria if isinstance(c, dict)]
        steps = [str(c.get("label", "")) for c in crit]               # the done-when checks, in order
        current = next((i for i, c in enumerate(crit) if c.get("last") != "pass"), len(crit))
        proc = self.proc
        runtime = {}
        for key, fn in (("progress", lambda: proc.progress.state()), ("memory", lambda: proc.memory.state()),
                        ("skills", lambda: proc.skill_engine.state()), ("phase", lambda: getattr(proc, "phase", "")),
                        ("context", lambda: {"window": proc.keeper.window, "compactions": getattr(proc.keeper, "compactions", 0),
                                             "forced": getattr(proc.keeper, "forced", 0)}),
                        ("artifacts", lambda: [{"id": a.id, "name": a.name, "chars": a.chars, "parts": len(a.parts)}
                                               for a in proc.artifacts.items.values()])):
            try:
                if proc is not None:
                    runtime[key] = fn()
            except Exception:
                pass
        try:
            runtime["specialists"] = self.b.specialist_jobs.status()
        except Exception:
            pass
        return {"objective": self.objective_text, "criteria": self.criteria, "route": self.route, "runtime": runtime,
                "plan": {"steps": steps, "current": current}, "now": self.detail or self.status,
                "step": self.step, "maxSteps": self.limits["max_steps"], "costUsd": t["costUsd"],
                "minutes": round((time.time() - self.started) / 60, 1), "maxMinutes": self.limits["max_minutes"],
                "cortex": self.b.cortex_ref(self.cortex_id), "telemetry": t,
                "counts": {"decisions": sum(1 for r in rec if r["kind"] == "decision"),
                           "constraints": sum(1 for r in rec if r["kind"] == "constraint"),
                           "specialists": t["specialistCalls"]}}

    def full(self) -> dict:
        return {"summary": self.summary(), "mission": self.mission(), "turns": self.turns, "mode": self.mode, "style": self.style, "worked": self.worked,
                "context": self.context_view(),
                "branch": self.b.git(self.workdir, "rev-parse", "--abbrev-ref", "HEAD") or "",
                "worktree": self.workdir, "record": self.record}

    def context_view(self) -> dict:
        c = dict(self.context or {})
        if not c.get("window"):
            try:
                c["window"] = self.b.cortex(self.cortex_id).context_window()
            except Exception:
                c["window"] = 0
        return {"used": int(c.get("used", 0)), "window": int(c.get("window", 0)), "compactions": int(c.get("compactions", 0)),
                "saved": int(c.get("saved", 0)), "spent": int(self.usage_total)}

    def history_text(self) -> str:
        """The session's conversation so far, newest kept: what the person asked, what Alpha said and did."""
        lines: list[str] = []
        tools: list[str] = []
        for t in self.turns:
            k = t.get("kind")
            if k == "user":
                if tools:
                    lines.append("  (Alpha used: " + ", ".join(tools[-8:]) + ")")
                    tools = []
                lines.append("Person: " + str(t.get("text", ""))[:800])
            elif k == "alpha":
                lines.append("Alpha: " + str(t.get("text", ""))[:800])
            elif k == "tool":
                tools.append(f"{t.get('tool')} {t.get('target', '')}".strip())
        if tools:
            lines.append("  (Alpha used: " + ", ".join(tools[-8:]) + ")")
        if len(lines) <= 1:
            return ""
        text = "\n".join(lines[:-1] if lines[-1].startswith("Person:") else lines)   # the newest message comes as the objective
        return text if len(text) <= HISTORY_CHARS else "…" + text[-int(HISTORY_CHARS):]

    # ---- events -------------------------------------------------------------------------
    def _touch(self) -> None:
        self.updated = time.time()
        self.save()
        self.b.emit({"type": "session.summary", "summary": self.summary()})

    _SAYS = re.compile(r"(?:^|[.!?\n]\s*)((?:Let me|I'll|I will|Now I'll|Next,? I'll|I'm going to|First,? I'll)\s+[^.!?\n]{4,80})", re.I)

    def _activity(self, text: str) -> None:
        """What Herzian is doing right now, in a few words, shown in place of a fixed "Writing...": the tool it
        runs, the file it reads, a memory search, a specialist it waits for, or the model's own next step."""
        text = (text or "").strip()
        if not text or text == getattr(self, "_act", ""):
            return
        self._act = text
        self.b.emit({"type": "stream", "sessionId": self.id, "activity": text[:90]}, self.id)

    @staticmethod
    def describe_action(tool: str, args: dict) -> str:
        a = args or {}
        name = lambda k: os.path.basename(str(a.get(k) or "").rstrip("\\/")) or str(a.get(k) or "")
        q = lambda k: (str(a.get(k) or "")[:50])
        cmd = str(a.get("command") or "")
        table = {
            "read_file": f"Reading {name('path')}", "read_attachment": f"Reading {name('name') or 'the attachment'}",
            "search_attachment": f"Searching the attachment for “{q('query')}”", "list_files": f"Looking through {name('path') or 'the folder'}",
            "search": f"Searching for “{q('pattern') or q('query')}”", "grep": f"Searching for “{q('pattern')}”",
            "code_search": f"Searching by meaning for “{q('query')}”", "write_file": f"Writing {name('path')}",
            "edit_file": f"Editing {name('path')}", "append_file": f"Adding to {name('path')}",
            "run_tests": "Running the tests", "run_command": f"Running {cmd[:50]}" if cmd else "Running a command",
            "web_search": f"Searching the web for “{q('query')}”", "web_fetch": f"Reading {q('url')}", "fetch": f"Reading {q('url')}",
            "describe_image": "Looking at the image", "recall": "Searching memory", "knowledge": "Looking up what it knows",
            "spawn_agent": "Starting a helper agent", "start_job": "Getting ready to work", "use_skill": f"Following the {q('name')} skill",
            "tool_search": f"Looking for a tool to {q('query')}", "call_tool": f"Using {q('name') or q('tool')}",
            "capability_search": f"Looking for a way to {q('need')}", "capability": f"Checking {q('name') or 'capabilities'}",
            "transcribe_audio": f"Listening to {q('path')}",
            "forge_tool": f"Building a new tool: {q('name')}", "ask_person": "Writing you a question",
        }
        return table.get(tool) or f"Using {tool.replace('_', ' ')}"

    def _live(self, kind: str, piece: str) -> None:
        """A piece of the reply the model is writing now, shown live; the turn replaces it when it lands.
        Pieces are batched so the socket carries a few updates a second, not one per token."""
        now = time.monotonic()
        if kind == "reset":
            self._live_buf, self._live_at, self._think_tail = {"text": "", "thinking": ""}, now, ""
            self._act = ""
            self.b.emit({"type": "stream", "sessionId": self.id, "reset": True}, self.id)
            return
        buf = getattr(self, "_live_buf", None)
        if buf is None:
            buf = self._live_buf = {"text": "", "thinking": ""}
            self._live_at = now
        buf[kind] = buf.get(kind, "") + piece
        if kind == "thinking":                           # the model's own next step, in its words
            tail = (getattr(self, "_think_tail", "") + piece)[-400:]
            self._think_tail = tail
            said = self._SAYS.findall(tail)
            if said:
                self._activity(said[-1].strip().rstrip(",:;") + "…")
        elif kind == "text" and getattr(self, "_act", "") != "Writing the reply":
            self._activity("Writing the reply")
        if (now - getattr(self, "_live_at", 0.0)) * 1000 >= int(LIVE_FLUSH_MS) or len(buf["text"]) + len(buf["thinking"]) > 600:
            self.b.emit({"type": "stream", "sessionId": self.id, "text": buf["text"], "thinking": buf["thinking"]}, self.id)
            self._live_buf, self._live_at = {"text": "", "thinking": ""}, now

    def _turn(self, turn: dict) -> None:
        for i, t in enumerate(self.turns):
            if t["id"] == turn["id"]:
                self.turns[i] = turn
                break
        else:
            self.turns.append(turn)
        self.save()
        self.b.emit({"type": "turn", "sessionId": self.id, "turn": turn}, self.id)

    def _who(self) -> str:
        """Who Herzian works with, from the person's profile (the first-run welcome or Settings > You)."""
        try:
            p = self.b.profile.view()
        except Exception:
            return ""
        if not p.get("name"):
            return ""
        out = f"You are working with {p['name']}" + (f" (call them {p['callMe']})" if p.get("callMe") and p["callMe"] != p["name"] else "")
        return out + (f"; they mostly work on {p['role']}." if p.get("role") else ".")

    def _arm_auto(self, cortex) -> None:
        """Auto permission mode: the session's model judges what the rules cannot, and each decision is recorded."""
        from ..instruments.autoperm import model_judge

        def chat(messages, max_tokens):
            return cortex.chat(messages, None, max_tokens=max_tokens, temperature=0.0).content

        def note(tool, what, d):
            if d.verdict == "allow" and not d.reason.startswith("an edit"):     # edits show in Changes already
                self.add_record("decision", f"Went ahead without asking: {tool} {str(what)[:120]} ({d.reason})", "herzian", "confirmed")
        self.gate.judge = model_judge(chat)
        self.gate.learned = self.b.auto_learned
        self.gate.on_auto = note

    def add_record(self, kind: str, text: str, by: str = "alpha", status: str = "unverified") -> dict:
        e = {"id": new_id("rec"), "kind": kind, "text": text, "by": by, "step": self.step, "status": status}
        self.record.append(e)
        self.save()
        self.b.emit({"type": "record", "sessionId": self.id, "entry": e}, self.id)
        return e

    def _on_event(self, ev) -> None:
        body = ev.body
        if ev.kind == "phase":
            self._activity({"understand": "Understanding the task", "plan": "Planning", "act": "Working",
                            "verify": "Checking the work", "complete": "Wrapping up"}.get(str(body.get("phase")), ""))
        if ev.kind == "context":
            if int(body.get("compactions") or 0) > int(self.context.get("compactions") or 0):
                self._activity("Making room: summarizing older context")
            self.context = {k: body.get(k, self.context.get(k, 0)) for k in ("used", "window", "compactions", "saved")}
            if "spent" in body:
                self.usage_total = self._spent_before + int(body["spent"])
            self.b.emit({"type": "context", "sessionId": self.id, "context": self.context_view()}, self.id)
            return
        if ev.kind == "signals":                     # the job's health and risk, live
            self.b.emit({"type": "signals", "sessionId": self.id, "health": body["health"], "risk": body["risk"]}, self.id)
            return
        if ev.kind == "action":
            self.step = self.proc.steps if self.proc else self.step
            self._tool_start[body["id"]] = time.time()
            self.detail = f"{body['tool']} {body['arguments'].get('path', '')}".strip()
            self._activity(self.describe_action(body["tool"], body["arguments"]))
            if body["tool"] in TERM_TOOLS:
                self._term_start(body["id"], body["tool"], body["arguments"])
        elif ev.kind == "observation":
            aid = body["action_id"]
            ms = int((time.time() - self._tool_start.pop(aid, time.time())) * 1000)
            self._turn({"kind": "tool", "id": aid, "step": self.step, "tool": body["tool"],
                        "target": self.detail.partition(" ")[2], "ms": ms, "expected": "",
                        "got": body["output"][:400], "surprise": body["status"] == "failed"})
            if body["tool"] in TERM_TOOLS:
                self._term_end(aid, body["output"], body["status"])
            self._activity("That failed: working out another way" if body["status"] == "failed" else "Deciding the next step")
            if body["status"] == "failed" and "failed the same way" in body["output"]:
                self.b.emit({"type": "notify", "kind": "surprise", "sessionId": self.id,
                             "title": "Alpha is surprised", "body": f"{body['tool']} keeps failing; it is changing approach"})
            if body["tool"] in ("write_file", "edit_file", "append_file"):
                self.b.emit({"type": "changes", "sessionId": self.id}, self.id)
        elif ev.kind == "note" and (body.get("text") or body.get("thinking")):
            self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step, "text": body.get("text") or "",
                        **({"thinking": body["thinking"]} if body.get("thinking") else {})})
        elif ev.kind == "learned":
            c = body.get("content", {})
            e = self.add_record("procedure", c.get("rule", ""), "alpha", "unverified")
            self._turn({"kind": "learned", "id": new_id("t"), "step": self.step, "entry": e,
                        "from": c.get("mistake", "")})
        elif ev.kind == "outcome":
            self.criteria = [{"id": c["id"], "label": c["label"], "command": c["command"], "last": c["last"]}
                             for c in body.get("criteria", [])]
        self.b.emit({"type": "mission", "sessionId": self.id, "mission": self.mission()}, self.id)
        self._touch()

    # ---- the Terminal pane ------------------------------------------------------------------
    def _term_start(self, aid: str, tool: str, args: dict) -> None:
        command = (args.get("command") or "") if tool == "run_command" else f"pytest -q {args.get('target') or 'tests'}"
        e = {"id": aid, "command": command, "cwd": self.workdir, "output": "", "status": "running", "at": now()}
        self.term = [*self.term, e][-TERM_HISTORY:]
        self.b.emit({"type": "terminal.command", "sessionId": self.id, "id": aid, "command": command,
                     "cwd": self.workdir}, self.id)

    def _term_end(self, aid: str, output: str, status: str) -> None:
        for i, e in enumerate(self.term):
            if e["id"] == aid and e["status"] == "running":
                out = output if len(output) <= TERM_OUTPUT_CHARS else output[:TERM_OUTPUT_CHARS] + "\n… (cut)"
                self.term[i] = {**e, "output": out, "status": "failed" if status == "failed" else "ok"}
                self.b.emit({"type": "terminal.output", "sessionId": self.id, "id": aid, "output": out,
                             "status": self.term[i]["status"]}, self.id)
                return

    # ---- permission asks ------------------------------------------------------------------
    def _ask(self, req) -> str:
        ev, box = threading.Event(), []
        self.asks[req.id] = (ev, box)
        self.status = "waiting"
        self._touch()
        self._turn({"kind": "ask", "id": "turn-" + req.id, "askId": req.id, "step": self.step,
                    "title": f"{req.tool} wants to {req.perm}", "reason": req.why, "command": req.command,
                    "why": req.why, "always": req.always})
        self.b.emit({"type": "notify", "kind": "needsMe", "sessionId": self.id, "title": "Alpha needs your permission",
                     "body": f"{req.tool}: {req.command}", "askId": req.id})
        ev.wait(ASK_TIMEOUT_S)
        choice = box[0] if box else "deny"
        self.status = "running"
        for t in self.turns:
            if t.get("askId") == req.id:
                self._turn({**t, "answered": choice})
        self._touch()
        return choice

    def answer(self, ask_id: str, choice: str) -> None:
        if ask_id in self.asks:
            ev, box = self.asks.pop(ask_id)
            box.append(choice)
            ev.set()

    # ---- running ---------------------------------------------------------------------
    def start(self, text: str | None = None, attachments: list[str] | None = None) -> None:
        """Start a job on `text` (the router already said it is work)."""
        self.worked = True
        self._grant_attached(attachments)
        if self.thread is not None and self.thread.is_alive():
            if text and self.running == "job" and self.proc is not None:
                if attachments and getattr(self.proc, "ws", None) is not None:
                    self.proc.ws.attach(attachments)
                self.proc.inbox.append(self._with_attachments(text, attachments))
            elif text:
                self.queue.append({"text": text, "attachments": list(attachments or [])})
            return
        self.running = "job"
        if text:
            self.objective_text = text
            self.attachments = list(attachments or [])
            self.title = self.title if self.turns else text.splitlines()[0][:80]
        self.stop_ev.clear()
        self.thread = threading.Thread(target=self._run, name=f"session-{self.id}", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        self.status, self.ended, self.detail = "running", None, ""
        self._timed_out = False
        self._touch()
        self.b.tasks.upsert(f"{self.id}:alpha", kind="session", sessionId=self.id, title=self.title, status="running",
                            detail="working", started=time.time())
        try:
            cortex = self.b.cortex(self.cortex_id)
            self._arm_auto(cortex)
            internal = self.b.internal()
            mind: Mind = self.b.mind
            ws = self._workspace()
            try:
                window = int(cortex.context_window())
            except Exception:
                window = 0
            att = self._digest(self.attachments, cortex, window) if self.attachments else None
            statement = self.objective_text + ("\n\n" + att.text if att and att.text else "")
            obj = Objective(new_id("obj"), statement, [], list(self.constraints))   # checks come from what changes
            st = self.b.settings
            opts = session_options(st, max_steps=SESSION_MAX_STEPS, budget_tokens=SESSION_BUDGET_TOKENS,
                                   max_minutes=SESSION_MAX_MINUTES)
            self.limits = {"max_steps": opts["max_steps"], "max_minutes": opts["max_minutes"]}
            self.gate.set_command_rules(st.get("code.allowedCommands"), st.get("code.alwaysAsk"))
            # Perceive: what this job brings to Alpha's mind goes into the harness's guidance.
            # Pull, not push: a one-line pointer; the memories themselves come through the recall tool.
            recalled = self.b.engine.headline(self.objective_text, os.path.basename(self.project), self.b.memory_person(self)) \
                if opts["recall"] != "none" else ""
            small = bool(window) and window <= int(SMALL_WINDOW)
            # Highest priority first; the app guide is dropped for small windows (its tools are in their specs).
            g = int(GUIDANCE_CHARS) // (2 if small else 1)
            guidance = budgeted([(" ".join(x for x in (self._who(), opts["guidance"]) if x), g // 4), (recalled, g // 4), (self.b.skill_guidance(), g * 3 // 8),
                                 ("" if small else msg("alpha_code/app_guide"), g // 4)], g)
            history = self.history_text()
            if small and len(history) > int(HISTORY_CHARS) // 3:
                history = "…" + history[-(int(HISTORY_CHARS) // 3):]
            self._spent_before = int(self.usage_total)
            cps = getattr(self.b, "checkpoints", None)
            cp = cps.load(self.id) if cps is not None else None
            resume = {"cp": cp, "why": self._resume_why, "unconfirmed": self._unconfirmed} if cp else None
            self._resume_why, self._unconfirmed = "after a pause", []
            self.proc = ObjectiveProcess(obj, ws, cortex, internal, mind, recall=opts["recall"], learn=opts["learn"],
                                         organs=Organs(), budget_tokens=opts["budget_tokens"],
                                         max_steps=opts["max_steps"], gate=self.gate, ask=self._ask,
                                         journal_path=self.b.journal_path(self.id), emit=self._on_event,
                                         stop=self.stop_ev, ask_person=self._ask_person, guidance=guidance,
                                         history=history,
                                         skills=self.b.skill_map(), skill_dirs=self.b.skill_files(),
                                         outputs_dir=os.path.join(self.b.home, "outputs", self.id),
                                         verify="auto", auto_continue=True, system_key="job",
                                         checkpoint=(lambda d: cps.save(self.id, d)) if cps is not None else None,
                                         resume=resume)
            self.proc.on_live = self._live
            from ..core.skills import SkillEngine
            try:
                emb = self.b.mind.lessons.embedder.embed
            except Exception:
                emb = None
            self.proc.skill_engine = SkillEngine.from_skills(self.b.plugins.skills(), emb)
            mid = cortex.model_id
            self.proc.on_tool_call = lambda name, ok, err: self.b.profiles.record(mid, ok, err)
            ws.touched.update(getattr(self, "touched", None) or {})     # Changes keeps every run's edits
            proj, person = os.path.basename(self.project), self.b.memory_person(self)
            # One memory for the job: Alpha's graph memory joins project memory, episodes, procedures and lessons
            # in the process's own recall (core/memory_runtime.py), and compaction notes go back into it.
            self.proc.memory.engine, self.proc.memory.person = self.b.engine, person
            self.proc.session_id = self.id
            self.proc.paused = self.pause_ev
            self.proc.models = self.b.models
            self.proc.calibration = self.b.verify_calibration
            self.proc.ask_picture = self._ask_picture
            self.proc._pool = self.b.session_pool(self)                 # agents and subagents show while they work
            self.proc.agent_profiles = self.b.agent_profiles()
            self.proc.on_agent_step = lambda r: self.b.agent_step(self, r)
            if att is not None:
                self.proc.images = att.images
            box = self.proc.box.tools
            box.update({t.name: t for t in self.b.mcp_tools()})
            if opts["forge"]:                         # Forge tools: make new ones; approved ones are at hand
                box.update({t.name: t for t in [*self.b.forge.tools(self.id), *self.b.forge.approved()]})
            box.update({t.name: t for t in self.b.instruments.tools(("environment",))})   # Blender, ... when installed
            if opts["computer"]:
                from ..instruments.computer import COMPUTER_TOOLS
                box.update({t.name: t for t in COMPUTER_TOOLS})
            if not opts["webIntoFiles"]:
                guard_web_copies(box)
            self.gate.set_trusted_sites(opts["sites"])
            self.proc.ctx.hooks["hardware"] = opts.get("hardware", True)
            if opts["route"]:
                self.proc.route = lambda agent: self.b.route_specialist(agent, self.cortex_id)
                self.proc.on_specialist = lambda agent, cid, ok: self.b.record_specialist(agent, cid or self.cortex_id, ok)
            for name in opts["denied"]:
                box.pop(name, None)
            try:
                self.proc.box.embed = self.b.mind.lessons.embedder.embed    # semantic tool discovery (tool_search)
            except Exception:
                pass
            shortlist(self.proc.box, statement, self.b.profiles.max_tools(mid, window))
            pb = self.proc.box                            # always reachable, whatever the model's tool budget
            want = ["call_tool", "capability_search", "capability"] + (["read_attachment", "search_attachment"] if self.proc.artifacts.items else []) \
                + (["describe_image"] if getattr(cortex, "blind", False) else [])
            pb.loaded += [n for n in want if pb._ok(n) and n not in pb.loaded]
            self._capabilities(pb, cortex, opts, statement, self.attachments)
            ready = pb.hci.resolve(statement, self._attached())
            self.proc.guidance = "\n\n".join(x for x in (self.proc.guidance, pb.hci.contract(), ready) if x)
            c = pb.hci.counts()
            self.proc._event("capabilities", **c, loaded=list(pb.loaded))
            log.info("capabilities for %s: %s", self.id, c)
            clock = threading.Timer(opts["max_minutes"] * 60, self._time_up)
            clock.daemon = True
            clock.start()
            try:
                res = self.proc.run()
            finally:
                clock.cancel()
            self.touched = dict(ws.touched)
            failing = [c["label"] for c in res.criteria if c["last"] != "pass"]
            halt = res.halt
            if halt == "stopped" and self._timed_out:
                halt = f"time limit reached ({opts['max_minutes']} min)"
            self.status, self.detail = outcome(res, halt, failing)
            if self.status == "done" and cps is not None:     # finished: the next message starts afresh
                cps.clear(self.id)
            if self.status == "idle" and self.detail != "waiting for your answer":
                self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step,
                            "text": f"Paused: {self.detail}. Send a message and I will carry on from here."})
        except CortexError as e:
            self.status, self.detail = "failed", f"model: {e}"
            self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step, "text": f"The model failed: {e}"})
        except Exception as e:                       # a crashed objective is reported, never silent
            self.status, self.detail = "failed", str(e)
            self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step,
                        "text": "Alpha hit an internal error:\n" + traceback.format_exc()[-1500:]})
        self.ended = time.time()
        self.running = ""
        self._touch()
        self.b.tasks.finish(f"{self.id}:alpha", {"done": "done", "failed": "failed"}.get(self.status, "stopped"),
                            self.detail if self.status == "done" else "paused: " + self.detail)
        # Reflect: the outcome trains Alpha's mind (world model, value, feeling) and becomes a lived memory.
        if self.b.settings.get("alpha.remember") is not False:
            used = sorted({t["tool"] for t in self.turns if t.get("kind") == "tool" and t.get("tool")})[:6]
            rec = self.b.engine.experience(self.objective_text, os.path.basename(self.project), self.status, self.detail,
                                           used, person=self.b.memory_person(self), session=self.id,
                                           inner=self.proc.inner() if self.proc is not None else None)
            if rec:
                self.b.emit({"type": "alpha.mind", "sessionId": self.id, "feeling": rec["feeling"],
                             "valence": rec.get("valence"), "arousal": rec.get("arousal"),
                             "surprise": rec["surprise"], "rpe": rec["rpe"], "outcome": rec["outcome"]})
        crit = self.criteria or []
        passed = sum(1 for c in crit if c.get("last") == "pass")
        body = {"done": "Done", "review": "Ready for review", "failed": "Stopped", "idle": "Paused"}.get(self.status, self.status)
        if crit:
            body += f" · {passed}/{len(crit)} checks pass"
        if self.detail:
            body += f" · {self.detail}"
        self.b.emit({"type": "notify", "kind": "jobDone", "sessionId": self.id, "title": self.title, "body": body})
        if any(c.get("last") == "fail" for c in crit):
            self.b.emit({"type": "notify", "kind": "testFails", "sessionId": self.id, "title": "A watched test fails",
                         "body": ", ".join(c["label"] for c in crit if c.get("last") == "fail")})
        if self.status == "done" and self.b.settings.get("code.prAuto"):
            self.b.emit({"type": "notify", "kind": "needsMe", "sessionId": self.id, "title": "Checks pass: open a PR?",
                         "body": "Push the branch and open a pull request from the Changes pane."})
        self._drain()

    def _time_up(self) -> None:
        self._timed_out = True
        self.stop_ev.set()

    def _drain(self) -> None:
        """Messages that came while the thread was busy: handle the next once this thread ends."""
        if not self.queue:
            return
        me = threading.current_thread()

        def nxt():
            me.join()
            if self.queue:
                item = self.queue.pop(0)
                if isinstance(item, dict):                # the whole message: its words and what was attached
                    self.dispatch(str(item.get("text", "")), list(item.get("attachments") or []) or None)
                else:
                    self.dispatch(str(item))
        threading.Thread(target=nxt, name=f"session-{self.id}-next", daemon=True).start()

    # ---- routing: talk or work --------------------------------------------------------
    def _prev_reply(self) -> str:
        for t in reversed(self.turns[:-1] if self.turns and self.turns[-1].get("kind") == "user" else self.turns):
            if t.get("kind") == "alpha":
                return str(t.get("text", ""))
        return ""

    _BACK = re.compile(r"(?i)\b(try again|retry|again|it|this|that|the (file|pdf|document|image|attachment|doc)|attached|"
                       r"summar|read|continue|go on|do it)\b")

    def _attached(self) -> list[str]:
        """Every file and folder the person attached in this session (they stay reachable by name)."""
        out = list(self.attachments or [])
        for t in self.turns:
            out += [str(f) for f in (t.get("attachments") or [])]
        return [f for f in dict.fromkeys(out) if f]

    def _workspace(self) -> Workspace:
        """The project folder (where relative paths start), the folders the person allowed, and their attachments.
        A workspace, not a fence: absolute paths reach anywhere, and the permission gate decides."""
        ws = Workspace(self.workdir, [f.path for f in getattr(self.gate, 'folders', [])])
        ws.attach(self._attached())
        return ws

    def _capabilities(self, box, cortex, opts: dict, text: str, attachments) -> None:
        """Capability Intelligence for this task's box: every provider's capabilities and their state, requests that
        go to the backend, and the transcribe hook for audio (instruments/capabilities.py)."""
        from ..instruments.capabilities import CapabilityIntelligence
        box.hci = CapabilityIntelligence(box, lambda: self.b.capability_sources(opts),
                                         lambda cap, why: self.b.capability_request(cap, why, self.id),
                                         blind=bool(getattr(cortex, "blind", False)))
        voice = getattr(self.b, "voice", None)
        if voice is not None:
            box.ctx.hooks["transcribe"] = lambda path: voice.transcribe_file(str(box.ctx.ws.path(str(path))))
        try:
            box.embed = box.embed or self.b.mind.lessons.embedder.embed
        except Exception:
            pass

    def _grant_attached(self, attachments) -> None:
        """Attaching a file is the person's consent to read it: it is readable wherever it is, without asking."""
        have = {os.path.normcase(f.path) for f in getattr(self.gate, "folders", [])}
        for a in attachments or []:
            try:
                p = os.path.abspath(os.path.expanduser(str(a)))
            except (TypeError, ValueError):
                continue
            if os.path.exists(p) and os.path.normcase(p) not in have:
                self.gate.folders.append(Folder(p, "read", attached=True))
                have.add(os.path.normcase(p))

    def _recent_attachments(self, text: str) -> list[str]:
        """The files attached a message or two ago, when this message (no files of its own) refers back to them
        ("try again", "summarize it"): they go with it, so a retry or follow-up never loses the file."""
        users = [t for t in self.turns if t.get("kind") == "user"][:-1][-2:]
        for t in reversed(users):
            files = [f for f in (t.get("attachments") or []) if os.path.exists(f)]
            if files and (len(text) < 160 or self._BACK.search(text)):
                return files
        return []

    def dispatch(self, text: str, attachments: list[str] | None = None) -> Route:
        """A new message with nothing running: the router decides whether it is talk or work."""
        if not attachments:
            attachments = self._recent_attachments(text) or None
        router = getattr(self.b, "router", None)
        state = {"lastMode": (self.route or {}).get("mode") if isinstance(getattr(self, "route", None), dict) else None,
                 "status": self.status, "worked": self.worked, "attachments": len(attachments or [])}
        try:
            route = router.route(text, self._prev_reply(), state) if router is not None else Route("execute", 1.0, "off", "no router")
        except TypeError:                                # a router without state (tests' stand-ins)
            route = router.route(text, self._prev_reply())
        route = styled(route, self.style)
        self.route = route.to_dict()
        self.b.emit({"type": "route", "sessionId": self.id, "route": self.route}, self.id)
        if route.mode == "execute":
            self.start(text, attachments)
        else:
            self.stop_ev.clear()
            self.running = "converse"
            self.thread = threading.Thread(target=self._converse, args=(text, attachments, route),
                                           name=f"session-{self.id}-talk", daemon=True)
            self.thread.start()
        return route

    def _history_msgs(self) -> list[dict]:
        """The conversation so far as real messages (the newest user message excluded), tool use as a note."""
        out: list[dict] = []
        turns = self.turns[:-1] if self.turns and self.turns[-1].get("kind") == "user" else self.turns
        for t in turns:
            k = t.get("kind")
            if k == "user":
                out.append({"role": "user", "content": str(t.get("text", ""))[:2000]})
            elif k == "alpha":
                out.append({"role": "assistant", "content": str(t.get("text", ""))[:2000]})
        out = out[-int(CONVERSE_TURNS):]
        while out and out[0]["role"] != "user":
            out.pop(0)
        return out

    def _converse(self, text: str, attachments: list[str] | None, route: Route) -> None:
        """A conversation turn: the model answers, reading the project if it needs to. No job, no tests.
        If it calls start_job, the work starts as a job right after."""
        self.status, self.ended, self.detail = "running", None, route.mode
        self._touch()
        escalate: list[str] = []
        try:
            cortex = self.b.cortex(self.cortex_id)
            ctx = ToolContext(self._workspace(), self.gate, self._ask, cancel=self.stop_ev)
            proj, person = os.path.basename(self.project), self.b.memory_person(self)
            ctx.hooks["start_job"] = (lambda objective: (escalate.append(str(objective)), "the job is starting")[1]) if self.style != "chat"                 else (lambda objective: "this session is set to Chat: describe the work and let the person switch to Work")
            from ..core.memory_runtime import MemoryRuntime
            mem = MemoryRuntime(self.b.mind, self.b.engine, proj, person)
            ctx.hooks["recall"] = mem.answer
            store = self._artifacts()
            ctx.hooks["read_attachment"] = lambda id, part=1: store.read(str(id), part)
            ctx.hooks["search_attachment"] = lambda id, query: store.search(str(id), str(query))
            from ..models.specialists import see as _see
            ctx.hooks["see"] = lambda url, question="": _see(self.b.models, url, question, cancel=self.stop_ev)
            try:                                         # MCP tools that only read are reachable in a conversation too
                mcp_read = [t for t in self.b.mcp_tools() if t.perm == "read"]
            except Exception:
                mcp_read = []
            box = ToolBox(ctx, allowed=[n for n in CONVERSE_TOOLS if n in BY_NAME] + ["call_tool", "read_attachment",
                                                                                     "search_attachment", "describe_image"]
                          + [t.name for t in mcp_read], extra=mcp_read)
            onto = self.b.mind.ontology
            if onto is not None:
                from ..ontology.code import CodeIndexer
                from ..ontology.query import answer
                try:
                    CodeIndexer(onto).index(self.workdir, proj)
                except Exception:
                    pass
                ctx.hooks["knowledge"] = lambda name, ask="about": answer(onto, proj, str(name), str(ask or "about"))
                from ..models.specialists import embed
                from ..ontology.search import search
                ctx.hooks["code_search"] = lambda query: search(onto, proj, str(query), lambda t: embed(self.b.models, t))
            box.loaded = [n for n in ("read_file", "list_files", "grep", "glob", "outline", "find_symbol", "read_readme",
                                      "knowledge", "code_search", "recall", "start_job", "capability_search", "capability",
                                      "call_tool")
                          if box._ok(n)]
            if store.items:
                box.loaded += [n for n in ("read_attachment", "search_attachment") if box._ok(n)]
            if getattr(cortex, "blind", False):
                box.loaded += [n for n in ("describe_image",) if box._ok(n)]
            self._capabilities(box, cortex, session_options(self.b.settings), text, attachments or [])
            system = render("alpha_code/converse", mode=CONVERSE_MODES.get(route.mode, "a conversation"))
            system += "\n\n" + "\n\n".join(x for x in (box.hci.contract(), box.hci.resolve(text, attachments or [])) if x)
            self._activity("Searching memory")
            recalled = mem.guide(text) if self.b.settings.get("alpha.remember") is not False else ""
            if attachments:
                names = [os.path.basename(str(a).rstrip("\\/")) for a in attachments]
                self._activity(("Reading " + ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else ""))[:90])
            instr = " ".join(x for x in (self._who(), session_options(self.b.settings)["guidance"]) if x)
            extra = budgeted([instr, recalled], int(GUIDANCE_CHARS) // 2)
            if extra:
                system += "\n\n" + extra
            msgs = [{"role": "system", "content": system}, *self._history_msgs(),
                    {"role": "user", "content": self._with_attachments(text, attachments, cortex)}]
            from ..core.context import ContextKeeper
            try:
                keeper = ContextKeeper(int(cortex.context_window()))
            except Exception:
                keeper = ContextKeeper(32768)
            reply_text, spent, thoughts = "", 0, []
            for _ in range(int(CONVERSE_STEPS)):
                if self.stop_ev.is_set():
                    break
                keeper.ensure_fit(msgs)                  # a big paste or attachment never overflows the window
                self._activity("Thinking")
                with streaming(self._live):
                    r = cortex.chat(msgs, box.specs(), max_tokens=keeper.reply_budget(msgs, 0))
                spent += r.usage.total
                if not r.tool_calls:
                    reply_text = r.content or ""
                    if r.thinking:
                        thoughts.append(r.thinking)
                    break
                if (r.content or "").strip() or r.thinking:   # what it said and thought before reaching for tools
                    self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step, "text": (r.content or "").strip(),
                                **({"thinking": r.thinking} if r.thinking else {})})
                msgs.append({"role": "assistant", "content": r.content, "tool_calls": [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                    for c in r.tool_calls]})
                for c in r.tool_calls:
                    t0 = time.time()
                    self._activity(self.describe_action(c.name, c.arguments or {}))
                    out = box.dispatch(c)
                    ok, err = is_valid_call(c, out)
                    self.b.profiles.record(cortex.model_id, ok, err)
                    if c.name != "start_job":
                        self._turn({"kind": "tool", "id": new_id("t"), "step": 0, "tool": c.name,
                                    "target": str(c.arguments.get("path") or c.arguments.get("pattern") or c.arguments.get("query") or "")[:120],
                                    "ms": int((time.time() - t0) * 1000), "expected": "", "got": out[:400],
                                    "surprise": out.startswith("error:")})
                    cut = int(CONVERSE_TOOL_CHARS)
                    msgs.append({"role": "tool", "tool_call_id": c.id, "content": out if len(out) <= cut else out[:cut] + "\n[... cut]"})
                if escalate:
                    break
            else:
                reply_text = reply_text or "(I ran out of steps for this answer; ask me to continue or to start a job.)"
            self.usage_total = int(self.usage_total) + spent
            if escalate:
                note = (reply_text.strip() + "\n\n" if reply_text.strip() else "") + "Starting work: " + escalate[0]
                self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step, "text": note})
            elif reply_text or thoughts:
                self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step, "text": reply_text,
                            **({"thinking": "\n\n".join(thoughts)} if thoughts else {})})
            self.status, self.detail = "idle", ""
        except CortexError as e:
            self.status, self.detail = "failed", f"model: {e}"
            self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step, "text": f"The model failed: {e}"})
        except Exception as e:
            self.status, self.detail = "failed", str(e)
            self._turn({"kind": "alpha", "id": new_id("t"), "step": self.step,
                        "text": "Alpha hit an internal error:\n" + traceback.format_exc()[-1500:]})
        self.running = ""
        self.ended = time.time()
        self._touch()
        if escalate and self.status != "failed":
            me = threading.current_thread()

            def go():
                me.join()
                self.start(escalate[0] + "\n\n(The person asked: " + text[:1500] + ")")
            threading.Thread(target=go, name=f"session-{self.id}-job", daemon=True).start()
        else:
            self._drain()

    def _ask_person(self, question: str, why: str) -> str:
        """Inquiry decided this question is consequential: ask through the side thread."""
        ev, box = threading.Event(), []
        aid = new_id("q")
        self.asks[aid] = (ev, box)
        self.side.append({"role": "alpha", "text": f"{question}\n({why})" if why else question})
        self.b.emit({"type": "sidechat", "sessionId": self.id, "message": self.side[-1]}, self.id)
        self.b.emit({"type": "notify", "kind": "needsMe", "sessionId": self.id, "title": "Alpha has a question", "body": question})
        self._pending_question = aid
        ev.wait(ASK_TIMEOUT_S)
        return box[0] if box else ""

    def _ask_picture(self, kind: str, why: str) -> str:
        """Alpha asked for a screenshot or a camera photo: the app opens the capture with Alpha's words; wait for it."""
        ev, box = threading.Event(), []
        pid = new_id("pic")
        self.pictures = getattr(self, "pictures", {})
        self.pictures[pid] = (ev, box)
        title = "Alpha asked for a photo" if kind == "camera" else "Alpha asked for a screenshot"
        self.b.emit({"type": "notify", "kind": "needsMe", "sessionId": self.id, "title": title, "body": why,
                     "screenshot": kind == "screenshot", "camera": kind == "camera", "pictureId": pid})
        ev.wait(ASK_TIMEOUT_S)
        self.pictures.pop(pid, None)
        return box[0] if box else ""

    def give_picture(self, pid: str, path: str) -> bool:
        """The person's answer to a picture ask: the saved file's path, or "" when they declined."""
        got = getattr(self, "pictures", {}).get(pid)
        if got is None:
            return False
        got[1].append(path if path and os.path.isfile(path) else "")
        got[0].set()
        return True

    def _artifacts(self):
        from ..core.artifacts import ArtifactStore
        if getattr(self, "_store", None) is None:
            self._store = ArtifactStore(os.path.join(self.b.home, "outputs", self.id, "artifacts"))
        return self._store

    def _digest(self, attachments: list[str], cortex=None, window: int = 0):
        """Attachments read for the model: sized to its window (big documents become artifacts read in parts), and
        images described by the vision specialist when the model cannot see them."""
        from ..core.artifacts import inline_budget
        from ..instruments.attachments import digest
        from ..models.specialists import see
        blind = bool(getattr(cortex, "blind", False))
        return digest(attachments, vision=not blind, store=self._artifacts(),
                      budget_chars=inline_budget(window or 32768) if window or cortex is not None else None,
                      see=(lambda url: see(self.b.models, url, cancel=self.stop_ev)) if blind else None)

    def _with_attachments(self, text: str, attachments: list[str] | None, cortex=None):
        """The person's message as the model gets it: their words, what they attached read to text, and images."""
        if not attachments:
            return text
        if cortex is None:
            try:
                cortex = self.b.cortex(self.cortex_id)
            except Exception:
                cortex = None
        try:
            window = int(cortex.context_window()) if cortex is not None else 0
        except Exception:
            window = 0
        d = self._digest(attachments, cortex, window)
        full = text + ("\n\n" + d.text if d.text else "")
        return [{"type": "text", "text": full}, *d.images] if d.images else full

    def send(self, text: str, person: str | None = None, attachments: list[str] | None = None) -> None:
        if person is not None:
            self.person = person
        if self.b.settings.get("alpha.remember") is not False:
            self.b.engine.told(text, os.path.basename(self.project), self.b.memory_person(self), self.id)
        turn = {"kind": "user", "id": new_id("t"), "text": text}
        if attachments:
            turn["attachments"] = list(attachments)
            self._grant_attached(attachments)
        self._turn(turn)
        if self.thread is not None and self.thread.is_alive():
            if self.running == "job" and self.proc is not None:
                if attachments and getattr(self.proc, "ws", None) is not None:
                    self.proc.ws.attach(attachments)
                self.proc.inbox.append(self._with_attachments(text, attachments))
            else:
                self.queue.append({"text": text, "attachments": list(attachments or [])})
        else:
            self.dispatch(text, attachments)

    def side_send(self, text: str) -> None:
        self.side.append({"role": "user", "text": text})
        self.b.emit({"type": "sidechat", "sessionId": self.id, "message": self.side[-1]}, self.id)
        q = getattr(self, "_pending_question", None)
        if q and q in self.asks:
            self._pending_question = None
            self.answer(q, text)
            return
        threading.Thread(target=self._side_reply, args=(text,), daemon=True).start()

    def _side_reply(self, text: str) -> None:
        try:
            cortex = self.b.cortex(self.cortex_id)
            sys = render("alpha_code/server_chat", principles="\n".join(f"- {p}" for p in PRINCIPLES))
            hist = [{"role": "assistant" if m["role"] == "alpha" else "user", "content": m["text"]} for m in self.side[-12:]]
            r = cortex.chat([{"role": "system", "content": sys}] + hist)
            reply = r.content or "(no answer)"
        except CortexError as e:
            reply = f"(the model is not answering: {e})"
        self.side.append({"role": "alpha", "text": reply})
        self.b.emit({"type": "sidechat", "sessionId": self.id, "message": self.side[-1]}, self.id)

    def stop(self) -> None:
        self.stop_ev.set()
        self.pause_ev.clear()
        for aid in list(self.asks):
            self.answer(aid, "deny")
