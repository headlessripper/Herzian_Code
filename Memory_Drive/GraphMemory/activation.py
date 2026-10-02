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

from Core.config import setting

HOPS = setting("ALPHA_SPREAD_HOPS", 2, "Hops activation spreads through the memory graph.")
HOP_DECAY = setting("ALPHA_SPREAD_HOP_DECAY", 0.5, "Activation kept per hop.")
BRIDGE_DECAY = setting("ALPHA_SPREAD_BRIDGE_DECAY", 0.5,
                       "Extra damping when activation crosses a category (is_a) link.")


def fan_factor(graph, node, fan_ref) -> float:
    """The fan effect (Anderson, 1974): the more things a concept is linked to,
    the less any one cue through it means. A node with more than `fan_ref`
    links receives activation scaled by sqrt(fan_ref/degree), so a hub like
    "name" cannot pull in everything."""
    if not fan_ref:
        return 1.0
    deg = graph.degree(node) if node in graph else 0
    return 1.0 if deg <= fan_ref else (fan_ref / deg) ** 0.5


def spread_activation(
    graph: nx.DiGraph,
    seeds: dict[int, float],
    hops: int = HOPS,
    hop_decay: float = HOP_DECAY,
    bidirectional: bool = True,
    *,
    category_relation: str = "is_a",
    bridge_decay: float = BRIDGE_DECAY,
    fan_out_cap: int | None = None,
    track_bridged: bool = False,
    fan_ref: float | None = None,
) -> dict[int, float] | tuple[dict[int, float], set[int]]:
    """Propagate activation from `seeds` outward.

    Args:
        graph: DiGraph with 'weight' on each edge.
        seeds: {node_id: initial_activation}. Usually the vector-similarity hits.
        hops: how many synaptic steps activation travels.
        hop_decay: per-hop attenuation (0<hop_decay<=1). Lower = more local.
        bidirectional: if True, activation flows across edges in either direction.
        category_relation: edge type that represents hierarchical (is_a) relations.
        bridge_decay: additional attenuation multiplier for relays across category_relation edges.
        fan_out_cap: if set, only top-N category_relation edges (by weight) fire from category nodes.
        track_bridged: if True, return (activation, set of nodes reached via category_relation edges).

    Returns:
        If track_bridged=False: {node_id: total_activation} accumulated over all hops, including seeds.
        If track_bridged=True: ({node_id: total_activation}, {node_ids reached via category_relation edges}).
    """
    activation: dict[int, float] = dict(seeds)
    frontier: dict[int, float] = dict(seeds)
    bridged: set[int] = set()

    for _ in range(hops):
        next_frontier: dict[int, float] = {}
        for node, act in frontier.items():
            if node not in graph:
                continue
            neighbors = _typed_neighbors(graph, node, bidirectional, category_relation)
            # Fan-out cap only limits category_relation relays leaving a category node.
            is_category = graph.nodes[node].get("type") == "category"
            if fan_out_cap is not None and is_category:
                cat = [t for t in neighbors if t[2]]
                cat.sort(key=lambda t: t[1], reverse=True)
                neighbors = [t for t in neighbors if not t[2]] + cat[:fan_out_cap]
            total_w = sum(w for _, w, _ in neighbors)
            if total_w <= 0:
                continue
            for neighbor, w, is_bridge in neighbors:
                # Signal received is proportional to this synapse's share of the
                # node's outgoing strength, times the incoming activation and the
                # per-hop attenuation.
                delta = act * (w / total_w) * hop_decay * fan_factor(graph, neighbor, fan_ref)
                if is_bridge:
                    delta *= bridge_decay
                if delta <= 1e-9:
                    continue
                activation[neighbor] = activation.get(neighbor, 0.0) + delta
                next_frontier[neighbor] = next_frontier.get(neighbor, 0.0) + delta
                if is_bridge:
                    bridged.add(neighbor)
        frontier = next_frontier
        if not frontier:
            break

    return (activation, bridged) if track_bridged else activation


def _typed_neighbors(
    graph: nx.DiGraph, node: int, bidirectional: bool, category_relation: str
) -> list[tuple[int, float, bool]]:
    """Compute neighbors with type information.

    Returns:
        [(neighbor_id, summed_weight, is_bridge)]. is_bridge is True when the ONLY
        edge(s) to that neighbor are of `category_relation` type.
    """
    w_by: dict[int, float] = {}
    bridge_by: dict[int, bool] = {}

    def add(other, data):
        rel = data.get("type", "related_to")
        w = float(data.get("weight", 1.0))
        w_by[other] = w_by.get(other, 0.0) + w
        is_cat = (rel == category_relation)
        bridge_by[other] = is_cat if other not in bridge_by else (bridge_by[other] and is_cat)

    for _, dst, data in graph.out_edges(node, data=True):
        add(dst, data)
    if bidirectional:
        for src, _, data in graph.in_edges(node, data=True):
            add(src, data)

    return [(o, w_by[o], bridge_by[o]) for o in w_by]
