"""Phase 12-B: the Brain tab's data, from a state directory's telemetry and organ files."""
import json

from Core import telemetry
from ProvingGround.mindview import brain_view


def _seed(sd, now):
    telemetry.configure(str(sd / "telemetry.sqlite"))
    try:
        telemetry.record("turn", user="hi", valence=0.2, arousal=0.3, mood=0.1, volatility=0.0,
                         drives={"curiosity": 0.4, "boredom": 0.1, "social": 0.0}, interest=0.5,
                         interest_subject="bees")
        telemetry.record("read", book="Physics", passage=3, of=10, facts=2, surprise=0.6)
        telemetry.record("lookup", question="what are hives?", origin="curiosity", subject="hives",
                         status="learned", query="beehive", title="Beehive", url="https://x", facts=["a", "b"])
        telemetry.record("consolidation", dreamed=True, memory={"observations": 12, "entities": 30, "relations": 50})
        telemetry.record("pc", why="sleep", lessons_talk=3, lessons_reading=20, lessons_replay=600,
                         surprise_reading=0.55, skill_copy=0.1)
    finally:
        telemetry.configure(None)
    (sd / "alpha_aversion.json").write_text(json.dumps({"marks": {"football": 0.5}, "ever": ["football", "opinion"]}))


def test_every_section_from_seeded_activity(tmp_path):
    import time
    now = time.time()
    _seed(tmp_path, now)
    v = brain_view(str(tmp_path), hours=2, now=now + 1)
    t = v["timeline"]
    assert sum(t["talk"]) == 1 and sum(t["read"]) == 1 and sum(t["search"]) == 1
    assert sum(t["sleep"]) == 1 and sum(t["dream"]) == 1
    assert v["feeling"]["volatility"] == [0.0] and v["drives"]["curiosity"] == [0.4]
    assert v["memory"]["observations"] == [12]
    assert v["predictor"]["lessons_replay"] == [600]
    assert v["lookups"][0]["title"] == "Beehive" and v["lookups"][0]["facts"] == ["a", "b"]
    assert {m["concept"]: m["fear"] for m in v["fear"]} == {"football": 0.5, "opinion": 0.0}


def test_an_empty_state_has_empty_sections(tmp_path):
    v = brain_view(str(tmp_path))
    assert v["lookups"] == [] and v["fear"] == [] and v["reading"] == []
    assert sum(v["timeline"]["talk"]) == 0


def test_a_turn_records_every_organ(tmp_path):
    from Core import telemetry as T
    from Emotion_Drive.Affect.affect import AffectiveState
    from Emotion_Drive.Affect.aversion import AversionMemory
    from Emotion_Drive.Arousal.volatility import VolatilityMonitor
    from Executive_Drive.Workspace.appraisal import Appraisal
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    from Memory_Drive.GraphMemory import GraphMemory

    class LLM:
        def ask(self, prompt, system=None, **kw):
            return "ok"

    class Appraiser:
        def appraise(self, *a, **k):
            return Appraisal(intent="chat", concepts=["football"], sentiment=0.4)

        def relevance(self, *a):
            return 0.0

    av = AversionMemory()
    av.observe(["football"], -0.9)
    T.configure(str(tmp_path / "t.sqlite"))
    try:
        ws = GlobalWorkspace(llm=LLM(), memory=GraphMemory(str(tmp_path / "m.sqlite")), affect=AffectiveState(),
                             appraiser=Appraiser(), volatility=VolatilityMonitor(), aversion=av)
        ws.process("football again")
        row = T.read("turn")[-1]
    finally:
        T.configure(None)
    for k in ("mood", "emotion", "volatility", "intent", "sentiment", "fear"):
        assert k in row, k
    assert row["fear"] == 1.0


def test_the_brain_route_serves_live_and_refuses_unknown_forks(tmp_path, monkeypatch):
    from Interface.WebUI import server
    monkeypatch.setenv("ALPHA_STATE_DIR", str(tmp_path))
    c = server.app.test_client()
    r = c.get("/api/console/brain?hours=6")
    assert r.status_code == 200 and "timeline" in r.get_json()
    assert c.get("/api/console/brain?source=nope-fork").status_code == 404
