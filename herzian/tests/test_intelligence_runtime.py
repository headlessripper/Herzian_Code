"""The harness intelligence runtime, piece by piece: specialist slots, multimodal pairing, artifacts, guaranteed context
fit, progress, unified memory, the tool fabric, engine updates, the multi-root workspace, permissions outside it, the
stateful router, the Forge, agent contracts, skills, Needle intent-to-call and the autonomy nudge."""
import os
import threading
import time

import pytest

from herzian.core.artifacts import ArtifactStore, inline_budget
from herzian.core.context import ContextKeeper
from herzian.core.memory_runtime import MemoryRuntime
from herzian.core.progress import ProgressEngine
from herzian.core.skills import SkillCard, SkillEngine
from herzian.instruments.permissions import PermissionGate
from herzian.instruments.tools import BY_NAME, ToolBox, ToolCall, ToolContext
from herzian.instruments.workspace import OutsideWorkspace, Workspace
from herzian.server.engine_update import build_of, pick_asset, supported


# ---- specialists ------------------------------------------------------------------------------------
def test_resource_slots_serialize_a_one_slot_specialist():
    from herzian.models.specialist_deps import ResourceScheduler
    r = ResourceScheduler("vision=1,*=3")
    assert r.acquire("vision", timeout=0) and not r.acquire("vision", timeout=0)
    got = []
    t = threading.Thread(target=lambda: got.append(r.acquire("vision", timeout=2)))
    t.start()
    time.sleep(0.1)
    r.release("vision")
    t.join()
    assert got == [True] and r.status()["vision"]["busy"] == 1
    r.release("vision")
    assert all(r.acquire("other", timeout=0) for _ in range(3)) and not r.acquire("other", timeout=0)


def test_a_projector_error_is_recognized_and_the_best_precision_chosen():
    from herzian.models.multimodal import choose_remote, needs_projector
    assert needs_projector("image input is not supported - hint: you may need to provide the mmproj")
    assert not needs_projector("context size exceeded")
    files = [{"file": "m-Q4.gguf"}, {"file": "mmproj-m-q8_0.gguf"}, {"file": "mmproj-m-f16.gguf"}]
    assert choose_remote(files, "m-Q4.gguf")["file"] == "mmproj-m-f16.gguf"
    assert choose_remote([{"file": "m-Q4.gguf"}], "m") is None


# ---- context and memory ----------------------------------------------------------------------------
def test_an_artifact_is_split_searched_and_read_in_parts(tmp_path):
    s = ArtifactStore(str(tmp_path))
    text = "".join(f"## Part {i}\n" + "filler " * 900 + "\n" for i in range(12)) + "## Secret\nthe key is 42\n"
    a = s.add("doc.md", text)
    assert len(a.parts) > 3
    assert "the key is 42" in s.search(a.id, "secret key")
    assert "Part 0" in s.read(a.id, 1) and s.read("nope").startswith("error")
    assert inline_budget(8192) < inline_budget(131072)


def test_ensure_fit_always_fits_even_one_huge_message(tmp_path):
    k = ContextKeeper(2048, str(tmp_path))
    msgs = [{"role": "system", "content": "s" * 20000}, {"role": "user", "content": "u" * 200000}]
    k.ensure_fit(msgs)
    assert k.estimate(msgs) < k.window and msgs[0]["role"] == "system"


def test_progress_serves_an_identical_read_and_escalates_on_no_progress():
    p = ProgressEngine()
    p.after("read_file", {"path": "a"}, "A", True)
    assert p.before("read_file", {"path": "a"}) is not None
    p.after("edit_file", {"path": "a"}, "ok", True)                      # a change: the read is stale now
    assert p.before("read_file", {"path": "a"}) is None
    levels = []
    for _ in range(60):
        p.after("grep", {"pattern": "x"}, "nothing", True, repeated=True)
        lv, _ = p.check()
        if lv:
            levels.append(lv)
    assert levels[0] == 1 and 2 in levels


def test_memory_runtime_fuses_sources_and_says_nothing_when_empty():
    class Proj:
        def recall(self, q, project):
            class R:
                text, kind, source = "the build uses uv", "fact", "told"
            return [R()]

    class Mind:
        project = Proj()
    m = MemoryRuntime(Mind(), None, "p")
    assert "uv" in m.answer("how do we build")
    assert MemoryRuntime(None, None, "p").answer("anything") in ("", "(nothing relevant)")


# ---- the tool fabric ---------------------------------------------------------------------------------
def _box(tmp_path, **kw):
    ws = Workspace(str(tmp_path / "repo"), **kw)
    return ToolBox(ToolContext(ws, gate=PermissionGate.open_for(str(ws.root)))), ws


