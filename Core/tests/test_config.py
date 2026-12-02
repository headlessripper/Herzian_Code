import os

import pytest

from Core import config


def test_parse_env_handles_comments_quotes_and_export():
    text = """
# a comment
ALPHA_A=1
export ALPHA_B = "two words"
ALPHA_C='x=y'
ALPHA_D=3 # inline note
not a line
=nokey
"""
    assert config.parse_env(text) == {"ALPHA_A": "1", "ALPHA_B": "two words",
                                      "ALPHA_C": "x=y", "ALPHA_D": "3"}


@pytest.mark.parametrize("default,raw,want", [
    (True, "false", False), (False, "YES", True), (3, "7", 7), (3, "7.0", 7),
    (0.5, "0.25", 0.25), ("a", "b", "b"), ([1, 2], "3, 4", [3, 4]),
    ([0.5, 1.0], "1,2", [1.0, 2.0]), (("hey", "hi"), "yo,oi", ("yo", "oi")),
])
def test_values_take_the_defaults_type(monkeypatch, default, raw, want):
    monkeypatch.setenv("ALPHA_TEST_CONVERT", raw)
    got = config._convert("ALPHA_TEST_CONVERT", raw, default)
    assert got == want and type(got) is type(want)


@pytest.mark.parametrize("default,raw", [(True, "maybe"), (3, "3.5"), (0.5, "abc")])
def test_bad_values_fail_loudly(default, raw):
    with pytest.raises(ValueError, match="ALPHA_TEST_BAD"):
        config._convert("ALPHA_TEST_BAD", raw, default)


def test_setting_reads_env_else_default(monkeypatch):
    monkeypatch.delenv("ALPHA_TEST_SETTING", raising=False)
    assert config.setting("ALPHA_TEST_SETTING", 0.7, "doc") == 0.7
    monkeypatch.setenv("ALPHA_TEST_SETTING", "0.9")
    assert config.setting("ALPHA_TEST_SETTING", 0.7, "doc") == 0.9
    with pytest.raises(ValueError):
        config.setting("ALPHA_TEST_SETTING", 0.8, "a different default")
    with pytest.raises(ValueError):
        config.setting("NOT_ALPHA", 1)


def test_load_env_never_overrides_real_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("ALPHA_TEST_FROM_FILE=file\nALPHA_TEST_ALREADY=file\n")
    monkeypatch.setenv("ALPHA_TEST_ALREADY", "shell")
    monkeypatch.delenv("ALPHA_TEST_FROM_FILE", raising=False)
    assert config.load_env(str(env)) == str(env)
    assert os.environ["ALPHA_TEST_FROM_FILE"] == "file"
    assert os.environ["ALPHA_TEST_ALREADY"] == "shell"
    monkeypatch.delenv("ALPHA_TEST_FROM_FILE")


def test_suite_runs_without_the_operators_env():
    # conftest.py sets ALPHA_ENV_FILE=none so edits to .env never change test results
    assert os.environ.get("ALPHA_ENV_FILE") == "none"
    assert config._env_file() is None


def test_sync_appends_only_missing_keys(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OPENVOX_DISABLE=1\nALPHA_WEB_PORT=6006\n")
    config.import_all()
    added = config.sync_env(str(env))
    text = env.read_text()
    assert "ALPHA_WEB_PORT=6006" in text and text.count("ALPHA_WEB_PORT=") == 1
    assert "ALPHA_PC_ETA=0.05" in text and "ALPHA_PC_ETA" in added
    assert config.sync_env(str(env)) == []          # idempotent


def test_every_module_imports_and_the_env_is_current():
    """.env (committed) holds every setting; .env.example was retired (662a599)."""
    failed = config.import_all()
    assert failed == [], failed
    reg = {k: v for k, v in config.registry().items() if not k.startswith("ALPHA_TEST_")}
    assert len(reg) > 150
    assert all(s.doc for s in reg.values()), [k for k, s in reg.items() if not s.doc]
    with open(config.ENV_PATH, encoding="utf-8") as f:
        env = config.parse_env(f.read())
    missing = sorted(set(reg) - set(env))
    assert not missing, f"run: python -m Core.config sync ({missing})"


def test_old_herzian_names_are_read_as_the_new_ones(tmp_path, monkeypatch):
    from Core import config as C
    assert C.current_name("ALPHA_AC_TOOL_MODE") == "HERZIAN_TOOL_MODE"
    assert C.current_name("ALPHA_CODE_HOME") == "HERZIAN_HOME" and C.current_name("ALPHA_LLM_URL") == "ALPHA_LLM_URL"
    env = {"ALPHA_AC_X": "1", "HERZIAN_Y": "new", "ALPHA_AC_Y": "old"}
    C.adopt_legacy_environ(env)
    assert env["HERZIAN_X"] == "1" and env["HERZIAN_Y"] == "new"
    f = tmp_path / "e.env"
    f.write_text("ALPHA_AC_ZZ_ONE=old\nHERZIAN_ZZ_ONE=new\nALPHA_AC_ZZ_TWO=7\n", encoding="utf-8")
    for k in ("HERZIAN_ZZ_ONE", "HERZIAN_ZZ_TWO"):
        monkeypatch.delenv(k, raising=False)
    C.load_env(str(f))
    import os
    assert os.environ["HERZIAN_ZZ_ONE"] == "new" and os.environ["HERZIAN_ZZ_TWO"] == "7"
    assert C.setting("HERZIAN_ZZ_TWO", 1, "test") == 7
    C.write_env_value(str(f), "HERZIAN_ZZ_TWO", "9")
    text = f.read_text(encoding="utf-8")
    assert "ALPHA_AC_ZZ_TWO" not in text and "HERZIAN_ZZ_TWO=9" in text
    for k in ("HERZIAN_ZZ_ONE", "HERZIAN_ZZ_TWO", "ALPHA_AC_ZZ_ONE", "ALPHA_AC_ZZ_TWO"):
        monkeypatch.delenv(k, raising=False)
    C._REGISTRY.pop("HERZIAN_ZZ_TWO", None)
