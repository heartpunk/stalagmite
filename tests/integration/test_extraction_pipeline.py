"""Integration tests for the extraction pipeline.

Tests the full flow: fixture replay files -> parse -> extract -> verify
production structure matches expected grammar shape.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from extract_productions import extract_all_productions, extract_nt_productions

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


class TestTermExtraction:
    """End-to-end extraction for term NT."""

    def test_three_productions(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        assert len(prods) == 3

    def test_id_branch_structure(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        id_prod = next(p for p in prods if p["entry_name"] == "ID")
        assert id_prod["calls"] == []
        assert id_prod["path_count"] >= 1

    def test_int_branch_structure(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        int_prod = next(p for p in prods if p["entry_name"] == "INT")
        assert int_prod["calls"] == []
        assert int_prod["path_count"] >= 1

    def test_lpar_branch_calls_paren_expr(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        lpar_prod = next(p for p in prods if p["entry_name"] == "LPAR")
        assert lpar_prod["calls"] == ["paren_expr"]


class TestSumExtraction:
    """End-to-end extraction for sum NT — tests repetition evidence."""

    def test_multiple_call_count_groups(self, sample_sum_replay):
        """Sum should have groups with varying term() call counts."""
        prods = extract_nt_productions(sample_sum_replay, "sum")
        call_counts = {len(p["calls"]) for p in prods}
        assert len(call_counts) >= 2  # at least single + multi

    def test_all_calls_are_term(self, sample_sum_replay):
        """Every callee in sum is term()."""
        prods = extract_nt_productions(sample_sum_replay, "sum")
        for p in prods:
            for c in p["calls"]:
                assert c == "term"

    def test_binop_tokens_present(self, sample_sum_replay):
        """Multi-call groups have PLUS or MINUS tokens interleaved."""
        prods = extract_nt_productions(sample_sum_replay, "sum")
        multi = [p for p in prods if len(p["calls"]) >= 2]
        assert len(multi) >= 1
        for p in multi:
            # Tokens should include PLUS (8) or MINUS (9)
            all_toks = {t for seq in p["all_token_sequences"] for t in seq}
            assert all_toks & {8, 9}  # at least one binop token


class TestProgramExtraction:
    """End-to-end extraction for program NT — literal entry_sym."""

    def test_literal_entry_preserved(self, sample_program_replay):
        prods = extract_nt_productions(sample_program_replay, "program")
        assert prods[0]["entry_sym"] == "program"
        assert prods[0]["entry_name"] == "program"

    def test_delegates_to_statement(self, sample_program_replay):
        prods = extract_nt_productions(sample_program_replay, "program")
        assert prods[0]["calls"] == ["statement"]


class TestExtractAllFromFixtures:
    """Integration test using all fixture files via extract_all_productions."""

    def test_loads_fixtures_as_data_dir(self):
        """extract_all_productions can load from fixtures directory
        if files follow the naming convention."""
        # Fixtures are named sample_*_replay.txt, not replay_compositional_*.txt,
        # so extract_all won't find them. This tests the "no files" case.
        result = extract_all_productions(FIXTURES_DIR)
        assert result == {}

    def test_with_correctly_named_files(self, tmp_path):
        """Copy fixtures with correct names and verify full extraction."""
        for name in ["term", "sum", "program"]:
            src = FIXTURES_DIR / f"sample_{name}_replay.txt"
            dst = tmp_path / f"replay_compositional_{name}.txt"
            dst.write_text(src.read_text())

        result = extract_all_productions(tmp_path)
        assert set(result.keys()) == {"term", "sum", "program"}
        assert len(result["term"]) == 3
        assert len(result["sum"]) == 3
        assert len(result["program"]) == 1


class TestCLIInterface:
    """Integration tests for the command-line interface."""

    def test_single_file_json_output(self):
        fixture = FIXTURES_DIR / "sample_term_replay.txt"
        result = subprocess.run(
            [sys.executable, "-m", "extract_productions",
             str(fixture), "--nt", "term"],
            capture_output=True, text=True,
            cwd=str(FIXTURES_DIR.parent.parent),
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert "term" in data
        assert len(data["term"]) == 3

    def test_compact_output(self):
        fixture = FIXTURES_DIR / "sample_term_replay.txt"
        result = subprocess.run(
            [sys.executable, "-m", "extract_productions",
             str(fixture), "--nt", "term", "--compact"],
            capture_output=True, text=True,
            cwd=str(FIXTURES_DIR.parent.parent),
        )
        assert result.returncode == 0
        # Compact: no newlines within the JSON (except the trailing one)
        lines = result.stdout.strip().splitlines()
        assert len(lines) == 1

    def test_missing_nt_flag_errors(self):
        fixture = FIXTURES_DIR / "sample_term_replay.txt"
        result = subprocess.run(
            [sys.executable, "-m", "extract_productions", str(fixture)],
            capture_output=True, text=True,
            cwd=str(FIXTURES_DIR.parent.parent),
        )
        assert result.returncode != 0

    def test_data_dir_mode(self, tmp_path):
        src = FIXTURES_DIR / "sample_term_replay.txt"
        (tmp_path / "replay_compositional_term.txt").write_text(src.read_text())
        result = subprocess.run(
            [sys.executable, "-m", "extract_productions",
             "--data-dir", str(tmp_path)],
            capture_output=True, text=True,
            cwd=str(FIXTURES_DIR.parent.parent),
        )
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert "term" in data
