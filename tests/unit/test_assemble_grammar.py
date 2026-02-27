"""Unit tests for assemble_grammar.py."""

import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from assemble_grammar import (
    NT_ORDER,
    assemble_entry_group,
    assemble_grammar,
    assemble_nt,
    classify_consumed,
    entry_dispatched,
    extract_spine,
    find_block,
    find_optionality,
    find_repetition,
    is_grammar_terminal,
    render_sym,
    main,
)
from extract_productions import extract_nt_productions


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_prod(
    entry_sym,
    calls: list[str],
    events: list[list],
    all_event_patterns: list | None = None,
    nt: str = "f",
) -> dict:
    """Build a minimal production dict for testing."""
    return {
        "nt": nt,
        "entry_sym": entry_sym,
        "entry_name": str(entry_sym),
        "calls": calls,
        "tokens": [],
        "token_names": [],
        "path_count": 1,
        "all_token_sequences": [[]],
        "events": events,
        "all_event_patterns": all_event_patterns or [events],
    }


# ---------------------------------------------------------------------------
# TestIsGrammarTerminal
# ---------------------------------------------------------------------------


class TestIsGrammarTerminal:
    def test_keywords_are_terminals(self):
        for v in range(0, 13):
            assert is_grammar_terminal(v), f"expected {v} to be terminal"

    def test_id_not_terminal(self):
        assert not is_grammar_terminal(14)

    def test_int_not_terminal(self):
        assert not is_grammar_terminal(13)

    def test_eoi_not_terminal(self):
        assert not is_grammar_terminal(15)

    def test_string_not_terminal(self):
        assert not is_grammar_terminal("program")

    def test_negative_not_terminal(self):
        assert not is_grammar_terminal(-1)


# ---------------------------------------------------------------------------
# TestRenderSym
# ---------------------------------------------------------------------------


class TestRenderSym:
    def test_known_values(self):
        assert render_sym(0) == "DO_SYM"
        assert render_sym(8) == "PLUS"
        assert render_sym(12) == "EQUAL"

    def test_unknown_value(self):
        assert render_sym(99) == "SYM_99"


# ---------------------------------------------------------------------------
# TestEntryDispatched
# ---------------------------------------------------------------------------


class TestEntryDispatched:
    def test_token_after_entry_is_dispatched(self):
        events = [["ENTRY", 14], ["TOKEN", 15], ["CALL", "term"]]
        assert entry_dispatched(events) is True

    def test_call_after_entry_not_dispatched(self):
        events = [["ENTRY", 14], ["CALL", "term"], ["SYM", 15]]
        assert entry_dispatched(events) is False

    def test_sym_after_entry_not_dispatched(self):
        events = [["ENTRY", 4], ["SYM", 5], ["TOKEN", 14]]
        assert entry_dispatched(events) is False

    def test_empty_events(self):
        assert entry_dispatched([]) is False

    def test_entry_only(self):
        assert entry_dispatched([["ENTRY", 11]]) is False


# ---------------------------------------------------------------------------
# TestClassifyConsumed
# ---------------------------------------------------------------------------


