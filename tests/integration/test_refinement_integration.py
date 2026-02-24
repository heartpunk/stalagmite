"""Integration tests for refine_loops.py pipeline.

Tests the full chain:
  fixture replay files → extract_productions → count_max_repetitions →
  is_bounded_by_limit → classify_loop_exit (with synthetic SMT2) →
  refine_grammar_loops
"""

from pathlib import Path

import pytest

from extract_productions import extract_nt_productions
from refine_loops import (
    classify_loop_exit,
    count_max_repetitions,
    extract_loop_bound_from_smt2,
    is_bounded_by_limit,
    refine_grammar_loops,
    refine_quantifier,
)

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


# ---------------------------------------------------------------------------
# TestSumLoopAnalysis — use sample_sum_replay.txt from conftest
# ---------------------------------------------------------------------------


class TestSumLoopAnalysis:
    """sum() fixture has 3 term-call paths (max) with a 6-iteration limit."""

    @pytest.fixture
    def sum_prods(self, sample_sum_replay):
        return extract_nt_productions(sample_sum_replay, "sum")

    def test_sum_max_iterations(self, sum_prods):
        """Fixture test000003 has 3 term calls → max_iter = 3."""
        max_iter = count_max_repetitions(sum_prods)
        assert max_iter == 3

    def test_sum_max_below_loop_limit_6(self, sum_prods):
        """3 < 6 → would trigger SMT2 analysis in a real pipeline."""
        max_iter = count_max_repetitions(sum_prods)
        assert is_bounded_by_limit(max_iter, loop_limit=6) is True

    def test_sum_token_smt2_keeps_star(self, sum_prods, tmp_path):
        """With token-exit SMT2, the sum rule keeps `*`."""
        token_smt2 = (FIXTURES_DIR / "sum_token_exit.smt2").read_text()
        (tmp_path / "test000001.smt2").write_text(token_smt2)

        rule = "sum ::= term ((PLUS | MINUS) term)*"
        result = refine_grammar_loops(
            {"sum": rule},
            {"sum": tmp_path},
            {"sum": sum_prods},
            loop_limit=6,
        )
        assert result["sum"] == rule

    def test_sum_counter_smt2_refines_star(self, sum_prods, tmp_path):
        """With counter-exit SMT2 (hypothetical), the sum rule gets `{0,4}`."""
        counter_smt2 = (FIXTURES_DIR / "counter_bounded_exit.smt2").read_text()
        (tmp_path / "test000001.smt2").write_text(counter_smt2)

        rule = "sum ::= term ((PLUS | MINUS) term)*"
        result = refine_grammar_loops(
            {"sum": rule},
            {"sum": tmp_path},
            {"sum": sum_prods},
            loop_limit=6,
        )
        assert "{0,4}" in result["sum"]


# ---------------------------------------------------------------------------
# TestTokenExitFixture
# ---------------------------------------------------------------------------


class TestTokenExitFixture:
    """The sum_token_exit.smt2 fixture classifies correctly end-to-end."""

    @pytest.fixture
    def content(self):
        return (FIXTURES_DIR / "sum_token_exit.smt2").read_text()

    def test_classified_as_token(self, content):
        assert classify_loop_exit(content, ["term_stub_sym"]) == "token"

    def test_classified_as_token_auto_detect(self, content):
        # Auto-detection finds term_stub_sym_0 → classifies as token
        assert classify_loop_exit(content) == "token"

    def test_no_counter_bound(self, content):
        assert extract_loop_bound_from_smt2(content, ["term_stub_sym"]) is None

    def test_refine_quantifier_unchanged(self, content):
        rule = "term ((PLUS | MINUS) term)*"
        result = refine_quantifier(rule, content, ["term_stub_sym"])
        assert result == rule


# ---------------------------------------------------------------------------
# TestCounterExitFixture
# ---------------------------------------------------------------------------


class TestCounterExitFixture:
    """The counter_bounded_exit.smt2 fixture classifies correctly end-to-end."""

    @pytest.fixture
    def content(self):
        return (FIXTURES_DIR / "counter_bounded_exit.smt2").read_text()

    def test_classified_as_counter(self, content):
        assert classify_loop_exit(content, []) == "counter"

    def test_classified_as_counter_auto_detect(self, content):
        assert classify_loop_exit(content) == "counter"

    def test_bound_is_4(self, content):
        assert extract_loop_bound_from_smt2(content) == 4

    def test_refine_quantifier_adds_bound(self, content):
        rule = "hex_digit (hex_digit)*"
        result = refine_quantifier(rule, content, [])
        assert "{0,4}" in result

    def test_refine_quantifier_with_min_1(self, content):
        rule = "hex_digit (hex_digit)*"
        result = refine_quantifier(rule, content, [], min_observed=1)
        assert "{1,4}" in result


# ---------------------------------------------------------------------------
# TestRefinePipelineNonRepetition
# ---------------------------------------------------------------------------


class TestRefinePipelineNonRepetition:
    """NTs without `)*` pass through refine_grammar_loops unchanged."""

    @pytest.fixture
    def term_prods(self, sample_term_replay):
        return extract_nt_productions(sample_term_replay, "term")

    def test_term_rule_unchanged(self, term_prods):
        rule = "term ::= paren_expr | INT | ID"
        result = refine_grammar_loops({"term": rule}, {}, {"term": term_prods})
        assert result["term"] == rule

    def test_paren_expr_rule_unchanged(self):
        rule = "paren_expr ::= LPAR expr RPAR"
        result = refine_grammar_loops({"paren_expr": rule}, {}, {})
        assert result["paren_expr"] == rule
