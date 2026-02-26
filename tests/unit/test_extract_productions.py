"""Unit tests for extract_productions.py."""

import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from extract_productions import (
    ALL_NTS,
    extract_all_productions,
    extract_nt_productions,
    main,
)
from replay_parser import sym_name


class TestExtractNtProductions:
    """Tests for extract_nt_productions."""

    def test_term_production_count(self, sample_term_replay):
        """Term has 3 distinct productions: ID, INT, LPAR."""
        prods = extract_nt_productions(sample_term_replay, "term")
        assert len(prods) == 3

    def test_term_entry_names(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        names = {p["entry_name"] for p in prods}
        assert names == {"ID", "INT", "LPAR"}

    def test_term_nt_field(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        for p in prods:
            assert p["nt"] == "term"

    def test_term_id_production(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        id_prod = next(p for p in prods if p["entry_name"] == "ID")
        assert id_prod["entry_sym"] == 14
        assert id_prod["calls"] == []
        assert id_prod["path_count"] == 2

    def test_term_int_production(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        int_prod = next(p for p in prods if p["entry_name"] == "INT")
        assert int_prod["entry_sym"] == 13
        assert int_prod["calls"] == []
        assert int_prod["path_count"] == 2

    def test_term_lpar_production(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        lpar_prod = next(p for p in prods if p["entry_name"] == "LPAR")
        assert lpar_prod["entry_sym"] == 6
        assert lpar_prod["calls"] == ["paren_expr"]
        assert lpar_prod["path_count"] == 2

    def test_term_sorted_by_path_count(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        counts = [p["path_count"] for p in prods]
        assert counts == sorted(counts, reverse=True)

    def test_term_token_names_match_tokens(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        for p in prods:
            assert len(p["tokens"]) == len(p["token_names"])
            for tok, name in zip(p["tokens"], p["token_names"]):
                assert name == sym_name(tok)

    def test_term_id_all_token_sequences(self, sample_term_replay):
        """ID branch: test000001 has TOKEN:15, test000004 has TOKEN:12."""
        prods = extract_nt_productions(sample_term_replay, "term")
        id_prod = next(p for p in prods if p["entry_name"] == "ID")
        assert len(id_prod["all_token_sequences"]) == 2
        flat = {tuple(s) for s in id_prod["all_token_sequences"]}
        assert (15,) in flat
        assert (12,) in flat

    def test_term_lpar_no_tokens(self, sample_term_replay):
        """LPAR branch calls paren_expr but doesn't call next_sym directly."""
        prods = extract_nt_productions(sample_term_replay, "term")
        lpar_prod = next(p for p in prods if p["entry_name"] == "LPAR")
        assert lpar_prod["tokens"] == []
        assert lpar_prod["token_names"] == []
        assert lpar_prod["all_token_sequences"] == [[]]

    def test_term_representative_is_most_common(self, sample_term_replay):
        """Representative token sequence should be the most frequent."""
        prods = extract_nt_productions(sample_term_replay, "term")
        int_prod = next(p for p in prods if p["entry_name"] == "INT")
        # INT branch: test000002 TOKEN:8, test000005 TOKEN:9 — each once
        # Both equally common, so either is valid as representative
        assert int_prod["tokens"] in [[8], [9]]

    def test_sum_production_count(self, sample_sum_replay):
        """Sum has 3 distinct signatures."""
        # (14, (term,)) — test000001+test000004
        # (13, (term,term)) — test000002
        # (14, (term,term,term)) — test000003
        prods = extract_nt_productions(sample_sum_replay, "sum")
        assert len(prods) == 3

    def test_sum_varying_call_counts(self, sample_sum_replay):
        prods = extract_nt_productions(sample_sum_replay, "sum")
        call_counts = sorted(len(p["calls"]) for p in prods)
        assert call_counts == [1, 2, 3]

    def test_sum_single_term_group(self, sample_sum_replay):
        """(14,(term,)) group has 2 paths with no consumed tokens."""
        prods = extract_nt_productions(sample_sum_replay, "sum")
        single = next(p for p in prods if len(p["calls"]) == 1)
        assert single["path_count"] == 2
        # No TOKEN events in base case: trailing TOKENs were follow-tokens
        flat = {tuple(s) for s in single["all_token_sequences"]}
        assert flat == {()}

    def test_sum_binop_tokens(self, sample_sum_replay):
        """Two-call group has interleaved binop token."""
        prods = extract_nt_productions(sample_sum_replay, "sum")
        two_call = next(p for p in prods if len(p["calls"]) == 2)
        # test000002: TOKEN:8 (PLUS) — trailing TOKEN:15 was follow-token
        assert two_call["all_token_sequences"] == [[8]]

    def test_sum_three_call_tokens(self, sample_sum_replay):
        """Three-call group has two binop tokens."""
        prods = extract_nt_productions(sample_sum_replay, "sum")
        three_call = next(p for p in prods if len(p["calls"]) == 3)
        # test000003: TOKEN:9 (MINUS), TOKEN:8 (PLUS) — trailing TOKEN:15 was follow-token
        assert three_call["all_token_sequences"] == [[9, 8]]

    def test_program_literal_entry(self, sample_program_replay):
        prods = extract_nt_productions(sample_program_replay, "program")
        assert len(prods) == 1
        prod = prods[0]
        assert prod["entry_sym"] == "program"
        assert prod["entry_name"] == "program"

    def test_program_calls_statement(self, sample_program_replay):
        prods = extract_nt_productions(sample_program_replay, "program")
        assert prods[0]["calls"] == ["statement"]

    def test_program_path_count(self, sample_program_replay):
        """Program: 3 blocks, 2 successes, 1 failure."""
        prods = extract_nt_productions(sample_program_replay, "program")
        assert prods[0]["path_count"] == 2

    def test_representative_is_most_frequent(self):
        """When one token sequence appears more often, it becomes representative."""
        # 3 paths: two with TOKEN:8, one with TOKEN:9. Same signature (14, ()).
        text = (
            "=== test000001.ktest ===\n"
            "ENTRY:14\nTOKEN:8\n"
            "KLEE: WARNING: f() returned successfully\nEXIT:0\n"
            "=== test000002.ktest ===\n"
            "ENTRY:14\nTOKEN:8\n"
            "KLEE: WARNING: f() returned successfully\nEXIT:0\n"
            "=== test000003.ktest ===\n"
            "ENTRY:14\nTOKEN:9\n"
            "KLEE: WARNING: f() returned successfully\nEXIT:0\n"
        )
        prods = extract_nt_productions(text, "f")
        assert len(prods) == 1
        # TOKEN:8 appears 2x vs TOKEN:9 1x — representative must be [8]
        assert prods[0]["tokens"] == [8]

    def test_sort_descending_with_unequal_counts(self):
        """Productions with different path counts are sorted descending."""
        # 3 paths with entry=14 (ID), 1 path with entry=13 (INT)
        text = (
            "=== test000001.ktest ===\n"
            "ENTRY:14\nTOKEN:15\n"
            "KLEE: WARNING: f() returned successfully\nEXIT:0\n"
            "=== test000002.ktest ===\n"
            "ENTRY:14\nTOKEN:15\n"
            "KLEE: WARNING: f() returned successfully\nEXIT:0\n"
            "=== test000003.ktest ===\n"
            "ENTRY:14\nTOKEN:12\n"
            "KLEE: WARNING: f() returned successfully\nEXIT:0\n"
            "=== test000004.ktest ===\n"
            "ENTRY:13\nTOKEN:8\n"
            "KLEE: WARNING: f() returned successfully\nEXIT:0\n"
        )
        prods = extract_nt_productions(text, "f")
        assert len(prods) == 2
        assert prods[0]["path_count"] == 3  # ID branch: 3 paths
        assert prods[1]["path_count"] == 1  # INT branch: 1 path
        assert prods[0]["path_count"] > prods[1]["path_count"]

    def test_empty_input(self):
        prods = extract_nt_productions("", "empty")
        assert prods == []

    def test_all_failures(self):
        text = (
            "=== test000001.ktest ===\n"
            "ENTRY:14\n"
            "EXIT:6\n"
            "=== test000002.ktest ===\n"
            "ENTRY:13\n"
            "EXIT:6\n"
        )
        prods = extract_nt_productions(text, "failing")
        assert prods == []

    def test_production_keys(self, sample_term_replay):
        prods = extract_nt_productions(sample_term_replay, "term")
        expected_keys = {
            "nt", "entry_sym", "entry_name", "calls", "tokens",
            "token_names", "path_count", "all_token_sequences",
            "events", "all_event_patterns",
        }
        for p in prods:
            assert set(p.keys()) == expected_keys

    def test_path_count_sum_equals_successes(self, sample_term_replay):
        """Total path count across all productions = number of successful paths."""
        prods = extract_nt_productions(sample_term_replay, "term")
        total = sum(p["path_count"] for p in prods)
        assert total == 6  # 7 blocks - 1 failure

    def test_all_token_sequences_sorted(self, sample_term_replay):
        """all_token_sequences should be sorted for deterministic output."""
        prods = extract_nt_productions(sample_term_replay, "term")
        for p in prods:
            assert p["all_token_sequences"] == sorted(p["all_token_sequences"])

    def test_events_present(self, sample_term_replay):
        """Every production has an events list."""
        prods = extract_nt_productions(sample_term_replay, "term")
        for p in prods:
            assert isinstance(p["events"], list)

    def test_events_contain_entry(self, sample_term_replay):
        """Representative events start with ENTRY."""
        prods = extract_nt_productions(sample_term_replay, "term")
        for p in prods:
            if p["events"]:
                assert p["events"][0][0] == "ENTRY"

    def test_sum_events_have_syms(self, sample_sum_replay):
        """Sum productions include SYM events from term stub."""
        prods = extract_nt_productions(sample_sum_replay, "sum")
        for p in prods:
            sym_events = [e for e in p["events"] if e[0] == "SYM"]
            assert len(sym_events) >= 1

    def test_all_event_patterns_sorted(self, sample_term_replay):
        """all_event_patterns should be sorted for deterministic output."""
        prods = extract_nt_productions(sample_term_replay, "term")
        for p in prods:
            assert p["all_event_patterns"] == sorted(p["all_event_patterns"])


class TestExtractAllProductions:
    """Tests for extract_all_productions."""

    def test_loads_available_nts(self, tmp_path):
        (tmp_path / "replay_compositional_term.txt").write_text(
            "=== test000001.ktest ===\n"
            "ENTRY:14\n"
            "KLEE: WARNING: term() returned successfully\n"
            "EXIT:0\n"
        )
        (tmp_path / "replay_compositional_sum.txt").write_text(
            "=== test000001.ktest ===\n"
            "ENTRY:14\n"
            "CALL:term\n"
            "KLEE: WARNING: sum() returned successfully\n"
            "EXIT:0\n"
        )
        result = extract_all_productions(tmp_path)
        assert "term" in result
        assert "sum" in result
        assert "expr" not in result

    def test_skips_missing_files(self, tmp_path):
        result = extract_all_productions(tmp_path)
        assert result == {}

    def test_production_structure(self, tmp_path):
        """Verify productions from extract_all have correct structure."""
        (tmp_path / "replay_compositional_term.txt").write_text(
            "=== test000001.ktest ===\n"
            "ENTRY:14\n"
            "TOKEN:15\n"
            "KLEE: WARNING: term() returned successfully\n"
            "EXIT:0\n"
        )
        result = extract_all_productions(tmp_path)
        prod = result["term"][0]
        assert prod["nt"] == "term"
        assert prod["entry_sym"] == 14
        assert prod["entry_name"] == "ID"

    def test_all_nts_constant(self):
        assert len(ALL_NTS) == 7
        assert "term" in ALL_NTS
        assert "program" in ALL_NTS


class TestMain:
    """Tests for CLI main() via direct invocation."""

    def test_single_file_mode(self, tmp_path):
        fixture = tmp_path / "replay.txt"
        fixture.write_text(
            "=== test000001.ktest ===\n"
            "ENTRY:14\n"
            "TOKEN:15\n"
            "KLEE: WARNING: term() returned successfully\n"
            "EXIT:0\n"
        )
        out = io.StringIO()
        with patch.object(sys, "argv", ["prog", str(fixture), "--nt", "term"]):
            with patch.object(sys, "stdout", out):
                ret = main()
        assert ret == 0
        data = json.loads(out.getvalue())
        assert "term" in data
        assert len(data["term"]) == 1

    def test_data_dir_mode(self, tmp_path):
        (tmp_path / "replay_compositional_term.txt").write_text(
            "=== test000001.ktest ===\n"
            "ENTRY:14\n"
            "KLEE: WARNING: term() returned successfully\n"
            "EXIT:0\n"
        )
        out = io.StringIO()
        with patch.object(sys, "argv", ["prog", "--data-dir", str(tmp_path)]):
            with patch.object(sys, "stdout", out):
                ret = main()
        assert ret == 0
        data = json.loads(out.getvalue())
        assert "term" in data

    def test_compact_mode(self, tmp_path):
        fixture = tmp_path / "replay.txt"
        fixture.write_text(
            "=== test000001.ktest ===\n"
            "ENTRY:14\n"
            "KLEE: WARNING: term() returned successfully\n"
            "EXIT:0\n"
        )
        out = io.StringIO()
        with patch.object(sys, "argv", ["prog", str(fixture), "--nt", "term", "--compact"]):
            with patch.object(sys, "stdout", out):
                ret = main()
        assert ret == 0
        lines = out.getvalue().strip().splitlines()
        assert len(lines) == 1

    def test_missing_nt_errors(self, tmp_path):
        fixture = tmp_path / "replay.txt"
        fixture.write_text("=== test000001.ktest ===\nENTRY:14\nEXIT:0\n")
        with patch.object(sys, "argv", ["prog", str(fixture)]):
            with pytest.raises(SystemExit) as exc_info:
                main()
            assert exc_info.value.code != 0

    def test_no_args_errors(self):
        with patch.object(sys, "argv", ["prog"]):
            with pytest.raises(SystemExit) as exc_info:
                main()
            assert exc_info.value.code != 0