def test_call_tool_reaches_unloaded_tools_and_suggests_near_names(tmp_path):
    box, ws = _box(tmp_path)
    (ws.root / "a.txt").write_text("hello", encoding="utf-8")
    box.loaded = ["call_tool"]
    out = box.dispatch(ToolCall("1", "call_tool", {"name": "read_file", "arguments": {"path": "a.txt"}}))
    assert "hello" in out
    out = box.dispatch(ToolCall("2", "call_tool", {"name": "read_fil", "arguments": {}}))
    assert "read_file" in out


def test_tool_discovery_uses_meaning_when_an_embedder_is_there(tmp_path):
    box, _ = _box(tmp_path)
    vec = lambda t: [1.0, 0.0] if ("screenshot" in t or "picture of the screen" in t) else [0.0, 1.0]
    box.embed = vec
    names = [t.name for t in box.search("a picture of the screen")]
    assert names and any("screenshot" in n for n in names[:3])


def test_engine_update_keeps_only_flags_the_build_knows():
    cmd = ["llama-server", "-m", "x.gguf", "--fit", "on", "--jinja", "--mmproj", "p.gguf"]
    out, dropped = supported(cmd, {"-m", "--jinja", "--mmproj"})
    assert out == ["llama-server", "-m", "x.gguf", "--jinja", "--mmproj", "p.gguf"] and dropped == ["--fit on"]
    assert build_of("version: 6123 (abc)") == 6123
    assets = [{"name": "llama-b6123-bin-win-cuda-12.4-x64.zip"}, {"name": "cudart-llama-bin-win-cuda-12.4-x64.zip"},
              {"name": "llama-b6123-bin-win-cpu-x64.zip"}]
    names = [a["name"] for a in pick_asset(assets, "cuda", windows=True)]
    assert names[0].endswith("bin-win-cuda-12.4-x64.zip") and any(n.startswith("cudart") for n in names)


# ---- workspace and permissions ---------------------------------------------------------------------
def test_a_multi_root_workspace_reaches_its_other_roots(tmp_path):
    other = tmp_path / "docs"
    other.mkdir()
    (other / "n.md").write_text("notes", encoding="utf-8")
    ws = Workspace(str(tmp_path / "repo"), [str(other)])
    assert ws.path("docs:n.md") == (other / "n.md").resolve()
    assert ws.path(str(other / "n.md")) == (other / "n.md").resolve()
    with pytest.raises(OutsideWorkspace):
        ws.path("../escape.txt")
    with pytest.raises(OutsideWorkspace):
        ws.path("docs:../../x")


def test_outside_the_allowed_folders_a_read_asks_and_always_grants_the_folder(tmp_path):
    g = PermissionGate.open_for(str(tmp_path / "repo"))
    target = str(tmp_path / "elsewhere" / "f.txt")
    d = g.check("read_file", "read", target)
    assert d.verdict == "ask"
    assert g.check("write_file", "edit", target).verdict == "deny"
    assert g.answer(d.ask_id, "always")
    assert g.check("read_file", "read", str(tmp_path / "elsewhere" / "g.txt")).verdict == "allow"


# ---- routing, Forge, agents, skills -----------------------------------------------------------------
def test_the_router_reads_a_short_follow_up_after_work_as_more_work():
    from herzian.core.router import rules
    assert rules("still broken", "", {"lastMode": "execute"}).mode == "execute"
    assert rules("try again", "", {"worked": True}).mode == "execute"


def test_the_forge_reads_real_parameters_and_reach():
    from herzian.server.forge import params_of, reach_of
    props, req = params_of("def run(url: str, *, retries: int = 3) -> str:\n    return url\n")
    assert props["url"]["type"] == "string" and props["retries"]["type"] == "integer" and req == ["url"]
    assert reach_of("import httpx\nos.remove(p)") == ["network", "deletes"]


def test_an_agent_report_and_contract():
    from herzian.instruments.agents import contract_for, parse_report

    class P:
        tools, max_steps = ["read_file", "edit_file"], 10
    assert contract_for(P(), "fix the login bug").deliverable == "change"
    assert contract_for(P(), "explain how login works").deliverable == "report"
    assert contract_for(P(), "fix it. Done when: tests pass; no lint errors").done_when == ["tests pass", "no lint errors"]
    r = parse_report("did it\nRESULT: partial\nCHANGED: a.py\nEVIDENCE: pytest\nLEFT: docs")
    assert r == {"result": "partial", "changed": "a.py", "evidence": "pytest", "left": "docs"}


def test_skills_match_by_description_and_enforce_once():
    se = SkillEngine([SkillCard("tdd", "Use when implementing any feature or bugfix", lambda: "Write the failing test first."),
                      SkillCard("pdf", "Use when filling PDF forms", lambda: "x")])
    assert [n for n, _ in se.match("fix the bug in the parser")][:1] == ["tdd"]
    se.activate("fix the bug in the parser")
    acts = [{"tool": "edit_file", "target": "src/p.py", "status": "done"}]
    assert se.unmet(acts) and not se.unmet(acts)                # enforced once
    assert not SkillEngine([]).activate("anything")


