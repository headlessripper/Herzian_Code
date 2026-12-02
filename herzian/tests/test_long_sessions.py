"""Long sessions (P2): a job saves its place, resumes after a pause, a restart or with another model, and rolls
over to a fresh context when it has outgrown its window again and again."""
from herzian.core import checkpoint as K
from herzian.core.process import Mind, ObjectiveProcess, Organs
from herzian.instruments.permissions import PermissionGate
from herzian.instruments.tools import Workspace
from herzian.organs.memory import EpisodeStore
from herzian.organs.plasticity import LessonStore

from .conftest import FakeCortex, FakeInternal, emb, reply, write

REPO = {"calc.py": "def add(a, b):\n    return a + b\n",
        "tests/test_calc.py": "from calc import add\n\n\ndef test_add():\n    assert add(2, 2) == 4\n"}


class Named(FakeCortex):
    def __init__(self, script, name):
        super().__init__(script)
        self._name = name

    @property
    def model_id(self):
        return self._name


def _proc(tmp_path, cortex, statement="work on calc", **kw):
    ws = Workspace(str(tmp_path / "repo")) if (tmp_path / "repo").exists() else write(tmp_path / "repo", REPO)
    mind = Mind(LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb()))
    return ObjectiveProcess(statement, ws, cortex, FakeInternal(), mind, recall="none", learn=False,
                            organs=Organs.plasticity_only(), verify="auto", auto_continue=True,
                            gate=PermissionGate.open_for(str(ws.root)), **kw)


# ---- the portable form ------------------------------------------------------------------------------------------------
def test_checkpoints_drop_images_cut_big_output_and_keep_calls_paired():
    msgs = [{"role": "system", "content": "sys"},
            {"role": "user", "content": [{"type": "text", "text": "look"}, {"type": "image_url", "image_url": {"url": "data:..."}}]},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "x" * (int(K.CHECKPOINT_TOOL_CHARS) + 50)}]
    p = K.portable(msgs)
    assert p[1]["content"] == "look\n[an image was shown here]"
    assert p[2]["tool_calls"][0]["id"] == "c1" and p[3]["tool_call_id"] == "c1"
    assert "cut in the checkpoint: 50 more" in p[3]["content"]
    many = [{"role": "system", "content": "s"}] + [m for _ in range(10) for m in msgs[2:]]
    t = K.trim(many, 5)
    assert t[0]["role"] == "system" and t[1]["role"] == "assistant" and len(t) <= 5


def test_checkpoints_are_kept_per_session_and_expire(tmp_path, monkeypatch):
    cps = K.Checkpoints(str(tmp_path / "cp"))
    cps.save("s1", {"messages": [{"role": "user", "content": "hi"}], "steps": 2})
    assert cps.load("s1")["steps"] == 2 and cps.load("s2") is None
    monkeypatch.setattr(K, "CHECKPOINT_TTL_DAYS", -1.0)
    assert cps.load("s1") is None
    cps.clear("s1")
    cps.clear("s1")


# ---- a job saves its place --------------------------------------------------------------------------------------------
def test_a_job_checkpoints_as_it_works_and_when_it_stops(tmp_path):
    saved = []
    loop = [reply("", [("list_files", {})]) for _ in range(7)]
    p = _proc(tmp_path, Named(loop, "qwen"), max_steps=7, checkpoint=saved.append)
    r = p.run()
    assert r.halt.startswith("step limit reached")
    assert [s["steps"] for s in saved][:2] == [3, 6] and saved[-1]["steps"] == 7
    last = saved[-1]
    assert last["model"] == "qwen" and last["statement"] == "work on calc"
    assert any(m["role"] == "tool" for m in last["messages"])


