"""The sidecar over a real WebSocket: the contract's methods, errors and events."""
import asyncio
import json
import re
import threading
import time

import pytest

from Core.paths import ROOT
from Alpha_Code.gym.theme import make_task
from Alpha_Code.server.app import serve_async
from Alpha_Code.server.backend import Backend

from .conftest import emb, write


@pytest.fixture
def server(tmp_path, monkeypatch):
    import Alpha_Code.instruments.keys as keys
    store = {}
    monkeypatch.setattr(keys, "set_key", lambda p, k: store.__setitem__(p, k))
    monkeypatch.setattr(keys, "get_key", lambda p: store.get(p, ""))
    monkeypatch.setattr(keys, "has_key", lambda p: p in store)
    monkeypatch.setattr(keys, "delete_key", lambda p: store.pop(p, None))
    backend = Backend(str(tmp_path / "home"), embedder=emb())
    ready, loop = threading.Event(), asyncio.new_event_loop()
    import socket
    with socket.socket() as probe:              # a port nothing holds (a hash of the path could collide)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    th = threading.Thread(target=lambda: loop.run_until_complete(serve_async("127.0.0.1", port, backend, ready)),
                          daemon=True)
    th.start()
    assert ready.wait(10)
    yield port, backend, tmp_path
    loop.call_soon_threadsafe(loop.stop)


def _rpc(port, calls, collect_s=0.0):
    import websockets

    async def go():
        async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
            out, events = [], []
            for i, (m, p) in enumerate(calls):
                await ws.send(json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("method") == "event":
                        events.append(msg["params"])
                        continue
                    out.append(msg)
                    break
            end = time.time() + collect_s
            while time.time() < end:
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), end - time.time()))
                    if msg.get("method") == "event":
                        events.append(msg["params"])
                except asyncio.TimeoutError:
                    break
            return out, events
    return asyncio.run(go())


def test_every_contract_method_is_served():
    names = re.findall(r'^\s*"([a-z]+\.[A-Za-z]+)":', open(f"{ROOT}/desktop/src/contract/methods.ts", encoding="utf-8").read(), re.M)
    assert len(names) >= 50 and all(hasattr(Backend, "m_" + n.replace(".", "_")) for n in names)


def test_basic_methods_and_errors(server):
    port, _, _ = server
    out, _ = _rpc(port, [("session.list", {}), ("cortex.list", {}), ("identity.get", {}), ("tools.list", {}),
                         ("settings.get", {}), ("no.such", {}), ("session.get", {"id": "nope"})])
    assert out[0]["result"] == {"sessions": [], "proposals": []}
    assert len(out[1]["result"]) >= 22 and out[2]["result"]["name"] == "Alpha"
    assert len(out[3]["result"]) >= 98 and out[4]["result"]["defaultCortex"] == "llama-server"
    assert out[5]["error"]["code"] == -32601 and out[6]["error"]["code"] == -32004


def test_api_keys_go_to_the_keyring_not_settings(server):
    port, backend, tmp_path = server
    out, _ = _rpc(port, [("settings.set", {"key": "apiKey.openrouter", "value": "sk-test"})])
    assert out[0]["result"]["hasKey.openrouter"] is True
    assert "sk-test" not in (tmp_path / "home" / "settings.json").read_text() if (tmp_path / "home" / "settings.json").exists() else True


def test_a_session_runs_an_objective_and_streams_events(server, monkeypatch):
    port, backend, tmp_path = server
    from .conftest import FakeCortex, FakeInternal
    backend.cortex = lambda cid: FakeCortex([])
    backend.internal = lambda: FakeInternal()
    t = make_task(2, "B")
    write(tmp_path / "proj", t.files)
    out, _ = _rpc(port, [("events.subscribe", {}),
                         ("session.create", {"objective": t.statement, "project": str(tmp_path / "proj"),
                                             "cortexId": "llama-server", "mode": "bypass"})])
    sid = out[1]["result"]["id"]
    s = backend.sessions[sid]
    s.thread.join(120)
    out, _ = _rpc(port, [("session.get", {"id": sid}), ("changes.list", {"sessionId": sid}),
                         ("memory.graph", {"scope": "all"}), ("agents.graph", {"sessionId": sid})])
    sess = out[0]["result"]
    assert sess["summary"]["status"] in ("done", "review", "failed") and sess["turns"]
    assert "files" in out[1]["result"] and any(n["kind"] == "episode" for n in out[2]["result"]["nodes"])
    assert len(out[3]["result"]["agents"]) >= 21


