"""Integration test: full pipeline on tinyc ground truth."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import analyze_parser as ap

TINYC_SOURCE = str(
    Path(__file__).resolve().parent.parent.parent
    / "subjects" / "tinyc" / "tiny_orig.c"
)


@pytest.fixture(scope="module")
def tinyc_result():
    """Run full analysis on tiny_orig.c."""
    return ap.analyze(TINYC_SOURCE, "program")


class TestTinyCGroundTruth:
    def test_lexer(self, tinyc_result):
        assert tinyc_result["lexer"]["function"] == "next_sym"
        assert tinyc_result["lexer"]["token_variable"] == "sym"
        assert tinyc_result["lexer"]["token_type"] == "int"

    def test_entry(self, tinyc_result):
        assert tinyc_result["entry_function"] == "program"

    def test_nonterminals_count(self, tinyc_result):
        assert len(tinyc_result["nonterminals"]) == 7

    def test_nonterminal_names(self, tinyc_result):
        expected = {"program", "statement", "paren_expr", "expr", "test", "sum", "term"}
        assert set(tinyc_result["nonterminals"].keys()) == expected

    def test_lexer_not_in_nts(self, tinyc_result):
        assert "next_sym" not in tinyc_result["nonterminals"]

    def test_helpers_not_in_nts(self, tinyc_result):
        for name in ["new_node", "syntax_error", "next_ch", "main", "parse_expr",
                      "c", "g", "hole", "fix", "run"]:
            assert name not in tinyc_result["nonterminals"]

    def test_token_enum_count(self, tinyc_result):
        assert tinyc_result["token_enum"]["count"] == 16

    def test_token_enum_values(self, tinyc_result):
        consts = tinyc_result["token_enum"]["constants"]
        assert consts["DO_SYM"] == 0
        assert consts["EOI"] == 15
        assert consts["ID"] == 14
        assert consts["INT"] == 13

    def test_sccs(self, tinyc_result):
        sccs = tinyc_result["sccs"]
        types = {scc["type"] for scc in sccs}
        assert "mutual_recursion" in types
        assert "self_recursive" in types
        assert "simple" in types

        # Find each SCC by type
        mutual = [s for s in sccs if s["type"] == "mutual_recursion"]
        self_rec = [s for s in sccs if s["type"] == "self_recursive"]
        simple = [s for s in sccs if s["type"] == "simple"]

        assert len(mutual) == 1
        assert set(mutual[0]["functions"]) == {"expr", "paren_expr", "sum", "term", "test"}

        assert len(self_rec) == 1
        assert self_rec[0]["functions"] == ["statement"]

        assert len(simple) == 1
        assert simple[0]["functions"] == ["program"]

    def test_program_calls_statement(self, tinyc_result):
        assert "statement" in tinyc_result["nonterminals"]["program"]["calls_nts"]

    def test_statement_is_self_recursive(self, tinyc_result):
        assert tinyc_result["nonterminals"]["statement"]["self_recursive"] is True

    def test_expr_is_self_recursive(self, tinyc_result):
        assert tinyc_result["nonterminals"]["expr"]["self_recursive"] is True

    def test_term_not_self_recursive(self, tinyc_result):
        assert tinyc_result["nonterminals"]["term"]["self_recursive"] is False

    def test_call_graph_has_all_functions(self, tinyc_result):
        cg = tinyc_result["call_graph"]
        # All NTs should be in call graph
        for nt in tinyc_result["nonterminals"]:
            assert nt in cg

    def test_program_call_graph(self, tinyc_result):
        cg = tinyc_result["call_graph"]
        assert set(cg["program"]) == {"new_node", "next_sym", "statement", "syntax_error"}

    def test_return_types(self, tinyc_result):
        for nt_name in ["program", "statement", "expr", "term", "sum", "test", "paren_expr"]:
            assert tinyc_result["nonterminals"][nt_name]["return_type"] == "node *"

    def test_token_comparisons_statement(self, tinyc_result):
        comps = tinyc_result["nonterminals"]["statement"]["token_comparisons"]
        # statement checks: IF_SYM, WHILE_SYM, DO_SYM, SEMI, LBRA, RBRA, ELSE_SYM
        expected = {"DO_SYM", "ELSE_SYM", "IF_SYM", "LBRA", "RBRA", "SEMI", "WHILE_SYM"}
        assert set(comps) == expected

    def test_token_comparisons_term(self, tinyc_result):
        comps = tinyc_result["nonterminals"]["term"]["token_comparisons"]
        assert set(comps) == {"ID", "INT"}
