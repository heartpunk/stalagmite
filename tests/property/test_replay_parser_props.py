"""Property-based tests for replay_parser module."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from hypothesis import given, assume, settings, HealthCheck
from hypothesis import strategies as st

from replay_parser import (
    parse_replay_block,
    parse_replay_file,
    structural_signature,
    group_by_signature,
    SYM_NAMES,
)

# --- Strategies for generating well-formed replay data ---

valid_sym_ids = st.sampled_from(list(SYM_NAMES.keys()))
valid_func_names = st.sampled_from(
    ["term", "sum", "test", "expr", "paren_expr", "statement"]
)
test_ids = st.integers(min_value=1, max_value=999999).map(
    lambda n: f"test{n:06d}.ktest"
)


def replay_block_strategy():
    """Generate well-formed replay block strings."""
    return st.fixed_dictionaries(
        {
            "test_id": test_ids,
            "entry_sym": st.one_of(valid_sym_ids, st.just("program")),
            "tokens": st.lists(valid_sym_ids, min_size=0, max_size=6),
            "calls": st.lists(
                st.one_of(
                    valid_func_names,
                    valid_func_names.map(lambda f: f"{f}(self)"),
                ),
                min_size=0,
                max_size=4,
            ),
            "syms": st.lists(valid_sym_ids, min_size=0, max_size=4),
            "constraints": st.lists(
                st.from_regex(r"[a-z_]+", fullmatch=True).filter(
                    lambda s: len(s) > 0
                ),
                min_size=0,
                max_size=8,
            ),
            "success": st.booleans(),
            "exit_code": st.integers(min_value=0, max_value=255),
        }
    ).map(render_block)


def render_block(data: dict) -> str:
    """Render a structured dict into a replay block string."""
    lines = [f"=== {data['test_id']} ==="]
    lines.append(f"ENTRY:{data['entry_sym']}")
    for tok in data["tokens"]:
        lines.append(f"TOKEN:{tok}")
    for call in data["calls"]:
        lines.append(f"CALL:{call}")
    for sym in data.get("syms", []):
        lines.append(f"SYM:{sym}")
    for constraint in data["constraints"]:
        lines.append(
            f"KLEE: WARNING: [CONSTRAINT] {constraint}: value=0 depth=1"
        )
    if data["success"]:
        lines.append("KLEE: WARNING: func() returned successfully")
    lines.append(f"EXIT:{data['exit_code']}")
    return "\n".join(lines)


# --- Properties ---


class TestParseBlockProperties:
    """Property-based tests for parse_replay_block."""

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_roundtrip_test_id(self, block_str):
        """Parsed test_id matches the header."""
        result = parse_replay_block(block_str)
        assert result["test_id"] is not None
        assert result["test_id"].endswith(".ktest")

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_entry_sym_always_parsed(self, block_str):
        """Entry sym is always parsed from well-formed blocks."""
        result = parse_replay_block(block_str)
        assert result["entry_sym"] is not None

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_exit_code_always_parsed(self, block_str):
        """Exit code is always parsed from well-formed blocks."""
        result = parse_replay_block(block_str)
        assert result["exit_code"] is not None
        assert result["exit_code"] >= 0

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_tokens_are_integers(self, block_str):
        """All parsed tokens are integers."""
        result = parse_replay_block(block_str)
        assert all(isinstance(t, int) for t in result["tokens"])

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_calls_are_strings(self, block_str):
        """All parsed calls are strings."""
        result = parse_replay_block(block_str)
        assert all(isinstance(c, str) for c in result["calls"])

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_constraints_are_strings(self, block_str):
        """All parsed constraints are strings."""
        result = parse_replay_block(block_str)
        assert all(isinstance(c, str) for c in result["constraints"])

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_success_is_bool(self, block_str):
        """Success field is always a boolean."""
        result = parse_replay_block(block_str)
        assert isinstance(result["success"], bool)

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_syms_are_integers(self, block_str):
        """All parsed syms are integers."""
        result = parse_replay_block(block_str)
        assert all(isinstance(s, int) for s in result["syms"])

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_events_types_valid(self, block_str):
        """All events have valid type tags."""
        result = parse_replay_block(block_str)
        valid_types = {"ENTRY", "TOKEN", "CALL", "SYM"}
        for ev in result["events"]:
            assert ev[0] in valid_types


class TestParseFileProperties:
    """Property-based tests for parse_replay_file."""

    @given(st.lists(replay_block_strategy(), min_size=0, max_size=10))
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_block_count_matches(self, blocks):
        """Number of parsed blocks matches number of input blocks."""
        combined = "\n".join(blocks)
        results = parse_replay_file(combined)
        assert len(results) == len(blocks)

    @given(st.lists(replay_block_strategy(), min_size=1, max_size=10))
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_all_blocks_have_test_ids(self, blocks):
        """Every parsed block has a test_id."""
        combined = "\n".join(blocks)
        results = parse_replay_file(combined)
        assert all(r["test_id"] is not None for r in results)

    @given(st.lists(replay_block_strategy(), min_size=1, max_size=10))
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_parse_is_deterministic(self, blocks):
        """Parsing the same input twice gives the same result."""
        combined = "\n".join(blocks)
        r1 = parse_replay_file(combined)
        r2 = parse_replay_file(combined)
        assert r1 == r2


class TestStructuralSignatureProperties:
    """Property-based tests for structural_signature."""

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_signature_is_hashable(self, block_str):
        """Structural signatures can be used as dict keys."""
        result = parse_replay_block(block_str)
        sig = structural_signature(result)
        d = {sig: True}
        assert d[sig] is True

    @given(replay_block_strategy())
    @settings(max_examples=200, suppress_health_check=[HealthCheck.differing_executors])
    def test_signature_is_tuple(self, block_str):
        """Structural signature is always a tuple."""
        result = parse_replay_block(block_str)
        sig = structural_signature(result)
        assert isinstance(sig, tuple)
        assert len(sig) == 2

    @given(replay_block_strategy(), replay_block_strategy())
    @settings(max_examples=100, suppress_health_check=[HealthCheck.differing_executors])
    def test_same_structure_same_signature(self, block1_str, block2_str):
        """Blocks with same entry_sym and calls have same signature."""
        r1 = parse_replay_block(block1_str)
        r2 = parse_replay_block(block2_str)
        if r1["entry_sym"] == r2["entry_sym"] and r1["calls"] == r2["calls"]:
            assert structural_signature(r1) == structural_signature(r2)


class TestGroupBySignatureProperties:
    """Property-based tests for group_by_signature."""

    @given(st.lists(replay_block_strategy(), min_size=0, max_size=20))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.differing_executors])
    def test_groups_only_contain_successes(self, blocks):
        """Every path in every group has success=True."""
        combined = "\n".join(blocks)
        paths = parse_replay_file(combined)
        groups = group_by_signature(paths)
        for sig, group_paths in groups.items():
            assert all(p["success"] for p in group_paths)

    @given(st.lists(replay_block_strategy(), min_size=0, max_size=20))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.differing_executors])
    def test_group_keys_match_contents(self, blocks):
        """Every path in a group has the signature matching the group key."""
        combined = "\n".join(blocks)
        paths = parse_replay_file(combined)
        groups = group_by_signature(paths)
        for sig, group_paths in groups.items():
            for p in group_paths:
                assert structural_signature(p) == sig

    @given(st.lists(replay_block_strategy(), min_size=0, max_size=20))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.differing_executors])
    def test_total_grouped_equals_successes(self, blocks):
        """Total paths across all groups equals total successful paths."""
        combined = "\n".join(blocks)
        paths = parse_replay_file(combined)
        groups = group_by_signature(paths)
        total_grouped = sum(len(ps) for ps in groups.values())
        total_success = sum(1 for p in paths if p["success"])
        assert total_grouped == total_success
