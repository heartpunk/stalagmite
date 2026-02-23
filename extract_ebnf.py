#!/usr/bin/env python3
"""
extract_ebnf.py — Extract EBNF grammar rules from KLEE constraint data.

Reads warnings.txt marker sequences from a KLEE output directory, builds
invocation trees for the 5 expression NTs (term, sum, test, expr, paren_expr),
classifies production shapes, and emits EBNF with character classes from
SMT2 constraints.

Usage:
    uv run extract_ebnf.py <klee-output-dir>
    uv run extract_ebnf.py output_timed_tinyc/klee-term-bytes
"""

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from lark import Lark, Transformer, v_args

# Import shared utilities from parse_smt2.py (same directory)
sys.path.insert(0, str(Path(__file__).parent))
from parse_smt2 import (
    extract_byte_constraints_from_smt2,
    constraints_to_char_class,
    parse_ktest,
)


# ---------------------------------------------------------------------------
# Token type → character class mapping
# ---------------------------------------------------------------------------

# From tiny_symex.c lexer: enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM,
#   LBRA, RBRA, LPAR, RPAR, PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI }
#   =  0       1        2      3       4     5    6     7     8     9    10   11    12    13  14  15

SYM_TO_CHAR = {
    6: '(', 7: ')', 8: '+', 9: '-', 10: '<', 11: ';', 12: '=',
}
SYM_TO_CLASS = {
    14: '[a-z]',   # ID — variable terminal, confirmed by SMT2
    13: '[0-9]',   # INT — variable terminal, confirmed by SMT2
}

KNOWN_NTS = ['paren_expr', 'term', 'sum', 'test', 'expr']
# paren_expr first for longest-prefix matching in label parsing


# ---------------------------------------------------------------------------
# Stage 1: Parse warnings.txt into per-path marker sequences
# ---------------------------------------------------------------------------

# Regex for single-value markers: [CONSTRAINT] label: value=N depth=D
MARKER_RE_1 = re.compile(
    r'\[CONSTRAINT\]\s+(\w+):\s+value=(-?\d+)(?:\s+depth=(\d+))?'
)
# Regex for two-value markers: [CONSTRAINT] label: val1=N val2=M depth=D
MARKER_RE_2 = re.compile(
    r'\[CONSTRAINT\]\s+(\w+):\s+val1=(-?\d+)\s+val2=(-?\d+)(?:\s+depth=(\d+))?'
)


def parse_all_markers(warnings_path):
    """Read all constraint markers from warnings.txt.

    Returns list of (label, value, value2_or_None, depth_or_None) tuples.
    """
    markers = []
    if not os.path.exists(warnings_path):
        return markers

    with open(warnings_path) as f:
        for line in f:
            m2 = MARKER_RE_2.search(line)
            if m2:
                label = m2.group(1)
                val1 = int(m2.group(2))
                val2 = int(m2.group(3))
                depth = int(m2.group(4)) if m2.group(4) else None
                markers.append((label, val1, val2, depth))
                continue
            m1 = MARKER_RE_1.search(line)
            if m1:
                label = m1.group(1)
                val = int(m1.group(2))
                depth = int(m1.group(3)) if m1.group(3) else None
                markers.append((label, val, None, depth))
    return markers


def split_into_paths(all_markers):
    """Split flat marker list into per-path sequences.

    The harness calls term() at top level, so each path starts with
    term_entry and ends with the OUTERMOST term_exit (when nesting
    depth returns to 0).
    """
    paths = []
    current = []
    depth = 0

    for marker in all_markers:
        label = marker[0]
        current.append(marker)

        if label == 'term_entry':
            depth += 1
        elif label == 'term_exit':
            depth -= 1
            if depth == 0:
                paths.append(current)
                current = []

    # Leftover markers (incomplete path, e.g. syntax_error exit)
    if current:
        # Only keep if it looks like a real path (has at least an entry)
        has_entry = any(m[0] == 'term_entry' for m in current)
        if has_entry:
            paths.append(current)

    return paths


# ---------------------------------------------------------------------------
# Stage 2: Build invocation trees from marker sequences (lark grammar)
# ---------------------------------------------------------------------------

@dataclass
class NTInvocation:
    """One invocation of a nonterminal function."""
    nt: str
    branch_markers: list = field(default_factory=list)
    children: list = field(default_factory=list)  # list of NTInvocation

    def __repr__(self):
        kids = ', '.join(str(c) for c in self.children)
        branches = [m[0] for m in self.branch_markers]
        return f"{self.nt}({', '.join(branches)}{', children=[' + kids + ']' if kids else ''})"