# ---- the job loop ------------------------------------------------------------------------------------
def _proc(tmp_path, script, **kw):
    from herzian.core.process import Mind, ObjectiveProcess
    from .conftest import FakeCortex, FakeInternal, emb, write
    mind = Mind.at(str(tmp_path / "mind"), emb())
    ws = write(tmp_path / "repo", {"a.py": "x = 1\n"})
    f = FakeCortex(script)
    p = ObjectiveProcess("change x to 2 in a.py", ws, f, FakeInternal(), mind, gate=PermissionGate.open_for(str(ws.root)),
                         journal_path=str(tmp_path / "j.jsonl"), verify="none", system_key="job", **kw)
    return p, f


def test_needle_turns_a_stated_next_step_into_the_call(tmp_path):
    from .conftest import reply
    p, f = _proc(tmp_path, [reply("Let me read a.py first."), reply("done")], auto_continue=True)
    p.intent_to_calls = lambda text, specs: [{"name": "read_file", "arguments": {"path": "a.py"}}] if "read a.py" in text else []
    p.run()
    assert any(a["tool"] == "read_file" for a in p.actions)


def test_a_job_that_asks_before_doing_anything_is_told_to_carry_on_once(tmp_path):
    from .conftest import reply
    p, f = _proc(tmp_path, [reply("Which file do you mean?"), reply("", [("edit_file", {"path": "a.py", "old": "1", "new": "2"})]),
                            reply("done")], auto_continue=True)
    p.intent_to_calls = lambda text, specs: []
    p.run()
    assert (tmp_path / "repo" / "a.py").read_text(encoding="utf-8") == "x = 2\n" and p.halt != "waiting for your answer"


def test_latest_engine_is_the_newest_build_with_a_binary_for_this_computer(tmp_path):
    from herzian.server.engine_update import EngineUpdater

    class R:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class H:
        def get(self, url, headers=None):
            if url.endswith("/latest"):
                return R({"tag_name": "v1.1.1", "assets": [{"name": "nightly-tag.txt"}]})
            return R([{"tag_name": "v1.1.1", "assets": [{"name": "nightly-tag.txt"}]},
                      {"tag_name": "b13299", "prerelease": True, "assets": [{"name": "llama-b13299-bin-win-cuda-12.4-x64.zip"}]},
                      {"tag_name": "b13302", "prerelease": True, "assets": [{"name": "llama-b13302-bin-win-cuda-12.4-x64.zip"},
                                                                            {"name": "cudart-llama-bin-win-cuda-12.4-x64.zip"}]}])
    u = EngineUpdater(str(tmp_path), lambda: H())
    import os
    if os.name == "nt":
        assert u.release("latest", "cuda")["tag_name"] == "b13302"


def test_engine_matches_the_driver_cuda_version_and_keeps_engines_apart(tmp_path):
    from herzian.server.engine_update import EngineUpdater, kind_of
    assets = [{"name": n} for n in ("llama-b1-bin-win-cuda-12.4-x64.zip", "llama-b1-bin-win-cuda-13.5-x64.zip",
                                    "llama-b1-bin-win-cuda-13.5-arm64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip",
                                    "cudart-llama-b1-bin-ubuntu-cuda-13.5-x64.tar.gz",
                                    "cudart-llama-bin-win-cuda-13.5-x64.zip", "llama-b1-bin-win-cpu-x64.zip",
                                    "llama-b1-bin-win-vulkan-x64.zip", "llama-b1-bin-win-rocm-10.0-x64.zip")]
    pick = lambda k, cuda=None: [a["name"] for a in pick_asset(assets, k, windows=True, cuda=cuda)]
    assert pick("cuda", "13.5") == ["llama-b1-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"]
    assert pick("cuda", "12.8")[0] == "llama-b1-bin-win-cuda-12.4-x64.zip"
    assert pick("cuda", "11.8") == []                                  # too old a driver for any build
    assert pick("cuda")[0].endswith("cuda-12.4-x64.zip")
    assert pick("rocm") == ["llama-b1-bin-win-rocm-10.0-x64.zip"] and pick("vulkan") == ["llama-b1-bin-win-vulkan-x64.zip"]
    exe = "llama-server.exe" if os.name == "nt" else "llama-server"
    for k, tag in (("cuda", "b1000"), ("cuda", "b1200"), ("cpu", "b1100")):
        d = tmp_path / "llama" / k / tag
        d.mkdir(parents=True)
        (d / exe).write_text("x")
    (tmp_path / "llama" / ".staging" / "cpu-b99").mkdir(parents=True)
    (tmp_path / "llama" / ".staging" / "cpu-b99" / exe).write_text("x")
    got = EngineUpdater(str(tmp_path), lambda: None).installed_all()
    assert got["cuda"]["build"] == 1200 and got["cpu"]["build"] == 1100 and set(got) == {"cuda", "cpu"}
    assert kind_of(str(tmp_path / "llama" / "rocm" / "b1")) == "rocm"
