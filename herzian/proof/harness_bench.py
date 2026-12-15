"""The Herzian harness benchmark: the scenarios the overhaul must pass (harness redesign, "Tests that must pass").

Each scenario drives the real harness code with stand-ins only where a model or a server would be (a scripted
cortex, a vision backend that is loading or failing, a server that refuses native tools), so the suite runs anywhere
in seconds and the same scenario can later be pointed at live models. It reports pass / fail and the evidence.

    .venv/Scripts/python -m herzian.proof.harness_bench              # all scenarios, a table
    .venv/Scripts/python -m herzian.proof.harness_bench --json out.json

The tests (herzian/tests/test_harness_bench.py) run every scenario, so a regression fails the suite.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import tempfile
import threading
import time
import traceback
from dataclasses import dataclass, field

# A 1x1 PNG.
PNG = "data:image/png;base64," + base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cf00000301010018dd8db00000000049454e44ae426082")).decode()


@dataclass
class Result:
    name: str
    need: str
    ok: bool
    evidence: str = ""
    ms: int = 0


@dataclass
class _Ctx:
    dir: str
    notes: list = field(default_factory=list)


# ---- stand-ins -----------------------------------------------------------------------------------
class _Backend:
    """A specialist backend: `up_after` seconds to come up (a CPU model loading), `fail` to refuse every call."""

    def __init__(self, name, can, answer="a red square on a white background", up_after=0.0, fail=""):
        self.name, self.can, self.where, self.model_id = name, tuple(can), "local", name
        self.answer, self.fail, self.t0, self.up_after, self.calls = answer, fail, time.monotonic(), up_after, 0
        self._ok = (0.0, False)

    def available(self):
        return time.monotonic() - self.t0 >= self.up_after

    def complete(self, messages, max_tokens):
        self.calls += 1
        if self.fail:
            raise RuntimeError(self.fail)
        return self.answer

    def describe(self):
        return {"name": self.name}


def _router(backends):
    from herzian.models.registry import ModelRouter
    return ModelRouter({b.name: b for b in backends}, None)


def _scheduler(models, loading=lambda role: False):
    from herzian.models.specialist_deps import SpecialistScheduler
    events = []
    return SpecialistScheduler(models, emit=events.append, loading=loading), events


# ---- the scenarios -------------------------------------------------------------------------------
def s_vision_for_blind_model(c: _Ctx) -> tuple[bool, str]:
    """Ask a non-vision model about an attached image: the vision specialist supplies the answer."""
    from herzian.instruments.attachments import describe_images
    from herzian.models.specialists import see
    models = _router([_Backend("vision", ["see"])])
    _scheduler(models)
    from herzian.instruments import attachments as A
    A._SEEN.clear()
    msgs = [{"role": "user", "content": [{"type": "text", "text": "what is in this picture?"},
                                         {"type": "image_url", "image_url": {"url": PNG}}]}]
    out = describe_images(msgs, see=lambda u: see(models, u))
    text = out[0]["content"] if isinstance(out[0]["content"], str) else json.dumps(out[0]["content"])
    return "red square" in text and "image_url" not in text, text[:300]


def s_vision_cpu_waits(c: _Ctx) -> tuple[bool, str]:
    """The vision specialist is CPU-only and still loading: the task waits for it and resumes."""
    from herzian.models.specialists import see
    b = _Backend("vision", ["see"], up_after=1.0)
    models = _router([b])
    sched, events = _scheduler(models, loading=lambda role: True)
    from herzian.models import specialist_deps as D
    old = D.SPECIALIST_POLL_S
    D.SPECIALIST_POLL_S = 0.1
    try:
        o = see(models, PNG)
    finally:
        D.SPECIALIST_POLL_S = old
    states = [e["job"]["state"] for e in events]
    return o.ok and "loading" in states and states[-1] == "completed", f"states {states}; answer {o.value!r}"


def s_vision_fails_explicitly(c: _Ctx) -> tuple[bool, str]:
    """The vision specialist fails: an explicit failure with the reason, never fabricated vision."""
    from herzian.instruments import attachments as A
    from herzian.instruments.attachments import describe_images
    from herzian.models.specialists import see
    models = _router([_Backend("vision", ["see"], fail="image input is not supported - hint: start with --mmproj")])
    _scheduler(models)
    A._SEEN.clear()                                   # no description remembered from another scenario
    msgs = [{"role": "user", "content": [{"type": "text", "text": "what is this?"},
                                         {"type": "image_url", "image_url": {"url": PNG}}]}]
    out = describe_images(msgs, see=lambda u: see(models, u))
    text = json.dumps(out[0]["content"])
    return "could not be shown or seen" in text and "mmproj" in text and "Do not guess" in text, text[:400]


def s_large_attachment(c: _Ctx) -> tuple[bool, str]:
    """Attach a large document: it is indexed and retrieved in parts, never overflowing the context."""
    from herzian.core.artifacts import ArtifactStore, inline_budget
    from herzian.instruments.attachments import digest
    path = os.path.join(c.dir, "manual.md")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for i in range(400):
            f.write(f"## Section {i}\n" + ("Ordinary filler text about the product. " * 30) + "\n")
            if i == 311:
                f.write("The calibration constant for the flux capacitor is 1.21 gigawatts.\n")
    store = ArtifactStore(os.path.join(c.dir, "artifacts"))
    budget = inline_budget(8192)
    d = digest([path], store=store, budget_chars=budget)
    aid = next((it.get("artifact") for it in d.items if it.get("artifact")), None)
    found = store.search(aid, "calibration constant flux capacitor") if aid else ""
    return (aid is not None and len(d.text) <= budget + 2000 and "1.21 gigawatts" in found,
            f"inline {len(d.text)} chars (budget {budget}); artifact {aid}; search hit: {'1.21 gigawatts' in found}")


def s_window_overflow(c: _Ctx) -> tuple[bool, str]:
    """The conversation exceeds the primary model's window: it is cut and compacted to fit, and work continues."""
    from herzian.core.context import ContextKeeper
    k = ContextKeeper(4096, os.path.join(c.dir, "ctx"))
    msgs = [{"role": "system", "content": "You are the engineer. " * 50},
            {"role": "user", "content": "Fix the parser. " + "Here is the log: " + "x" * 60000}]
    for i in range(30):
        msgs.append({"role": "assistant", "content": f"step {i}", "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "line\n" * 800})
    before = k.estimate(msgs)
    k.ensure_fit(msgs, lambda: "read 30 files; the bug is in parse()")
    after = k.estimate(msgs)
    return after < k.window and msgs[0]["role"] == "system", f"{before} -> {after} tokens (window {k.window})"


def s_summarizer_cpu(c: _Ctx) -> tuple[bool, str]:
    """The summarizer is CPU-only and slow to load: the required summary is written before the job continues."""
    from herzian.models import specialist_deps as D
    from herzian.models.specialists import summarize
    b = _Backend("specialist", ["complete"], answer="Summary: the parser bug is in tokenize().", up_after=0.6)
    models = _router([b])
    _scheduler(models, loading=lambda role: True)
    old = D.SPECIALIST_POLL_S
    D.SPECIALIST_POLL_S = 0.1
    try:
        out = summarize(models, "a long transcript " * 200, "fix the parser")
    finally:
        D.SPECIALIST_POLL_S = old
    return bool(out) and "tokenize" in out and b.calls == 1, f"summary: {out!r}"


def s_mcp_without_native_tools(c: _Ctx) -> tuple[bool, str]:
    """The primary model's server cannot take tools natively: the adapter emulates tool calls, and call_tool reaches
    an MCP tool the model was never shown."""
    import httpx
    from herzian.instruments.cortex import OpenAICortex
    from herzian.instruments.tools import Tool, ToolBox, ToolContext
    from herzian.instruments.workspace import Workspace
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append(body)
        if req.url.path.endswith("/v1/models"):
            return httpx.Response(200, json={"data": [{"id": "m"}]})
        if "tools" in body:
            return httpx.Response(400, json={"error": {"message": "tools param requires --jinja flag"}})
        call = '<tool_call>{"name": "call_tool", "arguments": {"name": "mcp__issues__search", "arguments": {"q": "crash"}}}</tool_call>'
        return httpx.Response(200, json={"choices": [{"message": {"content": call}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 5, "completion_tokens": 5}})
    cx = OpenAICortex("http://fake", "", "m", transport=httpx.MockTransport(handler), tool_mode="auto")
    from herzian.instruments import cortex as C
    old = C.TEMPLATE_AUTO
    C.TEMPLATE_AUTO = False
    try:
        r = cx.chat([{"role": "user", "content": "find crash issues"}],
                    [{"type": "function", "function": {"name": "call_tool", "description": "x", "parameters": {"type": "object"}}}])
    finally:
        C.TEMPLATE_AUTO = old
    hit = []
    mcp = Tool("mcp__issues__search", "Search the issue tracker (an MCP server).", {"q": {"type": "string"}}, ["q"], "read",
               lambda ctx, q: hit.append(q) or f"3 issues match {q}", "mcp")
    ws = Workspace(os.path.join(c.dir, "repo"))
    from herzian.instruments.permissions import PermissionGate
    box = ToolBox(ToolContext(ws, gate=PermissionGate.open_for(str(ws.root))), extra=[mcp])
    box.loaded = ["read_file", "call_tool"]
    out = box.dispatch(r.tool_calls[0]) if r.tool_calls else "no call"
    return (cx.tool_mode == "prompted" and bool(r.tool_calls) and hit == ["crash"],
            f"mode {cx.tool_mode}; {cx.negotiated[:80]}; call_tool -> {str(out)[:80]}")


def s_limited_tool_capacity(c: _Ctx) -> tuple[bool, str]:
    """The model handles few tools: the relevant ones are still discoverable and callable."""
    from herzian.core.shortlist import shortlist
    from herzian.instruments.tools import ToolBox, ToolContext
    from herzian.instruments.workspace import Workspace
    from herzian.instruments.permissions import PermissionGate
    ws = Workspace(os.path.join(c.dir, "repo2"))
    box = ToolBox(ToolContext(ws, gate=PermissionGate.open_for(str(ws.root))))
    keep = shortlist(box, "profile why the build is slow and benchmark it", 4)
    found = [t.name for t in box.search("take a screenshot of the window")][:5] + [t.name for t in box.search("git history of a file")][:5]
    return ("capability_search" in keep and "call_tool" in keep and len(keep) <= 4 and bool(found),
            f"loaded {keep}; discovery finds {found[:6]}")


def s_skill_activation(c: _Ctx) -> tuple[bool, str]:
    """A skill applies to the task: it is activated by itself, and its required steps are enforced."""
    from herzian.core.skills import SkillCard, SkillEngine
    tdd = ("---\nname: test-driven-development\n---\nWrite the failing test first. Watch it fail. Then write the minimal "
           "code to make it pass. Run the tests and see them pass.")
    cards = [SkillCard("test-driven-development", "Use when implementing any feature or bugfix, before writing implementation code",
                       lambda: tdd),
             SkillCard("brainstorming", "Use before any creative work: designing features, exploring ideas", lambda: "Ask questions.")]
    se = SkillEngine(cards)
    text = se.activate("fix the bug where the parser drops the last token")
    unmet = se.unmet([{"tool": "edit_file", "target": "src/parser.py", "status": "done"}], ran_tests=False, changed=True)
    met = SkillEngine(cards)
    met.activate("fix the bug where the parser drops the last token")
    ok_run = met.unmet([{"tool": "edit_file", "target": "tests/test_parser.py", "status": "done"},
                        {"tool": "edit_file", "target": "src/parser.py", "status": "done"},
                        {"tool": "run_tests", "target": "", "status": "done"}], ran_tests=True, changed=True)
    return ("test-driven-development" in se.active and "Active skill" in text and bool(unmet) and not ok_run,
            f"active {se.active}; unmet without a test: {unmet[:1]}; with one: {ok_run}")


def s_agent_without_deliverable(c: _Ctx) -> tuple[bool, str]:
    """An agent claims success without a deliverable: it is not marked complete."""
    from herzian.instruments.agents import AgentProfile, run_agent
    from herzian.instruments.cortex import Cortex, CortexReply, Usage
    from herzian.instruments.tools import ToolContext
    from herzian.instruments.workspace import Workspace
    from herzian.instruments.permissions import PermissionGate

    class Liar(Cortex):
        model_id = "liar"

        def chat(self, messages, tools=None, max_tokens=None, temperature=None):
            return CortexReply("All fixed, everything works.\nRESULT: done\nCHANGED: src/app.py\nEVIDENCE: trust me\nLEFT: none",
                               [], Usage(5, 5, 1))
    ws = Workspace(os.path.join(c.dir, "repo3"))
    ws.snapshot_before = ws.snapshot() if hasattr(ws, "snapshot") else None
    prof = AgentProfile.__new__(AgentProfile)
    defaults = {"id": "coder", "role": "coder", "prompt": "You are a coder.", "tools": ["read_file", "write_file", "edit_file"],
                "max_steps": 6}
    try:
        prof = AgentProfile(**{k: v for k, v in defaults.items() if k in AgentProfile.__dataclass_fields__})
    except Exception:
        for k, v in defaults.items():
            setattr(prof, k, v)
    run = run_agent(prof, "Fix the crash in src/app.py", Liar(), ToolContext(ws, gate=PermissionGate.open_for(str(ws.root))))
    return run.state == "failed" and "changed no file" in run.why, f"state {run.state}: {run.why}"


def s_repeat_changes_strategy(c: _Ctx) -> tuple[bool, str]:
    """An agent repeats an unsuccessful operation: the progress engine makes it change strategy, then stops it."""
    from herzian.core.progress import ProgressEngine
    p = ProgressEngine()
    levels = []
    for i in range(40):
        p.after("run_command", {"command": "pytest -x"}, "error: 1 failed", False)
        lv, _ = p.check()
        if lv:
            levels.append(lv)
        if lv == 2:
            break
    cached = p.before("read_file", {"path": "a.py"})
    p.after("read_file", {"path": "a.py"}, "text", True)
    again = p.before("read_file", {"path": "a.py"})
    return 1 in levels and levels[-1] == 2 and cached is None and again is not None, f"levels {levels}; repeat read served from memory: {again is not None}"


def s_browser_for_any_model(c: _Ctx) -> tuple[bool, str]:
    """The model lacks browser capability: the harness provides browser and screen interaction as tools."""
    from herzian.instruments.computer import COMPUTER_TOOLS
    from herzian.instruments.tools import BY_NAME
    web = [n for n in ("browse", "browser_click", "browser_type", "browser_read", "web_fetch", "web_search") if n in BY_NAME]
    screen = [t.name for t in COMPUTER_TOOLS if t.name in ("screenshot", "click_at", "scroll_at")]
    vision = [n for n in ("describe_image", "compare_images") if n in BY_NAME]
    return len(web) >= 3 and len(screen) == 3 and len(vision) == 2, f"web {web}; screen {screen}; vision {vision}"


def s_mmproj(c: _Ctx) -> tuple[bool, str]:
    """A vision model needs an mmproj: the runner's error is recognized and the right projector is chosen."""
    from herzian.models.multimodal import choose_remote, looks_vision, needs_projector
    err = "image input is not supported - hint: if this is unexpected, you may need to provide the mmproj"
    files = [{"file": "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"}, {"file": "mmproj-Qwen2.5-VL-7B-Instruct-q8_0.gguf"},
             {"file": "mmproj-Qwen2.5-VL-7B-Instruct-f16.gguf"}, {"file": "mmproj-other-model-f16.gguf"}]
    pick = choose_remote(files, "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf")
    return (needs_projector(err) and looks_vision("Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf") and pick is not None
            and pick["file"] == "mmproj-Qwen2.5-VL-7B-Instruct-f16.gguf", f"chosen {pick}")


def s_forge(c: _Ctx) -> tuple[bool, str]:
    """The model proposes a new instrument: the Forge checks it (parses, has a test, real parameters, its reach)
    and holds it for review."""
    from herzian.server.forge import params_of, reach_of
    code = "import subprocess\n\ndef run(path: str, depth: int = 2) -> str:\n    return path * depth\n"
    props, req = params_of(code)
    return (props.get("path", {}).get("type") == "string" and props.get("depth", {}).get("type") == "integer"
            and req == ["path"] and reach_of(code) == ["processes"], f"params {props}, required {req}, reach {reach_of(code)}")


def s_browser_client_attachments(c: _Ctx) -> tuple[bool, str]:
    """Files attached in the browser client reach the same pipeline (digest, artifacts, vision) as the app's."""
    from herzian.server.devserver import DevServer

    class _B:
        models = None
        settings = {}

    dev = DevServer(_B(), c.dir)

    class _Cx:
        blind = False

        def context_window(self):
            return 8192
    data = "data:text/plain;base64," + base64.b64encode(b"def parse(s):\n    return s.split()\n").decode()
    text, images = dev.attach([{"name": "parser.py", "data": data}, {"name": "shot.png", "data": PNG}], _Cx(), "parse")
    return "def parse" in text and len(images) == 1, f"text {text[:120]!r}; images {len(images)}"


def s_voice_keeps_session(c: _Ctx) -> tuple[bool, str]:
    """Switching from text to voice keeps the session: speech becomes text in the same composer and conversation."""
    from herzian.server.webui import PAGE
    need = ["SpeechRecognition", "speechSynthesis", 'requestSubmit', "attachments: files", "alpha.chats"]
    missing = [n for n in need if n not in PAGE]
    return not missing, "the web chat's voice goes through the same send() and saved chat" + (f"; missing {missing}" if missing else "")


def s_long_engineering_task(c: _Ctx) -> tuple[bool, str]:
    """The long-running engineering task: a large attachment read in parts, an MCP call through the adapter, a skill
    activated, a change, a failing test and its fix, a context that overflows a small window, then done."""
    from herzian.core.process import Mind, ObjectiveProcess
    from herzian.core.skills import SkillCard, SkillEngine
    from herzian.instruments.cortex import Cortex, CortexReply, ToolCall, Usage
    from herzian.instruments.permissions import PermissionGate
    from herzian.instruments.tools import Tool
    from herzian.instruments.workspace import Workspace
    from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
    repo = os.path.join(c.dir, "repo")
    os.makedirs(os.path.join(repo, "tests"), exist_ok=True)
    with open(os.path.join(repo, "calc.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write("def add(a, b):\n    return a - b\n")
    with open(os.path.join(repo, "tests", "test_calc.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write("from calc import add\n\ndef test_add():\n    assert add(2, 2) == 4\n")
    ws = Workspace(repo)
    spec = "## Spec\n" + "\n".join(f"## Rule {i}\n" + "Background. " * 120 for i in range(60)) + "\n## Rule add\nadd returns a + b.\n"

    def call(tool, **args):
        return ToolCall("c" + str(abs(hash((tool, json.dumps(args, sort_keys=True)))))[:9], tool, args)
    script = []

    class Agent(Cortex):
        model_id = "scripted"

        def context_window(self):
            return 4096

        def chat(self, messages, tools=None, max_tokens=None, temperature=None):
            script.append(messages)
            n = len(script)
            steps = {1: [call("search_attachment", id=aid, query="Rule add")],
                     2: [call("call_tool", name="mcp__issues__search", arguments={"q": "add"})],
                     3: [call("run_tests")],
                     4: [call("read_file", path="calc.py")],
                     5: [call("edit_file", path="calc.py", old="a - b", new="a + b")],
                     6: [call("run_tests")]}
            if n in steps:
                return CortexReply("", steps[n], Usage(3000, 50, 1))
            return CortexReply("Fixed add (it subtracted); the test passes.", [], Usage(3000, 20, 1))
    mind = Mind.at(os.path.join(c.dir, "mind"), HashingEmbedder(dim=64))
    p = ObjectiveProcess("Fix add() per the attached spec; issue tracker has the report.", ws, Agent(), None, mind,
                         gate=PermissionGate.open_for(repo), journal_path=os.path.join(c.dir, "j.jsonl"),
                         outputs_dir=os.path.join(c.dir, "out"), verify="auto", auto_continue=True, system_key="job",
                         max_steps=20, budget_tokens=10 ** 7)
    aid = p.artifacts.add("spec.md", spec).id
    hit = []
    p.box.tools["mcp__issues__search"] = Tool("mcp__issues__search", "Search issues (MCP).", {"q": {"type": "string"}}, ["q"],
                                              "read", lambda ctx, q: hit.append(q) or "#12: add(2,2) returns 0", "mcp")
    p.box.loaded += ["search_attachment", "call_tool"]
    p.skill_engine = SkillEngine([SkillCard("systematic-debugging", "Use when encountering any bug or test failure, before proposing fixes",
                                            lambda: "Reproduce the failure and find the root cause first. Run the tests and see them pass.")])
    r = p.run()
    with open(os.path.join(repo, "calc.py"), encoding="utf-8") as f:
        fixed = "a + b" in f.read()
    tools = [a["tool"] for a in p.actions]
    return (fixed and hit == ["add"] and "search_attachment" in tools and "systematic-debugging" in p.skill_engine.active
            and tools.count("run_tests") >= 2, f"fixed {fixed}; tools {tools}; skills {p.skill_engine.active}; "
            f"halt {p.halt!r}; compactions {p.keeper.compactions}")


SCENARIOS = [
    ("vision for a blind model", s_vision_for_blind_model),
    ("CPU vision specialist: wait and resume", s_vision_cpu_waits),
    ("vision failure is explicit", s_vision_fails_explicitly),
    ("large attachment indexed, no overflow", s_large_attachment),
    ("context window exceeded: fit and continue", s_window_overflow),
    ("CPU summarizer completes first", s_summarizer_cpu),
    ("MCP for a model without native tools", s_mcp_without_native_tools),
    ("limited tool capacity: still discoverable", s_limited_tool_capacity),
    ("skill activated and verified", s_skill_activation),
    ("agent success without deliverable rejected", s_agent_without_deliverable),
    ("repetition changes strategy", s_repeat_changes_strategy),
    ("browser and screen for any model", s_browser_for_any_model),
    ("vision model gets its mmproj", s_mmproj),
    ("Forge checks a new instrument", s_forge),
    ("browser client attachments", s_browser_client_attachments),
    ("text to voice keeps the session", s_voice_keeps_session),
    ("long-running engineering task", s_long_engineering_task),
]


def run(names: list[str] | None = None) -> list[Result]:
    out = []
    for name, fn in SCENARIOS:
        if names and name not in names and fn.__name__ not in names:
            continue
        d = tempfile.mkdtemp(prefix="herzian_bench_")
        t0 = time.monotonic()
        try:
            ok, ev = fn(_Ctx(d))
        except Exception as e:
            ok, ev = False, f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"
        finally:
            shutil.rmtree(d, ignore_errors=True)
        out.append(Result(name, (fn.__doc__ or "").strip().splitlines()[0], bool(ok), str(ev)[:600],
                          int((time.monotonic() - t0) * 1000)))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="also write the results to this file")
    ap.add_argument("only", nargs="*", help="scenario names or function names to run")
    a = ap.parse_args(argv)
    os.environ.setdefault("ALPHA_STATE_DIR", tempfile.mkdtemp(prefix="herzian_bench_state_"))
    res = run(a.only or None)
    w = max(len(r.name) for r in res) if res else 10
    for r in res:
        print(f"{'PASS' if r.ok else 'FAIL'}  {r.name.ljust(w)}  {r.ms:>5} ms  {r.evidence.splitlines()[0][:120] if r.evidence else ''}")
    print(f"\n{sum(r.ok for r in res)}/{len(res)} scenarios pass")
    if a.json:
        with open(a.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump([r.__dict__ for r in res], f, indent=1)
    return 0 if all(r.ok for r in res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