class TestClassifyConsumed:
    def test_empty_events(self):
        assert classify_consumed([]) == set()

    def test_no_sym_events(self):
        events = [["ENTRY", 14], ["TOKEN", 15], ["CALL", "term"]]
        assert classify_consumed(events) == set()

    def test_sym_at_end_not_consumed(self):
        events = [["ENTRY", 14], ["CALL", "term"], ["SYM", 15]]
        assert classify_consumed(events) == set()

    def test_sym_then_token_consumed(self):
        events = [["SYM", 8], ["TOKEN", 8]]
        assert classify_consumed(events) == {0}

    def test_sym_then_call_not_consumed(self):
        events = [["SYM", 8], ["CALL", "term"]]
        assert classify_consumed(events) == set()

    def test_mixed_consumed_and_not(self):
        # sum-like: CALL, SYM(consumed via TOKEN), CALL, SYM(end)
        events = [
            ["CALL", "term"], ["SYM", 8], ["TOKEN", 8],
            ["CALL", "term"], ["SYM", 15],
        ]
        assert classify_consumed(events) == {1}

    def test_multiple_consumed(self):
        events = [["SYM", 8], ["TOKEN", 8], ["CALL", "x"], ["SYM", 9], ["TOKEN", 9]]
        assert classify_consumed(events) == {0, 3}

    def test_real_sum_base(self):
        # sum base case: ENTRY, CALL:term, SYM:15 (EOI, not consumed)
        events = [["ENTRY", 14], ["CALL", "term"], ["SYM", 15]]
        assert classify_consumed(events) == set()

    def test_real_sum_binop(self):
        # sum with one binop: CALL:term, SYM:8, TOKEN:8, CALL:term, SYM:15
        events = [
            ["ENTRY", 14], ["CALL", "term"], ["SYM", 8], ["TOKEN", 8],
            ["CALL", "term"], ["SYM", 15],
        ]
        assert classify_consumed(events) == {2}

    def test_real_paren_expr(self):
        # paren_expr: ENTRY, TOKEN, CALL:expr, SYM:7, TOKEN:14
        events = [["ENTRY", 6], ["TOKEN", 14], ["CALL", "expr"], ["SYM", 7], ["TOKEN", 14]]
        assert classify_consumed(events) == {3}


# ---------------------------------------------------------------------------
# TestExtractSpine
# ---------------------------------------------------------------------------


class TestExtractSpine:
    def test_empty_events(self):
        prod = make_prod(14, [], [])
        assert extract_spine(prod) == []

    def test_call_only(self):
        events = [["ENTRY", 14], ["CALL", "term"], ["SYM", 15]]
        prod = make_prod(14, ["term"], events)
        assert extract_spine(prod) == [("CALL", "term")]

    def test_separator_between_calls_included(self):
        # SYM:8(PLUS) between two CALL:term events → separator → include
        events = [
            ["ENTRY", 14],
            ["CALL", "term"],
            ["SYM", 8],
            ["TOKEN", 8],
            ["CALL", "term"],
            ["SYM", 15],
        ]
        prod = make_prod(14, ["term", "term"], events)
        spine = extract_spine(prod)
        assert spine == [("CALL", "term"), ("SYM", 8), ("CALL", "term")]

    def test_non_terminal_sym_excluded(self):
        # SYM:15(EOI) is not grammar terminal (>12) → excluded
        events = [["ENTRY", 14], ["CALL", "sum"], ["SYM", 15]]
        prod = make_prod(14, ["sum"], events)
        assert extract_spine(prod) == [("CALL", "sum")]

    def test_consumed_trailing_sym_included(self):
        # SYM:7(RPAR) followed by TOKEN → consumed → include
        events = [["ENTRY", 6], ["TOKEN", 14], ["CALL", "expr"], ["SYM", 7], ["TOKEN", 11]]
        prod = make_prod(6, ["expr"], events)
        spine = extract_spine(prod)
        assert spine == [("CALL", "expr"), ("SYM", 7)]

    def test_non_consumed_trailing_sym_excluded(self):
        # SYM:10(LESS) at end with no TOKEN → not consumed → excluded
        events = [["ENTRY", 14], ["CALL", "term"], ["SYM", 10]]
        prod = make_prod(14, ["term"], events)
        spine = extract_spine(prod)
        assert spine == [("CALL", "term")]

    def test_self_call_suffix_stripped(self):
        # CALL:expr(self) → stripped to CALL:expr
        events = [
            ["ENTRY", 14],
            ["CALL", "test"],
            ["SYM", 12],
            ["TOKEN", 14],
            ["CALL", "expr(self)"],
            ["SYM", 15],
        ]
        prod = make_prod(14, ["test", "expr(self)"], events)
        spine = extract_spine(prod)
        assert spine == [("CALL", "test"), ("SYM", 12), ("CALL", "expr")]

    def test_non_grammar_terminal_sym_between_calls_excluded(self):
        # SYM:14(ID=14, not 0-12) between calls is not grammar terminal → excluded
        events = [
            ["ENTRY", 4],
            ["TOKEN", 5],
            ["CALL", "statement"],
            ["SYM", 14],
            ["CALL", "statement(self)"],
            ["SYM", 5],
            ["TOKEN", 8],
        ]
        prod = make_prod(4, ["statement", "statement(self)"], events)
        spine = extract_spine(prod)
        # SYM:14 excluded (not grammar terminal), SYM:5 trailing + consistent
        assert spine == [("CALL", "statement"), ("CALL", "statement"), ("SYM", 5)]


