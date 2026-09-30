import os

import pytest

from ProvingGround.configs import CONFIGS
from ProvingGround.runner import run
from ProvingGround.scenario import ScenarioError, load_dir, parse
from ProvingGround.store import ResultStore
from ProvingGround.tests.test_runner_report import FakeMind

SCEN = parse({"id": "reads", "tier": "smoke",
              "library": {"atlas.md": "Veloria's capital is Marnhollow."},
              "sessions": [{"turns": [{"user": "hi", "checks": [{"reply_contains": "x"}]}]}]})


def test_library_documents_parse():
    assert SCEN.library == {"atlas.md": "Veloria's capital is Marnhollow."}
    with pytest.raises(ScenarioError):
        parse({"id": "x", "library": {"a.exe": "no"}, "sessions": [{"turns": [{"user": "hi"}]}]})
    with pytest.raises(ScenarioError):
        parse({"id": "x", "library": {"../a.md": "no"}, "sessions": [{"turns": [{"user": "hi"}]}]})


def test_each_trial_reads_its_own_sandbox_library(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHA_LIBRARY_DIR", raising=False)
    seen = []

    def factory(config, state_dir):
        lib = os.environ.get("ALPHA_LIBRARY_DIR")
        seen.append((lib, sorted(os.listdir(lib))))
        return FakeMind(config)

    run([SCEN], ["full"], 1, ResultStore(str(tmp_path / "r.sqlite")), tier="smoke",
        adapter_factory=factory, seed_fn=lambda s: None, model_id_fn=lambda: "f",
        sandbox_root=str(tmp_path))
    (lib, files), = seen
    assert lib.startswith(str(tmp_path)) and files == ["atlas.md"]
    assert os.environ.get("ALPHA_LIBRARY_DIR") is None


def test_reading_ablation_config_and_scenario_exist():
    from ProvingGround.__main__ import SCENARIOS_DIR
    assert CONFIGS["-reading"] == (frozenset(), frozenset({"read"}))
    assert "learned_from_reading" in [s.id for s in load_dir(SCENARIOS_DIR, tier="smoke")]
