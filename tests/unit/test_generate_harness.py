"""Unit tests for generate_harness.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import generate_harness as gh


# ---------------------------------------------------------------------------
# Fixtures: minimal analysis dicts
# ---------------------------------------------------------------------------

@pytest.fixture
def tinyc_analysis() -> dict:
    """A minimal tinyc-like analysis result with 3 NTs."""
    return {
        "source_file": "subjects/tinyc/tiny_orig.c",
        "entry_function": "program",
        "lexer": {
            "function": "next_sym",
            "token_variable": "sym",
            "token_type": "int",
        },
        "globals": {
            "sym": "int",
            "int_val": "int",
            "id_name": "char[100]",
        },
        "nonterminals": {
            "term": {
                "return_type": "node *",
                "params": [],
                "calls_lexer": True,
                "calls_nts": ["paren_expr"],
                "self_recursive": False,
                "scc_id": 0,
                "token_comparisons": ["ID", "INT", "LPAR"],
                "direct_lexer_calls": 1,
            },
            "sum": {
                "return_type": "node *",
                "params": [],
                "calls_lexer": True,
                "calls_nts": ["term"],
                "self_recursive": False,
                "scc_id": 1,
                "token_comparisons": ["MINUS", "PLUS"],
                "direct_lexer_calls": 1,
            },
            "program": {
                "return_type": "node *",
                "params": [],
                "calls_lexer": True,
                "calls_nts": ["statement"],
                "self_recursive": False,
                "scc_id": 2,
                "token_comparisons": ["EOI"],
                "direct_lexer_calls": 1,
            },
        },
        "token_enum": {
            "constants": {
                "DO_SYM": 0, "ELSE_SYM": 1, "IF_SYM": 2, "WHILE_SYM": 3,
                "LBRA": 4, "RBRA": 5, "LPAR": 6, "RPAR": 7,
                "PLUS": 8, "MINUS": 9, "LESS": 10, "SEMI": 11,
                "EQUAL": 12, "INT": 13, "ID": 14, "EOI": 15,
            },
            "count": 16,
        },
        "return_struct": {
            "name": "node",
            "tag": "struct node",
            "fields": [
                {"name": "kind", "type": "int"},
                {"name": "o1", "type": "struct node *"},
                {"name": "o2", "type": "struct node *"},
                {"name": "o3", "type": "struct node *"},
                {"name": "val", "type": "int"},
            ],
        },
        "call_graph": {},
        "sccs": [],
    }


@pytest.fixture
def self_recursive_analysis() -> dict:
    """Analysis with a self-recursive NT (expr)."""
    return {
        "source_file": "subjects/tinyc/tiny_orig.c",
        "entry_function": "program",
        "lexer": {
            "function": "next_sym",
            "token_variable": "sym",
            "token_type": "int",
        },
        "globals": {"sym": "int", "int_val": "int", "id_name": "char[100]"},
        "nonterminals": {
            "expr": {
                "return_type": "node *",
                "params": [],
                "calls_lexer": True,
                "calls_nts": ["expr", "test"],
                "self_recursive": True,
                "scc_id": 0,
                "token_comparisons": ["EQUAL", "ID"],
                "direct_lexer_calls": 1,
            },
        },
        "token_enum": {
            "constants": {"ID": 14, "EQUAL": 12, "EOI": 15},
            "count": 3,
        },
        "return_struct": {
            "name": "node",
            "tag": "struct node",
            "fields": [
                {"name": "kind", "type": "int"},
                {"name": "val", "type": "int"},
            ],
        },
        "call_graph": {},
        "sccs": [],
    }


# ---------------------------------------------------------------------------
# Stub generation tests
# ---------------------------------------------------------------------------

class TestGenerateStub:
    def test_stub_has_function_name(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert "term(void)" in stub
        assert "node *" in stub

    def test_stub_has_eoi_define(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert "#define EOI 15" in stub

    def test_stub_has_struct_definition(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert "struct node" in stub
        assert "typedef struct node node;" in stub

    def test_stub_has_extern_sym(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert "extern int sym;" in stub

    def test_stub_has_stub_arrays(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert "int term_stub_kind[MAX_TERM_STUB_CALLS];" in stub
        assert "int term_stub_sym[MAX_TERM_STUB_CALLS];" in stub

    def test_stub_has_call_log(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert 'CALL:term' in stub

    def test_stub_has_new_node(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert "new_node(term_stub_kind[idx])" in stub

    def test_stub_sets_sym(self, tinyc_analysis):
        stub = gh.generate_stub(tinyc_analysis, "term")
        assert "sym = term_stub_sym[idx];" in stub

    def test_stub_different_nts(self, tinyc_analysis):
        stub_term = gh.generate_stub(tinyc_analysis, "term")
        stub_sum = gh.generate_stub(tinyc_analysis, "sum")
        assert "term_stub_kind" in stub_term
        assert "sum_stub_kind" in stub_sum
        assert "term_stub_kind" not in stub_sum


# ---------------------------------------------------------------------------
# Harness generation tests
# ---------------------------------------------------------------------------

class TestGenerateHarness:
    def test_harness_has_includes(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "#include <klee/klee.h>" in h
        assert "#include <stdlib.h>" in h

    def test_harness_has_enum_definition(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "enum {" in h
        assert "EOI" in h

    def test_harness_has_extern_nt(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "extern node * term(void);" in h or "extern node *term(void);" in h

    def test_harness_has_callee_stub_externs(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "extern int paren_expr_stub_kind" in h
        assert "extern int paren_expr_stub_sym" in h

    def test_harness_has_token_buffer(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "static int token_buf[MAX_TOKENS];" in h
        assert "static int token_idx = 0;" in h

    def test_harness_has_next_sym(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "void next_sym(void)" in h

    def test_harness_has_main(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "int main(void)" in h

    def test_harness_has_klee_make_symbolic(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "klee_make_symbolic" in h

    def test_harness_has_return_check(self, tinyc_analysis):
        h = gh.generate_harness(tinyc_analysis, "term")
        assert 'klee_warning("term() returned successfully")' in h

    def test_symbolic_entry_sym(self, tinyc_analysis):
        """term() doesn't call first NT, so gets fully symbolic entry sym."""
        h = gh.generate_harness(tinyc_analysis, "term")
        assert "entry_sym" in h
        assert "klee_assume(entry_sym >= 0 && entry_sym <= EOI);" in h

    def test_concrete_entry_sym(self, tinyc_analysis):
        """NT with calls_first_nt=True uses concrete entry sym."""
        analysis = tinyc_analysis.copy()
        analysis["nonterminals"] = dict(analysis["nonterminals"])
        analysis["nonterminals"]["sum"] = dict(analysis["nonterminals"]["sum"])
        analysis["nonterminals"]["sum"]["calls_first_nt"] = True
        h = gh.generate_harness(analysis, "sum")
        # Should use concrete entry sym
        assert "sym = ID;" in h

    def test_entry_function_none_mode(self, tinyc_analysis):
        """program() is the entry function with direct_lexer_calls > 0."""
        h = gh.generate_harness(tinyc_analysis, "program")
        assert 'ENTRY:program' in h

    def test_self_recursive_harness(self, self_recursive_analysis):
        """Self-recursive NT has both callee stubs and self-stub arrays."""
        h = gh.generate_harness(self_recursive_analysis, "expr")
        # callee stub (test)
        assert "extern int test_stub_kind" in h
        # self stub
        assert "extern int expr_stub_kind" in h
        assert "extern int expr_stub_sym" in h


