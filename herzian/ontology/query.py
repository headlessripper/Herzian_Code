"""The `knowledge` tool: what the ontology knows about a name, pulled by the model when it needs it
(spec §3.5: pull, not push). Answers are short, structured text built from typed rows, no model call.

    knowledge("ObjectiveProcess")                    -> where it is defined, what it is, its relations
    knowledge("process.py", "dependents")            -> every module that depends on it, transitively
    knowledge("calc.py", "tests")                    -> tests that cover it
    knowledge("Module", "list")                      -> entities of a type
"""
from __future__ import annotations

from Core.config import setting

from .schema import TYPES
from .store import Ontology

KNOWLEDGE_ITEMS = setting("HERZIAN_KNOWLEDGE_ITEMS", 25, "Most items one knowledge-tool answer lists.")

ASKS = ("about", "dependents", "dependencies", "tests", "callers", "callees", "members", "list", "check", "who_can", "learned")


def _type_named(text: str, types=None) -> str | None:
    t = text.strip()
    for k in (types or TYPES):
        if k == t or k.split(".")[-1].lower() == t.lower():
            return k
    return None


def answer(onto: Ontology, project: str, name: str, ask: str = "about") -> str:
    ask = (ask or "about").strip().lower()
    n = int(KNOWLEDGE_ITEMS)
    if ask not in ASKS:
        return f"error: ask is one of {', '.join(ASKS)}"
    if ask == "who_can":                              # the harness's own knowledge: which models and tools can do it
        from .operational import who_can
        found = who_can(onto, name.strip())
        return f"{name}: " + (", ".join(found) if found else "nothing known provides it")
    if ask == "learned":
        lt = onto.learned()
        return ("types learned: " + (", ".join(f"{t['name']} < {t['parent']}" for t in lt["types"]) or "none") +
                "\nrelations learned: " + (", ".join(f"{r['name']} ({r['domain']} -> {r['range']})" for r in lt["relations"]) or "none") +
                "\nawaiting evidence: " + (", ".join(f"{k} x{v}" for k, v in lt["pending"].items()) or "none"))
    if ask == "check":
        bad = onto.contradictions(project)
        return "no contradictions" if not bad else "\n".join(bad[:n])
    if ask == "list":
        t = _type_named(name, onto.types)
        if t is None:
            return f"error: no type {name}; types: {', '.join(sorted(onto.types))}"
        items = onto.of_type(t, project)
        return f"{len(items)} {t}:\n" + "\n".join(f"- {e.name}" for e in items[:n]) + ("\n…" if len(items) > n else "")
    hit = onto.resolve(name, project)                 # entity resolution first: an alias or the path written another way
    hits = [hit] if hit is not None else onto.find(name, project)
    if not hits:
        st = onto.stats(project)
        return (f"nothing named {name!r} in the project's knowledge ({st['entities']} entities indexed)."
                + (" The index is empty: it fills when a job starts in this project." if not st["entities"] else ""))
    e = hits[0]
    others = [h.name for h in hits[1:6]]
    tail = ("\nAlso matching: " + ", ".join(others)) if others else ""
    if ask == "about":
        return onto.describe(e) + tail
    if ask == "dependents":
        xs = [x for x in onto.closure(e, "depends_on", reverse=True)]
        return f"{len(xs)} depend on {e.name} (directly or not):\n" + "\n".join(f"- {x.name}" for x in xs[:n]) + tail
    if ask == "dependencies":
        xs = onto.closure(e, "depends_on")
        return f"{e.name} depends on {len(xs)}:\n" + "\n".join(f"- {x.name} [{x.type}]" for x in xs[:n]) + tail
    if ask == "tests":
        target = [e] + [x for _, x in onto.out(e, "defines")]
        tests = {t.name for x in target for _, t in onto.into(x, "tests")}
        return (f"{len(tests)} test files/tests cover {e.name}:\n" + "\n".join(f"- {t}" for t in sorted(tests)[:n])) if tests \
            else f"no tests are known to cover {e.name}" + tail
    if ask == "callers":
        xs = [x for _, x in onto.into(e, "calls")]
        return f"{len(xs)} call {e.name}:\n" + "\n".join(f"- {x.name}" for x in xs[:n]) + tail
    if ask == "callees":
        xs = [x for _, x in onto.out(e, "calls")]
        return f"{e.name} calls {len(xs)}:\n" + "\n".join(f"- {x.name}" for x in xs[:n]) + tail
    xs = [x for _, x in onto.into(e, "member_of")] or [x for _, x in onto.out(e, "defines")]
    return f"{e.name} has {len(xs)}:\n" + "\n".join(f"- {x.name} [{x.type}]" for x in xs[:n]) + tail
