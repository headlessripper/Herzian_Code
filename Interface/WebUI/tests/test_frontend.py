import re
import shutil
import subprocess
from pathlib import Path

import pytest

from Interface.WebUI import server

STATIC = Path(server.__file__).parent / "static"
TEMPLATES = Path(server.__file__).parent / "templates"


def _mood_map():
    text = (STATIC / "mood.js").read_text(encoding="utf-8")
    # extract "word": "#RRGGBB" pairs from the ALPHA_MOODS object
    return dict(re.findall(r'"(\w+)"\s*:\s*"(#[0-9A-Fa-f]{6})"', text))


def test_palette_covers_exactly_the_affect_grid():
    from Emotion_Drive.Affect.affect import _GRID
    grid_words = {w for band in _GRID.values() for w in band.values()}
    palette = _mood_map()
    assert grid_words <= set(palette), f"missing moods: {grid_words - set(palette)}"
    assert "neutral" in palette   # the documented default must exist


def test_index_page_wires_the_assets_and_stream():
    html = (TEMPLATES / "index.html").read_text(encoding="utf-8")
    for asset in ("mood.js", "state.js", "app.js", "app.css"):
        assert asset in html, f"index.html must reference {asset}"
    assert "ALPHA" in html          # the wordmark
    assert "assistant" not in html.lower() and "chatbot" not in html.lower()


def test_dev_page_still_reachable():
    client = server.app.test_client()
    assert client.get("/dev").status_code == 200


def test_index_route_serves_the_interface():
    client = server.app.test_client()
    body = client.get("/").get_data(as_text=True)
    assert "ALPHA" in body and "app.js" in body


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_delta_assembler_builds_the_line():
    # app.js exposes assembleReply(deltas, done) for testability under node
    script = f"""
      globalThis.window = {{}};
      {(STATIC / "app.js").read_text(encoding="utf-8")}
      const out = assembleReply(["Hel","lo"], "Hello");
      console.log(out);
    """
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == "Hello"
