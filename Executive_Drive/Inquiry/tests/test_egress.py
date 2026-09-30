from types import SimpleNamespace

import pytest

from Executive_Drive.Inquiry import egress
from Executive_Drive.Inquiry.egress import EgressDenied, EgressPolicy, private_terms


def _pol(tmp_path, **kw):
    return EgressPolicy(str(tmp_path / "web.json"), **kw)


def test_on_by_default_and_toggle_persists(tmp_path):
    p = _pol(tmp_path)
    assert p.enabled is True
    p.set_enabled(False)
    assert _pol(tmp_path).enabled is False


def test_fetch_refuses_when_off_or_off_allowlist(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "_http_get", lambda *a, **k: pytest.fail("network touched"))
    p = _pol(tmp_path)
    p.set_enabled(False)
    with pytest.raises(EgressDenied):
        p.fetch_json("https://en.wikipedia.org/w/api.php")
    p.set_enabled(True)
    for url in ("https://evil.example.com/x", "http://en.wikipedia.org/w/api.php",
                "https://wikipedia.org.evil.com/x"):
        with pytest.raises(EgressDenied):
            p.fetch_json(url)


def test_fetch_enforces_size_and_returns_json(tmp_path, monkeypatch):
    seen = {}

    def fake_get(url, params, timeout, headers, follow_redirects):
        seen.update(headers=headers, follow=follow_redirects)
        return SimpleNamespace(content=b'{"ok": 1}', raise_for_status=lambda: None,
                               json=lambda: {"ok": 1})

    monkeypatch.setattr(egress, "_http_get", fake_get)
    p = _pol(tmp_path)
    p.set_enabled(True)
    assert p.fetch_json("https://en.wikipedia.org/w/api.php", {"a": 1}) == {"ok": 1}
    assert "Alpha" in seen["headers"]["User-Agent"] and seen["follow"] is False
    monkeypatch.setattr(egress, "MAX_BYTES", 3)
    with pytest.raises(EgressDenied):
        p.fetch_json("https://en.wikipedia.org/w/api.php")


def test_rate_limit_per_hour(tmp_path):
    p = _pol(tmp_path, max_per_hour=2)
    assert p.begin_lookup(0) and p.begin_lookup(10)
    assert not p.begin_lookup(20)
    assert p.begin_lookup(3700)


def test_privacy_filter_blocks_name_and_proper_nouns_only(tmp_path):
    p = _pol(tmp_path)
    terms = {"samuel", "okafor", "enugu"}
    assert p.allow_query("how do beehives survive the dry season", terms) == (True, "")
    ok, why = p.allow_query("beekeeping in Enugu", terms)
    assert not ok and why
    assert not p.allow_query("Samuel Okafor beehives", terms)[0]
    assert not p.allow_query("   ", terms)[0]


def test_private_terms_from_user_model():
    um = SimpleNamespace(_live_facts=lambda now: [
        {"text": "Samuel Okafor", "kind": "name"},
        {"text": "Keeps three beehives on a farm in Enugu", "kind": "fact"}])
    assert private_terms(um) == {"samuel okafor", "samuel", "okafor", "enugu"}
    assert private_terms(None) == set()
