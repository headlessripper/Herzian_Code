"""Semantic code search over the ontology's code entities: "where do we retry failed requests?".

Each class and function is embedded once from its name, signature and docstring line (by the
embed_code specialist role) and cached in the ontology database per embedding model; a query is
embedded the same way and ranked by cosine similarity.
"""
from __future__ import annotations

import math
import struct

from Core.config import setting

from .store import Ontology

CODE_SEARCH_MAX = setting("ALPHA_AC_CODE_SEARCH_MAX", 4000, "Most code entities one project embeds for semantic search.")
CODE_SEARCH_BATCH = setting("ALPHA_AC_CODE_SEARCH_BATCH", 64, "Entities embedded per call while building the search index.")
CODE_SEARCH_RESULTS = setting("ALPHA_AC_CODE_SEARCH_RESULTS", 10, "Results one code_search returns.")

_KINDS = ("software.Class", "software.Function")


def _pack(v: list[float]) -> bytes:
    return struct.pack(f"{len(v)}f", *v)


def _unpack(b: bytes) -> list[float]:
    return list(struct.unpack(f"{len(b) // 4}f", b))


def _unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def entity_text(e) -> str:
    a = e.attrs
    return " ".join(p for p in (e.name.split("::")[-1], a.get("sig", ""), a.get("doc", ""), e.name.split("::")[0]) if p)


def search(onto: Ontology, project: str, query: str, embed) -> str:
    """`embed(texts) -> (vectors, model)` or None. Returns a short ranked list for the model."""
    onto.conn.execute("CREATE TABLE IF NOT EXISTS vectors (entity INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE, "
                      "model TEXT NOT NULL, vec BLOB NOT NULL, PRIMARY KEY (entity, model))")
    q = embed([query])
    if q is None:
        return "error: no embedding model is available for code search"
    (qv,), model = q
    qv = _unit(qv)
    ents = [e for t in _KINDS for e in onto.of_type(t, project)][:int(CODE_SEARCH_MAX)]
    if not ents:
        return "the project's code is not indexed yet (it is indexed when a job or conversation starts here)"
    have = {eid: vec for eid, vec in onto.conn.execute("SELECT entity, vec FROM vectors WHERE model=?", (model,))}
    todo = [e for e in ents if e.id not in have]
    b = int(CODE_SEARCH_BATCH)
    for i in range(0, len(todo), b):
        chunk = todo[i:i + b]
        got = embed([entity_text(e) for e in chunk])
        if got is None or got[1] != model:
            break
        for e, v in zip(chunk, got[0]):
            blob = _pack(_unit(v))
            have[e.id] = blob
            onto.conn.execute("INSERT OR REPLACE INTO vectors(entity, model, vec) VALUES (?,?,?)", (e.id, model, blob))
    onto.commit()
    scored = []
    for e in ents:
        blob = have.get(e.id)
        if blob is None:
            continue
        v = _unpack(blob)
        if len(v) != len(qv):
            continue
        scored.append((sum(x * y for x, y in zip(v, qv)), e))
    scored.sort(key=lambda t: -t[0])
    top = scored[:int(CODE_SEARCH_RESULTS)]
    if not top:
        return "nothing found"
    return f"closest code to {query!r} ({model}):\n" + "\n".join(
        f"- {e.name}" + (f" ({e.attrs.get('file')}:{e.attrs.get('line')})" if e.attrs.get("line") else "")
        + (f" — {e.attrs['doc']}" if e.attrs.get("doc") else "") + f"  [{s:.2f}]" for s, e in top)
