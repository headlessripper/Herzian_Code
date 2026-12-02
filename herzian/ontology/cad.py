"""3D and CAD documents into the ontology, deterministically, from what Blender reports about a scene: the
document, its scene, each object (cameras and lights as such), its parent, its materials. Re-indexing a file
replaces what was known about it, so the graph follows the scene as Herzian changes it."""
from __future__ import annotations


def index_scene(onto, project: str, file: str, scene: dict | None) -> int:
    if not scene:
        return 0
    file = str(file).replace("\\", "/")
    onto.remove_where(project, "document", file)
    doc = file
    onto.add(doc, "cad.Document", project, {"document": file}, source="blender")
    sid = f"{file}#{scene.get('name', 'Scene')}"
    onto.add(sid, "cad.Scene", project, {"document": file, "engine": scene.get("engine", ""), "frames": scene.get("frames"),
                                          "unit": scene.get("unit", "")}, source="blender")
    onto.relate(sid, "part_of", doc, project, source="blender")
    n = 2
    kind = {"CAMERA": "cad.Camera", "LIGHT": "cad.Light"}
    objs = scene.get("objects") or []
    for o in objs:
        oid = f"{sid}/{o['name']}"
        onto.add(oid, kind.get(o.get("type", ""), "cad.Object"), project,
                 {"document": file, "blender_type": o.get("type"), "location": o.get("location"),
                  "dimensions": o.get("dimensions"), "hidden": bool(o.get("hidden"))}, source="blender")
        onto.alias(oid, o["name"], project)
        n += 1
        for m in o.get("materials") or []:
            mid = f"{file}#material/{m}"
            onto.add(mid, "cad.Material", project, {"document": file}, source="blender")
            onto.relate(oid, "has_material", mid, project, source="blender")
    for o in objs:
        oid = f"{sid}/{o['name']}"
        parent = f"{sid}/{o['parent']}" if o.get("parent") else sid
        try:
            onto.relate(oid, "part_of", parent, project, source="blender")
        except Exception:
            onto.relate(oid, "part_of", sid, project, source="blender")
    onto.commit()
    return n
