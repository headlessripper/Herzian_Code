import os

from Core import paths


def test_state_path_defaults_to_project_state(monkeypatch):
    monkeypatch.delenv("ALPHA_STATE_DIR", raising=False)
    assert paths.state_path("x.json") == os.path.join(paths.STATE_DIR, "x.json")


def test_state_path_follows_env_at_call_time(monkeypatch, tmp_path):
    sandbox = tmp_path / "sandbox"
    monkeypatch.setenv("ALPHA_STATE_DIR", str(sandbox))
    assert paths.state_path("x.json") == os.path.join(str(sandbox), "x.json")
    assert sandbox.is_dir()          # created on demand, like the live dir
    monkeypatch.delenv("ALPHA_STATE_DIR")
    assert paths.state_path("x.json").startswith(paths.STATE_DIR)
