"""Settings that used to do nothing: Allowed sites, Bridge: read hardware (Density is CSS, tested in the app)."""
import json

from herzian.instruments.permissions import Folder, PermissionGate
from herzian.instruments.tools import ToolContext, Workspace, t_sysinfo
from herzian.server.policy import session_options


def test_allowed_sites_open_without_asking(tmp_path, monkeypatch):
    import herzian.instruments.permissions as P
    monkeypatch.setattr(P, "OPEN_WEB", False)
    opts = session_options({"code.allowedSites": ["docs.python.org"]})
    g = PermissionGate(mode="default")
    g.set_folders([Folder(str(tmp_path), "run")])
    g.set_trusted_sites(opts["sites"])
    assert g.check("browse", "network", "", "https://docs.python.org/3/").verdict == "allow"
    assert g.check("browse", "network", "", "https://example.com/").verdict == "ask"


def test_reading_hardware_follows_the_setting(tmp_path):
    assert session_options({})["hardware"] is True
    assert session_options({"bridge.readHardware": False})["hardware"] is False
    ctx = ToolContext(Workspace(str(tmp_path)), PermissionGate.open_for(str(tmp_path)))
    assert "memory" not in json.loads(t_sysinfo(ctx))
    ctx.hooks["hardware"] = True
    out = json.loads(t_sysinfo(ctx))
    assert "memory" in out or "hardware_error" in out