# ---------------------------------------------------------------------------
# TestFindRepetition
# ---------------------------------------------------------------------------


class TestFindRepetition:
    def _make_sum_spines(self):
        return [
            [("CALL", "term")],
            [("CALL", "term"), ("SYM", 8), ("CALL", "term")],
            [("CALL", "term"), ("SYM", 9), ("CALL", "term"), ("SYM", 8), ("CALL", "term")],
        ]

    def test_sum_pattern_detected(self):
        result = find_repetition(self._make_sum_spines())
        assert result == "term ((PLUS | MINUS) term)*"

    def test_requires_three_spines(self):
        assert find_repetition([
            [("CALL", "term")],
            [("CALL", "term"), ("SYM", 8), ("CALL", "term")],
        ]) is None

    def test_requires_same_callee(self):
        assert find_repetition([
            [("CALL", "term")],
            [("CALL", "sum"), ("SYM", 8), ("CALL", "sum")],
            [("CALL", "sum"), ("SYM", 8), ("CALL", "sum"), ("SYM", 9), ("CALL", "sum")],
        ]) is None

    def test_requires_min_count_one(self):
        # Counts 2, 3, 4 (no count of 1)
        spines = [
            [("CALL", "x"), ("SYM", 8), ("CALL", "x")],
            [("CALL", "x"), ("SYM", 8), ("CALL", "x"), ("SYM", 8), ("CALL", "x")],
            [("CALL", "x")] * 4 + [("SYM", 8)] * 3,  # malformed
        ]
        assert find_repetition(spines) is None

    def test_wrong_sym_count_rejected(self):
        # 2-call spine should have 1 SYM but has 2
        assert find_repetition([
            [("CALL", "x")],
            [("CALL", "x"), ("SYM", 8), ("SYM", 9), ("CALL", "x")],
            [("CALL", "x"), ("SYM", 8), ("CALL", "x"), ("SYM", 9), ("CALL", "x")],
        ]) is None

    def test_single_separator(self):
        spines = [
            [("CALL", "x")],
            [("CALL", "x"), ("SYM", 8), ("CALL", "x")],
            [("CALL", "x"), ("SYM", 8), ("CALL", "x"), ("SYM", 8), ("CALL", "x")],
        ]
        result = find_repetition(spines)
        assert result == "x (PLUS x)*"

    def test_empty_spine_in_list_returns_none(self):
        spines = [
            [],
            [("CALL", "x"), ("SYM", 8), ("CALL", "x")],
            [("CALL", "x"), ("SYM", 8), ("CALL", "x"), ("SYM", 9), ("CALL", "x")],
        ]
        assert find_repetition(spines) is None


# ---------------------------------------------------------------------------
# TestFindBlock
# ---------------------------------------------------------------------------


