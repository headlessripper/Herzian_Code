import json
import os

import pytest

from ProvingGround.configs import CONFIGS
from ProvingGround.runner import run
from ProvingGround.scenario import ScenarioError, load_dir, parse
from ProvingGround.store import ResultStore

PAGE = {"title": "Tidal locking", "keywords": ["tidal"], "text": "The Moon is tidally locked."}
SCEN = parse({"id": "looks", "tier": "smoke", "web": [PAGE], "sessions": [
    {"turns": [{"user": "hi"}]},
    {"wonder": ["tidal locking"], "between": ["idle"],
     "turns": [{"user": "why?", "checks": [{"reply_contains": "x"}]}]}]})


def test_web_pages_wonder_and_idle_parse():
    assert SCEN.web == [PAGE]
    assert SCEN.sessions[1].wonder == ["tidal locking"] and SCEN.sessions[1].between == ["idle"]
    with pytest.raises(ScenarioError):
        parse({"id": "x", "web": [{"title": "t"}], "sessions": [{"turns": [{"user": "hi"}]}]})
    with pytest.raises(ScenarioError):
        parse({"id": "x", "sessions": [{"wonder": "tides", "turns": [{"user": "hi"}]}]})


class Mind:
    log = []

    def __init__(self, config):
        fx = os.environ.get("ALPHA_LOOKUP_FIXTURE")
        state = os.environ.get("ALPHA_STATE_DIR")
        with open(fx, encoding="utf-8") as f:
            pages = json.load(f)
        with open(os.path.join(state, "web_learning.json"), encoding="utf-8") as f:
            switch = json.load(f)
        Mind.log.append(("build", pages, switch))

    def turn(self, text):
        from ProvingGround.checks import TurnRecord
        return TurnRecord(text, "ok", [], [])

    def wonder(self, subject):
        Mind.log.append(("wonder", subject))

    def idle(self):
        Mind.log.append(("idle",))

    def new_session(self):
        pass

    def close(self):
        pass

    snapshot = telemetry_rows = None


def test_runner_serves_the_fixture_and_drives_wonder_then_idle(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHA_LOOKUP_FIXTURE", raising=False)
    Mind.log = []
    run([SCEN], ["full"], 1, ResultStore(str(tmp_path / "r.sqlite")), tier="smoke",
        adapter_factory=lambda c, s: Mind(c), seed_fn=lambda s: None, model_id_fn=lambda: "f",
        sandbox_root=str(tmp_path))
    build, wonder, idle = Mind.log
    assert build[1] == {"pages": [PAGE]} and build[2] == {"enabled": True}
    assert wonder == ("wonder", "tidal locking") and idle == ("idle",)
    assert os.environ.get("ALPHA_LOOKUP_FIXTURE") is None


def test_lookup_config_and_scenario_exist():
    from ProvingGround.__main__ import SCENARIOS_DIR
    assert CONFIGS["-lookup"] == (frozenset({"lookup"}), frozenset())
    assert "looked_it_up" in [s.id for s in load_dir(SCENARIOS_DIR, tier="smoke")]
