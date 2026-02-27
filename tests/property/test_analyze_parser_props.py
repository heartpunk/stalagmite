"""Property-based tests for graph algorithms in analyze_parser.py."""

from __future__ import annotations

import sys
from pathlib import Path

from hypothesis import given, settings, HealthCheck
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import analyze_parser as ap


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

node_names = st.sampled_from(list("abcdefghij"))


@st.composite
def directed_graphs(draw, min_nodes=2, max_nodes=8):
    """Generate random directed graphs as dict[str, set[str]]."""
    n = draw(st.integers(min_value=min_nodes, max_value=max_nodes))
    names = sorted(set(draw(st.lists(node_names, min_size=n, max_size=n))))
    if len(names) < min_nodes:
        names = list("abcdefgh")[:min_nodes]
    graph = {}
    for name in names:
        edges = draw(st.lists(st.sampled_from(names), max_size=len(names)))
        graph[name] = set(edges)
    return graph


# ---------------------------------------------------------------------------
# Tarjan SCC properties
# ---------------------------------------------------------------------------

class TestSCCProperties:
    @given(directed_graphs())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_every_node_in_exactly_one_scc(self, graph):
        sccs = ap.tarjan_scc(graph)
        all_nodes = set()
        for scc in sccs:
            for node in scc:
                assert node not in all_nodes, f"{node} in multiple SCCs"
                all_nodes.add(node)
        assert all_nodes == set(graph.keys())

    @given(directed_graphs())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_scc_members_mutually_reachable(self, graph):
        sccs = ap.tarjan_scc(graph)
        for scc in sccs:
            if len(scc) <= 1:
                continue
            for u in scc:
                for v in scc:
                    assert ap.transitively_calls(graph, u, v), \
                        f"{u} cannot reach {v} in SCC {scc}"

    @given(directed_graphs())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_scc_is_maximal(self, graph):
        """No node outside an SCC is mutually reachable with all SCC members."""
        sccs = ap.tarjan_scc(graph)
        scc_sets = [set(scc) for scc in sccs]
        for scc_set in scc_sets:
            if len(scc_set) <= 1:
                continue
            for node in set(graph.keys()) - scc_set:
                # node should NOT be mutually reachable with every SCC member
                all_mutual = all(
                    ap.transitively_calls(graph, node, m)
                    and ap.transitively_calls(graph, m, node)
                    for m in scc_set
                )
                assert not all_mutual, \
                    f"{node} is mutually reachable with all of {scc_set}"


# ---------------------------------------------------------------------------
# Reachability properties
# ---------------------------------------------------------------------------

class TestReachabilityProperties:
    @given(directed_graphs())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_entry_always_reachable_from_itself(self, graph):
        entry = sorted(graph.keys())[0]
        reachable = ap.find_reachable(graph, entry)
        assert entry in reachable

    @given(directed_graphs())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_reachable_set_is_closed(self, graph):
        """If f is reachable and f calls g, then g is reachable."""
        entry = sorted(graph.keys())[0]
        reachable = ap.find_reachable(graph, entry)
        for f in reachable:
            for g in graph.get(f, set()):
                assert g in reachable

    @given(directed_graphs())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_transitively_calls_reflexive(self, graph):
        for node in graph:
            assert ap.transitively_calls(graph, node, node)

    @given(directed_graphs())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_reachable_subset_of_graph(self, graph):
        entry = sorted(graph.keys())[0]
        reachable = ap.find_reachable(graph, entry)
        assert reachable <= set(graph.keys())


# ---------------------------------------------------------------------------
# NT monotonicity (T3 analog)
# ---------------------------------------------------------------------------

class TestNTMonotonicity:
    @given(directed_graphs(min_nodes=4, max_nodes=6), st.data())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_adding_edges_preserves_nts(self, base_graph, data):
        """Adding edges to the call graph should only add NTs, never remove."""
        nodes = sorted(base_graph.keys())
        if len(nodes) < 4:
            return
        entry = nodes[0]
        lexer = nodes[1]
        token_var = "tok"

        # Create reads: some nodes read tok
        readers = set(data.draw(
            st.lists(st.sampled_from(nodes[2:]), min_size=0, max_size=len(nodes) - 2),
        ))
        reads = {n: ({token_var} if n in readers else set()) for n in nodes}
        functions = {n: {} for n in nodes}

        nts1 = ap.identify_nonterminals(
            functions, base_graph, reads, entry, token_var, lexer,
        )

        # Add some random edges
        extended_graph = {k: set(v) for k, v in base_graph.items()}
        extra_edges = data.draw(st.lists(
            st.tuples(st.sampled_from(nodes), st.sampled_from(nodes)),
            max_size=5,
        ))
        for u, v in extra_edges:
            extended_graph[u].add(v)

        nts2 = ap.identify_nonterminals(
            functions, extended_graph, reads, entry, token_var, lexer,
        )

        # Monotonicity: all NTs from base should still be NTs in extended
        assert nts1 <= nts2, f"Lost NTs: {nts1 - nts2}"
