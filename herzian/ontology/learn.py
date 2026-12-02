"""How the ontology learns instead of being written by hand.

The seed schema (schema.py) only starts it. From then on:

    place        a new type is put under a parent: by a placer (a model or an embedder) when one is attached,
                 else by its name (cad.Gear sits with the cad types; HttpAPI ends like API) and by the relations
                 the entities that claimed it take part in
    infer_types  an entity stored as plain Entity gets a type from what it is related to (the domains and ranges
                 its relations require) or, with an embedder, from the typed entities it resembles
    extract      a model reads text (a lesson, a page, a README) and proposes typed entities and relations; they
                 are resolved against what is known, checked against the schema, and kept at the confidence
                 extraction earns; unknown types and relations enter through the open world and are promoted
                 by evidence like any other
    link         a lesson or an episode is tied to the things it concerns, so memory and knowledge meet

Nothing here is trusted blindly: every learned row carries its source and a confidence below what a parser's
deterministic facts get, and repeated evidence is what raises it (store.relate reinforces).
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Callable

from Core.config import setting

from .schema import ancestors, common_ancestor

EXTRACT_TOKENS = setting("HERZIAN_ONTO_EXTRACT_TOKENS", 600, "Reply tokens the model may use to extract entities and relations from text.")
EXTRACT_CONFIDENCE = setting("HERZIAN_ONTO_EXTRACT_CONFIDENCE", 0.5, "Confidence of a fact a model extracted (parsers' facts get 1.0).")
INFER_NEIGHBOURS = setting("HERZIAN_ONTO_INFER_NEIGHBOURS", 5, "Typed neighbours that vote on an untyped entity's type.")
INFER_MIN_SIMILARITY = setting("HERZIAN_ONTO_INFER_MIN_SIM", 0.55, "Similarity below which a neighbour's type does not count.")


def _suffix(name: str) -> str:
    return name.rsplit(".", 1)[-1]


def place(onto, name: str) -> str:
    """The parent a new type should have."""
    cands = sorted(onto.types)
    if callable(getattr(onto, "placer", None)):
        try:
            p = onto.placer(name, cands)
            if p in onto.types and p != name:
                return p
        except Exception:
            pass
    leaf = _suffix(name)
    # its name ends like a known type: HttpAPI -> API, GearMesh -> Mesh
    tails = [t for t in cands if t != name and leaf.lower().endswith(_suffix(t).lower()) and len(_suffix(t)) >= 3]
    if tails:
        return max(tails, key=lambda t: (len(_suffix(t)), len(ancestors(t, onto.types))))
    # the relations its claimants take part in say what they must be
    need = _required(onto, onto.conn.execute("SELECT eid FROM claims WHERE claimed=?", (name,)).fetchall())
    if need and need != "Entity":
        return need
    # its domain: sit beside the domain's types, under the parent they share most
    if "." in name:
        dom = name.split(".", 1)[0] + "."
        parents = Counter(onto.types[t][0] for t in cands if t.startswith(dom) and onto.types[t][0]
                          and not str(onto.types[t][0]).startswith(dom))
        if parents:
            return parents.most_common(1)[0][0]
    return "Entity"


def _required(onto, eids) -> str:
    """The most specific type every relation of these entities requires of them (Entity when none do)."""
    need = None
    for (eid,) in eids:
        for col, end in (("src", "domain"), ("dst", "range")):
            for (rel,) in onto.conn.execute(f"SELECT rel FROM relations WHERE {col}=?", (eid,)):
                r = onto.relations.get(rel)
                if r is None:
                    continue
                t = getattr(r, end)
                need = t if need is None else (t if onto.is_a(t, need) else need if onto.is_a(need, t)
                                               else common_ancestor(t, need, onto.types))
    return need or "Entity"


def _cos(a, b) -> float:
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def make_placer(embed: Callable[[list[str]], list[list[float]]]):
    """A placer that puts a new type under the existing type whose name and description it reads most like."""
    def placer(name: str, cands: list[str]) -> str:
        texts = [f"{_suffix(name)}"] + [f"{_suffix(t)}: {t}" for t in cands]
        vecs = embed(texts)
        if not vecs or len(vecs) != len(texts):
            return ""
        best = max(range(1, len(texts)), key=lambda i: _cos(vecs[0], vecs[i]))
        return cands[best - 1] if _cos(vecs[0], vecs[best]) >= float(INFER_MIN_SIMILARITY) else ""
    return placer


def infer_types(onto, project: str | None = None, embed: Callable[[list[str]], list[list[float]]] | None = None,
                limit: int = 500) -> int:
    """Give plain-Entity rows a type. Returns how many were typed."""
    q = "SELECT id, name, attrs FROM entities WHERE type='Entity'" + (" AND project=?" if project is not None else "")
    rows = onto.conn.execute(q + f" LIMIT {int(limit)}", (project,) if project is not None else ()).fetchall()
    if not rows:
        return 0
    typed = []
    if embed is not None:
        tq = "SELECT name, type FROM entities WHERE type!='Entity' AND confidence>=0.5" + (" AND project=?" if project is not None else "")
        typed = onto.conn.execute(tq + " LIMIT 2000", (project,) if project is not None else ()).fetchall()
    tvecs = embed([n for n, _ in typed]) if typed and embed is not None else []
    done = 0
    with onto._lock:
        for eid, name, attrs in rows:
            t = _required(onto, [(eid,)])
            if t == "Entity" and tvecs:
                v = embed([name])[0]
                sims = sorted(((_cos(v, tv), typed[i][1]) for i, tv in enumerate(tvecs)), reverse=True)[:int(INFER_NEIGHBOURS)]
                votes = Counter(tt for s, tt in sims if s >= float(INFER_MIN_SIMILARITY))
                if votes:
                    t = votes.most_common(1)[0][0]
            if t != "Entity":
                onto.conn.execute("UPDATE entities SET type=?, source='inferred', confidence=MAX(confidence, 0.5) WHERE id=?", (t, eid))
                done += 1
    return done


EXTRACT_PROMPT = ("Extract the things this text names and how they relate. Reply with JSON only: "
                  '{"entities": [{"name": "...", "type": "..."}], "relations": [["subject", "relation", "object"]]}. '
                  "Use these types when one fits (a new dotted type like domain.Kind is allowed when none does): {types}. "
                  "Prefer these relations: {rels}. Names as the text writes them; no more than 20 entities.")


def extract(onto, text: str, chat: Callable[[list[dict], int], str], project: str = "", source: str = "extracted") -> dict:
    """A model reads `text` and proposes typed facts; returns {"entities": n, "relations": n, "refused": [...]}."""
    prompt = EXTRACT_PROMPT.replace("{types}", ", ".join(sorted(onto.types))[:1500]).replace(
        "{rels}", ", ".join(sorted(onto.relations))[:600])
    try:
        raw = chat([{"role": "system", "content": prompt}, {"role": "user", "content": text[:6000]}], int(EXTRACT_TOKENS)) or ""
    except Exception as e:
        return {"entities": 0, "relations": 0, "refused": [f"the model could not answer: {str(e)[:80]}"]}
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    conf = float(EXTRACT_CONFIDENCE)
    names: dict[str, str] = {}
    ents = rels = 0
    refused: list[str] = []
    for e in (data.get("entities") or [])[:20]:
        name, typ = str(e.get("name", "")).strip(), str(e.get("type", "Entity")).strip() or "Entity"
        if not name:
            continue
        hit = onto.resolve(name, project)
        if hit is not None:                              # entity resolution: the known thing, not a duplicate
            names[name] = hit.name
            continue
        onto.add(name, typ, project, {"from": source}, source=source, confidence=conf)
        names[name] = name
        ents += 1
    for r in (data.get("relations") or [])[:40]:
        if not (isinstance(r, (list, tuple)) and len(r) == 3):
            continue
        a, rel, b = (str(x).strip() for x in r)
        rel = re.sub(r"\W+", "_", rel.lower()).strip("_")
        a = names.get(a) or (onto.resolve(a, project).name if onto.resolve(a, project) else "")
        b = names.get(b) or (onto.resolve(b, project).name if onto.resolve(b, project) else "")
        if not (a and b and rel):
            continue
        try:
            onto.relate(a, rel, b, project, source=source, confidence=conf, strict=False)
            rels += 1
        except Exception as e:
            refused.append(f"{a} {rel} {b}: {e}")
    onto.commit()
    return {"entities": ents, "relations": rels, "refused": refused}


def link(onto, kind: str, name: str, text: str, project: str = "", attrs: dict | None = None) -> list[str]:
    """Record a lesson or episode as a typed entity and tie it to the known things its text mentions."""
    onto.add(name, "herzian.Lesson" if kind == "lesson" else "herzian.Episode", project, {**(attrs or {}), "text": text[:500]},
             source="memory", confidence=0.9)
    tied = []
    for tok in dict.fromkeys(re.findall(r"[\w./\\-]{3,}", text or "")):
        e = onto.resolve(tok, project)
        if e is not None and e.name != name and not e.type.startswith("herzian.Lesson"):
            onto.relate(name, "concerns", e.name, project, source="memory", strict=False)
            tied.append(e.name)
        if len(tied) >= 12:
            break
    onto.commit()
    return tied
