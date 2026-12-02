"""The operational ontology filled from what Herzian actually has: its models and what each can do, its
instruments and the tools they offer, its environments, its agents and its skills. Re-run whenever these change
(a model loads, an MCP server connects, a tool is forged); rows that no longer exist are dropped.

This is how the harness knows itself: the knowledge tool can answer "what can describe an image?" or "which
instrument offers blender_render?" from the same graph that holds the code, and the router, permissions and
memory all talk about the same named things.
"""
from __future__ import annotations

OPS = "herzian"          # the project the operational ontology lives under


def _cap(onto, name: str) -> str:
    cid = f"capability:{name}"
    onto.add(cid, "herzian.Capability", OPS, {"name": name}, source="harness")
    return cid


def index(onto, *, models: dict | None = None, instruments: list[dict] | None = None, tools: list | None = None,
          agents: list[dict] | None = None, skills: list[dict] | None = None, environments: list[dict] | None = None) -> dict:
    """models: ModelRouter.status(); instruments: InstrumentRegistry.describe(); tools: Tool objects (name, group,
    description); agents: profiles {name, tools?}; skills: {name, description}; environments: {name, available}."""
    keep: set[str] = set()

    def add(name, typ, attrs=None):
        onto.add(name, typ, OPS, attrs or {}, source="harness")
        keep.add(name)
        return name

    for t in tools or []:
        add(f"tool:{t.name}", "herzian.Tool", {"group": getattr(t, "group", ""), "perm": getattr(t, "perm", ""),
                                               "description": str(getattr(t, "description", ""))[:200]})
        g = getattr(t, "group", "")
        if g:
            keep.add(_cap(onto, g))
            onto.relate(f"tool:{t.name}", "provides", f"capability:{g}", OPS, source="harness", strict=False)
    for i in instruments or []:
        iid = add(f"instrument:{i['name']}", "herzian.Instrument", {"kind": i.get("kind", ""), "available": bool(i.get("available")),
                                                                     "description": i.get("description", "")})
        for tn in i.get("tools") or []:
            if str(tn).startswith("(error"):
                continue
            add(f"tool:{tn}", "herzian.Tool")
            onto.relate(iid, "offers", f"tool:{tn}", OPS, source="harness", strict=False)
    backends = (models or {}).get("backends") or {}
    for bname, b in backends.items():
        mid = add(f"model:{bname}", "herzian.Model", {"model": b.get("model", ""), "where": b.get("where", ""), "up": bool(b.get("up"))})
        for c in b.get("can") or []:
            keep.add(_cap(onto, c))
            onto.relate(mid, "provides", f"capability:{c}", OPS, source="harness", strict=False)
    for e in environments or []:
        eid = add(f"environment:{e['name']}", "herzian.Environment", {"available": bool(e.get("available"))})
        for tn in e.get("tools") or []:
            add(f"tool:{tn}", "herzian.Tool")
            onto.relate(f"tool:{tn}", "runs_in", eid, OPS, source="harness", strict=False)
    for a in agents or []:
        aid = add(f"agent:{a['name']}", "herzian.Agent", {"description": str(a.get("description", ""))[:200]})
        for tn in a.get("tools") or []:
            if onto.get(f"tool:{tn}", OPS) is not None:
                onto.relate(aid, "uses", f"tool:{tn}", OPS, source="harness", strict=False)
    for s in skills or []:
        add(f"skill:{s['name']}", "herzian.Skill", {"description": str(s.get("description", ""))[:200]})
    keep |= {n for (n,) in onto.conn.execute("SELECT name FROM entities WHERE project=? AND type='herzian.Capability'", (OPS,))}
    gone = 0
    for (n, t) in onto.conn.execute("SELECT name, type FROM entities WHERE project=? AND source='harness'", (OPS,)).fetchall():
        if n not in keep and t != "herzian.Capability":
            onto.remove(n, OPS)
            gone += 1
    onto.commit()
    return {"entities": len(keep), "removed": gone}


def who_can(onto, capability: str) -> list[str]:
    """Models and tools that provide a capability: the question the router and the model both ask."""
    e = onto.get(f"capability:{capability}", OPS)
    return [] if e is None else sorted(x.name for _, x in onto.into(e, "provides"))