class TestMaxTokens:
    def test_max_tokens_from_direct_calls(self, tinyc_analysis):
        assert gh._max_tokens(tinyc_analysis, "term") == 2  # 1 * 2 = 2

    def test_max_tokens_minimum(self, tinyc_analysis):
        """MAX_TOKENS is at least 2."""
        analysis = tinyc_analysis.copy()
        analysis["nonterminals"] = dict(analysis["nonterminals"])
        analysis["nonterminals"]["term"] = dict(analysis["nonterminals"]["term"])
        analysis["nonterminals"]["term"]["direct_lexer_calls"] = 0
        assert gh._max_tokens(analysis, "term") == 2


class TestEntrySym:
    def test_symbolic_by_default(self, tinyc_analysis):
        assert gh._entry_sym_mode(tinyc_analysis, "term") == "symbolic"

    def test_concrete_when_calls_first_nt(self, tinyc_analysis):
        """NT with calls_first_nt=True -> concrete."""
        analysis = tinyc_analysis.copy()
        analysis["nonterminals"] = dict(analysis["nonterminals"])
        analysis["nonterminals"]["sum"] = dict(analysis["nonterminals"]["sum"])
        analysis["nonterminals"]["sum"]["calls_first_nt"] = True
        assert gh._entry_sym_mode(analysis, "sum") == "concrete"

    def test_none_for_entry_with_lexer_calls(self, tinyc_analysis):
        assert gh._entry_sym_mode(tinyc_analysis, "program") == "none"


