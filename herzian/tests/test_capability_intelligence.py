"""Herzian Capability Intelligence (instruments/capabilities.py): the model never takes the limits of its tool list
for the limits of Herzian. One test per acceptance case: what is exposed versus what exists, finding and loading a
hidden tool, MCP tools connected and not, vision for a model that cannot see, permissions, the Forge, a search that
finds nothing, a small context window, and a tool that fails."""
import json

from herzian.core.shortlist import shortlist
from herzian.instruments.capabilities import Capability, CapabilityIntelligence, intents
from herzian.instruments.cortex import ToolCall
from herzian.instruments.permissions import Folder, PermissionGate
from herzian.instruments.tools import ToolBox, ToolContext, Workspace, Tool
from herzian.server.session import CONVERSE_TOOLS


def _box(tmp_path, mode="default", extra=None, allowed=None):
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    gate = PermissionGate(mode=mode)
    gate.set_folders([Folder(str(repo), "run")])
    return ToolBox(ToolContext(Workspace(str(repo)), gate, lambda req: "once"), allowed=allowed, extra=extra)


def _call(box, tool, **args):
    return box.dispatch(ToolCall("1", tool, args))


def _mcp(name, desc):
    return Tool(name, desc, {"title": {"type": "string"}}, ["title"], "network", lambda ctx, **a: f"done {a}", "mcp")


def test_exposed_and_registered_are_told_apart(tmp_path):
    box = _box(tmp_path)
    shortlist(box, "fix the failing test", 11)
    hci = box.capabilities()
    c = hci.counts()
    assert c["exposed"] == len([n for n in box.loaded if n not in ("capability_search", "capability", "call_tool")])
    assert c["registered"] > 80 and c["available"] > 60
    spec = next(s for s in box.specs() if s["function"]["name"] == "capability_search")
    assert f"{c['exposed']} of the" in spec["function"]["description"] and "shortlist" in spec["function"]["description"]
    assert "Never say Herzian has only the tools you can see" in hci.contract()


def test_a_hidden_filesystem_capability_is_found_and_loaded(tmp_path):
    box = _box(tmp_path)
    shortlist(box, "say hello", 6)
    assert "largest_files" not in box.loaded
    out = json.loads(_call(box, "capability_search", need="find the biggest files taking up disk space"))
    assert "largest_files" in out["loadedNow"] and "largest_files" in box.loaded
    assert any(m["name"] == "largest_files" and m["state"] in ("exposed", "available") for m in out["matches"])
    # and it runs straight away
    assert not _call(box, "largest_files").startswith("error: unknown tool")


def test_a_connected_mcp_tool_is_found_and_exposed(tmp_path):
    box = _box(tmp_path, extra=[_mcp("github__create_issue", "Open a new issue in a GitHub repository")])
    out = json.loads(_call(box, "capability_search", need="open an issue on github about the crash"))
    assert "github__create_issue" in out["loadedNow"]
    row = next(m for m in out["matches"] if m["name"] == "github__create_issue")
    assert row["provider"] == "mcp:github"


def test_a_disconnected_mcp_server_is_unavailable_not_missing(tmp_path):
    box = _box(tmp_path)
    asked = []
    box.hci = CapabilityIntelligence(box, lambda: [Capability("mcp:slack", "MCP server slack", "post messages to Slack channels",
                                                              "mcp:slack", "MCP", "provider", "", "disconnected", "failed to start")],
                                     lambda cap, why: asked.append(cap.id) or f"{cap.id} reconnected")
    out = json.loads(_call(box, "capability_search", need="post a message to slack"))
    slack = next(m for m in out["matches"] if m["name"] == "mcp:slack")
    assert slack["state"] == "disconnected" and "failed to start" in slack["why"]
    assert _call(box, "capability", action="request", name="mcp:slack") == "mcp:slack reconnected" and asked == ["mcp:slack"]


def test_a_model_that_cannot_see_gets_the_vision_specialist_without_asking(tmp_path):
    box = _box(tmp_path)
    box.loaded = [n for n in box.loaded if n != "describe_image"]
    box.hci = CapabilityIntelligence(box, lambda: [Capability("specialist:vision", "vision specialist", "sees images",
                                                              "specialist", "vision", "specialist", "describe_image")],
                                     blind=True)
    note = box.hci.resolve("what is wrong in this screenshot?", [str(tmp_path / "shot.png")])
    assert "describe_image" in box.loaded and "cannot see images" in note
    # a vision specialist still downloading is said, not guessed around
    box2 = _box(tmp_path)
    box2.loaded = [n for n in box2.loaded if n != "describe_image"]
    box2.hci = CapabilityIntelligence(box2, lambda: [Capability("specialist:vision", "vision specialist", "sees images", "specialist",
                                                                "vision", "specialist", "describe_image", "loading", "its model is downloading")],
                                      blind=True)
    assert "downloading" in box2.hci.resolve("describe this", [str(tmp_path / "a.jpg")]) and "describe_image" not in box2.loaded


def test_a_capability_that_needs_permission_says_so(tmp_path):
    box = _box(tmp_path, mode="plan")
    row = next(r for r in box.capabilities().index() if r.id == "write_file")
    assert row.state == "held back" and "plan mode" in row.reason
    assert "write_file" not in box.capabilities().expose(["write_file"])
    talk = _box(tmp_path, allowed=list(CONVERSE_TOOLS))
    assert "start_job" in _call(talk, "run_command", command="ls")              # held back, not "unknown"
    assert "start_job" in _call(talk, "capability", action="request", name="run_command")


