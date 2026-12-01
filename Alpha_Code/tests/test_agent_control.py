"""Alpha drives its agents from the cortex: deploy one and keep working, check on it, wait for it, stop it."""
from Alpha_Code.core.process import Mind, ObjectiveProcess, Organs
from Alpha_Code.organs.memory import EpisodeStore
from Alpha_Code.organs.plasticity import LessonStore

from .conftest import FakeCortex, FakeInternal, emb, reply, write
from Alpha_Code.instruments.permissions import PermissionGate


def _proc(tmp_path, script):
    ws = write(tmp_path / "repo", {"a.py": "x = 1\n"})
    f = FakeCortex(script)
    p = ObjectiveProcess("Find the bug", ws, f, FakeInternal(),
                         Mind(LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb())),
                         recall="none", learn=False, organs=Organs(), tests=False,
                         gate=PermissionGate.open_for(str(ws.root)))
    return p, f


def _tool_out(seen, name):
    return [str(m.get("content")) for m in seen if m.get("role") == "tool" and m.get("name", name) == name]


def test_alpha_deploys_an_agent_without_waiting_then_waits_for_its_report(tmp_path):
    # Alpha: deploy the explorer, check status, wait for it, then finish. The explorer itself answers at once.
    p, f = _proc(tmp_path, [
        reply("", [("deploy_agent", {"agent": "explainer", "objective": "find where x is set"})]),
        reply("", [("agent_status", {})]),
        reply("", [("wait_agent", {"id": "", "seconds": 30})]),
        reply("done"),
    ])
    agent = FakeCortex([reply("x is set in a.py line 1")])          # the explainer thinks with its own (routed) cortex
    p.route = lambda name: ("other", agent)
    p.run()
    flat = "\n".join(str(m.get("content")) for m in f.seen[-1])
    assert "deployed explainer-" in flat
    assert "x is set in a.py line 1" in flat


def test_stop_agent_and_unknown_agents_say_so(tmp_path):
    p, f = _proc(tmp_path, [reply("", [("stop_agent", {"id": "nope"})]), reply("", [("deploy_agent", {"agent": "ghost", "objective": "x"})]), reply("ok")])
    p.run()
    flat = "\n".join(str(m.get("content")) for m in f.seen[-1])
    assert "no agent run nope" in flat and "no agent ghost" in flat
