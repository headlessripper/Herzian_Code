"""Blender as an environment: the first non-code world Herzian works in (spec P2).

Herzian drives Blender headless (`blender -b`), one process per operation, on a .blend file inside the project.
Every change runs inside a transaction: the file is copied first, the change runs, then the file is opened
again and its scene read back (verify). A script that raises, or leaves a file Blender cannot open, is rolled
back by itself; `blender_undo` rolls back the last change on purpose (several levels deep).

    blender_scene    what is in the file: objects (type, location, dimensions, materials), frames, render engine
    blender_python   run bpy code against the file and save it (transactional)
    blender_new      start a new .blend (optionally from a script)
    blender_render   render a still to an image in the project, to look at with view_image
    blender_undo     roll back the last change to the file
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import subprocess
import tempfile

from Core.config import setting

from .base import FileSnapshotEnvironment

BLENDER_EXE = setting("HERZIAN_BLENDER_EXE", "auto", "Blender executable for the Blender environment (auto: find an installed one; none: off).")
BLENDER_TIMEOUT_S = setting("HERZIAN_BLENDER_TIMEOUT_S", 180.0, "Seconds one Blender operation may take.")
BLENDER_UNDO = setting("HERZIAN_BLENDER_UNDO", 5, "Changes to a .blend that can be rolled back.")
BLENDER_RENDER_SIZE = setting("HERZIAN_BLENDER_RENDER_SIZE", 640, "Longest side (pixels) of a preview render.")
BLENDER_OUTPUT_CHARS = setting("HERZIAN_BLENDER_OUTPUT_CHARS", 4000, "Most characters of a script's printed output returned.")

_STORE = {"root": os.path.join(tempfile.gettempdir(), "herzian-environments")}

# Runs inside Blender. Reads the job (code, whether to save, where to) from the JSON file after "--".
WRAPPER = r'''
import bpy, contextlib, io, json, sys, traceback
job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
out, buf = {"ok": True}, io.StringIO()
try:
    with contextlib.redirect_stdout(buf):
        if job.get("code"):
            exec(compile(job["code"], "<herzian>", "exec"), {"bpy": bpy, "__name__": "__herzian__"})
        if job.get("render"):
            sc = bpy.context.scene
            if sc.camera is None:
                cams = [o for o in sc.objects if o.type == "CAMERA"]
                if cams:
                    sc.camera = cams[0]
            r = sc.render
            if job.get("engine"):
                r.engine = job["engine"]
            longest = int(job.get("size", 640))
            w, h = r.resolution_x, r.resolution_y
            r.resolution_percentage = 100
            r.resolution_x, r.resolution_y = (longest, max(1, int(longest * h / w))) if w >= h else (max(1, int(longest * w / h)), longest)
            r.filepath = job["render"]
            r.image_settings.file_format = "PNG"
            bpy.ops.render.render(write_still=True)
    if job.get("save_as"):
        bpy.ops.wm.save_as_mainfile(filepath=job["save_as"])
    elif job.get("save"):
        bpy.ops.wm.save_mainfile()
except Exception:
    out = {"ok": False, "error": traceback.format_exc()[-3000:]}
out["stdout"] = buf.getvalue()
sc = bpy.context.scene
def mats(o):
    return [s.material.name for s in getattr(o, "material_slots", []) if s.material]
out["scene"] = {"name": sc.name, "engine": sc.render.engine, "frames": [sc.frame_start, sc.frame_end],
                "camera": sc.camera.name if sc.camera else None, "unit": sc.unit_settings.system,
                "objects": [{"name": o.name, "type": o.type, "location": [round(v, 3) for v in o.location],
                             "dimensions": [round(v, 3) for v in o.dimensions], "parent": o.parent.name if o.parent else None,
                             "materials": mats(o), "hidden": o.hide_get() if hasattr(o, "hide_get") else False}
                            for o in sc.objects][:300],
                "collections": [c.name for c in bpy.data.collections][:100]}
print("HERZIAN_RESULT " + json.dumps(out))
'''


def configure(store_root: str) -> None:
    """Where transactions keep their snapshots (the app's home, so a rollback survives a restart)."""
    _STORE["root"] = store_root


def find_blender(choice: str | None = None) -> str | None:
    choice = (choice if choice is not None else str(BLENDER_EXE)).strip()
    if choice.lower() == "none":
        return None
    if choice and choice.lower() != "auto":
        return choice if os.path.isfile(choice) else None
    import shutil
    found = shutil.which("blender")
    if found:
        return found
    pats = [r"C:\Program Files\Blender Foundation\Blender*\blender.exe", "/Applications/Blender.app/Contents/MacOS/Blender",
            "/usr/bin/blender", "/snap/bin/blender"]
    hits = sorted((p for pat in pats for p in glob.glob(pat)), reverse=True)     # newest version first
    return hits[0] if hits else None


class Blender:
    """One operation at a time against a .blend file."""

    def __init__(self, exe: str):
        self.exe = exe

    def call(self, blend: str | None, job: dict) -> dict:
        with tempfile.TemporaryDirectory(prefix="herzian-blender-") as d:
            script, jobf = os.path.join(d, "wrapper.py"), os.path.join(d, "job.json")
            with open(script, "w", encoding="utf-8") as f:
                f.write(WRAPPER)
            with open(jobf, "w", encoding="utf-8") as f:
                json.dump(job, f)
            argv = [self.exe, "-b", "--factory-startup"] + ([blend] if blend else []) + ["--python", script, "--", jobf]
            try:
                r = subprocess.run(argv, capture_output=True, text=True, timeout=float(BLENDER_TIMEOUT_S),
                                   encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                return {"ok": False, "error": f"Blender took longer than {float(BLENDER_TIMEOUT_S):.0f}s"}
            except OSError as e:
                return {"ok": False, "error": f"Blender could not start: {e}"}
        for line in reversed((r.stdout or "").splitlines()):
            if line.startswith("HERZIAN_RESULT "):
                try:
                    return json.loads(line[len("HERZIAN_RESULT "):])
                except ValueError:
                    break
        tail = ((r.stdout or "") + (r.stderr or ""))[-2000:]
        return {"ok": False, "error": f"Blender exited {r.returncode} without a result (the file may not open):\n{tail}"}


class BlendFile(FileSnapshotEnvironment):
    """One .blend under transactions."""
    name = "blender"
    description = "a Blender scene (.blend)"

    def __init__(self, blender: Blender, path: str):
        store = os.path.join(_STORE["root"], "blender", hashlib.sha1(os.path.abspath(path).lower().encode()).hexdigest()[:12])
        super().__init__([path], store)
        self.blender, self.path = blender, path
        self.keep_undo = int(BLENDER_UNDO)
        self.last_scene: dict | None = None

    def verify(self) -> tuple[bool, str]:
        if not os.path.isfile(self.path):
            return False, "the file is gone"
        r = self.blender.call(self.path, {})
        if not r.get("ok") or "scene" not in r:
            return False, (r.get("error") or "it does not open").strip().splitlines()[-1][:300]
        self.last_scene = r["scene"]
        return True, ""


# ---- the tools --------------------------------------------------------------------------------------------------------
def _env(ctx, file: str, must_exist: bool = True) -> BlendFile:
    exe = find_blender()
    if exe is None:
        raise ValueError("Blender is not installed here (or HERZIAN_BLENDER_EXE=none)")
    if not str(file).lower().endswith(".blend"):
        raise ValueError("file must be a .blend")
    p = str(ctx.ws.path(file))
    if must_exist and not os.path.isfile(p):
        raise ValueError(f"no such .blend: {file}")
    return BlendFile(Blender(exe), p)


def scene_text(scene: dict | None) -> str:
    if not scene:
        return "(no scene)"
    lines = [f"scene {scene['name']}: engine {scene['engine']}, frames {scene['frames'][0]}-{scene['frames'][1]}, "
             f"camera {scene['camera'] or 'none'}, {len(scene['objects'])} object(s)"]
    for o in scene["objects"]:
        lines.append(f"- {o['name']} ({o['type']}) at {o['location']} size {o['dimensions']}" +
                     (f" parent {o['parent']}" if o.get("parent") else "") +
                     (f" materials {', '.join(o['materials'])}" if o.get("materials") else "") + (" hidden" if o.get("hidden") else ""))
    return "\n".join(lines)


def _know(ctx, file: str, r: dict) -> None:
    """Keep the ontology's picture of the scene current (cad.Document, Scene, Object, Material)."""
    f = ctx.hooks.get("index_scene") if hasattr(ctx, "hooks") else None
    if callable(f) and r.get("scene"):
        try:
            f(str(file), r["scene"])
        except Exception:
            pass


def _report(r: dict) -> str:
    out = (r.get("stdout") or "")[-int(BLENDER_OUTPUT_CHARS):]
    return ("printed:\n" + out.rstrip() + "\n" if out.strip() else "") + scene_text(r.get("scene"))


def t_scene(ctx, file):
    env = _env(ctx, file)
    r = env.blender.call(env.path, {})
    if r.get("ok"):
        _know(ctx, file, r)
    return _report(r) if r.get("ok") else f"error: {r.get('error')}"


def t_python(ctx, file, code):
    env = _env(ctx, file)
    box: dict = {}

    def change():
        r = env.blender.call(env.path, {"code": code, "save": True})
        box["r"] = r
        if not r.get("ok"):
            raise RuntimeError(r.get("error", "the script failed").strip())
        return _report(r)
    kept, report = env.run(f"python: {code.strip().splitlines()[0][:80] if code.strip() else ''}", change)
    if kept:
        _know(ctx, file, box.get("r") or {})
        return "saved.\n" + report
    return report


def t_new(ctx, file, code=""):
    env = _env(ctx, file, must_exist=False)
    if os.path.isfile(env.path):
        return f"error: {file} already exists (use blender_python to change it)"
    os.makedirs(os.path.dirname(env.path) or ".", exist_ok=True)

    def change():
        r = env.blender.call(None, {"code": code, "save_as": env.path})
        if not r.get("ok"):
            raise RuntimeError(r.get("error", "the script failed").strip())
        return _report(r)
    kept, report = env.run(f"new {file}", change)
    return ("created.\n" + report) if kept else report


def t_render(ctx, file, out, engine=""):
    env = _env(ctx, file)
    if not str(out).lower().endswith(".png"):
        return "error: out must be a .png"
    dst = str(ctx.ws.path(out))
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    job = {"render": dst, "size": int(BLENDER_RENDER_SIZE)}
    if engine:
        job["engine"] = engine
    r = env.blender.call(env.path, job)
    if not r.get("ok"):
        return f"error: {r.get('error')}"
    if not os.path.isfile(dst):
        return "error: Blender rendered nothing (is there a camera?)"
    if hasattr(ctx.ws, "touched"):
        ctx.ws.touched.setdefault(str(out).replace("\\", "/"), None)
    return f"rendered {out} (look at it with view_image)"


def t_undo(ctx, file):
    env = _env(ctx, file, must_exist=False)
    return env.undo()


def tools() -> list:
    from ..instruments.tools import Tool, _p
    F = "the .blend file, relative to the project"
    return [
        Tool("blender_scene", "Blender: what is in a .blend (objects with type, location, size, materials; camera, frames, engine).",
             _p(file=F), ["file"], "read", t_scene, "blender", target="file"),
        Tool("blender_python", "Blender: run bpy Python against a .blend and save it. Runs in a transaction: if the script fails "
             "or leaves the file broken, the file is restored. print() output is returned with the new scene.",
             _p(file=F, code="bpy code to run (bpy is imported)"), ["file", "code"], "edit", t_python, "blender", target="file"),
        Tool("blender_new", "Blender: create a new .blend (the default empty scene), optionally running bpy code first.",
             _p(file=F, code="optional bpy code to build the scene"), ["file"], "edit", t_new, "blender", target="file"),
        Tool("blender_render", "Blender: render the scene's camera view to a .png in the project (preview size).",
             _p(file=F, out="the .png to write", engine="optional: BLENDER_EEVEE_NEXT, CYCLES or BLENDER_WORKBENCH"),
             ["file", "out"], "edit", t_render, "blender", target="out"),
        Tool("blender_undo", "Blender: roll back the last change made to a .blend through these tools.",
             _p(file=F), ["file"], "edit", t_undo, "blender", target="file"),
    ]


class BlenderEnvironment:
    """The registry's view of Blender: there or not, and its tools."""
    name = "blender"
    description = "Blender scenes (.blend): inspect, script with bpy, render, undo; every change is transactional"

    def available(self) -> bool:
        return find_blender() is not None

    def tools(self) -> list:
        return tools()

    def describe(self) -> dict:
        exe = find_blender()
        return {"name": self.name, "description": self.description, "available": exe is not None, "exe": exe or ""}