class TestFindBlock:
    def _make_lbra_spines(self):
        return [
            [("SYM", 5)],
            [("CALL", "statement"), ("SYM", 5)],
            [("CALL", "statement"), ("CALL", "statement"), ("SYM", 5)],
        ]

    def test_lbra_pattern_detected(self):
        callee, terminal = find_block(self._make_lbra_spines())
        assert callee == "statement"
        assert terminal == "RBRA"

    def test_requires_zero_call_body(self):
        # No 0-call body → None
        assert find_block([
            [("CALL", "x"), ("SYM", 5)],
            [("CALL", "x"), ("CALL", "x"), ("SYM", 5)],
        ]) is None

    def test_requires_consistent_terminal(self):
        assert find_block([
            [("SYM", 5)],
            [("CALL", "x"), ("SYM", 4)],  # different terminal
        ]) is None

    def test_requires_same_callee(self):
        assert find_block([
            [("SYM", 5)],
            [("CALL", "x"), ("SYM", 5)],
            [("CALL", "y"), ("SYM", 5)],  # different callee
        ]) is None

    def test_requires_all_call_bodies(self):
        # Body contains SYM → not pure CALL sequence → None
        assert find_block([
            [("SYM", 5)],
            [("CALL", "x"), ("SYM", 8), ("SYM", 5)],
        ]) is None

    def test_single_spine_returns_none(self):
        assert find_block([[("SYM", 5)]]) is None

    def test_two_spines_sufficient(self):
        result = find_block([[("SYM", 5)], [("CALL", "x"), ("SYM", 5)]])
        assert result == ("x", "RBRA")

    def test_spine_without_trailing_sym_returns_none(self):
        assert find_block([
            [("CALL", "x")],
            [("CALL", "x"), ("CALL", "x")],
        ]) is None

    def test_empty_spine_is_zero_body(self):
        result = find_block([[], [("CALL", "x"), ("SYM", 5)]])
        assert result == ("x", "RBRA")

    def test_empty_spine_with_multiple_bodies(self):
        # 0-body (empty spine) + 1-body + 2-body
        result = find_block([
            [],
            [("CALL", "x"), ("SYM", 5)],
            [("CALL", "x"), ("CALL", "x"), ("SYM", 5)],
        ])
        assert result == ("x", "RBRA")

    def test_all_empty_spines_returns_none(self):
        assert find_block([[], []]) is None


# ---------------------------------------------------------------------------
# TestFindOptionality
# ---------------------------------------------------------------------------


class TestFindOptionality:
    def test_test_pattern_detected(self):
        spines = [
            [("CALL", "sum")],
            [("CALL", "sum"), ("SYM", 10), ("CALL", "sum")],
        ]
        base, opt = find_optionality(spines)
        assert base == [("CALL", "sum")]
        assert opt == [("SYM", 10), ("CALL", "sum")]

    def test_requires_two_spines(self):
        assert find_optionality([[("CALL", "x")]]) is None
        assert find_optionality([
            [("CALL", "x")],
            [("CALL", "x"), ("SYM", 1)],
            [("CALL", "x"), ("SYM", 1), ("CALL", "x")],
        ]) is None

    def test_requires_prefix_relation(self):
        # Neither is prefix of the other
        assert find_optionality([
            [("CALL", "a"), ("SYM", 1)],
            [("CALL", "b"), ("SYM", 2)],
        ]) is None

    def test_equal_length_not_optionality(self):
        assert find_optionality([
            [("CALL", "a")],
            [("CALL", "b")],
        ]) is None

    def test_order_independent(self):
        spines1 = [
            [("CALL", "sum"), ("SYM", 10), ("CALL", "sum")],
            [("CALL", "sum")],
        ]
        spines2 = [
            [("CALL", "sum")],
            [("CALL", "sum"), ("SYM", 10), ("CALL", "sum")],
        ]
        assert find_optionality(spines1) == find_optionality(spines2)


# ---------------------------------------------------------------------------
# TestAssembleEntryGroup
# ---------------------------------------------------------------------------