# Lark grammar for the marker trace language.
#
# This grammar describes what valid marker sequences look like for our
# instrumented parser. It's FIXED — same grammar regardless of which
# target parser we're extracting. It only changes if we change the
# instrumentation pattern (entry/branch/call/exit).
#
# Each NT invocation is: entry marker, then any mix of branch markers
# and child NT invocations (recursively), then exit marker.

MARKER_GRAMMAR = r"""
    start: term_inv

    // NT invocations — entry, body, exit
    term_inv: TERM_ENTRY term_body TERM_EXIT
    sum_inv: SUM_ENTRY sum_body SUM_EXIT
    test_inv: TEST_ENTRY test_body TEST_EXIT
    expr_inv: EXPR_ENTRY expr_body EXPR_EXIT
    paren_expr_inv: PAREN_EXPR_ENTRY paren_expr_body PAREN_EXPR_EXIT

    // Bodies — mix of branch markers and child NT calls
    term_body: TERM_BRANCH* (paren_expr_call)?
    paren_expr_call: TERM_CALLS_PAREN_EXPR paren_expr_inv TERM_RETURNS_FROM_PAREN_EXPR

    sum_body: term_inv (sum_binop_iter)*
    sum_binop_iter: SUM_BRANCH_BINOP term_inv

    test_body: sum_inv (test_less)?
    test_less: TEST_BRANCH_LESS sum_inv

    expr_body: expr_non_id_path | expr_id_path
    expr_non_id_path: EXPR_BRANCH_NON_ID test_inv
    expr_id_path: test_inv (expr_assign | expr_test_only)
    expr_assign: EXPR_BRANCH_ASSIGN expr_inv
    expr_test_only: EXPR_BRANCH_TEST_ONLY

    paren_expr_body: PAREN_EXPR_CALLS_EXPR expr_inv PAREN_EXPR_RETURNS_EXPR

    // Terminal tokens — marker labels (we match on the label string)
    TERM_ENTRY: /term_entry/
    TERM_EXIT: /term_exit/
    TERM_BRANCH: /term_branch_\w+/
    TERM_CALLS_PAREN_EXPR: /term_calls_paren_expr/
    TERM_RETURNS_FROM_PAREN_EXPR: /term_returns_from_paren_expr/

    SUM_ENTRY: /sum_entry/
    SUM_EXIT: /sum_exit/
    SUM_BRANCH_BINOP: /sum_branch_binop/

    TEST_ENTRY: /test_entry/
    TEST_EXIT: /test_exit/
    TEST_BRANCH_LESS: /test_branch_LESS/

    EXPR_ENTRY: /expr_entry/
    EXPR_EXIT: /expr_exit/
    EXPR_BRANCH_NON_ID: /expr_branch_non_ID/
    EXPR_BRANCH_ASSIGN: /expr_branch_ASSIGN/
    EXPR_BRANCH_TEST_ONLY: /expr_branch_test_only/

    PAREN_EXPR_ENTRY: /paren_expr_entry/
    PAREN_EXPR_EXIT: /paren_expr_exit/
    PAREN_EXPR_CALLS_EXPR: /paren_expr_calls_expr/
    PAREN_EXPR_RETURNS_EXPR: /paren_expr_returns_expr/

    %ignore /\s+/
"""

_marker_parser = Lark(MARKER_GRAMMAR, parser='earley', ambiguity='resolve')