def test_constraints_carry_to_the_next_session(server):
    port, backend, tmp_path = server
    (tmp_path / "p2").mkdir()
    backend.cortex = lambda cid: None
    _rpc(port, [("session.create", {"objective": "", "project": str(tmp_path / "p2"), "cortexId": "x",
                                    "mode": "default", "constraints": ["Never edit vendor/"]})])
    out, _ = _rpc(port, [("project.constraints", {"project": str(tmp_path / "p2")})])
    assert out[0]["result"] == ["Never edit vendor/"]


def test_port_probes_do_not_flood_the_log():
    import logging
    from Alpha_Code.server.app import ProbeFilter
    f = ProbeFilter()
    probe = logging.LogRecord("websockets.server", logging.ERROR, "", 0, "opening handshake failed", None, None)
    real = logging.LogRecord("alpha.code.server", logging.ERROR, "", 0, "method %s failed", ("x",), None)
    assert f.filter(probe) is False and f.filter(real) is True


def test_a_slow_call_never_holds_up_the_calls_behind_it(server):
    import websockets
    port, backend, _ = server
    backend.m_slow_test = lambda: (time.sleep(1.5), "slow")[1]
    backend.m_fast_test = lambda: "fast"

    async def go():
        async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "slow.test", "params": {}}))
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "fast.test", "params": {}}))
            order = []
            while len(order) < 2:
                msg = json.loads(await ws.recv())
                if "id" in msg:
                    order.append(msg["id"])
            return order
    assert asyncio.run(go()) == [2, 1]


def test_a_task_marked_keep_awake_reports_it(server):
    from types import SimpleNamespace
    _, backend, _ = server
    backend.sessions["s1"] = SimpleNamespace(id="s1", status="running", title="t", turns=[], detail="", step=1,
                                             started=0, proc=None, pool=None)
    try:
        assert backend.m_tasks_list("s1")[0]["keepAwake"] is False
        backend.m_tasks_keepAwake("s1:alpha", True)
        assert backend.m_tasks_list("s1")[0]["keepAwake"] is True
        backend.m_tasks_keepAwake("s1:alpha", False)
        assert backend.m_tasks_list("s1")[0]["keepAwake"] is False
    finally:
        backend.sessions.pop("s1", None)


def test_projects_clone_clones_a_repo_into_the_chosen_folder(server, tmp_path):
    import subprocess as sp
    _, backend, _ = server
    src = tmp_path / "origin"
    src.mkdir()
    sp.run(["git", "init", "-q", str(src)], check=True)
    (src / "a.txt").write_text("hi\n")
    sp.run(["git", "-C", str(src), "add", "."], check=True)
    sp.run(["git", "-C", str(src), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "c"], check=True)
    into = tmp_path / "code"
    r = backend.m_projects_clone(str(src), str(into))
    assert r["path"] == str(into / "origin") and (into / "origin" / "a.txt").exists()
    import pytest
    with pytest.raises(Exception, match="already"):
        backend.m_projects_clone(str(src), str(into))
    with pytest.raises(Exception, match="git URL"):
        backend.m_projects_clone("not a url; rm -rf", str(into))


def test_waking_an_agent_with_no_job_gives_it_its_role_on_this_project(server, monkeypatch):
    from types import SimpleNamespace
    _, backend, _ = server
    backend.sessions["s2"] = SimpleNamespace(id="s2", objective_text="CSV importer", pool=None)
    got = {}
    monkeypatch.setattr(backend, "m_agents_deploy", lambda sid, aid, job: got.update(sid=sid, aid=aid, job=job) or {"id": "r1"})
    try:
        assert backend.m_agents_wake("s2", "reviewer") == {"id": "r1"}
        assert got["aid"] == "reviewer" and "code reviewer" in got["job"] and "CSV importer" in got["job"]
        backend.m_agents_wake("s2", "reviewer", "check a.py")
        assert got["job"] == "check a.py"
    finally:
        backend.sessions.pop("s2", None)