class TestAssembleEntryGroup:
    def test_single_prod_dispatched(self):
        # SEMI branch: dispatched=True, spine=[]
        events = [["ENTRY", 11], ["TOKEN", 9]]
        prod = make_prod(11, [], events)
        result = assemble_entry_group(11, [prod])
        assert result == "SEMI"

    def test_single_prod_with_callee(self):
        # WHILE branch: entry consumed, then paren_expr + statement
        events = [
            ["ENTRY", 3], ["TOKEN", 5],
            ["CALL", "paren_expr"], ["SYM", 14],
            ["CALL", "statement"], ["SYM", 15],
        ]
        prod = make_prod(3, ["paren_expr", "statement"], events)
        result = assemble_entry_group(3, [prod])
        assert result == "WHILE_SYM paren_expr statement"

    def test_single_prod_not_dispatched(self):
        # expr SEMI: entry=ID, not dispatched, CALL:expr + SYM:11 (consistent)
        events = [["ENTRY", 14], ["CALL", "expr"], ["SYM", 11], ["TOKEN", 9]]
        prod = make_prod(14, ["expr"], events)
        result = assemble_entry_group(14, [prod])
        assert result == "expr SEMI"

    def test_repetition_pattern(self):
        # Three sum-style prods → find_repetition fires
        e1 = [["ENTRY", 14], ["CALL", "term"], ["SYM", 15]]
        e2 = [["ENTRY", 14], ["CALL", "term"], ["SYM", 8], ["TOKEN", 8], ["CALL", "term"], ["SYM", 15]]
        e3 = [
            ["ENTRY", 14], ["CALL", "term"], ["SYM", 9], ["TOKEN", 9],
            ["CALL", "term"], ["SYM", 8], ["TOKEN", 8], ["CALL", "term"], ["SYM", 15],
        ]
        prods = [
            make_prod(14, ["term"], e1),
            make_prod(14, ["term", "term"], e2),
            make_prod(14, ["term", "term", "term"], e3),
        ]
        result = assemble_entry_group(14, prods)
        assert result == "term ((PLUS | MINUS) term)*"

    def test_block_pattern(self):
        e0 = [["ENTRY", 4], ["TOKEN", 9], ["SYM", 5], ["TOKEN", 14]]
        e1 = [["ENTRY", 4], ["TOKEN", 8], ["CALL", "statement"], ["SYM", 5], ["TOKEN", 14]]
        e2 = [
            ["ENTRY", 4], ["TOKEN", 5],
            ["CALL", "statement"], ["SYM", 14],
            ["CALL", "statement(self)"], ["SYM", 5], ["TOKEN", 8],
        ]
        prods = [
            make_prod(4, [], e0),
            make_prod(4, ["statement"], e1),
            make_prod(4, ["statement", "statement(self)"], e2),
        ]
        result = assemble_entry_group(4, prods)
        assert result == "LBRA statement* RBRA"

    def test_optionality_pattern(self):
        # SYM:15(EOI) not consumed → not included; SYM:10(LESS) consumed → separator
        e1 = [["ENTRY", 14], ["CALL", "sum"], ["SYM", 15]]
        e2 = [["ENTRY", 14], ["CALL", "sum"], ["SYM", 10], ["TOKEN", 7], ["CALL", "sum"], ["SYM", 15]]
        prods = [
            make_prod(14, ["sum"], e1),
            make_prod(14, ["sum", "sum"], e2),
        ]
        result = assemble_entry_group(14, prods)
        assert result == "sum (LESS sum)?"

    def test_block_pattern_empty_spine(self):
        # Real KLEE trace: 0-body block [ENTRY:4, TOKEN:5, TOKEN:14] has no SYM
        # event — RBRA consumed directly without while-loop body executing.
        e0 = [["ENTRY", 4], ["TOKEN", 5], ["TOKEN", 14]]
        e1 = [["ENTRY", 4], ["TOKEN", 9], ["SYM", 5], ["TOKEN", 14]]
        e2 = [
            ["ENTRY", 4], ["TOKEN", 5],
            ["CALL", "statement"], ["SYM", 14],
            ["CALL", "statement(self)"], ["SYM", 5], ["TOKEN", 8],
        ]
        prods = [
            make_prod(4, [], e0),
            make_prod(4, [], e1),
            make_prod(4, ["statement", "statement(self)"], e2),
        ]
        result = assemble_entry_group(4, prods)
        assert result == "LBRA statement* RBRA"

    def test_repetition_all_event_patterns(self):
        # The representative always picks PLUS, but MINUS exists in
        # all_event_patterns for the 2-call prod.
        e1 = [["ENTRY", 14], ["CALL", "term"], ["SYM", 15]]
        e2_plus = [
            ["ENTRY", 14], ["CALL", "term"], ["SYM", 8], ["TOKEN", 8],
            ["CALL", "term"], ["SYM", 15],
        ]
        e2_minus = [
            ["ENTRY", 14], ["CALL", "term"], ["SYM", 9], ["TOKEN", 9],
            ["CALL", "term"], ["SYM", 15],
        ]
        e3 = [
            ["ENTRY", 14], ["CALL", "term"], ["SYM", 9], ["TOKEN", 9],
            ["CALL", "term"], ["SYM", 8], ["TOKEN", 8], ["CALL", "term"], ["SYM", 15],
        ]
        prods = [
            make_prod(14, ["term"], e1),
            make_prod(14, ["term", "term"], e2_plus, all_event_patterns=[e2_plus, e2_minus]),
            make_prod(14, ["term", "term", "term"], e3),
        ]
        result = assemble_entry_group(14, prods)
        assert result == "term ((PLUS | MINUS) term)*"

    def test_string_entry_sym_no_prefix(self):
        events = [["ENTRY", "program"], ["TOKEN", 14], ["CALL", "statement"], ["SYM", 15]]
        prod = make_prod("program", ["statement"], events)
        result = assemble_entry_group("program", [prod])
        assert result == "statement"


