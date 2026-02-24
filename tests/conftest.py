"""Shared fixtures for STALAGMITE test suites."""

import multiprocessing
import sys
from pathlib import Path

import pytest

# mutmut 3.5.0 calls set_start_method('fork') at module level in __main__,
# which crashes on Python 3.14 macOS where context is already set.
# Patch to tolerate redundant calls before mutmut's trampoline fires.
_orig_ssm = multiprocessing.set_start_method

def _safe_set_start_method(method, force=False):
    try:
        _orig_ssm(method, force=force)
    except RuntimeError:
        pass

multiprocessing.set_start_method = _safe_set_start_method

# When running inside mutmut's mutants/ directory, add the project root
# to sys.path so replay_parser (and other non-mutated modules) are importable.
_project_root = Path(__file__).resolve().parent.parent
if _project_root.name == "mutants":
    sys.path.insert(0, str(_project_root.parent))

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_term_replay() -> str:
    return (FIXTURES_DIR / "sample_term_replay.txt").read_text()


@pytest.fixture
def sample_sum_replay() -> str:
    return (FIXTURES_DIR / "sample_sum_replay.txt").read_text()


@pytest.fixture
def sample_program_replay() -> str:
    return (FIXTURES_DIR / "sample_program_replay.txt").read_text()


@pytest.fixture
def sample_test_replay() -> str:
    return (FIXTURES_DIR / "sample_test_replay.txt").read_text()


@pytest.fixture
def sample_expr_replay() -> str:
    return (FIXTURES_DIR / "sample_expr_replay.txt").read_text()


@pytest.fixture
def sample_paren_expr_replay() -> str:
    return (FIXTURES_DIR / "sample_paren_expr_replay.txt").read_text()


@pytest.fixture
def sample_statement_replay() -> str:
    return (FIXTURES_DIR / "sample_statement_replay.txt").read_text()


@pytest.fixture
def single_success_block() -> str:
    return """\
=== test000001.ktest ===
ENTRY:14
TOKEN:15
KLEE: WARNING: [CONSTRAINT] term_entry
KLEE: WARNING: [CONSTRAINT] term_branch_ID
KLEE: WARNING: [CONSTRAINT] term_exit
KLEE: WARNING: term() returned successfully
EXIT:0
"""


@pytest.fixture
def single_failure_block() -> str:
    return """\
=== test000006.ktest ===
ENTRY:14
TOKEN:15
EXIT:6
"""


@pytest.fixture
def block_with_call() -> str:
    return """\
=== test000003.ktest ===
ENTRY:6
CALL:paren_expr
SYM:8
KLEE: WARNING: [CONSTRAINT] term_entry
KLEE: WARNING: [CONSTRAINT] term_calls_paren_expr
KLEE: WARNING: [CONSTRAINT] term_exit
KLEE: WARNING: term() returned successfully
EXIT:0
"""


@pytest.fixture
def block_with_self_call() -> str:
    return """\
=== test000010.ktest ===
ENTRY:14
TOKEN:12
CALL:test
SYM:12
CALL:expr(self)
SYM:15
TOKEN:15
KLEE: WARNING: [CONSTRAINT] expr_entry
KLEE: WARNING: [CONSTRAINT] expr_branch_ASSIGN
KLEE: WARNING: [CONSTRAINT] expr_exit
KLEE: WARNING: expr() returned successfully
EXIT:0
"""


@pytest.fixture
def program_entry_block() -> str:
    return """\
=== test000001.ktest ===
ENTRY:program
TOKEN:14
CALL:statement
SYM:15
KLEE: WARNING: program() returned successfully
EXIT:0
"""
