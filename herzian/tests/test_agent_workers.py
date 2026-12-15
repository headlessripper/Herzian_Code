"""Agents as workers under the lead: delegation never stalls the lead, a failed dependency stops what needs it,
a broken change never reaches the lead's files, conflicting changes are redone, and the record of who did
what well shapes the next choice."""
import subprocess
import threading

from herzian.core import process as P
from herzian.core.process import Mind, ObjectiveProcess, Organs
from herzian.core.router import Router
from herzian.instruments.agents import EDIT, AgentProfile, Record, SubagentPool, kind_of
from herzian.instruments.cortex import Cortex
from herzian.instruments.permissions import PermissionGate
from herzian.instruments.tools import ToolContext, Workspace
from herzian.organs.memory import EpisodeStore
from herzian.organs.plasticity import LessonStore

from .conftest import FakeCortex, FakeInternal, emb, reply, write


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path, files):
    p = tmp_path / "proj"
    write(p, files)
    _git(p, "init", "-q", "-b", "main")
    _git(p, "config", "user.email", "t@example.com")
    _git(p, "config", "user.name", "T")
    _git(p, "add", "-A")
    _git(p, "commit", "-qm", "init")
    return p


def _ctx(root):
    return ToolContext(Workspace(str(root)), PermissionGate.open_for(str(root)))


class Held(Cortex):
    """An agent that thinks until released."""

    def __init__(self, gate: threading.Event, answer="report"):
        super().__init__()
        self.gate, self.answer = gate, answer

    @property
    def model_id(self):
        return "held"

    def chat(self, messages, tools=None, max_tokens=None, temperature=None):
        self.gate.wait(30)
        return reply(self.answer)


class Broken(Cortex):
    @property
    def model_id(self):
        return "broken"

    def chat(self, messages, tools=None, max_tokens=None, temperature=None):
        raise RuntimeError("model fell over")


def test_delegate_hands_back_a_run_id_and_the_lead_keeps_working(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DELEGATE_WAIT_S", 0.05)
    ws = write(tmp_path / "repo", {"a.py": "x = 1\n"})
    release = threading.Event()
    lead = FakeCortex([
        reply("", [("delegate", {"agent": "explainer", "objective": "explain a.py"})]),
        reply("", [("read_file", {"path": "a.py"})]),          # the lead keeps stepping while the helper thinks
        reply("", [("wait_agent", {"id": "", "seconds": 30})]),
        reply("done"),
    ])
    p = ObjectiveProcess("Look into a.py", ws, lead, FakeInternal(),
                         Mind(LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb())),
                         recall="none", learn=False, organs=Organs(), tests=False, gate=PermissionGate.open_for(str(ws.root)))
    p.route = lambda name: ("other", Held(release, "a.py sets x"))
    orig = lead.chat

    def chat(messages, *a, **k):
        if any("still working as" in str(m.get("content")) for m in messages if m.get("role") == "tool") and \
                any(m.get("role") == "tool" and "x = 1" in str(m.get("content")) for m in messages):
            release.set()                                       # the helper finishes only after the lead moved on
        return orig(messages, *a, **k)
    lead.chat = chat
    p.run()
    flat = "\n".join(str(m.get("content")) for m in lead.seen[-1])
    assert "explainer is still working as explainer-" in flat
    assert "a.py sets x" in flat


def test_a_failed_dependency_skips_what_needs_it(tmp_path):
    root = write(tmp_path / "w", {"a.txt": "a\n"}).root
    pool = SubagentPool(2)
    reader = AgentProfile("reader", "reader", "", ["read_file"])
    a, fa = pool.spawn("collect the facts", Broken(), _ctx(root), profile=reader)
    b, fb = pool.spawn("write them up", FakeCortex([reply("written")]), _ctx(root), profile=reader, after=[a.id])
    fb.result(30)
    assert a.state == "failed" and b.state == "skipped" and a.id in b.result
    assert [t["after"] for t in pool.graph()] == [[], [a.id]]


def test_a_broken_change_is_held_and_never_reaches_the_lead(tmp_path):
    proj = _repo(tmp_path, {"calc.py": "def f():\n    return 1\n"})
    pool = SubagentPool(2)
    writer = AgentProfile("writer", "writer", "", EDIT)
    agent = FakeCortex([reply("", [("write_file", {"path": "calc.py", "content": "def f(:\n    return 2\n"})]), reply("changed it")])
    run, fut = pool.spawn("fix calc", agent, _ctx(proj), profile=writer)
    fut.result(60)
    assert run.merge.startswith("held") and "syntax" in run.verified
    assert (proj / "calc.py").read_text(encoding="utf-8") == "def f():\n    return 1\n"