# ---------------------------------------------------------------------------
# TestAssembleNt
# ---------------------------------------------------------------------------


class TestAssembleNt:
    def test_empty_prods_returns_empty_set(self):
        result = assemble_nt("x", [])
        assert result == "x ::= ∅"

    def test_term_golden(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        result = assemble_nt("term", prods)
        assert result == "term ::= paren_expr | INT | ID"

    def test_sum_golden(self, sample_sum_replay):
        prods = extract_nt_productions(sample_sum_replay, "sum")
        result = assemble_nt("sum", prods)
        assert result == "sum ::= term ((PLUS | MINUS) term)*"

    def test_test_golden(self, sample_test_replay):
        prods = extract_nt_productions(sample_test_replay, "test")
        result = assemble_nt("test", prods)
        assert result == "test ::= sum (LESS sum)?"

    def test_expr_golden(self, sample_expr_replay):
        prods = extract_nt_productions(sample_expr_replay, "expr")
        result = assemble_nt("expr", prods)
        assert result == "expr ::= test (EQUAL expr)?"

    def test_paren_expr_golden(self, sample_paren_expr_replay):
        prods = extract_nt_productions(sample_paren_expr_replay, "paren_expr")
        result = assemble_nt("paren_expr", prods)
        assert result == "paren_expr ::= LPAR expr RPAR"

    def test_statement_golden(self, sample_statement_replay):
        prods = extract_nt_productions(sample_statement_replay, "statement")
        result = assemble_nt("statement", prods)
        expected = (
            "statement ::= DO_SYM statement WHILE_SYM paren_expr SEMI"
            " | IF_SYM paren_expr statement (ELSE_SYM statement)?"
            " | WHILE_SYM paren_expr statement"
            " | LBRA statement* RBRA"
            " | SEMI"
            " | expr SEMI"
        )
        assert result == expected

    def test_program_golden(self, sample_program_replay):
        prods = extract_nt_productions(sample_program_replay, "program")
        result = assemble_nt("program", prods)
        assert result == "program ::= statement"


# ---------------------------------------------------------------------------
# TestAssembleGrammar
# ---------------------------------------------------------------------------


GOLDEN_GRAMMAR = """\
term       ::= paren_expr | INT | ID
sum        ::= term ((PLUS | MINUS) term)*
test       ::= sum (LESS sum)?
expr       ::= test (EQUAL expr)?
paren_expr ::= LPAR expr RPAR
statement  ::= DO_SYM statement WHILE_SYM paren_expr SEMI | IF_SYM paren_expr statement (ELSE_SYM statement)? | WHILE_SYM paren_expr statement | LBRA statement* RBRA | SEMI | expr SEMI
program    ::= statement"""


class TestAssembleGrammar:
    @pytest.fixture
    def all_prods(
        self,
        sample_term_replay,
        sample_sum_replay,
        sample_test_replay,
        sample_expr_replay,
        sample_paren_expr_replay,
        sample_statement_replay,
        sample_program_replay,
    ):
        return {
            "term": extract_nt_productions(sample_term_replay, "term"),
            "sum": extract_nt_productions(sample_sum_replay, "sum"),
            "test": extract_nt_productions(sample_test_replay, "test"),
            "expr": extract_nt_productions(sample_expr_replay, "expr"),
            "paren_expr": extract_nt_productions(sample_paren_expr_replay, "paren_expr"),
            "statement": extract_nt_productions(sample_statement_replay, "statement"),
            "program": extract_nt_productions(sample_program_replay, "program"),
        }

    def test_full_golden_grammar(self, all_prods):
        result = assemble_grammar(all_prods)
        assert result == GOLDEN_GRAMMAR

    def test_nt_order_respected(self, all_prods):
        lines = assemble_grammar(all_prods).splitlines()
        nt_names = [line.split(" ::=")[0].strip() for line in lines]
        expected_order = ["term", "sum", "test", "expr", "paren_expr", "statement", "program"]
        assert nt_names == expected_order

    def test_aligned_colons(self, all_prods):
        lines = assemble_grammar(all_prods).splitlines()
        positions = [line.index(" ::=") for line in lines]
        assert len(set(positions)) == 1, "::= not aligned across rules"

    def test_empty_dict_returns_empty(self):
        assert assemble_grammar({}) == ""

    def test_subset_only_present_nts(self, sample_term_replay, sample_sum_replay):
        prods = {
            "term": extract_nt_productions(sample_term_replay, "term"),
            "sum": extract_nt_productions(sample_sum_replay, "sum"),
        }
        result = assemble_grammar(prods)
        assert "term" in result
        assert "sum" in result
        assert "test" not in result

    def test_deterministic(self, all_prods):
        assert assemble_grammar(all_prods) == assemble_grammar(all_prods)


# ---------------------------------------------------------------------------
# TestMain
# ---------------------------------------------------------------------------


class TestMain:
    def test_stdin_mode(
        self,
        sample_term_replay,
        tmp_path,
    ):
        prods = {"term": extract_nt_productions(sample_term_replay, "term")}
        json_input = json.dumps(prods)
        out = io.StringIO()
        with patch("sys.stdin", io.StringIO(json_input)):
            with patch.object(sys, "stdout", out):
                with patch.object(sys, "argv", ["prog"]):
                    ret = main()
        assert ret == 0
        assert "term ::=" in out.getvalue()

    def test_file_mode(self, sample_term_replay, tmp_path):
        prods = {"term": extract_nt_productions(sample_term_replay, "term")}
        f = tmp_path / "prods.json"
        f.write_text(json.dumps(prods))
        out = io.StringIO()
        with patch.object(sys, "argv", ["prog", str(f)]):
            with patch.object(sys, "stdout", out):
                ret = main()
        assert ret == 0
        assert "term ::=" in out.getvalue()

    def test_data_dir_mode(self, tmp_path, sample_term_replay):
        (tmp_path / "replay_compositional_term.txt").write_text(sample_term_replay)
        out = io.StringIO()
        with patch.object(sys, "argv", ["prog", "--data-dir", str(tmp_path)]):
            with patch.object(sys, "stdout", out):
                ret = main()
        assert ret == 0
        assert "term ::=" in out.getvalue()