class TestHelpers:
    def test_eoi_value(self, tinyc_analysis):
        assert gh._eoi_value(tinyc_analysis) == 15

    def test_eoi_value_no_enum(self):
        assert gh._eoi_value({}) == 0

    def test_return_type_no_ptr(self):
        assert gh._return_type_no_ptr("node *") == "node"
        assert gh._return_type_no_ptr("int") == "int"

    def test_struct_definition(self, tinyc_analysis):
        defn = gh._struct_definition(tinyc_analysis)
        assert "struct node" in defn
        assert "int kind;" in defn

    def test_callee_stubs(self, tinyc_analysis):
        assert gh._callee_stubs(tinyc_analysis, "term") == ["paren_expr"]
        assert gh._callee_stubs(tinyc_analysis, "sum") == ["term"]

    def test_callee_stubs_excludes_self(self, self_recursive_analysis):
        callees = gh._callee_stubs(self_recursive_analysis, "expr")
        assert "expr" not in callees
        assert "test" in callees

    def test_enum_definition(self, tinyc_analysis):
        defn = gh._enum_definition(tinyc_analysis)
        assert defn.startswith("enum {")
        assert "EOI" in defn

    def test_globals_externs(self, tinyc_analysis):
        externs = gh._globals_externs(tinyc_analysis)
        assert "extern int sym;" in externs
        assert "extern char id_name[100];" in externs


# ---------------------------------------------------------------------------
# Script generation tests
# ---------------------------------------------------------------------------

class TestRunScript:
    def test_run_script_has_shebang(self, tinyc_analysis):
        script = gh.generate_run_script(tinyc_analysis)
        assert script.startswith("#!/usr/bin/env bash")

    def test_run_script_has_all_nts(self, tinyc_analysis):
        script = gh.generate_run_script(tinyc_analysis)
        assert "program)" in script
        assert "sum)" in script
        assert "term)" in script

    def test_run_script_has_docker(self, tinyc_analysis):
        script = gh.generate_run_script(tinyc_analysis)
        assert "docker run" in script

    def test_run_script_self_recursive(self, self_recursive_analysis):
        script = gh.generate_run_script(self_recursive_analysis)
        assert "gen_self_recursive_nt_script" in script
        assert "__self_stub_expr" in script

    def test_run_script_default_source_name(self, tinyc_analysis):
        """Default source_name is derived as <stem>_symex."""
        script = gh.generate_run_script(tinyc_analysis)
        assert "tiny_orig_symex" in script

    def test_run_script_symex_source_override(self, tinyc_analysis):
        """--symex-source overrides the derived source name."""
        script = gh.generate_run_script(tinyc_analysis, symex_source="tiny_symex")
        assert "tiny_symex" in script
        assert "tiny_orig_symex" not in script

    def test_run_script_custom_subject_dir(self, tinyc_analysis):
        script = gh.generate_run_script(
            tinyc_analysis, subject_dir="/stalagmite-host/subjects/tinyc/gen",
        )
        assert "/stalagmite-host/subjects/tinyc/gen" in script

    def test_run_script_custom_output_mount(self, tinyc_analysis):
        script = gh.generate_run_script(
            tinyc_analysis,
            output_mount="/home/heartpunk/code/stalagmite/output_timed_tinyc_gen",
        )
        assert "output_timed_tinyc_gen" in script


