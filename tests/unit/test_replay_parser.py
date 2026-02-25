"""Unit tests for replay_parser module."""

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from replay_parser import (
    parse_replay_block,
    parse_replay_file,
    sym_name,
    structural_signature,
    group_by_signature,
    SYM_NAMES,
    SYM_IDS,
)


class TestParseReplayBlock:
    """Tests for parse_replay_block."""

    def test_success_block_basic_fields(self, single_success_block):
        result = parse_replay_block(single_success_block)
        assert result["test_id"] == "test000001.ktest"
        assert result["entry_sym"] == 14
        assert result["success"] is True
        assert result["exit_code"] == 0

    def test_success_block_tokens(self, single_success_block):
        result = parse_replay_block(single_success_block)
        assert result["tokens"] == [15]

    def test_success_block_constraints(self, single_success_block):
        result = parse_replay_block(single_success_block)
        assert result["constraints"] == ["term_entry", "term_branch_ID", "term_exit"]

    def test_success_block_no_calls(self, single_success_block):
        result = parse_replay_block(single_success_block)
        assert result["calls"] == []

    def test_failure_block(self, single_failure_block):
        result = parse_replay_block(single_failure_block)
        assert result["test_id"] == "test000006.ktest"
        assert result["entry_sym"] == 14
        assert result["success"] is False
        assert result["exit_code"] == 6
        assert result["constraints"] == []

    def test_block_with_call(self, block_with_call):
        result = parse_replay_block(block_with_call)
        assert result["calls"] == ["paren_expr"]
        assert result["entry_sym"] == 6
        assert result["success"] is True

    def test_block_with_call_syms(self, block_with_call):
        result = parse_replay_block(block_with_call)
        assert result["syms"] == [8]

    def test_block_with_call_events(self, block_with_call):
        result = parse_replay_block(block_with_call)
        assert ("ENTRY", 6) in result["events"]
        assert ("CALL", "paren_expr") in result["events"]
        assert ("SYM", 8) in result["events"]

    def test_block_with_self_call(self, block_with_self_call):
        result = parse_replay_block(block_with_self_call)
        assert result["calls"] == ["test", "expr(self)"]
        assert result["tokens"] == [12, 15]
        assert result["constraints"] == [
            "expr_entry",
            "expr_branch_ASSIGN",
            "expr_exit",
        ]

    def test_block_with_self_call_syms(self, block_with_self_call):
        result = parse_replay_block(block_with_self_call)
        assert result["syms"] == [12, 15]

    def test_block_with_self_call_events_order(self, block_with_self_call):
        result = parse_replay_block(block_with_self_call)
        events = result["events"]
        assert events == [
            ("ENTRY", 14),
            ("TOKEN", 12),
            ("CALL", "test"),
            ("SYM", 12),
            ("CALL", "expr(self)"),
            ("SYM", 15),
            ("TOKEN", 15),
        ]

    def test_program_entry_literal(self, program_entry_block):
        result = parse_replay_block(program_entry_block)
        assert result["entry_sym"] == "program"
        assert result["calls"] == ["statement"]
        assert result["tokens"] == [14]

    def test_program_entry_syms(self, program_entry_block):
        result = parse_replay_block(program_entry_block)
        assert result["syms"] == [15]

    def test_empty_block(self):
        result = parse_replay_block("")
        assert result["test_id"] is None
        assert result["entry_sym"] is None
        assert result["tokens"] == []
        assert result["calls"] == []
        assert result["syms"] == []
        assert result["events"] == []
        assert result["success"] is False

    def test_block_with_only_header(self):
        result = parse_replay_block("=== test000099.ktest ===\n")
        assert result["test_id"] == "test000099.ktest"
        assert result["entry_sym"] is None
        assert result["success"] is False

    def test_multiple_tokens_ordering(self):
        block = """\
=== test000001.ktest ===
ENTRY:14
TOKEN:12
TOKEN:8
TOKEN:15
EXIT:0
"""
        result = parse_replay_block(block)
        assert result["tokens"] == [12, 8, 15]

    def test_multiple_calls_ordering(self):
        block = """\
=== test000001.ktest ===
ENTRY:14
CALL:term
TOKEN:8
CALL:term
TOKEN:9
CALL:term
KLEE: WARNING: sum() returned successfully
EXIT:0
"""
        result = parse_replay_block(block)
        assert result["calls"] == ["term", "term", "term"]

    def test_exit_code_nonzero(self):
        block = """\
=== test000001.ktest ===
ENTRY:14
EXIT:139
"""
        result = parse_replay_block(block)
        assert result["exit_code"] == 139

    def test_exit_is_terminal(self):
        """Content after EXIT must not be parsed (EXIT is a terminal symbol)."""
        block = """\
=== test000001.ktest ===
ENTRY:14
TOKEN:13
EXIT:0
TOKEN:99
CALL:ghost
"""
        result = parse_replay_block(block)
        assert result["exit_code"] == 0
        assert result["tokens"] == [13]
        assert result["calls"] == []

    def test_whitespace_handling(self):
        block = """\
  === test000001.ktest ===
  ENTRY:14
  TOKEN:15
  EXIT:0
"""
        result = parse_replay_block(block)
        assert result["test_id"] == "test000001.ktest"
        assert result["entry_sym"] == 14

    def test_no_exit_line_exit_code_is_none(self):
        # Mutants 19/20: key "exit_code" must exist with None when no EXIT line
        block = """\
=== test000001.ktest ===
ENTRY:14
TOKEN:15
KLEE: WARNING: term() returned successfully
"""
        result = parse_replay_block(block)
        assert "exit_code" in result
        assert result["exit_code"] is None

    def test_empty_line_mid_block_does_not_stop_parsing(self):
        # Mutant 23: continue vs break on empty line — empty lines must be skipped
        block = """\
=== test000001.ktest ===
ENTRY:14

TOKEN:15
EXIT:0
"""
        result = parse_replay_block(block)
        assert result["tokens"] == [15]
        assert result["exit_code"] == 0

    # Mutant 130 (continue->break after EXIT line) is an equivalent mutant:
    # EXIT is always the last non-empty line in well-formed replay output,
    # so break and continue produce identical results for all valid inputs.


