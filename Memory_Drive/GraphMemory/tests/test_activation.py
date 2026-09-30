import networkx as nx

from Memory_Drive.GraphMemory.activation import spread_activation


def _chain_graph():
    # A --5--> B --5--> C , and A --0.1--> D (weak)
    g = nx.DiGraph()
    g.add_edge(1, 2, weight=5.0)  # A->B
    g.add_edge(2, 3, weight=5.0)  # B->C
    g.add_edge(1, 4, weight=0.1)  # A->D (weak)
    return g


def test_activation_reaches_multiple_hops():
    g = _chain_graph()
    act = spread_activation(g, {1: 1.0}, hops=2, hop_decay=0.5)
    # C is two hops from the seed but should receive some activation
    assert act.get(3, 0.0) > 0.0


def test_strong_edges_carry_more_activation():
    g = _chain_graph()
    act = spread_activation(g, {1: 1.0}, hops=1, hop_decay=1.0)
    # B (strong edge) must be more activated than D (weak edge)
    assert act[2] > act[4]


def test_seed_activation_preserved():
    g = _chain_graph()
    act = spread_activation(g, {1: 1.0}, hops=2, hop_decay=0.5)
    assert act[1] >= 1.0


def test_bidirectional_reaches_parents():
    g = _chain_graph()
    # Seed at C; with bidirectional it should flow back to B and A.
    act = spread_activation(g, {3: 1.0}, hops=2, hop_decay=0.5, bidirectional=True)
    assert act.get(2, 0.0) > 0.0
    assert act.get(1, 0.0) > 0.0