@v_args(inline=True)
class MarkerTreeBuilder(Transformer):
    """Transform lark parse tree into NTInvocation tree."""

    def term_inv(self, entry, body, exit):
        inv = body
        inv.nt = 'term'
        return inv

    def term_body(self, *args):
        inv = NTInvocation(nt='term')
        for a in args:
            if isinstance(a, NTInvocation):
                inv.children.append(a)
            elif isinstance(a, str):
                inv.branch_markers.append((a, 0, None, None))
        return inv

    def paren_expr_call(self, call_marker, paren_inv, ret_marker):
        return paren_inv

    def sum_inv(self, entry, body, exit):
        inv = body
        inv.nt = 'sum'
        return inv

    def sum_body(self, first_term, *binop_iters):
        inv = NTInvocation(nt='sum')
        inv.children.append(first_term)
        for bi in binop_iters:
            inv.branch_markers.append(bi[0])  # the binop marker
            inv.children.append(bi[1])  # the term invocation
        return inv

    def sum_binop_iter(self, binop_marker, term):
        return ((str(binop_marker), 0, None, None), term)

    def test_inv(self, entry, body, exit):
        inv = body
        inv.nt = 'test'
        return inv

    def test_body(self, sum_inv, *less):
        inv = NTInvocation(nt='test')
        inv.children.append(sum_inv)
        if less:
            inv.branch_markers.append(less[0][0])
            inv.children.append(less[0][1])
        return inv

    def test_less(self, less_marker, sum_inv):
        return (('test_branch_LESS', 0, None, None), sum_inv)

    def expr_inv(self, entry, body, exit):
        inv = body
        inv.nt = 'expr'
        return inv

    def expr_body(self, path):
        return path

    def expr_non_id_path(self, marker, test_inv):
        inv = NTInvocation(nt='expr')
        inv.branch_markers.append(('expr_branch_non_ID', 0, None, None))
        inv.children.append(test_inv)
        return inv

    def expr_id_path(self, test_inv, suffix):
        inv = NTInvocation(nt='expr')
        inv.children.append(test_inv)
        if isinstance(suffix, NTInvocation):
            # assign path — suffix is the recursive expr
            inv.branch_markers.append(('expr_branch_ASSIGN', 0, None, None))
            inv.children.append(suffix)
        else:
            # test_only path
            inv.branch_markers.append(('expr_branch_test_only', 0, None, None))
        return inv

    def expr_assign(self, marker, expr_inv):
        return expr_inv

    def expr_test_only(self, marker):
        return 'test_only'

    def paren_expr_inv(self, entry, body, exit):
        inv = body
        inv.nt = 'paren_expr'
        return inv

    def paren_expr_body(self, call_marker, expr_inv, ret_marker):
        inv = NTInvocation(nt='paren_expr')
        inv.children.append(expr_inv)
        return inv

    def start(self, tree):
        return tree


_tree_builder = MarkerTreeBuilder()


def build_invocation_tree(path_markers):
    """Build an invocation tree from a flat marker sequence using lark.

    Converts markers to a label-only string, parses with the marker grammar,
    then transforms the parse tree into NTInvocation nodes.
    """
    # Convert marker tuples to space-separated label string for lark
    labels = ' '.join(m[0] for m in path_markers)
    try:
        parse_tree = _marker_parser.parse(labels)
        return _tree_builder.transform(parse_tree)
    except Exception:
        return None  # corrupted/incomplete path (e.g. syntax_error exit)


# ---------------------------------------------------------------------------
# Stage 3: Classify production shapes per NT
# ---------------------------------------------------------------------------

def collect_invocations(trees):
    """Walk all trees and collect invocations grouped by NT name."""
    invocations = defaultdict(list)

    def walk(node):
        if node is None:
            return
        invocations[node.nt].append(node)
        for child in node.children:
            walk(child)

    for tree in trees:
        walk(tree)

    return invocations


def _has_marker(inv, prefix):
    """Check if an invocation has a marker whose label starts with prefix."""
    return any(m[0].startswith(prefix) for m in inv.branch_markers)


def _marker_count(inv, prefix):
    """Count how many markers in an invocation match the prefix."""
    return sum(1 for m in inv.branch_markers if m[0].startswith(prefix))


def _marker_values(inv, prefix):
    """Get all value fields from markers matching prefix."""
    return [m[1] for m in inv.branch_markers if m[0].startswith(prefix)]


def classify_term(invocations):
    """Classify term() invocations into production shapes."""
    shapes = defaultdict(int)
    for inv in invocations:
        if _has_marker(inv, 'term_branch_ID'):
            shapes['ID'] += 1
        elif _has_marker(inv, 'term_branch_INT'):
            shapes['INT'] += 1
        elif _has_marker(inv, 'term_calls_paren_expr'):
            shapes['PAREN'] += 1
        else:
            shapes['UNKNOWN'] += 1
    return dict(shapes)


def classify_sum(invocations):
    """Classify sum() invocations — detect loop iterations."""
    loop_counts = defaultdict(int)
    binop_values = set()
    for inv in invocations:
        n = _marker_count(inv, 'sum_branch_binop')
        loop_counts[n] += 1
        binop_values.update(_marker_values(inv, 'sum_branch_binop'))
    return {
        'loop_counts': dict(loop_counts),
        'has_loop': any(n > 0 for n in loop_counts),
        'binop_sym_values': binop_values,
    }


