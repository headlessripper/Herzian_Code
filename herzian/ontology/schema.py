"""What kinds of things exist and how they may relate (spec §3.6).

Three layers: an upper ontology shared by every domain, domain ontologies (software first), and the
operational ontology of Herzian itself. Types are dotted names; a type's parent makes `is_a`
transitive. Relations carry a domain and range (checked with `is_a`) and whether they are
transitive or must stay acyclic. The schema is open: an unknown type is stored as `Entity` with
low confidence, so new kinds of things can be recorded before they are modelled.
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
    "Place": ("Entity", "where something is"),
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
]}


def ancestors(t: str) -> list[str]:
    out = []
    while t is not None and t in TYPES and t not in out:
        out.append(t)
        t = TYPES[t][0]
    return out


def is_a(t: str, ancestor: str) -> bool:
    return ancestor in ancestors(t)


def known(t: str) -> bool:
    return t in TYPES


def check(src_type: str, relation: str, dst_type: str) -> str:
    """'' when the relation fits its domain and range, else why not."""
    r = RELATIONS.get(relation)
    if r is None:
        return f"unknown relation {relation}"
    if not is_a(src_type, r.domain):
        return f"{relation} needs a {r.domain} first, not a {src_type}"
    if not is_a(dst_type, r.range):
        return f"{relation} needs a {r.range} second, not a {dst_type}"
    return ""
