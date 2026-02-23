"""Shared fixtures for STALAGMITE test suites."""

import pytest
from pathlib import Path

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
CALL:expr(self)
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
KLEE: WARNING: program() returned successfully
EXIT:0
"""