def test_creating_a_missing_tool_goes_through_the_forge(tmp_path):
    forge = Tool("forge_tool", "Make a new tool when none fits", {}, [], "run", lambda ctx, **a: "", "forged")
    compose = Tool("compose_tool", "Chain existing tools into a new one", {}, [], "read", lambda ctx, **a: "", "forged")
    box = _box(tmp_path, extra=[forge, compose])
    out = json.loads(_call(box, "capability", action="create", name="extract component dimensions from a STEP CAD file"))
    assert set(out["loadedNow"]) >= {"forge_tool", "compose_tool"}
    assert any("compose_tool" in s for s in out["steps"]) and any("reviews" in s for s in out["steps"])
    off = json.loads(_call(_box(tmp_path), "capability", action="create", name="extract dimensions from CAD"))
    assert "Forge is off" in off["forge"]


def test_a_search_that_finds_nothing_offers_the_other_ways(tmp_path):
    box = _box(tmp_path)
    out = json.loads(_call(box, "capability_search", need="qwxz zzyq"))
    assert out["matches"] == [] and "deploy_agent" in out["next"] and "create" in out["next"] and "'all'" in out["next"]


def test_a_small_window_discovers_without_loading_the_catalog(tmp_path):
    box = _box(tmp_path)
    keep = shortlist(box, "profile why the build is slow", 4)
    assert len(keep) <= 4 and "capability_search" in keep and "call_tool" in keep
    before = list(box.loaded)
    cat = _call(box, "capability_search", need="all")
    assert box.loaded == before and "exposed to you now" in cat and "git" in cat
    # and through call_tool, for a model that only uses that
    assert "loadedNow" in _call(box, "call_tool", name="capability_search", arguments={"need": "show git history of a file"})


def test_a_loaded_tool_that_fails_reports_the_real_failure(tmp_path):
    def boom(ctx, **a):
        raise RuntimeError("the device is busy")
    box = _box(tmp_path, extra=[Tool("flaky_scan", "Scan the device", {}, [], "read", boom, "alpha")])
    _call(box, "capability", action="load", name="flaky_scan")
    out = _call(box, "flaky_scan")
    assert "the device is busy" in out


def test_an_unknown_tool_points_to_discovery():
    assert intents("render the blender scene") == ["3d"]
    assert "vision" in intents("look at this screenshot") and "web" in intents("check https://example.com")


def test_inspect_tells_arguments_needs_and_companions(tmp_path):
    box = _box(tmp_path)
    rows = json.loads(_call(box, "capability", action="inspect", name="git_commit"))
    assert rows[0]["needs"] == "editing files" and "message" in rows[0]["arguments"] and "git_add" in rows[0]["usedWith"]
    st = json.loads(_call(box, "capability", action="status"))
    assert st["counts"]["registered"] > 80


def test_every_model_family_reaches_discovery(tmp_path):
    """gpt-oss (harmony), Qwen (<tool_call>) and Llama-style bare JSON all reach capability_search the same way."""
    from herzian.instruments.cortex import text_tool_calls
    need = '{"need": "show the git history of a file"}'
    for written in (f"<|start|>assistant<|channel|>commentary to=functions.capability_search <|constrain|>json<|message|>{need}<|call|>",
                    f'<tool_call>{{"name": "capability_search", "arguments": {need}}}</tool_call>',
                    f'{{"name": "capability_search", "arguments": {need}}}'):
        _, calls = text_tool_calls(written)
        assert [c.name for c in calls] == ["capability_search"], written
        box = _box(tmp_path)
        out = json.loads(box.dispatch(calls[0]))
        assert "git_log" in out["loadedNow"] or any(m["name"] == "git_log" for m in out["matches"])
    # the earlier name still works for a model that learned it
    assert "loadedNow" in _call(_box(tmp_path), "tool_search", query="run the python tests")


def test_plugins_their_skills_and_mcp_servers_are_capabilities(tmp_path):
    box = _box(tmp_path)
    box.hci = CapabilityIntelligence(box, lambda: [
        Capability("plugin:github", "plugin GitHub", "Work with GitHub. Brings 1 skills, 1 servers.", "plugin:github", "plugins", "provider", "",
                   "disabled", "installed but turned off in Settings > Customize > Plugins"),
        Capability("skill:pr-review", "pr-review", "review a pull request against the team checklist", "plugin:github", "skills", "skill", "use_skill"),
        Capability("mcp:linear", "MCP server linear", "4 tools (from plugin linear): create_issue", "mcp:linear", "MCP", "provider", "",
                   "disconnected", "failed to start"),
    ])
    out = json.loads(_call(box, "capability_search", need="review this pull request"))
    skill = next(m for m in out["matches"] if m["name"] == "skill:pr-review")
    assert skill["use"] == "use_skill(name='pr-review')" and skill["from"] == "plugin:github" and "use_skill" in box.loaded
    out = json.loads(_call(box, "capability_search", need="which plugins and mcp integrations do I have"))
    names = {m["name"]: m for m in out["matches"]}
    assert names["plugin:github"]["state"] == "disabled" and "Customize > Plugins" in names["plugin:github"]["why"]
    assert names["mcp:linear"]["state"] == "disconnected"
    cat = _call(box, "capability_search", need="all")
    assert "Skills (use_skill)" in cat and "plugin GitHub" in cat and "MCP server linear" in cat


def test_a_tool_whose_model_is_missing_is_not_offered_as_ready(tmp_path):
    box = _box(tmp_path)
    box.hci = CapabilityIntelligence(box, lambda: [Capability("transcribe_audio", "speech recognition", "speech to text", "specialist",
                                                              "audio", "specialist", "transcribe_audio", "not installed",
                                                              "the speech model is not downloaded (Settings > Voice)")])
    note = box.hci.resolve("transcribe this meeting", [str(tmp_path / "meeting.mp3")])
    assert "transcribe_audio" not in box.loaded and "not downloaded" in note
