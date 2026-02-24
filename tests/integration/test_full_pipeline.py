"""Integration tests for the full grammar assembly pipeline.

Tests flow: fixture replay files → extract_productions → assemble_grammar → golden grammar.
"""

import io
import json
import sys
from pathlib import Path

import pytest

from assemble_grammar import assemble_grammar, assemble_nt
from extract_productions import extract_nt_productions

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"

GOLDEN_GRAMMAR = """\
term       ::= paren_expr | INT | ID
sum        ::= term ((PLUS | MINUS) term)*
test       ::= sum (LESS sum)?
expr       ::= test (EQUAL expr)?
paren_expr ::= LPAR expr RPAR
statement  ::= DO_SYM statement WHILE_SYM paren_expr SEMI | IF_SYM paren_expr statement (ELSE_SYM statement)? | WHILE_SYM paren_expr statement | LBRA statement* RBRA | SEMI | expr SEMI
program    ::= statement"""


@pytest.fixture
def all_prods(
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


class TestFullPipeline:
    def test_full_grammar_matches_golden(self, all_prods):
        result = assemble_grammar(all_prods)
        assert result == GOLDEN_GRAMMAR

    def test_grammar_has_seven_rules(self, all_prods):
        result = assemble_grammar(all_prods)
        assert result.count("::=") == 7

    def test_grammar_rules_are_aligned(self, all_prods):
        """All ::= signs appear at the same column."""
        result = assemble_grammar(all_prods)
        positions = [line.index("::=") for line in result.splitlines() if "::=" in line]
        assert len(set(positions)) == 1, f"Misaligned ::= at columns {positions}"

    def test_grammar_nt_order(self, all_prods):
        """NTs appear in term/sum/test/expr/paren_expr/statement/program order."""
        result = assemble_grammar(all_prods)
        nt_names = [
            line.split("::=")[0].strip()
            for line in result.splitlines()
            if "::=" in line
        ]
        expected = ["term", "sum", "test", "expr", "paren_expr", "statement", "program"]
        assert nt_names == expected


class TestMarkerIndependence:
    """Stripping [CONSTRAINT] lines from replay output must not change the grammar."""

    @staticmethod
    def strip_constraints(text: str) -> str:
        """Remove only [CONSTRAINT] marker lines from replay text."""
        lines = [
            line for line in text.splitlines()
            if "[CONSTRAINT]" not in line
        ]
        return "\n".join(lines) + "\n"

    def test_term_marker_independent(self, sample_term_replay):
        prods_with = extract_nt_productions(sample_term_replay, "term")
        prods_without = extract_nt_productions(
            self.strip_constraints(sample_term_replay), "term"
        )
        assert assemble_nt("term", prods_with) == assemble_nt("term", prods_without)

    def test_sum_marker_independent(self, sample_sum_replay):
        prods_with = extract_nt_productions(sample_sum_replay, "sum")
        prods_without = extract_nt_productions(
            self.strip_constraints(sample_sum_replay), "sum"
        )
        assert assemble_nt("sum", prods_with) == assemble_nt("sum", prods_without)

    def test_full_grammar_marker_independent(
        self,
        all_prods,
        sample_term_replay,
        sample_sum_replay,
        sample_test_replay,
        sample_expr_replay,
        sample_paren_expr_replay,
        sample_statement_replay,
        sample_program_replay,
    ):
        """Full grammar from stripped fixtures matches golden grammar."""
        stripped_prods = {
            "term": extract_nt_productions(self.strip_constraints(sample_term_replay), "term"),
            "sum": extract_nt_productions(self.strip_constraints(sample_sum_replay), "sum"),
            "test": extract_nt_productions(self.strip_constraints(sample_test_replay), "test"),
            "expr": extract_nt_productions(self.strip_constraints(sample_expr_replay), "expr"),
            "paren_expr": extract_nt_productions(self.strip_constraints(sample_paren_expr_replay), "paren_expr"),
            "statement": extract_nt_productions(self.strip_constraints(sample_statement_replay), "statement"),
            "program": extract_nt_productions(self.strip_constraints(sample_program_replay), "program"),
        }
        result = assemble_grammar(stripped_prods)
        assert result == GOLDEN_GRAMMAR


class TestCLIIntegration:
    def test_stdin_json_mode(self, all_prods, capsys):
        """CLI reads JSON from stdin, prints grammar to stdout."""
        from assemble_grammar import main
        from unittest.mock import patch

        json_text = json.dumps(all_prods)
        with patch("sys.argv", ["assemble_grammar.py"]):
            with patch("sys.stdin", io.StringIO(json_text)):
                rc = main()
        assert rc == 0
        captured = capsys.readouterr()
        assert captured.out.strip() == GOLDEN_GRAMMAR

    def test_file_arg_mode(self, all_prods, tmp_path, capsys):
        """CLI reads JSON from file argument, prints grammar to stdout."""
        from assemble_grammar import main
        from unittest.mock import patch

        json_file = tmp_path / "prods.json"
        json_file.write_text(json.dumps(all_prods))
        with patch("sys.argv", ["assemble_grammar.py", str(json_file)]):
            rc = main()
        assert rc == 0
        captured = capsys.readouterr()
        assert captured.out.strip() == GOLDEN_GRAMMAR
