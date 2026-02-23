"""Property-based tests for extract_productions.py."""

import hypothesis.strategies as st
from hypothesis import HealthCheck, given, settings

from extract_productions import extract_nt_productions
from replay_parser import SYM_NAMES, sym_name


# --- Strategies ---

valid_sym_ids = st.sampled_from(list(SYM_NAMES.keys()))
valid_func_names = st.sampled_from(
    ["term", "sum", "test", "expr", "paren_expr", "statement"]
)
test_ids = st.integers(1, 999999).map(lambda n: f"test{n:06d}.ktest")


def render_success_block(data: dict) -> str:
    """Render a successful replay block from structured data."""
    lines = [f"=== {data['test_id']} ==="]
    lines.append(f"ENTRY:{data['entry_sym']}")
    for tok in data.get("tokens", []):
        lines.append(f"TOKEN:{tok}")
    for call in data.get("calls", []):
        lines.append(f"CALL:{call}")
    for sym in data.get("syms", []):
        lines.append(f"SYM:{sym}")
    lines.append(f"KLEE: WARNING: {data.get('nt', 'func')}() returned successfully")
    lines.append("EXIT:0")
    return "\n".join(lines)


success_blocks = st.fixed_dictionaries({
    "test_id": test_ids,
    "entry_sym": valid_sym_ids,
    "tokens": st.lists(valid_sym_ids, min_size=0, max_size=5),
    "calls": st.lists(valid_func_names, min_size=0, max_size=4),
    "syms": st.lists(valid_sym_ids, min_size=0, max_size=4),
    "nt": st.just("test_nt"),
}).map(render_success_block)

replay_files = st.lists(success_blocks, min_size=1, max_size=10).map(
    lambda blocks: "\n".join(blocks)
)


class TestExtractProductions:
    """Property-based tests for extract_nt_productions."""

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_every_production_has_valid_entry_name(self, text):
        """Every production's entry_name is a known sym name or a string."""
        prods = extract_nt_productions(text, "test_nt")
        known_names = set(SYM_NAMES.values())
        for p in prods:
            if isinstance(p["entry_sym"], int):
                # Either known or UNKNOWN(N) format
                assert p["entry_name"] in known_names or p["entry_name"].startswith("UNKNOWN(")
            else:
                assert isinstance(p["entry_name"], str)

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_production_count_le_distinct_signatures(self, text):
        """Number of productions <= number of distinct (entry_sym, calls) pairs."""
        prods = extract_nt_productions(text, "test_nt")
        sigs = {(p["entry_sym"], tuple(p["calls"])) for p in prods}
        assert len(prods) == len(sigs)

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_path_count_sum_equals_successes(self, text):
        """Sum of path_counts across all productions = total successful paths."""
        from replay_parser import parse_replay_file
        paths = parse_replay_file(text)
        n_success = sum(1 for p in paths if p["success"])
        prods = extract_nt_productions(text, "test_nt")
        total = sum(p["path_count"] for p in prods)
        assert total == n_success

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_sorted_by_path_count_descending(self, text):
        prods = extract_nt_productions(text, "test_nt")
        counts = [p["path_count"] for p in prods]
        assert counts == sorted(counts, reverse=True)

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_token_names_length_matches_tokens(self, text):
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            assert len(p["token_names"]) == len(p["tokens"])

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_token_names_are_sym_names(self, text):
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            for tok, name in zip(p["tokens"], p["token_names"]):
                assert name == sym_name(tok)

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_all_token_sequences_sorted(self, text):
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            assert p["all_token_sequences"] == sorted(p["all_token_sequences"])

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_representative_tokens_in_all_sequences(self, text):
        """The representative token sequence is one of the observed sequences."""
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            if p["all_token_sequences"]:
                assert p["tokens"] in p["all_token_sequences"]

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_nt_field_propagated(self, text):
        prods = extract_nt_productions(text, "my_nt")
        for p in prods:
            assert p["nt"] == "my_nt"

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_deterministic(self, text):
        """Same input produces same output."""
        prods1 = extract_nt_productions(text, "test_nt")
        prods2 = extract_nt_productions(text, "test_nt")
        assert prods1 == prods2

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_path_count_positive(self, text):
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            assert p["path_count"] >= 1

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_all_token_sequences_nonempty(self, text):
        """Every production has at least one token sequence observed."""
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            assert len(p["all_token_sequences"]) >= 1

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_events_is_list(self, text):
        """Every production has an events list."""
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            assert isinstance(p["events"], list)

    @given(replay_files)
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_all_event_patterns_sorted(self, text):
        """all_event_patterns should be sorted for deterministic output."""
        prods = extract_nt_productions(text, "test_nt")
        for p in prods:
            assert p["all_event_patterns"] == sorted(p["all_event_patterns"])
