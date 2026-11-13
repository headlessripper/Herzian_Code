"""Settings > Environment: the person changes Alpha's tunables from the app; changes land in their own overrides
file, are checked against each setting's type, can be reset, and secrets never come back to the window."""
import pytest

from Alpha_Code.server import envtab
from Core import config


@pytest.fixture
def user_env(tmp_path, monkeypatch):
    p = tmp_path / "settings.env"
    monkeypatch.setenv("ALPHA_USER_ENV_FILE", str(p))
    config.setting("ALPHA_TEST_ENVTAB_N", 3, "A number for the Environment tab test.")
    config.setting("ALPHA_TEST_ENVTAB_FLAG", False, "A switch for the Environment tab test.")
    config.setting("ALPHA_TEST_ENVTAB_API_KEY", "", "A secret for the Environment tab test.")
    monkeypatch.delenv("ALPHA_TEST_ENVTAB_N", raising=False)
    monkeypatch.delenv("ALPHA_TEST_ENVTAB_API_KEY", raising=False)
    return p


def item(key):
    return next(i for i in envtab.listing()["items"] if i["key"] == key)


def test_every_setting_is_listed_with_its_doc_type_and_source(user_env):
    i = item("ALPHA_TEST_ENVTAB_N")
    assert i["doc"].startswith("A number") and i["type"] == "int" and i["source"] == "default" and i["value"] == "3"
    assert envtab.listing()["file"] == str(user_env)


def test_a_change_is_checked_saved_to_the_persons_file_and_reset(user_env):
    with pytest.raises(ValueError, match="int"):
        envtab.change("ALPHA_TEST_ENVTAB_N", "lots")
    assert envtab.change("ALPHA_TEST_ENVTAB_N", "7")["source"] == "you"
    envtab.change("ALPHA_TEST_ENVTAB_FLAG", True)
    text = user_env.read_text()
    assert "ALPHA_TEST_ENVTAB_N=7" in text and "ALPHA_TEST_ENVTAB_FLAG=true" in text
    assert item("ALPHA_TEST_ENVTAB_N")["value"] == "7"
    envtab.change("ALPHA_TEST_ENVTAB_N", "8")
    assert user_env.read_text().count("ALPHA_TEST_ENVTAB_N=") == 1
    assert envtab.change("ALPHA_TEST_ENVTAB_N", None)["source"] == "default"
    assert "ALPHA_TEST_ENVTAB_N" not in user_env.read_text() and "ALPHA_TEST_ENVTAB_FLAG=true" in user_env.read_text()


def test_unknown_keys_and_multiline_values_are_refused(user_env):
    with pytest.raises(ValueError, match="not one of"):
        envtab.change("ALPHA_NOT_A_SETTING", "1")
    with pytest.raises(ValueError, match="one line"):
        envtab.change("ALPHA_TEST_ENVTAB_N", "1\nALPHA_X=2")


def test_secrets_are_never_sent_back(user_env):
    envtab.change("ALPHA_TEST_ENVTAB_API_KEY", "sk-very-secret")
    i = item("ALPHA_TEST_ENVTAB_API_KEY")
    assert i["secret"] and i["set"] and i["value"] == "" and "sk-very" not in str(envtab.listing())
