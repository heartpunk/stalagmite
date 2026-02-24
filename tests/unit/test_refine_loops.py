"""Unit tests for refine_loops.py."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from refine_loops import (
    _auto_detect_sym_arrays,
    _find_counter_bound,
    _get_sym_array_name,
    _has_sym_not_equal_constraint,
    _iter_assert_blocks,
    classify_loop_exit,
    count_max_repetitions,
    extract_loop_bound_from_smt2,
    is_bounded_by_limit,
    main,
    refine_grammar_loops,
    refine_quantifier,
)

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"

TOKEN_EXIT_SMT2 = (FIXTURES_DIR / "sum_token_exit.smt2").read_text()
COUNTER_EXIT_SMT2 = (FIXTURES_DIR / "counter_bounded_exit.smt2").read_text()


# ---------------------------------------------------------------------------
# TestCountMaxRepetitions
# ---------------------------------------------------------------------------


class TestCountMaxRepetitions:
    def test_empty_returns_zero(self):
        assert count_max_repetitions([]) == 0

    def test_single_prod_no_calls(self):
        assert count_max_repetitions([{"calls": []}]) == 0

    def test_single_prod_one_call(self):
        assert count_max_repetitions([{"calls": ["term"]}]) == 1

    def test_multiple_prods_picks_max(self):
        prods = [
            {"calls": ["term"]},
            {"calls": ["term", "term"]},
            {"calls": ["term", "term", "term"]},
        ]
        assert count_max_repetitions(prods) == 3

    def test_missing_calls_key_treated_as_zero(self):
        assert count_max_repetitions([{}]) == 0

    def test_four_calls(self):
        assert count_max_repetitions([{"calls": ["a", "b", "c", "d"]}]) == 4

    def test_max_with_mixed_lengths(self):
        prods = [{"calls": []}, {"calls": ["x", "y"]}, {"calls": ["z"]}]
        assert count_max_repetitions(prods) == 2


# ---------------------------------------------------------------------------
# TestIsBoundedByLimit
# ---------------------------------------------------------------------------


class TestIsBoundedByLimit:
    def test_equal_to_limit_is_not_bounded(self):
        assert is_bounded_by_limit(6, 6) is False

    def test_greater_than_limit_is_not_bounded(self):
        assert is_bounded_by_limit(7, 6) is False

    def test_less_than_limit_is_bounded(self):
        assert is_bounded_by_limit(3, 6) is True

    def test_zero_is_bounded(self):
        assert is_bounded_by_limit(0, 6) is True

    def test_one_less_than_limit(self):
        assert is_bounded_by_limit(5, 6) is True

    def test_limit_one_max_one_not_bounded(self):
        assert is_bounded_by_limit(1, 1) is False


# ---------------------------------------------------------------------------
# TestIterAssertBlocks
# ---------------------------------------------------------------------------


class TestIterAssertBlocks:
    def test_single_assert(self):
        blocks = list(_iter_assert_blocks("(assert (= x y))"))
        assert len(blocks) == 1
        assert blocks[0] == "(assert (= x y))"

    def test_declare_fun_skipped(self):
        content = "(declare-fun x () Int)(assert (= x 1))"
        blocks = list(_iter_assert_blocks(content))
        assert len(blocks) == 1
        assert "(assert" in blocks[0]

    def test_multiple_asserts(self):
        content = "(assert (= a 1))(assert (not (= b 2)))"
        blocks = list(_iter_assert_blocks(content))
        assert len(blocks) == 2

    def test_nested_parens_preserved(self):
        content = "(assert (not (= (concat x y) z)))"
        blocks = list(_iter_assert_blocks(content))
        assert len(blocks) == 1
        assert "concat" in blocks[0]

    def test_empty_content(self):
        assert list(_iter_assert_blocks("")) == []

    def test_check_sat_skipped(self):
        content = "(assert (= a b))(check-sat)"
        blocks = list(_iter_assert_blocks(content))
        assert len(blocks) == 1

    def test_whitespace_before_assert(self):
        content = "   (assert (= x 1))"
        blocks = list(_iter_assert_blocks(content))
        assert len(blocks) == 1


# ---------------------------------------------------------------------------
# TestHasSymNotEqualConstraint
# ---------------------------------------------------------------------------


class TestHasSymNotEqualConstraint:
    def test_token_exit_smt2_with_base_name(self):
        assert _has_sym_not_equal_constraint(TOKEN_EXIT_SMT2, "term_stub_sym") is True

    def test_token_exit_smt2_with_versioned_name(self):
        # term_stub_sym_0 is a substring match for "term_stub_sym_0"
        assert _has_sym_not_equal_constraint(TOKEN_EXIT_SMT2, "term_stub_sym_0") is True

    def test_counter_exit_has_no_sym_not_equal(self):
        assert _has_sym_not_equal_constraint(COUNTER_EXIT_SMT2, "term_stub_sym") is False

    def test_empty_content_returns_false(self):
        assert _has_sym_not_equal_constraint("", "term_stub_sym") is False

    def test_wrong_array_name_returns_false(self):
        assert _has_sym_not_equal_constraint(TOKEN_EXIT_SMT2, "sum_stub_sym") is False

    def test_array_present_but_no_not(self):
        content = "(assert (= term_stub_sym_0 (_ bv8 32)))"
        assert _has_sym_not_equal_constraint(content, "term_stub_sym") is False

    def test_not_present_but_no_array(self):
        content = "(assert (not (= x y)))"
        assert _has_sym_not_equal_constraint(content, "term_stub_sym") is False

    def test_both_conditions_met(self):
        content = "(assert (not (= term_stub_sym_0 (_ bv8 32))))"
        assert _has_sym_not_equal_constraint(content, "term_stub_sym") is True


# ---------------------------------------------------------------------------
# TestFindCounterBound
# ---------------------------------------------------------------------------


class TestFindCounterBound:
    def test_counter_exit_smt2_returns_4(self):
        assert _find_counter_bound(COUNTER_EXIT_SMT2, []) == 4

    def test_token_exit_smt2_returns_none(self):
        assert _find_counter_bound(TOKEN_EXIT_SMT2, ["term_stub_sym"]) is None

    def test_empty_content_returns_none(self):
        assert _find_counter_bound("", []) is None

    def test_bvsge_pattern(self):
        content = "(assert (bvsge loop_count (_ bv3 32)))"
        assert _find_counter_bound(content, []) == 3

    def test_sym_array_excluded_from_bvsle(self):
        content = "(assert (bvsle (_ bv4 32) term_stub_sym_0))"
        assert _find_counter_bound(content, ["term_stub_sym_0"]) is None

    def test_zero_bound_excluded(self):
        content = "(assert (bvsle (_ bv0 32) counter))"
        assert _find_counter_bound(content, []) is None

    def test_bv_prefixed_var_excluded(self):
        # bv8 looks like a literal in some SMT2 styles
        content = "(assert (bvsle (_ bv4 32) bv8))"
        assert _find_counter_bound(content, []) is None

    def test_bound_of_one_included(self):
        content = "(assert (bvsle (_ bv1 32) iter))"
        assert _find_counter_bound(content, []) == 1

    def test_bvsge_excluded_then_included(self):
        # First bvsge match fails (var in sym_set), second succeeds
        content = "(bvsge sym_arr (_ bv2 32))(bvsge real_count (_ bv5 32))"
        assert _find_counter_bound(content, ["sym_arr"]) == 5


# ---------------------------------------------------------------------------
# TestAutoDetectSymArrays
# ---------------------------------------------------------------------------


class TestAutoDetectSymArrays:
    def test_detects_versioned_array(self):
        content = "(declare-fun term_stub_sym_0 () (Array (_ BitVec 32) (_ BitVec 8)))"
        names = _auto_detect_sym_arrays(content)
        assert "term_stub_sym_0" in names

    def test_detects_unversioned_array(self):
        content = "(declare-fun sum_stub_sym () (Array (_ BitVec 32) (_ BitVec 8)))"
        names = _auto_detect_sym_arrays(content)
        assert "sum_stub_sym" in names

    def test_detects_multiple_arrays(self):
        content = (
            "(declare-fun term_stub_sym_0 () ...)\n"
            "(declare-fun sum_stub_sym_0 () ...)"
        )
        names = _auto_detect_sym_arrays(content)
        assert "term_stub_sym_0" in names
        assert "sum_stub_sym_0" in names

    def test_no_sym_arrays_returns_empty(self):
        content = "(declare-fun hex_count () (_ BitVec 32))"
        assert _auto_detect_sym_arrays(content) == []

    def test_token_exit_smt2_finds_term_sym_array(self):
        names = _auto_detect_sym_arrays(TOKEN_EXIT_SMT2)
        assert any("term_stub_sym" in n for n in names)

    def test_counter_smt2_finds_no_sym_arrays(self):
        names = _auto_detect_sym_arrays(COUNTER_EXIT_SMT2)
        assert names == []


# ---------------------------------------------------------------------------
# TestClassifyLoopExit
# ---------------------------------------------------------------------------


class TestClassifyLoopExit:
    def test_token_exit_with_explicit_name(self):
        assert classify_loop_exit(TOKEN_EXIT_SMT2, ["term_stub_sym"]) == "token"

    def test_token_exit_auto_detect(self):
        assert classify_loop_exit(TOKEN_EXIT_SMT2) == "token"

    def test_counter_exit_explicit(self):
        assert classify_loop_exit(COUNTER_EXIT_SMT2, []) == "counter"

    def test_counter_exit_auto_detect(self):
        # Counter SMT2 has no stub_sym arrays → auto-detects nothing
        # Falls through to counter check → "counter"
        assert classify_loop_exit(COUNTER_EXIT_SMT2) == "counter"

    def test_empty_content_is_unknown(self):
        assert classify_loop_exit("", []) == "unknown"

    def test_only_declarations_is_unknown(self):
        content = "(declare-fun x () (_ BitVec 32))\n(check-sat)"
        assert classify_loop_exit(content, []) == "unknown"

    def test_wrong_array_name_token_exit_not_detected(self):
        # Token exit SMT2, but wrong array name → token path not found
        # Counter patterns absent → "unknown"
        result = classify_loop_exit(TOKEN_EXIT_SMT2, ["sum_stub_sym"])
        assert result in ("unknown", "counter")


# ---------------------------------------------------------------------------
# TestExtractLoopBound
# ---------------------------------------------------------------------------


class TestExtractLoopBound:
    def test_counter_exit_returns_4(self):
        assert extract_loop_bound_from_smt2(COUNTER_EXIT_SMT2) == 4

    def test_token_exit_returns_none(self):
        assert extract_loop_bound_from_smt2(TOKEN_EXIT_SMT2, ["term_stub_sym"]) is None

    def test_empty_returns_none(self):
        assert extract_loop_bound_from_smt2("") is None

    def test_explicit_sym_arrays_do_not_affect_counter_result(self):
        # Even if we pass sym array names, a counter variable not in that list
        # should still be found
        assert extract_loop_bound_from_smt2(COUNTER_EXIT_SMT2, ["term_stub_sym"]) == 4

    def test_auto_detect_on_counter_smt2(self):
        # No stub_sym arrays in counter SMT2 → auto-detects nothing → finds counter
        assert extract_loop_bound_from_smt2(COUNTER_EXIT_SMT2) == 4


# ---------------------------------------------------------------------------
# TestRefineQuantifier
# ---------------------------------------------------------------------------


class TestRefineQuantifier:
    def test_no_star_unchanged(self):
        rule = "term ((PLUS | MINUS) term)+"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2)
        assert result == rule

    def test_token_exit_keeps_star(self):
        rule = "term ((PLUS | MINUS) term)*"
        result = refine_quantifier(rule, TOKEN_EXIT_SMT2, ["term_stub_sym"])
        assert result == rule

    def test_counter_exit_replaces_star(self):
        rule = "term ((SEP) term)*"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2, [])
        assert "{0,4}" in result
        assert ")*" not in result

    def test_counter_exit_with_min_one(self):
        rule = "base (SEP base)*"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2, [], min_observed=1)
        assert "{1,4}" in result

    def test_counter_exit_min_equals_bound(self):
        rule = "base (SEP base)*"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2, [], min_observed=4)
        assert "{4}" in result
        assert "0," not in result

    def test_unknown_smt2_keeps_star(self):
        rule = "base (SEP base)*"
        result = refine_quantifier(rule, "(check-sat)", [])
        assert result == rule

    def test_counter_classified_but_no_bound_extracted(self):
        # counter_bounded_exit.smt2 has (bvsle (_ bv4 32) hex_count)
        # If we pass sym_array_names=["hex_count"], it gets excluded → bound=None
        # So classify returns "counter" (via auto-detect with no sym arrays)
        # but extract with ["hex_count"] returns None → keeps `*`
        rule = "base (SEP base)*"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2, ["hex_count"])
        # hex_count is excluded → bound is None → rule unchanged
        assert result == rule

    def test_multiple_star_groups(self):
        # Only the first `)*` gets replaced; second is also `)*`
        rule = "a (X a)* (Y a)*"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2, [])
        # At least the first `)*` is replaced
        assert ")*" not in result.split("{")[0] or "{" not in result


# ---------------------------------------------------------------------------
# TestGetSymArrayName
# ---------------------------------------------------------------------------


class TestGetSymArrayName:
    def test_sum_prods_returns_term_stub_sym(self):
        prods = [{"calls": ["term", "term"]}]
        assert _get_sym_array_name("sum", prods) == "term_stub_sym"

    def test_empty_prods_returns_none(self):
        assert _get_sym_array_name("sum", []) is None

    def test_prods_with_no_calls_returns_none(self):
        assert _get_sym_array_name("sum", [{"calls": []}]) is None

    def test_self_call_qualifier_stripped(self):
        prods = [{"calls": ["expr(self)"]}]
        assert _get_sym_array_name("expr", prods) == "expr_stub_sym"

    def test_uses_first_call(self):
        prods = [{"calls": ["paren_expr", "term"]}]
        assert _get_sym_array_name("test", prods) == "paren_expr_stub_sym"

    def test_first_prod_with_calls_wins(self):
        prods = [{"calls": []}, {"calls": ["sum"]}]
        assert _get_sym_array_name("test", prods) == "sum_stub_sym"


# ---------------------------------------------------------------------------
# TestRefineGrammarLoops
# ---------------------------------------------------------------------------


class TestRefineGrammarLoops:
    def test_rule_without_star_unchanged(self):
        rules = {"term": "term ::= ID | INT"}
        result = refine_grammar_loops(rules, {}, {}, loop_limit=6)
        assert result["term"] == "term ::= ID | INT"

    def test_max_at_limit_keeps_star(self):
        # 6 calls, loop_limit=6 → not bounded → keep `*`
        rules = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"] * i} for i in range(1, 7)]}
        result = refine_grammar_loops(rules, {}, prods, loop_limit=6)
        assert result["sum"] == rules["sum"]

    def test_max_above_limit_keeps_star(self):
        rules = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"] * 8}]}
        result = refine_grammar_loops(rules, {}, prods, loop_limit=6)
        assert result["sum"] == rules["sum"]

    def test_no_klee_dir_keeps_star(self):
        rules = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"]}, {"calls": ["term", "term"]}]}
        result = refine_grammar_loops(rules, {}, prods, loop_limit=6)
        assert result["sum"] == rules["sum"]

    def test_nonexistent_klee_dir_keeps_star(self, tmp_path):
        rules = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"]}, {"calls": ["term", "term"]}]}
        result = refine_grammar_loops(
            rules, {"sum": tmp_path / "nonexistent"}, prods, loop_limit=6
        )
        assert result["sum"] == rules["sum"]

    def test_empty_klee_dir_keeps_star(self, tmp_path):
        rules = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"]}, {"calls": ["term", "term"]}]}
        result = refine_grammar_loops(rules, {"sum": tmp_path}, prods, loop_limit=6)
        assert result["sum"] == rules["sum"]

    def test_token_exit_smt2_keeps_star(self, tmp_path):
        smt2_file = tmp_path / "test000001.smt2"
        smt2_file.write_text(TOKEN_EXIT_SMT2)
        rules = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"]}, {"calls": ["term", "term"]}]}
        result = refine_grammar_loops(rules, {"sum": tmp_path}, prods, loop_limit=6)
        assert result["sum"] == rules["sum"]

    def test_counter_exit_smt2_refines_star(self, tmp_path):
        smt2_file = tmp_path / "test000001.smt2"
        smt2_file.write_text(COUNTER_EXIT_SMT2)
        rules = {"hyp": "hyp ::= base (SEP base)*"}
        prods = {"hyp": [{"calls": ["base"]}, {"calls": ["base", "base"]}]}
        result = refine_grammar_loops(rules, {"hyp": tmp_path}, prods, loop_limit=6)
        assert "{0,4}" in result["hyp"]

    def test_rule_without_colons_equal_handled(self, tmp_path):
        # Rule string without '::=' — uses raw rhs path
        smt2_file = tmp_path / "test000001.smt2"
        smt2_file.write_text(TOKEN_EXIT_SMT2)
        rules = {"sum": "base (SEP base)*"}  # no ::=
        prods = {"sum": [{"calls": ["base"]}, {"calls": ["base", "base"]}]}
        result = refine_grammar_loops(rules, {"sum": tmp_path}, prods, loop_limit=6)
        # Token exit → unchanged
        assert result["sum"] == "base (SEP base)*"

    def test_multiple_nts_processed_independently(self, tmp_path):
        smt2_file = tmp_path / "test000001.smt2"
        smt2_file.write_text(TOKEN_EXIT_SMT2)
        rules = {
            "sum": "sum ::= term ((PLUS | MINUS) term)*",
            "term": "term ::= ID | INT",
        }
        prods = {"sum": [{"calls": ["term"]}, {"calls": ["term", "term"]}]}
        result = refine_grammar_loops(rules, {"sum": tmp_path}, prods, loop_limit=6)
        assert result["term"] == "term ::= ID | INT"
        assert result["sum"] == rules["sum"]


# ---------------------------------------------------------------------------
# TestMain (CLI)
# ---------------------------------------------------------------------------


class TestMain:
    def test_smt2_token_exit(self, capsys):
        with patch("sys.argv", ["refine_loops.py", "--smt2",
                                str(FIXTURES_DIR / "sum_token_exit.smt2")]):
            rc = main()
        assert rc == 0
        out = capsys.readouterr().out
        assert "token" in out

    def test_smt2_counter_exit(self, capsys):
        with patch("sys.argv", ["refine_loops.py", "--smt2",
                                str(FIXTURES_DIR / "counter_bounded_exit.smt2")]):
            rc = main()
        assert rc == 0
        out = capsys.readouterr().out
        assert "counter" in out
        assert "4" in out

    def test_smt2_max_iter_at_limit_short_circuits(self, capsys):
        with patch("sys.argv", ["refine_loops.py", "--smt2",
                                str(FIXTURES_DIR / "sum_token_exit.smt2"),
                                "--max-iter", "6", "--loop-limit", "6"]):
            rc = main()
        assert rc == 0
        out = capsys.readouterr().out
        assert "token" in out

    def test_smt2_unknown_classification(self, tmp_path, capsys):
        # Write an SMT2 with no recognisable patterns → classify returns "unknown"
        empty_smt2 = tmp_path / "empty.smt2"
        empty_smt2.write_text("(set-logic QF_ABV)\n(check-sat)\n")
        with patch("sys.argv", ["refine_loops.py", "--smt2", str(empty_smt2)]):
            rc = main()
        assert rc == 0
        out = capsys.readouterr().out
        assert "unknown" in out or "conservative" in out

    def test_grammar_mode(self, tmp_path, capsys):
        grammar = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"]}]}
        grammar_file = tmp_path / "g.json"
        prods_file = tmp_path / "p.json"
        grammar_file.write_text(json.dumps(grammar))
        prods_file.write_text(json.dumps(prods))
        with patch("sys.argv", [
            "refine_loops.py",
            "--grammar", str(grammar_file),
            "--productions", str(prods_file),
        ]):
            rc = main()
        assert rc == 0
        out = capsys.readouterr().out
        result = json.loads(out)
        assert "sum" in result

    def test_grammar_mode_with_nt_and_klee_dir(self, tmp_path, capsys):
        grammar = {"sum": "sum ::= term ((PLUS | MINUS) term)*"}
        prods = {"sum": [{"calls": ["term"]}]}
        grammar_file = tmp_path / "g.json"
        prods_file = tmp_path / "p.json"
        grammar_file.write_text(json.dumps(grammar))
        prods_file.write_text(json.dumps(prods))
        klee_dir = tmp_path / "klee_out"
        klee_dir.mkdir()
        with patch("sys.argv", [
            "refine_loops.py",
            "--grammar", str(grammar_file),
            "--productions", str(prods_file),
            "--nt", "sum",
            "--klee-dir", str(klee_dir),
        ]):
            rc = main()
        assert rc == 0

    def test_no_args_error(self, capsys):
        with patch("sys.argv", ["refine_loops.py"]):
            with pytest.raises(SystemExit):
                main()
