"""The backend keeps itself current (herzian/server/selfupdate.py): which release it picks, the app installer beside
it, telling the person once, going back to the version before, and keeping only a few versions on disk."""
import json
import os

import pytest

from herzian import __version__
from herzian.server import selfupdate as su


class _Resp:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


class _Http:
    def __init__(self, rels):
        self.rels = rels

    def get(self, url, headers=None):
        return _Resp(self.rels)


def _bump(v: str, by: int) -> str:
    a = [int(x) for x in v.split(".")]
    a[-1] += by
    return ".".join(map(str, a))


NEXT = _bump(__version__, 1)
RELS = [
    {"tag_name": f"v{NEXT}", "draft": False, "prerelease": False, "body": "notes",
     "assets": [{"name": f"herzian-backend-{NEXT}-win-x64.zip", "browser_download_url": "z", "size": 10},
                {"name": f"herzian-backend-{NEXT}-win-x64.zip.sha256", "browser_download_url": "s"},
                {"name": f"Herzian.Code_{NEXT}_x64-setup.exe", "browser_download_url": "i", "size": 3 << 20}]},
    {"tag_name": "v0.0.1", "draft": False, "prerelease": False, "assets": []},
]


def _updater(tmp_path, monkeypatch, settings=None, rels=RELS):
    monkeypatch.setenv("HERZIAN_BACKEND_DIR", str(tmp_path / "backend"))
    monkeypatch.setattr(su, "mode", lambda: "packaged")
    events = []
    u = su.BackendUpdater(str(tmp_path / "alpha_code"), lambda: _Http(rels), events.append, settings=lambda: settings or {})
    return u, events


def _install(tmp_path, ver):
    exe = tmp_path / "backend" / ver / "AlphaVectis" / su.EXE_NAME
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    return exe


def test_a_newer_backend_and_the_app_installer_are_found(tmp_path, monkeypatch):
    u, _ = _updater(tmp_path, monkeypatch)
    st = u.check(force=True)
    assert st["available"] and st["latest"] == NEXT
    assert st["app"]["latest"] == NEXT and st["app"]["file"].endswith("_x64-setup.exe") and st["app"]["sizeMb"] == 3
    assert u.updates_dir == str(tmp_path / "updates")


def test_the_person_is_told_once_per_version_when_updates_are_not_automatic(tmp_path, monkeypatch):
    u, events = _updater(tmp_path, monkeypatch)
    u.tick()
    u.tick()
    told = [e for e in events if e.get("type") == "notify"]
    assert len(told) == 1 and told[0]["kind"] == "update" and NEXT in told[0]["title"]


def test_automatic_updates_install_instead_of_telling(tmp_path, monkeypatch):
    u, events = _updater(tmp_path, monkeypatch, settings={"updates.auto": True})
    started = []
    monkeypatch.setattr(u, "install", lambda: started.append(1) or {"ok": True})
    u.tick()
    assert started and not [e for e in events if e.get("type") == "notify"]
    assert u.status()["auto"] is True


def test_going_back_names_the_version_before_this_one(tmp_path, monkeypatch):
    u, _ = _updater(tmp_path, monkeypatch)
    old = _install(tmp_path, "0.0.9")
    _install(tmp_path, __version__)
    assert u.status()["previous"] == "0.0.9"
    u.rollback()
    cur = json.loads((tmp_path / "backend" / "current.json").read_text(encoding="utf-8"))
    assert cur["version"] == "0.0.9" and cur["exe"] == str(old)


def test_with_nothing_older_on_disk_going_back_says_so(tmp_path, monkeypatch):
    u, _ = _updater(tmp_path, monkeypatch)
    st = u.rollback()
    assert st["progress"]["note"] == "no earlier version is on this computer"


def test_old_versions_are_pruned_but_never_the_running_one(tmp_path, monkeypatch):
    u, _ = _updater(tmp_path, monkeypatch)
    for v in ("0.0.1", "0.0.2", "0.0.3", __version__):
        _install(tmp_path, v)
    monkeypatch.setattr(su, "UPDATE_KEEP", 2)
    gone = u.prune(keep={__version__})
    assert set(gone) == {"0.0.1", "0.0.2"}
    assert sorted(os.listdir(tmp_path / "backend")) == sorted(["0.0.3", __version__])


@pytest.mark.parametrize("name,tag,want", [("Herzian.Code_0.3.5_x64-setup.exe", "v9", "0.3.5"), ("setup.exe", "v1.2.3", "1.2.3")])
def test_an_installer_version_comes_from_its_name(name, tag, want):
    assert su._version_of(name, tag) == want


def test_a_github_token_is_sent_and_assets_come_through_the_api(monkeypatch):
    import httpx
    from herzian.server import github
    a = {"url": "https://api.github.com/repos/o/r/releases/assets/7", "browser_download_url": "https://github.com/o/r/x.zip"}
    monkeypatch.delenv("HERZIAN_GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(github, "GITHUB_TOKEN", "")
    assert "Authorization" not in github.headers() and github.asset(a) == (a["browser_download_url"], {})
    monkeypatch.setenv("HERZIAN_GITHUB_TOKEN", "t0ken")
    url, head = github.asset(a)
    assert url == a["url"] and head["Authorization"] == "Bearer t0ken" and head["Accept"] == "application/octet-stream"
    req = httpx.Request("GET", "https://api.github.com/x")
    limited = httpx.HTTPStatusError("403", request=req, response=httpx.Response(
        403, request=req, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1797367438"}))
    assert "hourly limit" in github.explain(limited)
    monkeypatch.delenv("HERZIAN_GITHUB_TOKEN")
    gone = httpx.HTTPStatusError("404", request=req, response=httpx.Response(404, request=req))
    assert "private repository needs a GitHub token" in github.explain(gone)
