"""Environments (P2): the instrument registry, transactions with rollback, and Blender as the first non-code
environment. The Blender tests drive a real Blender and are skipped where none is installed."""
import os

import pytest

from herzian.environments import base as B
from herzian.environments import blender as BL
from herzian.instruments.cortex import ToolCall
from herzian.instruments.permissions import PermissionGate
from herzian.instruments.registry import InstrumentRegistry, default_registry
from herzian.instruments.tools import Tool, ToolBox, ToolContext, Workspace


# ---- transactions ---------------------------------------------------------------------------------------------------
class Doc(B.FileSnapshotEnvironment):
    name = "doc"

    def __init__(self, path, store):
        super().__init__([path], store)
        self.path = path

    def verify(self):
        text = open(self.path, encoding="utf-8").read() if os.path.isfile(self.path) else ""
        return ("BROKEN" not in text), "the document says BROKEN"


def _write(p, text):
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def test_a_change_that_breaks_the_environment_is_rolled_back(tmp_path):
    p = str(tmp_path / "d.txt")
    _write(p, "v1")
    env = Doc(p, str(tmp_path / "store"))
    kept, _ = env.run("good", lambda: _write(p, "v2") or "wrote v2")
    assert kept and open(p).read() == "v2"
    kept, report = env.run("bad", lambda: _write(p, "BROKEN") or "wrote junk")
    assert not kept and "rolled back" in report and open(p).read() == "v2"
    kept, report = env.run("raises", lambda: (_write(p, "half"), 1 / 0))
    assert not kept and "ZeroDivisionError" not in report and "division" in report and open(p).read() == "v2"


def test_undo_walks_back_and_survives_a_restart(tmp_path):
    p = str(tmp_path / "d.txt")
    _write(p, "v1")
    store = str(tmp_path / "store")
    env = Doc(p, store)
    env.run("to v2", lambda: _write(p, "v2"))
    env.run("to v3", lambda: _write(p, "v3"))
    again = Doc(p, store)                                    # a new process: the log is on disk
    assert again.undo() == "rolled back: to v3" and open(p).read() == "v2"
    assert again.undo() == "rolled back: to v2" and open(p).read() == "v1"
    assert again.undo() == "nothing to undo"


def test_a_file_created_in_a_transaction_is_removed_by_its_rollback(tmp_path):
    p = str(tmp_path / "new.txt")
    env = Doc(p, str(tmp_path / "store"))
    kept, _ = env.run("bad new", lambda: _write(p, "BROKEN"))
    assert not kept and not os.path.exists(p)


def test_old_snapshots_beyond_the_undo_depth_are_dropped(tmp_path):
    p = str(tmp_path / "d.txt")
    _write(p, "0")
    env = Doc(p, str(tmp_path / "store"))
    env.keep_undo = 2
    for i in range(5):
        env.run(f"to {i}", lambda i=i: _write(p, str(i)))
    assert sum(1 for t in env.log.items if t.snapshot) == 2


# ---- the registry ------------------------------------------------------------------------------------------------------
def test_the_registry_lists_providers_and_skips_missing_or_broken_ones():
    reg = InstrumentRegistry()
    t = Tool("x_tool", "x", {}, [], "read", lambda ctx: "x", "x")
    reg.register("there", "environment", lambda: [t])
    reg.register("absent", "environment", lambda: [t], available=lambda: False)
    reg.register("broken", "mcp", lambda: 1 / 0)
    assert [x.name for x in reg.tools()] == ["x_tool"]
    rows = {r["name"]: r for r in reg.describe()}
    assert rows["there"]["available"] and not rows["absent"]["available"] and "error" in rows["broken"]["tools"][0]
    with pytest.raises(ValueError):
        reg.register("odd", "magic", lambda: [])


def test_the_default_registry_has_the_catalog_and_the_environments():
    reg = default_registry()
    names = {r["name"] for r in reg.describe()}
    assert "builtin:files" in names and "env:blender" in names
    assert any(t.name == "read_file" for t in reg.tools(("builtin",)))


# ---- Blender ----------------------------------------------------------------------------------------------------------
needs_blender = pytest.mark.skipif(BL.find_blender() is None, reason="Blender is not installed")


@pytest.fixture
def box(tmp_path):
    BL.configure(str(tmp_path / "envstore"))
    ws = Workspace(str(tmp_path / "proj"))
    os.makedirs(ws.root, exist_ok=True)
    b = ToolBox(ToolContext(ws, PermissionGate.open_for(str(ws.root))), extra=BL.tools())

    def call(name, **args):
        return b.dispatch(ToolCall("c", name, args))
    return call, ws


def test_without_blender_the_tools_say_so(box, monkeypatch):
    call, _ = box
    monkeypatch.setattr(BL, "BLENDER_EXE", "none")
    assert "not installed" in call("blender_scene", file="a.blend")
    assert not BL.BlenderEnvironment().available()


@needs_blender
def test_blender_builds_changes_rolls_back_and_renders_a_scene(box):
    call, ws = box
    out = call("blender_new", file="scenes/table.blend",
               code="import bpy\nbpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 1))\nbpy.context.object.name = 'Table'")
    assert out.startswith("created.") and "Table (MESH) at [0.0, 0.0, 1.0]" in out, out
    out = call("blender_python", file="scenes/table.blend",
               code="import bpy\nbpy.data.objects['Table'].location.x = 3\nprint('moved', bpy.data.objects['Table'].location.x)")
    assert out.startswith("saved.") and "moved 3.0" in out and "Table (MESH) at [3.0, 0.0, 1.0]" in out, out
    out = call("blender_python", file="scenes/table.blend",
               code="import bpy\nbpy.data.objects['Table'].location.x = 9\nraise RuntimeError('half way')")
    assert "half way" in out and "rolled back" in out
    assert "Table (MESH) at [3.0, 0.0, 1.0]" in call("blender_scene", file="scenes/table.blend")    # untouched
    assert call("blender_undo", file="scenes/table.blend").startswith("rolled back: python")
    assert "Table (MESH) at [0.0, 0.0, 1.0]" in call("blender_scene", file="scenes/table.blend")
    out = call("blender_render", file="scenes/table.blend", out="renders/table.png", engine="BLENDER_WORKBENCH")
    assert out.startswith("rendered") and os.path.getsize(ws.root / "renders" / "table.png") > 1000, out
    assert call("blender_python", file="../outside.blend", code="").startswith("error")
