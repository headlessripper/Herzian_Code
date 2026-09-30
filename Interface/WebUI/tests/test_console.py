"""The Mind Console's routes, on a temporary results store and state dir."""
import os

import pytest

from Interface.WebUI import console, server
from ProvingGround.checks import TurnRecord
from ProvingGround.runner import run
from ProvingGround.scenario import parse
from ProvingGround.store import ResultStore


class _Fake:
    def __init__(self, bare=False):
        if bare:
            self.snapshot = None
            self.telemetry_rows = None

    def turn(self, t): return TurnRecord(t, "Enugu", ["Enugu"], [])
    def new_session(self): pass
    def sleep(self): pass
    def restart(self): pass
    def snapshot(self): return {}
    def telemetry_rows(self): return []
    def close(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = str(tmp_path / "r.sqlite")
    monkeypatch.setenv("ALPHA_PG_RESULTS", db)
    monkeypatch.setenv("ALPHA_STATE_DIR", str(tmp_path / "state"))
    scen = parse({"id": "bees", "sessions": [{"turns": [{"user": "q", "checks": [
        {"reply_contains": "Enugu"}, {"recalled_contains": "Enugu"}]}]}]})
    store = ResultStore(db)
    run([scen], ["full", "bare_llm"], 1, store, adapter_factory=lambda c, d: _Fake(c == "bare_llm"),
        seed_fn=lambda s: None, model_id_fn=lambda: "fake.gguf", sandbox_root=str(tmp_path))
    store.close()
    return server.app.test_client()


def test_console_page_serves(client):
    body = client.get("/console").get_data(as_text=True)
    assert "console.js" in body and "charts.js" in body and "ALPHA" in body
    assert "assistant" not in body.lower() and "chatbot" not in body.lower()


def test_runs_and_detail(client):
    runs = client.get("/api/console/runs").get_json()
    assert len(runs) == 1 and runs[0]["mind_value"] == 0.0
    rid = runs[0]["run_id"]
    d = client.get(f"/api/console/runs/{rid}").get_json()
    assert {c["config"] for c in d["cells"]} == {"full", "bare_llm"}
    assert d["regressions"] == [] and d["previous"] is None
    t = client.get(f"/api/console/runs/{rid}/trials",
                   query_string={"scenario": "bees", "check": "reply_contains:Enugu",
                                 "config": "full"}).get_json()
    assert t[0]["outcome"] == "pass" and t[0]["detail"]["reply"] == "Enugu"
    assert client.get("/api/console/runs/999").status_code == 404


def test_mind_and_scenarios(client):
    m = client.get("/api/console/mind").get_json()
    assert m["source"] == "live" and "graph" in m and "telemetry" in m
    assert client.get("/api/console/mind?source=../../etc").status_code == 400
    assert client.get("/api/console/mind?source=nofork").status_code == 404
    scen = client.get("/api/console/scenarios").get_json()
    assert any(s["id"] == "fact_survives_sleep" for s in scen)


def test_run_launch_validates_and_respects_the_turn_lock(client):
    assert client.post("/api/console/run", json={"tier": "nightly"}).status_code == 400
    assert client.post("/api/console/run", json={"configs": ["soul"]}).status_code == 400
    server._turn_lock.acquire()
    try:
        r = client.post("/api/console/run", json={"tier": "smoke", "configs": ["full"]})
        assert r.status_code == 409
    finally:
        server._turn_lock.release()
    assert client.get("/api/console/job").get_json()["running"] is False


def test_promote_needs_typed_confirmation(client):
    r = client.post("/api/console/forks/anything/promote", json={"confirm": "wrong"})
    assert r.status_code == 400
