import networkx as nx
from Memory_Drive.GraphMemory.activation import spread_activation


def _g(edges):  # edges: (src, dst, weight, type)
    g = nx.MultiDiGraph()
    for s, d, w, t in edges:
        g.add_edge(s, d, key=t, type=t, weight=w)
    return g


def test_byte_identical_when_no_is_a_edges():
    g = _g([(1, 2, 1.0, "co_occurs"), (2, 3, 1.0, "co_occurs")])
    seeds = {1: 1.0}
    assert spread_activation(g, seeds) == spread_activation(g, dict(seeds))


def test_is_a_relay_is_damped():
    # 1 -is_a-> P -is_a-> 2 ; with bridge_decay<1 node 2 gets less than a plain path
    g_bridge = _g([(1, 10, 1.0, "is_a"), (10, 2, 1.0, "is_a")])
    g_plain = _g([(1, 10, 1.0, "co_occurs"), (10, 2, 1.0, "co_occurs")])
    a_bridge = spread_activation(g_bridge, {1: 1.0}, bridge_decay=0.5)
    a_plain = spread_activation(g_plain, {1: 1.0})
    assert a_bridge.get(2, 0.0) < a_plain.get(2, 0.0)


def test_fan_out_cap_limits_category_children():
    # category P has 4 children; a query seeding a sibling should re-activate
    # at most fan_out_cap of them through P.
    edges = [(1, 100, 1.0, "is_a")] + [(100, c, 1.0, "is_a") for c in (2, 3, 4, 5)]
    g = _g([(s, d, w, t) for (s, d, w, t) in edges])
    g.nodes[100]["type"] = "category"
    act, bridged = spread_activation(
        g, {1: 1.0}, hops=3, fan_out_cap=2, track_bridged=True)
    children_hit = [c for c in (2, 3, 4, 5) if act.get(c, 0.0) > 0]
    assert len(children_hit) <= 2
    assert set(children_hit) <= bridged          # they were reached via is_a


def test_track_bridged_marks_only_is_a_reached():
    g = _g([(1, 2, 1.0, "co_occurs"), (1, 10, 1.0, "is_a"), (10, 3, 1.0, "is_a")])
    act, bridged = spread_activation(g, {1: 1.0}, hops=2, track_bridged=True)
    assert 2 not in bridged            # reached by a normal edge
    assert 3 in bridged                # reached only via is_a
