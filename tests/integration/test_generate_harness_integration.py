"""Integration test: generate_harness.py against tinyc manual files."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import analyze_parser as ap
import generate_harness as gh

TINYC_SOURCE = str(
    Path(__file__).resolve().parent.parent.parent
    / "subjects" / "tinyc" / "tiny_orig.c"
)
TINYC_DIR = Path(__file__).resolve().parent.parent.parent / "subjects" / "tinyc"

EXPECTED_NTS = {"expr", "paren_expr", "program", "statement", "sum", "term", "test"}
SELF_RECURSIVE_NTS = {"expr", "statement"}


@pytest.fixture(scope="module")
def analysis():
    """Run full analysis on tiny_orig.c."""
    return ap.analyze(TINYC_SOURCE, "program")


@pytest.fixture(scope="module")
def generated(analysis, tmp_path_factory):
    """Generate all files to a temp directory."""
    out = tmp_path_factory.mktemp("tinyc_gen")
    gh.generate_all(analysis, out)
    return out


class TestAllFilesGenerated:
    def test_stub_count(self, generated):
        stubs = list((generated / "stubs").glob("*_stub.c"))
        assert len(stubs) == len(EXPECTED_NTS)

    def test_harness_count(self, generated):
        harnesses = list((generated / "harnesses").glob("*_harness.c"))
        assert len(harnesses) == len(EXPECTED_NTS)

    def test_run_script_exists(self, generated):
        assert (generated / "run_compositional.sh").exists()

    def test_replay_script_exists(self, generated):
        assert (generated / "replay_compositional.sh").exists()

    def test_all_nt_stubs_present(self, generated):
        for nt in EXPECTED_NTS:
            assert (generated / "stubs" / f"{nt}_stub.c").exists()

    def test_all_nt_harnesses_present(self, generated):
        for nt in EXPECTED_NTS:
            assert (generated / "harnesses" / f"{nt}_harness.c").exists()


class TestStubStructure:
    """Verify generated stubs match the structural pattern of manual stubs."""

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_has_klee_include(self, generated, nt):
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        assert "#include <klee/klee.h>" in stub

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_has_eoi_define(self, generated, nt):
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        assert "#define EOI 15" in stub

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_has_struct_definition(self, generated, nt):
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        assert "struct node" in stub
        assert "int kind" in stub

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_has_function_definition(self, generated, nt):
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        assert f"{nt}(void)" in stub

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_has_stub_arrays(self, generated, nt):
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        assert f"{nt}_stub_kind[" in stub
        assert f"{nt}_stub_sym[" in stub
        assert f"{nt}_stub_idx" in stub

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_has_exit_guard(self, generated, nt):
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        assert "exit(1)" in stub

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_sets_sym(self, generated, nt):
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        assert f"sym = {nt}_stub_sym[idx];" in stub


class TestStubMatchesManual:
    """Compare generated stubs with manual stubs for structural equivalence."""

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS - {"statement", "program"}))
    def test_stub_same_array_names(self, generated, nt):
        """Generated and manual stubs use the same array naming
        (except statement which manual calls stmt_stub_*,
        and program which has no manual stub)."""
        gen_stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        manual_stub = (TINYC_DIR / "stubs" / f"{nt}_stub.c").read_text()
        # Both should define the same stub arrays
        assert f"{nt}_stub_kind[" in gen_stub
        assert f"{nt}_stub_kind[" in manual_stub

    def test_statement_stub_naming_differs(self, generated):
        """Manual uses stmt_stub_*, generated uses statement_stub_*."""
        gen = (generated / "stubs" / "statement_stub.c").read_text()
        manual = (TINYC_DIR / "stubs" / "statement_stub.c").read_text()
        assert "statement_stub_kind[" in gen
        assert "stmt_stub_kind[" in manual


class TestHarnessStructure:
    """Verify generated harnesses have the right structural elements."""

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_harness_has_klee_include(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert "#include <klee/klee.h>" in h

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_harness_has_enum(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert "DO_SYM" in h
        assert "EOI" in h

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_harness_has_extern_target(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert f"extern" in h
        assert f"{nt}(void)" in h

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_harness_has_next_sym(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert "void next_sym(void)" in h

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_harness_has_klee_make_symbolic(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert "klee_make_symbolic" in h

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_harness_has_success_warning(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert f'{nt}() returned successfully' in h

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_harness_has_token_buffer(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert "MAX_TOKENS" in h
        assert "token_buf[" in h


class TestHarnessCalleeStubs:
    """Verify each harness externs the correct callee stub arrays."""

    def test_term_stubs_paren_expr(self, generated):
        h = (generated / "harnesses" / "term_harness.c").read_text()
        assert "extern int paren_expr_stub_kind[" in h

    def test_sum_stubs_term(self, generated):
        h = (generated / "harnesses" / "sum_harness.c").read_text()
        assert "extern int term_stub_kind[" in h

    def test_test_stubs_sum(self, generated):
        h = (generated / "harnesses" / "test_harness.c").read_text()
        assert "extern int sum_stub_kind[" in h

    def test_expr_stubs_test(self, generated):
        h = (generated / "harnesses" / "expr_harness.c").read_text()
        assert "extern int test_stub_kind[" in h

    def test_paren_expr_stubs_expr(self, generated):
        h = (generated / "harnesses" / "paren_expr_harness.c").read_text()
        assert "extern int expr_stub_kind[" in h

    def test_statement_stubs_expr_and_paren_expr(self, generated):
        h = (generated / "harnesses" / "statement_harness.c").read_text()
        assert "extern int expr_stub_kind[" in h
        assert "extern int paren_expr_stub_kind[" in h

    def test_program_stubs_statement(self, generated):
        h = (generated / "harnesses" / "program_harness.c").read_text()
        assert "extern int statement_stub_kind[" in h


class TestHarnessSelfRecursion:
    """Self-recursive NTs (expr, statement) should have self-stub arrays."""

    @pytest.mark.parametrize("nt", sorted(SELF_RECURSIVE_NTS))
    def test_self_recursive_has_self_stub(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        assert f"extern int {nt}_stub_kind[" in h
        assert f"extern int {nt}_stub_sym[" in h

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS - SELF_RECURSIVE_NTS))
    def test_non_self_recursive_no_self_stub(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        # Should not have its own stub arrays (only callee stubs)
        assert f"extern int {nt}_stub_kind[" not in h


class TestHarnessEntrySymMode:
    """Verify entry sym setup matches expectations."""

    def test_program_no_entry_sym(self, generated):
        """program() calls next_sym itself — no entry sym setup."""
        h = (generated / "harnesses" / "program_harness.c").read_text()
        assert "entry_sym" not in h
        assert 'ENTRY:program' in h

    def test_sum_concrete_entry(self, generated):
        """sum() calls term() first — concrete entry sym."""
        h = (generated / "harnesses" / "sum_harness.c").read_text()
        assert "entry_sym" not in h
        assert "sym = ID;" in h

    def test_test_concrete_entry(self, generated):
        """test() calls sum() first — concrete entry sym."""
        h = (generated / "harnesses" / "test_harness.c").read_text()
        assert "entry_sym" not in h
        assert "sym = ID;" in h

    def test_term_symbolic_entry(self, generated):
        """term() branches on sym — fully symbolic entry."""
        h = (generated / "harnesses" / "term_harness.c").read_text()
        assert "klee_make_symbolic(&entry_sym" in h
        assert "klee_assume(entry_sym >= 0 && entry_sym <= EOI);" in h

    def test_statement_symbolic_entry(self, generated):
        """statement() branches on sym — fully symbolic entry."""
        h = (generated / "harnesses" / "statement_harness.c").read_text()
        assert "klee_make_symbolic(&entry_sym" in h
        assert "klee_assume(entry_sym >= 0 && entry_sym <= EOI);" in h

    def test_paren_expr_symbolic_entry(self, generated):
        """paren_expr() checks sym == LPAR — fully symbolic entry."""
        h = (generated / "harnesses" / "paren_expr_harness.c").read_text()
        assert "klee_make_symbolic(&entry_sym" in h
        assert "klee_assume(entry_sym >= 0 && entry_sym <= EOI);" in h

    def test_expr_symbolic_entry(self, generated):
        """expr() branches on sym == ID — fully symbolic entry."""
        h = (generated / "harnesses" / "expr_harness.c").read_text()
        assert "klee_make_symbolic(&entry_sym" in h
        assert "klee_assume(entry_sym >= 0 && entry_sym <= EOI);" in h


class TestHarnessKindRange:
    """Generated harnesses use full [0, EOI] kind range (sound over-approx)."""

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_kind_range_is_full(self, generated, nt):
        h = (generated / "harnesses" / f"{nt}_harness.c").read_text()
        # All stub kind constraints should use [0, 15] (= [0, EOI])
        kind_constraints = re.findall(r"stub_kind\[i\] >= (\d+) && \w+_stub_kind\[i\] <= (\d+)", h)
        assert kind_constraints, f"{nt}: no kind constraints found"
        for lo, hi in kind_constraints:
            assert lo == "0", f"{nt}: kind lower bound should be 0, got {lo}"
            assert hi == "15", f"{nt}: kind upper bound should be 15 (EOI), got {hi}"


class TestRunScript:
    """Verify run_compositional.sh structure."""

    def test_has_all_nts_in_case(self, generated):
        script = (generated / "run_compositional.sh").read_text()
        for nt in EXPECTED_NTS:
            assert f"{nt})" in script

    def test_has_all_case(self, generated):
        script = (generated / "run_compositional.sh").read_text()
        assert "all)" in script

    def test_self_recursive_uses_redirect(self, generated):
        script = (generated / "run_compositional.sh").read_text()
        for nt in SELF_RECURSIVE_NTS:
            assert f"redirect-recursion" in script
            assert f"__self_stub_{nt}" in script

    def test_has_klee_invocation(self, generated):
        script = (generated / "run_compositional.sh").read_text()
        assert "klee" in script
        assert "--write-smt2s" in script

    def test_has_docker(self, generated):
        script = (generated / "run_compositional.sh").read_text()
        assert "docker run" in script


class TestReplayScript:
    def test_has_all_nts_in_case(self, generated):
        script = (generated / "replay_compositional.sh").read_text()
        for nt in EXPECTED_NTS:
            assert f"{nt})" in script

    def test_has_zstd_compression(self, generated):
        script = (generated / "replay_compositional.sh").read_text()
        assert "zstd" in script

    def test_has_docker(self, generated):
        script = (generated / "replay_compositional.sh").read_text()
        assert "docker run" in script


class TestInternalConsistency:
    """Verify stub globals match harness extern declarations."""

    @pytest.mark.parametrize("nt", sorted(EXPECTED_NTS))
    def test_stub_globals_match_harness_externs(self, generated, analysis, nt):
        """Every stub array defined in a stub.c file must be extern'd
        by any harness that uses that stub as a callee."""
        stub = (generated / "stubs" / f"{nt}_stub.c").read_text()
        # Extract defined globals from stub
        kind_match = re.search(rf"int {nt}_stub_kind\[", stub)
        sym_match = re.search(rf"int {nt}_stub_sym\[", stub)
        assert kind_match, f"{nt}_stub.c missing {nt}_stub_kind"
        assert sym_match, f"{nt}_stub.c missing {nt}_stub_sym"

        # Find which harnesses use this NT as a callee
        for other_nt, info in analysis["nonterminals"].items():
            callees = [c for c in info.get("calls_nts", []) if c != other_nt]
            if nt in callees:
                harness = (generated / "harnesses" / f"{other_nt}_harness.c").read_text()
                assert f"extern int {nt}_stub_kind[" in harness, \
                    f"{other_nt}_harness.c missing extern for {nt}_stub_kind"
                assert f"extern int {nt}_stub_sym[" in harness, \
                    f"{other_nt}_harness.c missing extern for {nt}_stub_sym"
