"""
Live demonstration of GraphMemory. Run from the Alpha_Project folder:

    python -m GraphMemory.demo

It builds a tiny knowledge graph, shows associative recall via spreading
activation, strengthens synapses through use, and runs a forgetting pass.
Uses whatever embedder is available (semantic if sentence-transformers is
installed, otherwise the deterministic hashing fallback).
"""

from __future__ import annotations

import os
import tempfile

from .embeddings import HashingEmbedder, get_default_embedder
from .graph_memory import GraphMemory


def main() -> None:
    # Use a throwaway DB so the demo is repeatable.
    path = os.path.join(tempfile.gettempdir(), "graph_memory_demo.sqlite")
    if os.path.exists(path):
        os.remove(path)

    embedder = get_default_embedder()
    if isinstance(embedder, HashingEmbedder):
        backend = "hashing fallback (no local model found)"
    else:
        backend = f"semantic ({getattr(embedder, 'model_name', 'unknown')}, dim={embedder.dim})"

    m = GraphMemory(path, embedder=embedder)
    print(f"Embedder: {backend}\n")

    # --- teach Alpha some facts, as a graph -------------------------------
    print("Teaching facts...")
    m.relate("Nate", "building", "Alpha")
    m.relate("Alpha", "needs", "real intelligence")
    m.relate("real intelligence", "requires", "memory")
    m.relate("memory", "stored_as", "knowledge graph")
    m.relate("knowledge graph", "made_of", "nodes and edges")
    m.relate("Einstein", "studied", "Physics")
    m.relate("Physics", "includes", "Relativity")

    m.remember(
        "Nate wants Alpha to think and learn like a human brain, not just chat.",
        mentions=["Nate", "Alpha", "real intelligence"],
    )
    print(f"Graph now: {m.stats()}\n")

    # --- associative recall ----------------------------------------------
    for cue in ["Alpha", "memory", "Einstein"]:
        print(f"--- recall('{cue}') ---")
        result = m.recall(cue)
        for c in result.concepts[:6]:
            print(f"  {c.name:<22} activation={c.activation:.3f} sim={c.similarity:.3f}")
        if result.observations:
            print("  memories:")
            for o in result.observations[:3]:
                print(f"    - {o}")
        print()

    # --- strengthening through use ---------------------------------------
    print("Reinforcing 'Nate -> building -> Alpha' three more times...")
    for _ in range(3):
        m.relate("Nate", "building", "Alpha")
    src = m.storage.upsert_entity("Nate")
    dst = m.storage.upsert_entity("Alpha")
    print(f"  synapse weight is now {m.storage.get_edge_weight(src, dst, 'building')}\n")

    # --- forgetting -------------------------------------------------------
    print("Running a decay pass (factor=0.9, floor=0.05)...")
    pruned = m.decay(factor=0.9, floor=0.05)
    print(f"  pruned {pruned} faded synapses; graph now: {m.stats()}")

    m.close()


if __name__ == "__main__":
    main()
