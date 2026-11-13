"""Remote Control (a phone page on the LAN, per-device tokens) and Browse plugins."""
import json
import urllib.error
import urllib.request

import pytest

from Alpha_Code.server.backend import Backend, RpcError
from Alpha_Code.server.remote import Remote

from .conftest import emb


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_remote_control_needs_a_device_token_and_lists_sessions(tmp_path):
    b = Backend(str(tmp_path / "home"), embedder=emb())
    b.remote = Remote(b, port=7951, host="127.0.0.1")
    (tmp_path / "p").mkdir()
    b.m_session_create("", str(tmp_path / "p"), "llama-server", "default")
    b.m_settings_set("alpha.tokens", ["Nate's phone", "Tablet"])
    b.m_settings_set("code.remoteControl", True)
    try:
        st = b.m_remote_status()
        assert st["running"] and [l["device"] for l in st["links"]] == ["Nate's phone", "Tablet"]
        token = st["links"][0]["url"].split("?t=")[1]
        assert _get("http://127.0.0.1:7951/api/sessions?t=wrong")[0] == 403
        code, body = _get(f"http://127.0.0.1:7951/api/sessions?t={token}")
        assert code == 200 and json.loads(body)["sessions"][0]["title"] == "New session"
        assert "Alpha" in _get(f"http://127.0.0.1:7951/?t={token}")[1]
        assert token not in json.dumps(b.m_settings_get())
    finally:
        b.m_settings_set("code.remoteControl", False)
    assert not b.m_remote_status()["running"]


def test_a_plugin_installs_its_skills_and_comes_off_again(tmp_path):
    b = Backend(str(tmp_path / "home"), embedder=emb())
    assert any(p["id"] == "test-first" and not p["installed"] for p in b.m_plugins_list())
    b.m_plugins_install("test-first")
    assert next(p for p in b.m_plugins_list() if p["id"] == "test-first")["installed"]
    assert "test-first" in b.skill_guidance()                      # the index names it ...
    assert "fails" in b.skill_map()["test-first"]()                 # ... use_skill loads its full text
    b.m_plugins_remove("test-first")
    assert "test-first" not in b.skill_guidance()
    with pytest.raises(RpcError):
        b.m_plugins_install("nope")
