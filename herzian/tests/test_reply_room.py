"""Replies get all the room the window has, a reply cut off mid tool call is retried with more room, and a job
always has its agents to hand."""
from herzian.core.context import ContextKeeper
from herzian.core.shortlist import shortlist
from herzian.instruments.cortex import CortexReply, ToolCall, Usage
from herzian.instruments.permissions import PermissionGate
from herzian.instruments.tools import CORE, ToolBox, ToolContext

from .conftest import reply, write
from .test_p0 import REPO, _proc


def test_a_reply_gets_the_free_room_not_a_fixed_cap():
    k = ContextKeeper(32768)
    msgs = [{"role": "system", "content": "x" * 3500}]            # ~1000 tokens used
    assert k.reply_budget(msgs, 0) == 16384                       # 0 = up to the reply cap
    assert k.reply_budget(msgs, 40000) > 30000                    # a bigger ask gets what is free
    full = [{"role": "system", "content": "x" * int(32700 * 3.5)}]
    # a nearly full window never gets a reply bigger than the room left (the provider would refuse the call);
    # the job compacts first because the window is cramped
    assert k.reply_budget(full, 0) <= max(1, k.window - k.estimate(full) - 64)
    assert k.cramped(full)


def test_the_window_compacts_early_enough_to_leave_room_for_a_reply():
    k = ContextKeeper(16384)
    assert k.reserve() == 16384 // 3
    msgs = [{"role": "system", "content": "x" * int(9000 * 3.5)}]
    assert k.needs_compact(msgs)


def test_a_tool_call_cut_off_is_retried_with_more_room_not_handed_back(tmp_path):
    cut = CortexReply("", [ToolCall("c0", "write_file", {}, "arguments are not valid JSON: Unterminated string")],
                      Usage(10, 10, 1), cut=True)
    whole = reply("", [("write_file", {"path": "big.txt", "content": "all of it"})])
    p, f, ws = _proc(tmp_path, [cut, whole, reply("done")])
    p.run()
    assert (ws.root / "big.txt").read_text() == "all of it"
    said = "\n".join(str(m.get("content")) for s in f.seen for m in s if m.get("role") == "tool")
    assert "cut off" not in said and "not valid JSON" not in said


def test_agents_are_always_offered_and_the_job_knows_its_team(tmp_path):
    assert "deploy_agent" in CORE and "wait_agent" in CORE
    ws = write(tmp_path / "r", REPO)
    box = ToolBox(ToolContext(ws, PermissionGate.open_for(str(ws.root))))
    keep = shortlist(box, "fix the add function in calc.py", max_tools=16)
    assert "deploy_agent" in keep and "wait_agent" in keep and "capability_search" in keep
    p, f, _ = _proc(tmp_path / "j", [reply("done")])
    p.run()
    system = f.seen[0][0]["content"]
    assert "Your team" in system and "- reviewer:" in system and "deploy_agent" in system


def test_ensure_fit_shrinks_a_whole_file_passed_to_a_tool():
    import json
    k = ContextKeeper(4096)
    big = json.dumps({"path": "big.py", "content": "x = 1\n" * 4000})
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "write it"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function",
                                                                "function": {"name": "write_file", "arguments": big}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "wrote big.py"}]
    k.ensure_fit(msgs)
    assert k.window - k.estimate(msgs) - 64 >= 1024
    assert "the file holds them now" in msgs[2]["tool_calls"][0]["function"]["arguments"]
