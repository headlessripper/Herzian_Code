"""The command library must only name scripts, modules and flags that exist."""
import os
import re

from Interface.WebUI import commands, server

ROOT = commands.ROOT


def _source(entry: str) -> str | None:
    """Source file for `Main.py`, `tools/x.py` or `-m Package.module`."""
    if entry.endswith(".py"):
        path = os.path.join(ROOT, entry)
    else:
        base = os.path.join(ROOT, *entry.split("."))
        path = os.path.join(base, "__main__.py") if os.path.isdir(base) else base + ".py"
    return path if os.path.isfile(path) else None


def test_every_command_targets_something_real_and_flags_exist():
    for c in commands.library():
        cmd = re.sub(r"^[A-Z_]+=\S+\s+", "", c["cmd"])      # drop an env prefix
        parts = cmd.split()
        assert parts[0].endswith("python"), c
        if parts[1] == "-m":
            target, args = parts[2], parts[3:]
            if target == "pytest":
                continue
        else:
            target, args = parts[1], parts[2:]
        src = _source(target)
        assert src, f"{c['title']}: {target} not found"
        text = open(src, encoding="utf-8").read()
        for a in args:
            if a.startswith("--"):
                assert f'"{a}"' in text, f"{c['title']}: {target} has no {a}"


def test_powershell_form_for_env_prefixes():
    assert commands.powershell("ALPHA_MAIN_VOICE=true python Main.py") == \
        '$env:ALPHA_MAIN_VOICE="true"; python Main.py'
    assert commands.powershell("python Main.py") is None


def test_library_route_serves_every_command():
    client = server.app.test_client()
    lib = client.get("/api/console/commands").get_json()
    assert len(lib) == len(commands.COMMANDS)
    assert all("{py}" not in c["cmd"] for c in lib)
    assert any("ProvingGround run --tier smoke" in c["cmd"] for c in lib)
    assert "Library" in client.get("/console").get_data(as_text=True)