def classify_test(invocations):
    """Classify test() invocations — detect optional LESS."""
    with_less = 0
    without_less = 0
    for inv in invocations:
        if _has_marker(inv, 'test_branch_LESS'):
            with_less += 1
        else:
            without_less += 1
    return {
        'with_less': with_less,
        'without_less': without_less,
        'is_optional': with_less > 0 and without_less > 0,
    }


def classify_expr(invocations):
    """Classify expr() invocations into production shapes."""
    shapes = defaultdict(int)
    for inv in invocations:
        if _has_marker(inv, 'expr_branch_non_ID'):
            shapes['test_only_non_id'] += 1
        elif _has_marker(inv, 'expr_branch_ASSIGN'):
            shapes['assign'] += 1
        elif _has_marker(inv, 'expr_branch_test_only'):
            shapes['test_only_id'] += 1
        else:
            shapes['UNKNOWN'] += 1
    return dict(shapes)


def classify_paren_expr(invocations):
    """Classify paren_expr() invocations — should be uniform."""
    return {'count': len(invocations)}


# ---------------------------------------------------------------------------
# Stage 4: Associate character classes and emit EBNF
# ---------------------------------------------------------------------------

def sym_to_terminal(sym_value):
    """Convert a sym enum value to a terminal string."""
    if sym_value in SYM_TO_CHAR:
        return f"'{SYM_TO_CHAR[sym_value]}'"
    if sym_value in SYM_TO_CLASS:
        return SYM_TO_CLASS[sym_value]
    return f'<sym_{sym_value}>'


def emit_ebnf(term_shapes, sum_info, test_info, expr_shapes, paren_info):
    """Generate EBNF rules from classified production shapes."""
    rules = []

    # term
    alts = []
    if 'ID' in term_shapes:
        alts.append('[a-z]')
    if 'INT' in term_shapes:
        alts.append('[0-9]+')
    if 'PAREN' in term_shapes:
        alts.append("'(' expr ')'")
    rules.append(f"term       ::= {' | '.join(alts)}")

    # sum
    if sum_info['has_loop']:
        binop_chars = sorted(SYM_TO_CHAR.get(v, f'?{v}') for v in sum_info['binop_sym_values'])
        if len(binop_chars) == 1:
            op = f"'{binop_chars[0]}'"
        else:
            op = '(' + ' | '.join(f"'{c}'" for c in binop_chars) + ')'
        rules.append(f"sum        ::= term ({op} term)*")
    else:
        rules.append(f"sum        ::= term")

    # test
    if test_info['is_optional']:
        rules.append(f"test       ::= sum ('<' sum)?")
    elif test_info['with_less'] > 0:
        rules.append(f"test       ::= sum '<' sum")
    else:
        rules.append(f"test       ::= sum")

    # expr
    has_test = ('test_only_non_id' in expr_shapes or 'test_only_id' in expr_shapes)
    has_assign = 'assign' in expr_shapes
    if has_test and has_assign:
        rules.append(f"expr       ::= test | [a-z] '=' expr")
    elif has_assign:
        rules.append(f"expr       ::= [a-z] '=' expr")
    else:
        rules.append(f"expr       ::= test")

    # paren_expr
    rules.append(f"paren_expr ::= '(' expr ')'")

    return '\n'.join(rules)