def test_a_good_change_is_checked_and_merged(tmp_path):
    proj = _repo(tmp_path, {"calc.py": "def f():\n    return 1\n"})
    pool = SubagentPool(2)
    writer = AgentProfile("writer", "writer", "", EDIT)
    agent = FakeCortex([reply("", [("write_file", {"path": "calc.py", "content": "def f():\n    return 2\n"})]), reply("ok")])
    run, fut = pool.spawn("fix calc", agent, _ctx(proj), profile=writer)
    fut.result(60)
    assert run.merge.startswith("merged") and (proj / "calc.py").read_text(encoding="utf-8").endswith("return 2\n")


def test_a_conflicting_change_is_redone_on_the_lead_s_current_files(tmp_path):
    proj = _repo(tmp_path, {"n.txt": "one\n"})
    pool = SubagentPool(2)
    writer = AgentProfile("writer", "writer", "", EDIT)
    hold = threading.Event()

    class Slow(Cortex):
        """Writes 'three', but only after the other agent's 'two' has landed; the redo sees 'two' and appends."""

        def __init__(self):
            super().__init__()
            self.calls = 0

        @property
        def model_id(self):
            return "slow"

        def chat(self, messages, tools=None, max_tokens=None, temperature=None):
            self.calls += 1
            if messages[-1]["role"] == "tool":
                return reply("ok")
            hold.wait(30)
            redo = "could not be merged" in messages[1]["content"]
            return reply("", [("write_file", {"path": "n.txt", "content": "two\nthree\n" if redo else "three\n"})])

    first, f1 = pool.spawn("set n to two", FakeCortex([reply("", [("write_file", {"path": "n.txt", "content": "two\n"})]), reply("ok")]),
                           _ctx(proj), profile=writer)
    second, f2 = pool.spawn("set n to three", Slow(), _ctx(proj), profile=writer)
    f1.result(60)
    hold.set()
    f2.result(60)
    assert first.merge.startswith("merged")
    assert second.redo == 1 and second.merge.startswith("merged")
    assert (proj / "n.txt").read_text(encoding="utf-8") == "two\nthree\n"


def test_the_record_ranks_agents_for_a_kind_of_job(tmp_path):
    rec = Record(str(tmp_path / "r.json"))
    rec.add("tester", "write tests for calc", True)
    rec.add("tester", "write tests for io", True)
    rec.add("docs", "write tests for calc", False)
    assert kind_of("Please write tests") == "write"
    assert rec.rate("tester", "write more tests") == (2, 2) and rec.rate("docs", "write x") == (0, 1)
    assert Record(str(tmp_path / "r.json")).rate("tester") == (2, 2)     # it survives a restart


def test_bundled_cactus_files_are_used_and_never_downloaded(tmp_path, monkeypatch):
    from herzian.models import bundled as Bm
    (tmp_path / "cactus").mkdir()
    (tmp_path / "cactus" / Bm.CACTUS_LIB).write_bytes(b"x")
    (tmp_path / "cactus" / Bm.NEEDLE).write_bytes(b"x")
    monkeypatch.setattr(Bm, "BUNDLED_DIR", str(tmp_path))
    monkeypatch.delenv("CACTUS_LIB_PATH", raising=False)
    monkeypatch.delenv("CACTUS_NEEDLE_WEIGHTS", raising=False)
    assert Bm.use_bundled_cactus()
    import os
    assert os.environ["CACTUS_LIB_PATH"].endswith(Bm.CACTUS_LIB) and os.environ["CACTUS_NEEDLE_WEIGHTS"].endswith(Bm.NEEDLE)
    assert os.environ["CACTUS_TELEMETRY"] == "0"


def test_the_specialist_servers_start_on_the_cpu_from_the_bundle(tmp_path, monkeypatch):
    from herzian.models import bundled as Bm
    from tools.specialist_server import EMBED_MODEL, SPECIALIST_MODEL
    for n in (SPECIALIST_MODEL, EMBED_MODEL):
        (tmp_path / n).write_bytes(b"x")
    exe = tmp_path / "llama-server.exe"
    exe.write_bytes(b"x")
    monkeypatch.setattr(Bm, "BUNDLED_DIR", str(tmp_path))
    monkeypatch.setattr(Bm, "_answers", lambda h, p: False)
    monkeypatch.setattr(Bm, "user_models_dir", lambda: str(tmp_path / "mine"))   # not the live models folder
    monkeypatch.setattr(Bm, "MODELS_DIR", str(tmp_path / "repo"))
    plan = dict(Bm.SpecialistServers([str(exe)]).plan())
    assert set(plan) == {"chat", "embed"}
    assert plan["chat"][plan["chat"].index("-ngl") + 1] == "0" and "--embedding" in plan["embed"]
