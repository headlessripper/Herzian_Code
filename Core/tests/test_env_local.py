"""Per-machine overrides: .env is committed and shared by both laptops; the
gitignored .env.local holds one machine's own values (cortex URL, API key,
GPU layers). Real environment variables win over both."""
import os

from Core import config


def test_local_overrides_shared_and_real_env_wins(tmp_path, monkeypatch):
    shared = tmp_path / ".env"
    shared.write_text("ALPHA_T_A=1\nALPHA_T_B=1\nALPHA_T_C=1\n", encoding="utf-8")
    local = tmp_path / ".env.local"
    local.write_text("ALPHA_T_B=2\nALPHA_T_C=2\n", encoding="utf-8")
    for k in ("ALPHA_T_A", "ALPHA_T_B"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ALPHA_T_C", "real")
    loaded = config.load_env_files(str(shared), str(local))
    assert loaded == [str(local), str(shared)]
    assert (os.environ["ALPHA_T_A"], os.environ["ALPHA_T_B"], os.environ["ALPHA_T_C"]) == ("1", "2", "real")
    for k in ("ALPHA_T_A", "ALPHA_T_B"):
        monkeypatch.delenv(k, raising=False)


def test_missing_local_file_is_fine(tmp_path, monkeypatch):
    shared = tmp_path / ".env"
    shared.write_text("ALPHA_T_D=1\n", encoding="utf-8")
    monkeypatch.delenv("ALPHA_T_D", raising=False)
    assert config.load_env_files(str(shared), str(tmp_path / "nope")) == [str(shared)]
    monkeypatch.delenv("ALPHA_T_D", raising=False)


def test_tests_never_see_a_local_file(monkeypatch):
    monkeypatch.setenv("ALPHA_ENV_FILE", "none")
    assert config._local_env_file() is None
