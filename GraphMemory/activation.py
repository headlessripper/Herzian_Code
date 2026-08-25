"""
Spreading activation over the in-memory graph.

Brain analogy: a cue lights up a few starting nodes (sensory recognition), and
activation then flows outward across synapses. Strong edges carry more signal;
each hop attenuates it, so nearby, strongly-connected concepts light up most.
This is how one thought summons related thoughts.

The graph is a networkx.DiGraph whose edges carry a 'weight' attribute
(synaptic strength). Activation is treated as flowing along edges in both
directions by default, because recall is associative, not one-way.
"""

from __future__ import annotations

import networkx as nx


def spread_activation(
    graph: nx.DiGraph,
    seeds: dict[int, float],
    hops: int = 2,
    hop_decay: float = 0.5,
    bidirectional: bool = True,
) -> dict[int, float]:
    """Propagate activation from `seeds` outward.

    Args:
        graph: DiGraph with 'weight' on each edge.
        seeds: {node_id: initial_activation}. Usually the vector-similarity hits.
        hops: how many synaptic steps activation travels.
        hop_decay: per-hop attenuation (0<hop_decay<=1). Lower = more local.
        bidirectional: if True, activation flows across edges in either direction.

    Returns:
        {node_id: total_activation} accumulated over all hops, including seeds.
    """
    activation: dict[int, float] = dict(seeds)
    frontier: dict[int, float] = dict(seeds)

    for _ in range(hops):
        next_frontier: dict[int, float] = {}
        for node, act in frontier.items():
            if node not in graph:
                continue
            neighbors = _weighted_neighbors(graph, node, bidirectional)
            total_w = sum(w for _, w in neighbors)
            if total_w <= 0:
                continue
            for neighbor, w in neighbors:
                # Signal received is proportional to this synapse's share of the
                # node's outgoing strength, times the incoming activation and the
                # per-hop attenuation.
                delta = act * (w / total_w) * hop_decay
                if delta <= 1e-9:
                    continue
                activation[neighbor] = activation.get(neighbor, 0.0) + delta
                next_frontier[neighbor] = next_frontier.get(neighbor, 0.0) + delta
        frontier = next_frontier
        if not frontier:
            break

    return activation


def _weighted_neighbors(
    graph: nx.DiGraph, node: int, bidirectional: bool
) -> list[tuple[int, float]]:
    out: dict[int, float] = {}
    for _, dst, data in graph.out_edges(node, data=True):
        out[dst] = out.get(dst, 0.0) + float(data.get("weight", 1.0))
    if bidirectional:
        for src, _, data in graph.in_edges(node, data=True):
            out[src] = out.get(src, 0.0) + float(data.get("weight", 1.0))
    return list(out.items())