class TestParseReplayFile:
    """Tests for parse_replay_file."""

    def test_term_replay_count(self, sample_term_replay):
        results = parse_replay_file(sample_term_replay)
        assert len(results) == 7

    def test_term_replay_success_count(self, sample_term_replay):
        results = parse_replay_file(sample_term_replay)
        successes = [r for r in results if r["success"]]
        assert len(successes) == 6

    def test_term_replay_failure_count(self, sample_term_replay):
        results = parse_replay_file(sample_term_replay)
        failures = [r for r in results if not r["success"]]
        assert len(failures) == 1
        assert failures[0]["test_id"] == "test000006.ktest"

    def test_term_replay_entry_syms(self, sample_term_replay):
        results = parse_replay_file(sample_term_replay)
        entry_syms = {r["entry_sym"] for r in results}
        assert entry_syms == {14, 13, 6}  # ID, INT, LPAR

    def test_term_replay_call_patterns(self, sample_term_replay):
        results = parse_replay_file(sample_term_replay)
        calls_with_paren = [r for r in results if "paren_expr" in r["calls"]]
        assert len(calls_with_paren) == 2

    def test_sum_replay_count(self, sample_sum_replay):
        results = parse_replay_file(sample_sum_replay)
        assert len(results) == 4

    def test_sum_replay_varying_call_counts(self, sample_sum_replay):
        results = parse_replay_file(sample_sum_replay)
        call_counts = [len(r["calls"]) for r in results]
        assert sorted(call_counts) == [1, 1, 2, 3]

    def test_sum_replay_syms(self, sample_sum_replay):
        results = parse_replay_file(sample_sum_replay)
        # test000001: 1 term call → SYM:15 (EOI, no loop)
        single = results[0]
        assert single["syms"] == [15]
        # test000002: 2 term calls → SYM:8 (PLUS), SYM:15 (EOI)
        double = results[1]
        assert double["syms"] == [8, 15]
        # test000003: 3 term calls → SYM:9, SYM:8, SYM:15
        triple = results[2]
        assert triple["syms"] == [9, 8, 15]

    def test_program_replay_literal_entry(self, sample_program_replay):
        results = parse_replay_file(sample_program_replay)
        assert all(r["entry_sym"] == "program" for r in results)

    def test_empty_input(self):
        results = parse_replay_file("")
        assert results == []

    def test_single_block(self, single_success_block):
        results = parse_replay_file(single_success_block)
        assert len(results) == 1

    def test_preserves_block_ordering(self, sample_term_replay):
        results = parse_replay_file(sample_term_replay)
        ids = [r["test_id"] for r in results]
        assert ids == [f"test{i:06d}.ktest" for i in range(1, 8)]

    def test_leading_noise_before_first_header(self):
        text = """\
some random noise line
another line
=== test000001.ktest ===
ENTRY:14
EXIT:0
"""
        results = parse_replay_file(text)
        assert len(results) == 1
        assert results[0]["test_id"] == "test000001.ktest"

    def test_line_with_equals_prefix_not_treated_as_header(self):
        """A line starting with '=== ' but not ending '.ktest ===' is noise."""
        text = """\
=== test000001.ktest ===
ENTRY:14
=== some debug output ===
TOKEN:15
EXIT:0
"""
        results = parse_replay_file(text)
        assert len(results) == 1
        assert results[0]["tokens"] == [15]
        assert results[0]["exit_code"] == 0