# ---- and resumes from it ------------------------------------------------------------------------------------------------
def test_a_resumed_job_continues_the_saved_conversation_with_another_model(tmp_path):
    cps = K.Checkpoints(str(tmp_path / "cp"))
    first = _proc(tmp_path, Named([reply("", [("read_file", {"path": "calc.py"})]) for _ in range(3)], "qwen"),
                  max_steps=3, checkpoint=lambda d: cps.save("s1", d))
    first.run()
    cp = cps.load("s1")
    other = Named([reply("Finished: add is correct.")], "llama")
    again = _proc(tmp_path, other, statement="carry on",
                  resume={"cp": cp, "why": "after Herzian Code restarted", "unconfirmed": ["write calc.py"]})
    again.run()
    sent = other.seen[0]
    assert sent[0]["role"] == "system" and any(m["role"] == "tool" and "def add" in m["content"] for m in sent)
    note = next(m["content"] for m in sent if m["role"] == "user" and "Resumed this job" in str(m["content"]))
    assert "after Herzian Code restarted" in note and "begun by qwen; you are llama" in note and "write calc.py" in note
    assert sent[-1] == {"role": "user", "content": "carry on"}             # the new message comes after the note


def test_resuming_with_the_same_statement_adds_no_duplicate_message(tmp_path):
    cp = {"messages": [{"role": "system", "content": "old"}, {"role": "user", "content": "work on calc"},
                       {"role": "assistant", "content": "", "tool_calls": [{"id": "x", "type": "function",
                                                                            "function": {"name": "list_files", "arguments": "{}"}}]}],
          "steps": 4, "model": "fake", "statement": "work on calc"}
    f = FakeCortex([reply("done")])
    _proc(tmp_path, f, resume={"cp": cp, "why": "after a pause"}).run()
    sent = f.seen[0]
    assert sent[0]["content"] != "old" and sum(1 for m in sent if m.get("content") == "work on calc") == 1
    assert "tool_calls" not in sent[2] and "begun by" not in sent[-1]["content"]    # calls without results are dropped


# ---- rollover ---------------------------------------------------------------------------------------------------------
def test_a_job_compacted_again_and_again_rolls_over_to_a_fresh_context(tmp_path, monkeypatch):
    monkeypatch.setattr(K, "ROLLOVER_AFTER", 1)
    import herzian.core.process as P
    monkeypatch.setattr(P, "ROLLOVER_AFTER", 1)
    saved = []
    f = Named([reply("", [("list_files", {})]), reply("", [("list_files", {})]), reply("done")], "m")
    p = _proc(tmp_path, f, checkpoint=saved.append)
    real_fit = p.keeper.fit

    def fit(msgs, progress):
        real_fit(msgs, progress)
        if len(msgs) > 3:
            p.keeper.compactions += 1                    # as if the window had filled
    p.keeper.fit = fit
    p.run()
    assert p.rollovers >= 1
    rolled = next(s for s in f.seen if any("Fresh context #1" in str(m.get("content")) for m in s))
    assert rolled[0]["role"] == "system" and rolled[1]["content"] == "work on calc" and len(rolled) == 3
    assert any(len(s["messages"]) > 3 for s in saved)     # the long conversation was saved before the rollover


# ---- the session around it ------------------------------------------------------------------------------------------
def test_a_session_interrupted_by_a_restart_resumes_instead_of_failing(tmp_path):
    from herzian.server.backend import Backend
    b = Backend(str(tmp_path / "home"), embedder=emb())
    loop = [reply("", [("list_files", {})]) for _ in range(4)]
    b.cortex = lambda cid: Named(loop, "qwen")
    b.internal = lambda: FakeInternal()
    write(tmp_path / "proj", REPO)
    b.m_settings_set("code.budgets", ["3 steps"])
    sid = b.m_session_create("Fix calc.py so add also handles floats", str(tmp_path / "proj"), "llama-server", "bypass")["id"]
    b.sessions[sid].thread.join(120)
    assert b.sessions[sid].status == "idle", (b.sessions[sid].status, b.sessions[sid].detail)
    assert b.checkpoints.load(sid) is not None                  # paused, so its place is kept
    s = b.sessions[sid]
    d = s.to_dict()
    d["status"] = "running"                                     # as if Herzian stopped mid-run
    from herzian.server.session import Session
    back = Session.from_dict(b, d)
    assert back.status == "idle" and back.detail.startswith("interrupted: resumes from step")
    assert "saved my place" in back.turns[-1]["text"] and back._resume_why == "after Herzian Code restarted"