def emit_json_grammar(term_shapes, sum_info, test_info, expr_shapes, paren_info):
    """Generate STALAGMITE-compatible JSON grammar."""
    grammar = {}

    # term
    term_alts = []
    if 'ID' in term_shapes:
        term_alts.append(['<id>'])
    if 'INT' in term_shapes:
        term_alts.append(['<int>'])
    if 'PAREN' in term_shapes:
        term_alts.append(['(', '<expr>', ')'])
    grammar['<term>'] = term_alts

    # sum
    if sum_info['has_loop']:
        binop_chars = sorted(SYM_TO_CHAR.get(v, f'?{v}') for v in sum_info['binop_sym_values'])
        grammar['<sum>'] = [['<term>'], ['<sum>', '<sum_op>', '<term>']]
        grammar['<sum_op>'] = [[c] for c in binop_chars]
    else:
        grammar['<sum>'] = [['<term>']]

    # test
    if test_info['is_optional']:
        grammar['<test>'] = [['<sum>'], ['<sum>', '<', '<sum>']]
    elif test_info['with_less'] > 0:
        grammar['<test>'] = [['<sum>', '<', '<sum>']]
    else:
        grammar['<test>'] = [['<sum>']]

    # expr
    expr_alts = []
    if 'test_only_non_id' in expr_shapes or 'test_only_id' in expr_shapes:
        expr_alts.append(['<test>'])
    if 'assign' in expr_shapes:
        expr_alts.append(['<id>', '=', '<expr>'])
    grammar['<expr>'] = expr_alts

    # paren_expr
    grammar['<paren_expr>'] = [['(', '<expr>', ')']]

    # terminal definitions
    grammar['<id>'] = [[c] for c in 'abcdefghijklmnopqrstuvwxyz']
    grammar['<int>'] = [['<digit>'], ['<digit>', '<int>']]
    grammar['<digit>'] = [[str(d)] for d in range(10)]

    return grammar


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def analyze(klee_dir, max_paths=5000):
    klee_dir = Path(klee_dir)
    warnings_path = klee_dir / 'warnings.txt'

    print(f"Analyzing KLEE output in: {klee_dir}")
    print()

    # Stage 1: Parse markers and split into paths
    print("Stage 1: Parsing warnings.txt...")
    all_markers = parse_all_markers(warnings_path)
    print(f"  Total markers: {len(all_markers)}")

    paths = split_into_paths(all_markers)
    print(f"  Paths found: {len(paths)}")

    if len(paths) > max_paths:
        print(f"  Sampling first {max_paths} paths")
        paths = paths[:max_paths]

    # Check for depth stamps
    has_depth = any(m[3] is not None for m in all_markers[:100])
    print(f"  Depth stamps present: {has_depth}")
    print()

    # Stage 2: Build invocation trees
    print("Stage 2: Building invocation trees...")
    trees = []
    failed = 0
    for path_markers in paths:
        tree = build_invocation_tree(path_markers)
        if tree is not None:
            trees.append(tree)
        else:
            failed += 1

    print(f"  Valid trees: {len(trees)}")
    if failed:
        print(f"  Failed paths (syntax_error / incomplete): {failed}")

    # Show a few example trees
    for i, tree in enumerate(trees[:3]):
        print(f"  Example {i}: {tree}")
    print()

    # Stage 3: Classify production shapes
    print("Stage 3: Classifying production shapes...")
    invocations = collect_invocations(trees)

    for nt in KNOWN_NTS:
        print(f"  {nt}: {len(invocations[nt])} invocations")

    term_shapes = classify_term(invocations['term'])
    sum_info = classify_sum(invocations['sum'])
    test_info = classify_test(invocations['test'])
    expr_shapes = classify_expr(invocations['expr'])
    paren_info = classify_paren_expr(invocations['paren_expr'])

    print()
    print(f"  term productions: {term_shapes}")
    print(f"  sum loop info: {sum_info}")
    print(f"  test optional: {test_info}")
    print(f"  expr productions: {expr_shapes}")
    print(f"  paren_expr: {paren_info}")
    print()

    # Stage 4: Emit EBNF
    print("=" * 60)
    print("EXTRACTED EBNF")
    print("=" * 60)
    print()
    ebnf = emit_ebnf(term_shapes, sum_info, test_info, expr_shapes, paren_info)
    print(ebnf)
    print()

    # Also emit JSON grammar
    print("=" * 60)
    print("JSON GRAMMAR (STALAGMITE-compatible)")
    print("=" * 60)
    print()
    json_grammar = emit_json_grammar(term_shapes, sum_info, test_info, expr_shapes, paren_info)
    print(json.dumps(json_grammar, indent=2))
    print()

    # Golden grammar comparison
    print("=" * 60)
    print("GOLDEN GRAMMAR (from tiny_symex.c source)")
    print("=" * 60)
    print()
    print("term       ::= [a-z] | [0-9] | '(' expr ')'")
    print("sum        ::= term (('+' | '-') term)*")
    print("test       ::= sum ('<' sum)?")
    print("expr       ::= test | [a-z] '=' expr")
    print("paren_expr ::= '(' expr ')'")
    print()

    return ebnf, json_grammar


def main():
    parser = argparse.ArgumentParser(
        description="Extract EBNF grammar from KLEE constraint markers"
    )
    parser.add_argument(
        "klee_dir",
        help="Path to KLEE output directory containing warnings.txt",
    )
    parser.add_argument(
        "--max-paths", type=int, default=5000,
        help="Max paths to analyze (default: 5000)",
    )
    args = parser.parse_args()
    analyze(args.klee_dir, max_paths=args.max_paths)


if __name__ == "__main__":
    main()
