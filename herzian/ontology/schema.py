"""What kinds of things exist and how they may relate (spec §3.6).

Three layers: an upper ontology shared by every domain, domain ontologies (software first), and the
operational ontology of Herzian itself. Types are dotted names; a type's parent makes `is_a`
transitive. Relations carry a domain and range (checked with `is_a`) and whether they are
transitive or must stay acyclic.

What is written here is only the seed. The schema an Ontology uses is data that grows (store.py, learn.py):
types and relations it has never seen are recorded, promoted to real types once the evidence repeats, placed
under the parent their relations and their names point to, and relations widen their domain and range as they
are used. The functions below take the live tables; without them they read the seed.
"""
from __future__ import annotations

from dataclasses import dataclass

# name -> (parent, description)
TYPES: dict[str, tuple[str | None, str]] = {
    # upper ontology
    "Entity": (None, "anything that can be named"),
    "Object": ("Entity", "a thing that persists: a file, a part, a machine"),
    "Agent": ("Entity", "something that acts: a person, a model, a worker"),
    "Event": ("Entity", "something that happens at a time"),
    "Process": ("Event", "an event with steps that takes time"),
    "Action": ("Event", "an event an agent causes"),
    "State": ("Entity", "how something is at a time"),
    "Property": ("Entity", "a quality or setting of something"),
    "Resource": ("Object", "something used to get work done"),
    "Space": ("Entity", "a region or extent"),
    "Place": ("Space", "where something is"),
    "Time": ("Entity", "a moment or a span of time"),
    "Person": ("Agent", "a human"),
    # software domain
    "software.Repository": ("Object", "a project folder under version control"),
    "software.Package": ("Object", "a folder of modules"),
    "software.Module": ("Object", "one source file"),
    "software.TestFile": ("software.Module", "a source file of tests"),
    "software.Class": ("Object", "a class"),
    "software.Function": ("Object", "a function"),
    "software.Method": ("software.Function", "a function defined in a class"),
    "software.Test": ("software.Function", "a test function"),
    "software.Dependency": ("Resource", "an external package the code imports"),
    "software.Setting": ("Property", "a tunable the code reads"),
    "software.Failure": ("State", "a test or command failing"),
    "software.Bug": ("State", "a defect in the code"),
    "software.API": ("Object", "an interface others call: an HTTP endpoint, a public module surface"),
    "software.Build": ("Process", "compiling, bundling or packaging"),
    # 3D and CAD (the Blender environment fills these in)
    "cad.Document": ("Object", "a 3D or CAD file"),
    "cad.Scene": ("Object", "a scene inside a 3D document"),
    "cad.Object": ("Object", "something placed in a scene"),
    "cad.Camera": ("cad.Object", "a camera in a scene"),
    "cad.Light": ("cad.Object", "a light in a scene"),
    "cad.Mesh": ("Resource", "geometry an object shows"),
    "cad.Material": ("Resource", "how a surface looks"),
    # Herzian's own world
    "herzian.Model": ("Agent", "a language or specialist model"),
    "herzian.Agent": ("Agent", "a worker the lead model dispatches"),
    "herzian.Tool": ("Resource", "one callable the model can use"),
    "herzian.Skill": ("Resource", "reusable instructions"),
    "herzian.Instrument": ("Resource", "a provider of tools: MCP server, API, app"),
    "herzian.Environment": ("Object", "a world Herzian acts in: a repo, a CAD document, a simulator"),
    "herzian.Job": ("Process", "a unit of work"),
    "herzian.Capability": ("Property", "something an agent, model or tool can do"),
    "herzian.Permission": ("Property", "what an action is allowed to do"),
    "herzian.Task": ("Process", "a step of a job"),
    "herzian.ExecutionState": ("State", "where a job or an action stands"),
    "herzian.Episode": ("Event", "a job as it was lived"),
    "herzian.Lesson": ("Resource", "something learned from an outcome"),
}


@dataclass(frozen=True)
class Relation:
    name: str
    domain: str
    range: str
    transitive: bool = False
    acyclic: bool = False
    inverse: str = ""
    description: str = ""


RELATIONS: dict[str, Relation] = {r.name: r for r in [
    Relation("part_of", "Entity", "Entity", transitive=True, acyclic=True, inverse="has_part", description="is a part of"),
    Relation("defines", "software.Module", "Object", inverse="defined_in", description="a module defines a class or function"),
    Relation("member_of", "software.Function", "software.Class", inverse="has_member", description="a method belongs to a class"),
    Relation("imports", "software.Module", "Object", inverse="imported_by", description="a module imports a module or package"),
    Relation("depends_on", "Object", "Object", transitive=True, inverse="needed_by", description="needs, directly or through others"),
    Relation("calls", "software.Function", "software.Function", inverse="called_by", description="a function calls another"),
    Relation("inherits", "software.Class", "software.Class", transitive=True, acyclic=True, inverse="inherited_by"),
    Relation("tests", "software.Module", "Object", inverse="tested_by", description="a test file or test covers code"),
    Relation("uses", "Entity", "Resource", inverse="used_by"),
    Relation("configures", "software.Setting", "Object", inverse="configured_by"),
    Relation("provides", "Entity", "herzian.Capability", inverse="provided_by"),
    Relation("causes", "Event", "Entity", inverse="caused_by"),
    Relation("related_to", "Entity", "Entity", inverse="related_to"),
    Relation("offers", "herzian.Instrument", "herzian.Tool", inverse="offered_by", description="an instrument offers a tool"),
    Relation("runs_in", "Entity", "herzian.Environment", inverse="hosts", description="acts or lives in an environment"),
    Relation("concerns", "Entity", "Entity", inverse="concerned_in", description="a lesson or episode is about something"),
    Relation("affects", "software.Bug", "Object", inverse="affected_by"),
    Relation("produces", "Process", "Object", inverse="produced_by", description="a build or job makes an artifact"),
    Relation("has_material", "cad.Object", "cad.Material", inverse="material_of"),
    Relation("shows", "cad.Object", "cad.Mesh", inverse="shown_by"),
    Relation("same_as", "Entity", "Entity", inverse="same_as", description="two names for one thing (entity resolution)"),
]}


def ancestors(t: str, types: dict | None = None) -> list[str]:
    types = TYPES if types is None else types
    out = []
    while t is not None and t in types and t not in out:
        out.append(t)
        t = types[t][0]
    return out


def is_a(t: str, ancestor: str, types: dict | None = None) -> bool:
    return ancestor in ancestors(t, types)


def known(t: str, types: dict | None = None) -> bool:
    return t in (TYPES if types is None else types)


def common_ancestor(a: str, b: str, types: dict | None = None) -> str:
    """The most specific type both are: what a learned relation's domain widens to."""
    up = ancestors(b, types)
    return next((t for t in ancestors(a, types) if t in up), "Entity")


def check(src_type: str, relation: str, dst_type: str, types: dict | None = None, relations: dict | None = None) -> str:
    """'' when the relation fits its domain and range, else why not."""
    r = (RELATIONS if relations is None else relations).get(relation)
    if r is None:
        return f"unknown relation {relation}"
    if not is_a(src_type, r.domain, types):
        return f"{relation} needs a {r.domain} first, not a {src_type}"
    if not is_a(dst_type, r.range, types):
        return f"{relation} needs a {r.range} second, not a {dst_type}"
    return ""