class TestReplayScript:
    def test_replay_script_has_shebang(self, tinyc_analysis):
        script = gh.generate_replay_script(tinyc_analysis)
        assert script.startswith("#!/usr/bin/env bash")

    def test_replay_script_has_replay_loop(self, tinyc_analysis):
        script = gh.generate_replay_script(tinyc_analysis)
        assert "gen_replay_loop" in script

    def test_replay_script_has_zstd(self, tinyc_analysis):
        script = gh.generate_replay_script(tinyc_analysis)
        assert "zstd" in script

    def test_replay_script_default_source_name(self, tinyc_analysis):
        script = gh.generate_replay_script(tinyc_analysis)
        assert "tiny_orig_symex" in script

    def test_replay_script_symex_source_override(self, tinyc_analysis):
        script = gh.generate_replay_script(tinyc_analysis, symex_source="tiny_symex")
        assert "tiny_symex" in script
        assert "tiny_orig_symex" not in script

    def test_replay_script_custom_subject_dir(self, tinyc_analysis):
        script = gh.generate_replay_script(
            tinyc_analysis, subject_dir="/stalagmite-host/subjects/tinyc/gen",
        )
        assert "/stalagmite-host/subjects/tinyc/gen" in script


# ---------------------------------------------------------------------------
# generate_all tests
# ---------------------------------------------------------------------------

class TestGenerateAll:
    def test_creates_all_files(self, tinyc_analysis, tmp_path):
        generated = gh.generate_all(tinyc_analysis, tmp_path)

        assert (tmp_path / "stubs" / "term_stub.c").exists()
        assert (tmp_path / "stubs" / "sum_stub.c").exists()
        assert (tmp_path / "stubs" / "program_stub.c").exists()
        assert (tmp_path / "harnesses" / "term_harness.c").exists()
        assert (tmp_path / "harnesses" / "sum_harness.c").exists()
        assert (tmp_path / "harnesses" / "program_harness.c").exists()
        assert (tmp_path / "run_compositional.sh").exists()
        assert (tmp_path / "replay_compositional.sh").exists()

    def test_generated_files_are_nonempty(self, tinyc_analysis, tmp_path):
        gh.generate_all(tinyc_analysis, tmp_path)
        for f in tmp_path.rglob("*.c"):
            assert f.stat().st_size > 0, f"{f} is empty"
        for f in tmp_path.rglob("*.sh"):
            assert f.stat().st_size > 0, f"{f} is empty"

    def test_returns_mapping(self, tinyc_analysis, tmp_path):
        generated = gh.generate_all(tinyc_analysis, tmp_path)
        assert "stub:term" in generated
        assert "harness:term" in generated
        assert "run_script" in generated
        assert "replay_script" in generated

    def test_forwards_symex_source(self, tinyc_analysis, tmp_path):
        gh.generate_all(tinyc_analysis, tmp_path, symex_source="tiny_symex")
        run_script = (tmp_path / "run_compositional.sh").read_text()
        replay_script = (tmp_path / "replay_compositional.sh").read_text()
        assert "tiny_symex" in run_script
        assert "tiny_orig_symex" not in run_script
        assert "tiny_symex" in replay_script
        assert "tiny_orig_symex" not in replay_script

    def test_forwards_subject_dir(self, tinyc_analysis, tmp_path):
        gh.generate_all(
            tinyc_analysis, tmp_path,
            subject_dir="/stalagmite-host/subjects/tinyc/gen",
        )
        run_script = (tmp_path / "run_compositional.sh").read_text()
        replay_script = (tmp_path / "replay_compositional.sh").read_text()
        assert "/stalagmite-host/subjects/tinyc/gen" in run_script
        assert "/stalagmite-host/subjects/tinyc/gen" in replay_script
