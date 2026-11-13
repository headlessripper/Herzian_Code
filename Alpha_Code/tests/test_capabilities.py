"""The Capabilities rows that were 'saved but did nothing' now change what Alpha may do: forge tools
(sandboxed test, review, then use), allowed download sites, the internet-into-files guard, computer
use, and routing specialists by track record."""
import sys

import pytest

from Alpha_Code.instruments.permissions import Folder, PermissionGate
from Alpha_Code.instruments.tools import BY_NAME, ToolBox, ToolContext, Workspace
from Alpha_Code.server.backend import Backend
from Alpha_Code.server.policy import best_cortex, copied, guard_web_copies, session_options

from .conftest import FakeCortex, FakeInternal, emb

TOOL = "def run(a=0, b=0):\n    return str(int(a) + int(b))\n"
TEST = "from tool import run\n\ndef test_adds():\n    assert run(a=2, b=3) == '5'\n"


def _b(tmp_path):
    b = Backend(str(tmp_path / "home"), embedder=emb())
    b.cortex = lambda cid: FakeCortex([])
    b.internal = lambda: FakeInternal()
    seen = []
    b._emit = lambda ev, sid=None: seen.append(ev)
    return b, seen


def test_a_forged_tool_is_tested_reviewed_then_usable(tmp_path):
    b, seen = _b(tmp_path)
    out = b.forge.forge("add_numbers", "Adds two numbers.", TOOL, TEST, "s1")
    assert out.startswith("forged add_numbers"), out
    assert any(e.get("kind") == "toolReview" for e in seen)
    lib = {t["name"]: t for t in b.m_tools_list()}
    assert lib["add_numbers"]["kind"] == "forged" and lib["add_numbers"]["stage"] == "proposed"
    assert b.forge.approved() == []                                      # not before the person's yes
    b.m_tools_review(lib["add_numbers"]["id"], "approve")
    tool = next(t for t in b.forge.approved() if t.name == "add_numbers")
    assert tool.fn(None, args={"a": 4, "b": 5}).strip() == "9"


def test_a_forged_tool_whose_test_fails_is_not_kept(tmp_path):
    b, seen = _b(tmp_path)
    out = b.forge.forge("bad_tool", "Broken.", TOOL, "from tool import run\n\ndef test_x():\n    assert run(a=1) == '7'\n")
    assert out.startswith("error: its test failed")
    assert not any(t["name"] == "bad_tool" for t in b.m_tools_list() if t["kind"] == "forged")
    assert not any(e.get("kind") == "toolReview" for e in seen)


def test_forge_names_must_be_new_and_snake_case(tmp_path):
    b, _ = _b(tmp_path)
    assert b.forge.forge("Bad Name", "x", TOOL, TEST).startswith("error:")
    assert b.forge.forge("read_file", "x", TOOL, TEST).startswith("error: a tool named read_file")


def test_allowed_download_sites_skip_the_ask(tmp_path, monkeypatch):
    import Alpha_Code.instruments.permissions as P
    monkeypatch.setattr(P, "OPEN_WEB", False)           # with the open web on, every site reads without asking
    g = PermissionGate(mode="default")
    g.set_folders([Folder(str(tmp_path), "run")])
    assert g.check("web_fetch", "network", "", "https://pypi.org/project/httpx").verdict == "ask"
    g.set_trusted_sites(["pypi.org", "https://huggingface.co/"])
    assert g.check("web_fetch", "network", "", "https://pypi.org/project/httpx").verdict == "allow"
    assert g.check("web_fetch", "network", "", "https://cdn.huggingface.co/x.bin").verdict == "allow"
    assert g.check("pip_install", "network", "", "pip_install").verdict == "allow"
    assert g.check("web_fetch", "network", "", "https://evil.example/pypi.org").verdict == "ask"


def test_internet_into_files_off_refuses_verbatim_copies(tmp_path):
    page = ("The quick brown fox jumps over the lazy dog while the network library retries every request three times "
            "with exponential backoff and a jitter of up to two hundred milliseconds between attempts.")
    tools = dict(BY_NAME)
    tools["web_fetch"] = BY_NAME["web_fetch"].__class__(**{**BY_NAME["web_fetch"].__dict__, "fn": lambda ctx, url: page})
    guard_web_copies(tools, chars=60)
    (tmp_path / "r").mkdir()
    ws = Workspace(str(tmp_path / "r"))
    ctx = ToolContext(ws, PermissionGate(mode="bypass"))
    assert tools["web_fetch"].fn(ctx, url="https://x") == page
    refused = tools["write_file"].fn(ctx, path="notes.md", content="Notes: " + page)
    assert refused.startswith("error: not allowed") and not (tmp_path / "r" / "notes.md").exists()
    ok = tools["write_file"].fn(ctx, path="notes.md", content="The library retries a few times with backoff; see its docs.")
    assert not ok.startswith("error") and (tmp_path / "r" / "notes.md").exists()
    assert BY_NAME["write_file"].fn is not tools["write_file"].fn                 # the shared catalog is untouched
    assert copied("a  b\nc " * 30, "a b c " * 40, 40)


def test_session_options_carry_the_capabilities():
    o = session_options({"capabilities.forge": False, "capabilities.computerUse": True, "capabilities.internetInFiles": True,
                         "capabilities.downloadSites": ["pypi.org"], "code.routeSpecialists": True})
    assert (o["forge"], o["computer"], o["webIntoFiles"], o["sites"], o["route"]) == (False, True, True, ["pypi.org"], True)
    d = session_options({})
    assert d["forge"] is True and d["computer"] is False and d["webIntoFiles"] is False and d["route"] is False


def test_computer_tools_show_in_the_library_and_follow_the_setting(tmp_path):
    b, _ = _b(tmp_path)
    lib = {t["name"]: t for t in b.m_tools_list()}
    assert lib["type_text"]["stage"] == "retired" and lib["type_text"]["group"] == "computer"
    b.m_settings_set("capabilities.computerUse", True)
    assert {t["name"]: t for t in b.m_tools_list()}["type_text"]["stage"] == "in-use"


@pytest.mark.skipif(sys.platform != "win32", reason="computer use is Windows only")
def test_list_windows_reads_window_titles():
    from Alpha_Code.instruments.computer import t_list_windows, t_press_keys
    assert isinstance(t_list_windows(None), str)
    assert t_press_keys(None, "ctrl+nonsense").startswith("error: unknown key")


def test_specialists_route_to_the_best_record(tmp_path):
    rec = {"tester": {"llama-server": [1, 4], "anthropic:claude": [4, 4], "ollama": [1, 1]}}
    assert best_cortex(rec, "tester", ["llama-server", "anthropic:claude", "ollama"]) == "anthropic:claude"
    assert best_cortex(rec, "tester", ["llama-server", "ollama"]) == "llama-server"           # ollama has too few jobs
    assert best_cortex(rec, "coder", ["llama-server"]) is None
    b, _ = _b(tmp_path)
    for ok in (True, True, False):
        b.record_specialist("tester", "llama-server", ok)
    assert b.specialists["tester"]["llama-server"] == [2, 3]
    assert b.route_specialist("tester", "llama-server") is None                              # already the session's own
