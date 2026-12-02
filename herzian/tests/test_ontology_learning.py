"""The ontology learns: unknown types are promoted by evidence and placed, unknown relations are learned and widen,
repeated facts gain confidence, untyped entities are typed, names resolve, versions are kept, models extract."""
import json

from herzian.ontology import Ontology
from herzian.ontology import learn as L
from herzian.ontology.store import PROMOTE_AFTER


def test_a_claimed_type_becomes_real_after_repeated_evidence_and_is_placed():
    o = Ontology(":memory:")
    for i in range(int(PROMOTE_AFTER) - 1):
        o.add(f"g{i}", "cad.Gear")
    assert o.get("g0").type == "Entity" and "cad.Gear" not in o.types
    o.add("g9", "cad.Gear")
    assert o.types["cad.Gear"][0] == "Object"                   # beside the other cad types
    assert all(o.get(n).type == "cad.Gear" for n in ("g0", "g1", "g9"))
    assert [t["name"] for t in o.learned()["types"]] == ["cad.Gear"]


def test_a_type_named_like_a_known_one_goes_under_it():
    o = Ontology(":memory:")
    assert L.place(o, "software.HttpAPI") == "software.API"


def test_a_new_relation_is_learned_and_widens_with_use():
    o = Ontology(":memory:")
    o.add("a.py", "software.Module")
    o.add("b.py", "software.Module")
    o.add("Robot", "Agent")
    o.relate("a.py", "mirrors", "b.py")
    assert o.relations["mirrors"].domain == "software.Module"
    o.relate("Robot", "mirrors", "b.py")
    assert o.relations["mirrors"].domain == "Entity"             # the common ancestor of Module and Agent
    assert o.contradictions() == []


def test_repeated_assertions_raise_confidence():
    o = Ontology(":memory:")
    o.add("x", "Object")
    o.add("y", "Object")
    o.relate("x", "related_to", "y", confidence=0.4)
    c1 = o.conn.execute("SELECT confidence FROM relations").fetchone()[0]
    o.relate("x", "related_to", "y", confidence=0.4)
    assert o.conn.execute("SELECT confidence FROM relations").fetchone()[0] > c1


def test_an_untyped_entity_gets_its_type_from_its_relations():
    o = Ontology(":memory:")
    o.add("thing", "Entity")
    o.add("Helper", "software.Class")
    o.relate("thing", "defines", "Helper", strict=False)
    assert L.infer_types(o) == 1 and o.get("thing").type == "software.Module"


def test_resolution_aliases_merge_and_history():
    o = Ontology(":memory:")
    o.add("src/app/main.py", "software.Module")
    assert o.resolve("src\\app\\main.py").name == "src/app/main.py"
    assert o.resolve("main.py").name == "src/app/main.py"
    o.alias("src/app/main.py", "the entry point")
    assert o.resolve("The Entry Point").name == "src/app/main.py"
    o.add("main module", "software.Module")
    o.add("cfg", "software.Setting")
    o.relate("cfg", "configures", "main module")
    o.merge("src/app/main.py", "main module")
    assert o.get("main module") is None and o.resolve("main module").name == "src/app/main.py"
    assert [x.name for _, x in o.into(o.get("src/app/main.py"))] == ["cfg"]
    o.add("src/app/main.py", "software.Module", attrs={"lines": 10})
    assert o.history("src/app/main.py")[0]["attrs"] == {}


def test_a_model_extracts_typed_facts_and_known_names_resolve():
    o = Ontology(":memory:")
    o.add("calc.py", "software.Module")
    reply = json.dumps({"entities": [{"name": "calc.py", "type": "software.Module"}, {"name": "rounding bug", "type": "software.Bug"}],
                        "relations": [["rounding bug", "affects", "calc.py"]]})
    r = L.extract(o, "calc.py rounds wrong", lambda msgs, n: reply)
    assert r == {"entities": 1, "relations": 1, "refused": []}
    assert o.get("rounding bug").type == "software.Bug" and o.get("rounding bug").confidence == 0.5


def test_a_lesson_links_to_what_it_concerns():
    o = Ontology(":memory:")
    o.add("calc.py", "software.Module")
    assert L.link(o, "lesson", "lesson-1", "Floats in calc.py need rounding") == ["calc.py"]
    assert o.get("lesson-1").type == "herzian.Lesson"


def test_learned_schema_survives_a_restart(tmp_path):
    p = str(tmp_path / "o.sqlite")
    o = Ontology(p)
    o.define_type("robotics.Joint", "Object")
    o.add("a", "Object")
    o.add("b", "Object")
    o.relate("a", "drives", "b")
    o.close()
    again = Ontology(p)
    assert "robotics.Joint" in again.types and "drives" in again.relations


def test_the_harness_knows_itself_and_drops_what_is_gone():
    from herzian.ontology.operational import index, who_can
    from herzian.instruments.tools import Tool
    o = Ontology(":memory:")
    t = Tool("blender_render", "render", {}, [], "run", lambda ctx: "", "3d")
    st = index(o, models={"backends": {"vision": {"can": ["describe_image"], "model": "llava", "where": "local", "up": True}}},
               instruments=[{"name": "env:blender", "kind": "environment", "available": True, "tools": ["blender_render"], "description": ""}],
               tools=[t], environments=[{"name": "blender", "available": True, "tools": ["blender_render"]}])
    assert st["entities"] > 0
    assert who_can(o, "describe_image") == ["model:vision"] and who_can(o, "3d") == ["tool:blender_render"]
    assert [x.name for _, x in o.out(o.get("instrument:env:blender", "herzian"), "offers")] == ["tool:blender_render"]
    index(o, models={"backends": {}}, instruments=[], tools=[])
    assert o.get("model:vision", "herzian") is None


def test_a_blender_scene_becomes_typed_3d_knowledge():
    from herzian.ontology.cad import index_scene
    o = Ontology(":memory:")
    scene = {"name": "Scene", "engine": "EEVEE", "frames": [1, 250], "camera": "Cam", "unit": "METRIC",
             "objects": [{"name": "Table", "type": "MESH", "location": [0, 0, 1], "dimensions": [2, 2, 2], "parent": None, "materials": ["Wood"]},
                         {"name": "Leg", "type": "MESH", "location": [1, 1, 0], "dimensions": [.1, .1, 1], "parent": "Table", "materials": []},
                         {"name": "Cam", "type": "CAMERA", "location": [5, 5, 5], "dimensions": [0, 0, 0], "parent": None, "materials": []}]}
    assert index_scene(o, "p", "scenes/t.blend", scene) == 5
    leg = o.resolve("Leg", "p")
    assert leg.type == "cad.Object" and o.resolve("Cam", "p").type == "cad.Camera"
    assert "scenes/t.blend" in [x.name for x in o.closure(leg, "part_of")]
    assert [x.name for _, x in o.out(o.resolve("Table", "p"), "has_material")] == ["scenes/t.blend#material/Wood"]
    index_scene(o, "p", "scenes/t.blend", {**scene, "objects": scene["objects"][:1]})
    assert o.resolve("Leg", "p") is None                      # the scene changed: the graph follows
