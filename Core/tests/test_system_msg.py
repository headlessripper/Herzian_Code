"""System_MSG/: every fixed instruction Alpha sends its cortex lives in one
folder, one YAML file per organ, and the code reads it from there."""
import os
import re

import pytest

from Core import system_msg
from Core.paths import ROOT

SAMPLE = '''# demo
hello:
  description: "A greeting."
  used_by: [x.py]
  placeholders: [name]
  text: |-
    You are $name. JSON: {"a": 1}
    Second line.
'''


@pytest.fixture
def demo(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(SAMPLE, encoding="utf-8")
    monkeypatch.setattr(system_msg, "SYSTEM_MSG_DIR", str(tmp_path))
    system_msg.reload()
    yield
    system_msg.reload()


def test_msg_and_render(demo):
    assert system_msg.msg("demo/hello") == 'You are $name. JSON: {"a": 1}\nSecond line.'
    assert system_msg.render("demo/hello", name="Briallaes").startswith("You are Briallaes.")
    with pytest.raises(KeyError):
        system_msg.render("demo/hello")                    # placeholder not supplied
    assert system_msg.names() == ["demo/hello"]
    assert system_msg.entry("demo/hello")["description"] == "A greeting."


def test_missing_organ_or_message_fails_loudly(demo):
    with pytest.raises(FileNotFoundError):
        system_msg.msg("nosuch/hello")
    with pytest.raises(KeyError):
        system_msg.msg("demo/nosuch")


def test_a_message_without_text_is_rejected(tmp_path, monkeypatch):
    (tmp_path / "bad.yaml").write_text("oops:\n  description: no text\n", encoding="utf-8")
    monkeypatch.setattr(system_msg, "SYSTEM_MSG_DIR", str(tmp_path))
    system_msg.reload()
    with pytest.raises(ValueError):
        system_msg.msg("bad/oops")
    system_msg.reload()


_CALL = re.compile(r"""\b(?:msg|render)\(\s*["']([\w/]+)["']""")
_SKIP = ("docs", "node_modules", "__pycache__", "tests")


def _used() -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIP and not d.startswith(".")]
        for f in files:
            if f.endswith(".py"):
                path = os.path.join(root, f)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    for name in _CALL.findall(fh.read()):
                        used.setdefault(name, set()).add(
                            os.path.relpath(path, ROOT).replace(os.sep, "/"))
    return used


def test_every_message_used_exists_and_every_message_is_used():
    files, used = set(system_msg.names()), _used()
    assert used, "no msg()/render() calls found"
    assert not (set(used) - files), f"used but missing: {sorted(set(used) - files)}"
    assert not (files - set(used)), f"in System_MSG but unused: {sorted(files - set(used))}"


def test_every_record_is_complete_and_truthful():
    used = _used()
    for name in system_msg.names():
        e = system_msg.entry(name)
        assert set(system_msg.FIELDS) <= set(e), f"{name}: missing fields"
        assert (e["placeholders"] or []) == system_msg.placeholders(e["text"]), f"{name}: placeholders"
        assert set(e["used_by"] or []) == used.get(name, set()), f"{name}: used_by is stale"