class TestSymName:
    """Tests for sym_name."""

    def test_known_symbols(self):
        assert sym_name(0) == "DO_SYM"
        assert sym_name(14) == "ID"
        assert sym_name(15) == "EOI"
        assert sym_name(6) == "LPAR"

    def test_unknown_symbol(self):
        assert sym_name(99) == "UNKNOWN(99)"
        assert sym_name(-1) == "UNKNOWN(-1)"

    def test_all_sym_names_covered(self):
        for i in range(16):
            name = sym_name(i)
            assert "UNKNOWN" not in name


class TestSymIds:
    """Tests for SYM_IDS reverse mapping."""

    def test_round_trip(self):
        for sym_id, name in SYM_NAMES.items():
            assert SYM_IDS[name] == sym_id

    def test_all_names_present(self):
        expected_names = {
            "DO_SYM", "ELSE_SYM", "IF_SYM", "WHILE_SYM",
            "LBRA", "RBRA", "LPAR", "RPAR",
            "PLUS", "MINUS", "LESS", "SEMI",
            "EQUAL", "INT", "ID", "EOI",
        }
        assert set(SYM_IDS.keys()) == expected_names


class TestStructuralSignature:
    """Tests for structural_signature."""

    def test_id_branch_signature(self, single_success_block):
        result = parse_replay_block(single_success_block)
        sig = structural_signature(result)
        assert sig == (14, ())

    def test_call_branch_signature(self, block_with_call):
        result = parse_replay_block(block_with_call)
        sig = structural_signature(result)
        assert sig == (6, ("paren_expr",))

    def test_self_call_signature(self, block_with_self_call):
        result = parse_replay_block(block_with_self_call)
        sig = structural_signature(result)
        assert sig == (14, ("test", "expr(self)"))

    def test_program_literal_signature(self, program_entry_block):
        result = parse_replay_block(program_entry_block)
        sig = structural_signature(result)
        assert sig == ("program", ("statement",))


class TestGroupBySignature:
    """Tests for group_by_signature."""

    def test_term_groups(self, sample_term_replay):
        paths = parse_replay_file(sample_term_replay)
        groups = group_by_signature(paths)
        # 3 distinct structural signatures for successful term paths:
        # (14, ()) = ID branch, (13, ()) = INT branch, (6, (paren_expr,)) = LPAR branch
        assert len(groups) == 3

    def test_term_group_counts(self, sample_term_replay):
        paths = parse_replay_file(sample_term_replay)
        groups = group_by_signature(paths)
        counts = {sig: len(ps) for sig, ps in groups.items()}
        assert counts[(14, ())] == 2  # two ID paths
        assert counts[(13, ())] == 2  # two INT paths
        assert counts[(6, ("paren_expr",))] == 2  # two LPAR paths

    def test_excludes_failures(self, sample_term_replay):
        paths = parse_replay_file(sample_term_replay)
        groups = group_by_signature(paths)
        all_grouped = sum(len(ps) for ps in groups.values())
        assert all_grouped == 6  # 7 total - 1 failure = 6

    def test_sum_groups(self, sample_sum_replay):
        paths = parse_replay_file(sample_sum_replay)
        groups = group_by_signature(paths)
        sigs = set(groups.keys())
        # term only (no binop): entries with 1 term call
        assert (14, ("term",)) in sigs or (13, ("term",)) in sigs
        # term + binop: entries with >1 term call
        has_multi_term = any(len(sig[1]) > 1 for sig in sigs)
        assert has_multi_term

    def test_empty_input(self):
        groups = group_by_signature([])
        assert groups == {}

    def test_all_failures(self):
        paths = [{"success": False, "entry_sym": 14, "calls": []}]
        groups = group_by_signature(paths)
        assert groups == {}
