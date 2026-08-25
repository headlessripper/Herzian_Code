# GraphMemory — Phase 1 of Alpha

An associative, self-strengthening knowledge-graph memory. Standalone and fully
tested in isolation; it will be hooked into Alpha's `Brain` in a later phase.

## The idea (brain → code)

| Brain | GraphMemory |
|---|---|
| Concepts / entities | **nodes** (`entities` table) |
| Synapses | **weighted, typed edges** (`relations` table) |
| Synaptic strength | edge **weight** — rises with use, decays with time |
| "Fire together, wire together" (Hebbian) | co-recalled / co-mentioned nodes get their edge strengthened |
| A cue lighting up a memory | **vector similarity** finds seed nodes |
| One thought summoning related ones | **spreading activation** across strong edges |
| Forgetting / pruning | **decay** pass weakens unused edges and prunes dead ones |
| Long-term memory on disk | **SQLite** (source of truth) |
| Active working recall | **NetworkX** graph in RAM (rebuilt from SQLite) |

The old Alpha `Brain` wiped all memory every 24 hours. This replaces that with
decay: used memories persist, unused ones fade.

## Layout

```
GraphMemory/
  embeddings.py    # pluggable text→vector: local model / sentence-transformers / hashing fallback
  storage.py       # SQLite: entities, relations, observations, mentions
  activation.py    # spreading activation over the in-memory graph
  graph_memory.py  # GraphMemory: ties it together (add/relate/remember/recall/decay)
  demo.py          # runnable demonstration
  tests/           # 23 tests (pytest)
```

## Install

```bash
pip install numpy networkx
# For semantic embeddings, either drop a sentence-transformers model FOLDER
# (e.g. all-MiniLM-L12-v2) in the project dir and install:
pip install transformers torch
# ...or:  pip install sentence-transformers
```

If no model is available it uses a built-in deterministic hashing embedder, so
it always runs.

## Try it

```bash
# from the Alpha_Project folder
python -m GraphMemory.demo
python -m pytest GraphMemory/tests -q
```

## Use it

```python
from GraphMemory import GraphMemory

m = GraphMemory("graph_memory.sqlite")          # auto-detects a local model in cwd

m.relate("Nate", "building", "Alpha")           # assert a relationship (a synapse)
m.relate("Alpha", "needs", "real intelligence")
m.remember("Nate wants Alpha to learn like a brain",
           mentions=["Nate", "Alpha"])          # store a raw memory + link concepts

result = m.recall("Alpha")                       # associative recall
print(result.as_context())                       # compact text block for an LLM prompt
```

## Key API

- `add_concept(name, type)` — add/refresh a node.
- `relate(src, relation, dst, weight_delta=1.0)` — create/strengthen a synapse.
- `remember(text, mentions=[...])` — store an observation linked to concepts.
- `recall(query, top_k_seeds, hops, ...) -> RecallResult` — cue → seeds → spreading activation.
- `decay(factor=0.95, floor=0.05) -> int` — forgetting pass; returns pruned-edge count.
- `set_extractor(fn)` — install `text -> [concept names]`. **This is the seam Alpha's LLM fills** so `remember(text)` can auto-extract entities.

## The seam to Alpha (later phase)

`remember(text)` currently needs `mentions=[...]` passed explicitly — no fake
NLP here. When wired into Alpha, the LLM becomes the `extractor`: it reads text,
returns the concepts and relations, and GraphMemory stores the graph. Nothing
else about this module changes.

## Notes / next

- Recall reinforces co-recalled seeds, so the edge count grows through use; the
  `decay` pass is what balances that. Tune `factor`/`floor` on a slow timer.
- Vector search is brute-force over node embeddings — fine into the hundreds of
  thousands of nodes. Swap in FAISS / `sqlite-vec` only if it ever gets slow.
- Deep traversal uses in-memory NetworkX; migrate the graph layer to Kùzu only
  if that outgrows RAM (years away for a single user).
