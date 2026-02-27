#!/usr/bin/env python3
"""
extract_ebnf.py — Extract EBNF grammar rules from per-test marker replay data.

Reads per_test_markers.txt (output of replay_and_extract.sh), builds invocation
trees for the 5 expression NTs (term, sum, test, expr, paren_expr), classifies
production shapes, and emits EBNF with character classes.

Usage:
    uv run extract_ebnf.py per_test_markers.txt
"""

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path


def _read_text_maybe_zst(path: Path) -> str:
    """Read a text file, transparently decompressing .zst if needed."""
    if path.suffix == ".zst":
        return subprocess.run(
            ["zstd", "-dqc", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout
    return path.read_text()

from lark import Lark, Transformer, v_args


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
# Stage 1: Parse per_test_markers.txt into per-test marker sequences
# ---------------------------------------------------------------------------

# Regex for test block delimiter
TEST_DELIM_RE = re.compile(r'^=== (test\d+\.ktest) ===$')

# Regex for single-value markers: [CONSTRAINT] label: value=N depth=D
MARKER_RE_1 = re.compile(
    r'\[CONSTRAINT\]\s+(\w+):\s+value=(-?\d+)(?:\s+depth=(\d+))?'
)
# Regex for two-value markers: [CONSTRAINT] label: val1=N val2=M depth=D
MARKER_RE_2 = re.compile(
    r'\[CONSTRAINT\]\s+(\w+):\s+val1=(-?\d+)\s+val2=(-?\d+)(?:\s+depth=(\d+))?'
)


def parse_marker_line(line):
    """Parse a single marker line.

    Returns (label, val1, val2_or_None, depth_or_None) or None.
    """
    m2 = MARKER_RE_2.search(line)
    if m2:
        return (m2.group(1), int(m2.group(2)), int(m2.group(3)),
                int(m2.group(4)) if m2.group(4) else None)
    m1 = MARKER_RE_1.search(line)
    if m1:
        return (m1.group(1), int(m1.group(2)), None,
                int(m1.group(3)) if m1.group(3) else None)
    return None


def parse_per_test_markers(markers_path):
    """Read per_test_markers.txt and return list of (test_name, markers) pairs.

    Each markers entry is a list of (label, val1, val2_or_None, depth_or_None).
    """
    tests = []
    current_name = None
    current_markers = []

    text = _read_text_maybe_zst(Path(markers_path))
    for line in text.splitlines():
        delim = TEST_DELIM_RE.match(line)
        if delim:
            if current_name and current_markers:
                tests.append((current_name, current_markers))
            current_name = delim.group(1)
            current_markers = []
        else:
            m = parse_marker_line(line)
            if m is not None:
                current_markers.append(m)

    if current_name and current_markers:
        tests.append((current_name, current_markers))

    return tests


# ---------------------------------------------------------------------------
# Stage 2: Build invocation trees from marker sequences (lark grammar)
# ---------------------------------------------------------------------------

@dataclass
class NTInvocation:
    """One invocation of a nonterminal function."""
    nt: str
    branch_markers: list = field(default_factory=list)
    # Each entry: (label, val1, val2_or_None, depth_or_None)
    children: list = field(default_factory=list)  # list of NTInvocation

    def __repr__(self):
        kids = ', '.join(str(c) for c in self.children)
        branches = [m[0] for m in self.branch_markers]
        return f"{self.nt}({', '.join(branches)}{', children=[' + kids + ']' if kids else ''})"


# Lark grammar for the marker trace language.
#
# Terminals include embedded :value suffixes so the transformer can
# recover original marker values without position-mapping hacks.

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

    // Terminal tokens — marker labels with embedded :value suffixes
    TERM_ENTRY: /term_entry:-?\d+(:-?\d+)?/
    TERM_EXIT: /term_exit:-?\d+(:-?\d+)?/
    TERM_BRANCH: /term_branch_\w+:-?\d+(:-?\d+)?/
    TERM_CALLS_PAREN_EXPR: /term_calls_paren_expr:-?\d+(:-?\d+)?/
    TERM_RETURNS_FROM_PAREN_EXPR: /term_returns_from_paren_expr:-?\d+(:-?\d+)?/

    SUM_ENTRY: /sum_entry:-?\d+(:-?\d+)?/
    SUM_EXIT: /sum_exit:-?\d+(:-?\d+)?/
    SUM_BRANCH_BINOP: /sum_branch_binop:-?\d+(:-?\d+)?/

    TEST_ENTRY: /test_entry:-?\d+(:-?\d+)?/
    TEST_EXIT: /test_exit:-?\d+(:-?\d+)?/
    TEST_BRANCH_LESS: /test_branch_LESS:-?\d+(:-?\d+)?/

    EXPR_ENTRY: /expr_entry:-?\d+(:-?\d+)?/
    EXPR_EXIT: /expr_exit:-?\d+(:-?\d+)?/
    EXPR_BRANCH_NON_ID: /expr_branch_non_ID:-?\d+(:-?\d+)?/
    EXPR_BRANCH_ASSIGN: /expr_branch_ASSIGN:-?\d+(:-?\d+)?/
    EXPR_BRANCH_TEST_ONLY: /expr_branch_test_only:-?\d+(:-?\d+)?/

    PAREN_EXPR_ENTRY: /paren_expr_entry:-?\d+(:-?\d+)?/
    PAREN_EXPR_EXIT: /paren_expr_exit:-?\d+(:-?\d+)?/
    PAREN_EXPR_CALLS_EXPR: /paren_expr_calls_expr:-?\d+(:-?\d+)?/
    PAREN_EXPR_RETURNS_EXPR: /paren_expr_returns_expr:-?\d+(:-?\d+)?/

    %ignore /\s+/
"""

_marker_parser = Lark(MARKER_GRAMMAR, parser='earley', ambiguity='resolve')


def _parse_token(token):
    """Parse 'label:val1[:val2]' token string into a marker tuple."""
    parts = str(token).split(':')
    label = parts[0]
    val1 = int(parts[1])
    val2 = int(parts[2]) if len(parts) > 2 else None
    return (label, val1, val2, None)


@v_args(inline=True)
class MarkerTreeBuilder(Transformer):
    """Transform lark parse tree into NTInvocation tree with marker values."""

    def term_inv(self, entry, body, exit_):
        body.nt = 'term'
        return body

    def term_body(self, *args):
        inv = NTInvocation(nt='term')
        for a in args:
            if isinstance(a, tuple) and len(a) == 2 and isinstance(a[1], NTInvocation):
                # paren_expr_call result: (marker_tuple, paren_inv)
                inv.branch_markers.append(a[0])
                inv.children.append(a[1])
            elif isinstance(a, NTInvocation):
                inv.children.append(a)
            else:
                # TERM_BRANCH token
                inv.branch_markers.append(_parse_token(a))
        return inv

    def paren_expr_call(self, call_marker, paren_inv, ret_marker):
        return (_parse_token(call_marker), paren_inv)

    def sum_inv(self, entry, body, exit_):
        body.nt = 'sum'
        return body

    def sum_body(self, first_term, *binop_iters):
        inv = NTInvocation(nt='sum')
        inv.children.append(first_term)
        for bi in binop_iters:
            inv.branch_markers.append(bi[0])  # the binop marker tuple
            inv.children.append(bi[1])  # the term invocation
        return inv

    def sum_binop_iter(self, binop_marker, term):
        return (_parse_token(binop_marker), term)

    def test_inv(self, entry, body, exit_):
        body.nt = 'test'
        return body

    def test_body(self, sum_inv, *less):
        inv = NTInvocation(nt='test')
        inv.children.append(sum_inv)
        if less:
            inv.branch_markers.append(less[0][0])
            inv.children.append(less[0][1])
        return inv

    def test_less(self, less_marker, sum_inv):
        return (_parse_token(less_marker), sum_inv)

    def expr_inv(self, entry, body, exit_):
        body.nt = 'expr'
        return body

    def expr_body(self, path):
        return path

    def expr_non_id_path(self, marker, test_inv):
        inv = NTInvocation(nt='expr')
        inv.branch_markers.append(_parse_token(marker))
        inv.children.append(test_inv)
        return inv

    def expr_id_path(self, test_inv, suffix):
        inv = NTInvocation(nt='expr')
        inv.children.append(test_inv)
        if isinstance(suffix, tuple) and len(suffix) == 2 and isinstance(suffix[1], NTInvocation):
            # assign: (marker_tuple, expr_inv)
            inv.branch_markers.append(suffix[0])
            inv.children.append(suffix[1])
        else:
            # test_only: marker_tuple
            inv.branch_markers.append(suffix)
        return inv

    def expr_assign(self, marker, expr_inv):
        return (_parse_token(marker), expr_inv)

    def expr_test_only(self, marker):
        return _parse_token(marker)

    def paren_expr_inv(self, entry, body, exit_):
        body.nt = 'paren_expr'
        return body

    def paren_expr_body(self, call_marker, expr_inv, ret_marker):
        inv = NTInvocation(nt='paren_expr')
        inv.children.append(expr_inv)
        return inv

    def start(self, tree):
        return tree


_tree_builder = MarkerTreeBuilder()


def markers_to_token_string(markers):
    """Convert marker tuples to space-separated label:value string for lark."""
    parts = []
    for m in markers:
        label, val1, val2, _depth = m
        if val2 is not None:
            parts.append(f"{label}:{val1}:{val2}")
        else:
            parts.append(f"{label}:{val1}")
    return ' '.join(parts)


def build_invocation_tree(path_markers):
    """Build an NTInvocation tree from a flat marker sequence.

    Embeds values in the token string (label:val1[:val2]), parses with lark,
    and transforms into NTInvocation nodes with original marker values.
    """
    token_str = markers_to_token_string(path_markers)
    try:
        parse_tree = _marker_parser.parse(token_str)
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
    """Get all val1 fields from markers matching prefix."""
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


def scan_global_features(test_paths):
    """Scan ALL test blocks for feature markers, regardless of path completeness.

    KLEE's recursion limit means many paths with interesting features (binop,
    less, assign) are incomplete and fail structural parsing. This function
    catches those features by simple marker presence across all tests.
    """
    features = {
        'term_has_id': False,
        'term_has_int': False,
        'term_has_paren': False,
        'sum_has_binop': False,
        'sum_binop_values': set(),
        'test_has_less': False,
        'test_without_less': False,
        'expr_has_assign': False,
        'expr_has_test_only': False,
        'expr_has_non_id': False,
    }
    for _name, markers in test_paths:
        for label, val1, val2, _depth in markers:
            if label == 'term_branch_ID':
                features['term_has_id'] = True
            elif label == 'term_branch_INT':
                features['term_has_int'] = True
            elif label == 'term_calls_paren_expr':
                features['term_has_paren'] = True
            elif label == 'sum_branch_binop':
                features['sum_has_binop'] = True
                features['sum_binop_values'].add(val1)
            elif label == 'test_branch_LESS':
                features['test_has_less'] = True
            elif label == 'expr_branch_ASSIGN':
                features['expr_has_assign'] = True
            elif label == 'expr_branch_test_only':
                features['expr_has_test_only'] = True
            elif label == 'expr_branch_non_ID':
                features['expr_has_non_id'] = True
            elif label == 'sum_exit':
                # sum_exit without prior sum_branch_binop in this test means
                # at least one path has sum without binop (base case)
                pass  # tracked via tree analysis

    # test: any sum_exit without test_branch_LESS confirms base case exists
    # (already detected by tree analysis — 799 invocations without less)
    # We just need to know if less EXISTS at all from incomplete paths.
    return features


def merge_with_global_features(term_shapes, sum_info, test_info, expr_shapes,
                                global_features):
    """Augment tree-based classification with globally scanned features."""
    # term: add productions seen globally but missing from complete trees
    if global_features['term_has_id'] and 'ID' not in term_shapes:
        term_shapes['ID'] = 0  # seen in incomplete paths
    if global_features['term_has_int'] and 'INT' not in term_shapes:
        term_shapes['INT'] = 0
    if global_features['term_has_paren'] and 'PAREN' not in term_shapes:
        term_shapes['PAREN'] = 0

    # sum: detect loop from incomplete paths
    if global_features['sum_has_binop']:
        sum_info['has_loop'] = True
        sum_info['binop_sym_values'] |= global_features['sum_binop_values']

    # test: detect optional from incomplete paths
    if global_features['test_has_less']:
        test_info['with_less'] = max(test_info['with_less'], 1)
        test_info['is_optional'] = test_info['without_less'] > 0

    # expr: detect assign from incomplete paths
    if global_features['expr_has_assign'] and 'assign' not in expr_shapes:
        expr_shapes['assign'] = 0
    if global_features['expr_has_test_only'] and 'test_only_id' not in expr_shapes:
        expr_shapes['test_only_id'] = 0
    if global_features['expr_has_non_id'] and 'test_only_non_id' not in expr_shapes:
        expr_shapes['test_only_non_id'] = 0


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

def analyze(markers_path, max_tests=5000):
    markers_path = Path(markers_path)

    print(f"Analyzing per-test markers from: {markers_path}")
    print()

    # Stage 1: Parse per-test marker sequences
    print("Stage 1: Parsing per-test markers...")
    test_paths = parse_per_test_markers(markers_path)
    print(f"  Test blocks: {len(test_paths)}")

    if len(test_paths) > max_tests:
        print(f"  Sampling first {max_tests} tests")
        test_paths = test_paths[:max_tests]
    print()

    # Stage 2: Build invocation trees
    print("Stage 2: Building invocation trees...")
    trees = []
    failed = 0
    for test_name, path_markers in test_paths:
        tree = build_invocation_tree(path_markers)
        if tree is not None:
            trees.append(tree)
        else:
            failed += 1

    print(f"  Valid trees: {len(trees)}")
    if failed:
        print(f"  Failed (incomplete / syntax_error): {failed}")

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
    print(f"  term productions (trees): {term_shapes}")
    print(f"  sum loop info (trees): {sum_info}")
    print(f"  test optional (trees): {test_info}")
    print(f"  expr productions (trees): {expr_shapes}")
    print(f"  paren_expr: {paren_info}")
    print()

    # Stage 3b: Global feature scan (catches features from incomplete paths)
    print("Stage 3b: Global feature scan (all test blocks)...")
    global_features = scan_global_features(test_paths)
    for k, v in sorted(global_features.items()):
        if k != 'sum_binop_values':
            print(f"  {k}: {v}")
        else:
            print(f"  {k}: {{{', '.join(str(x) for x in sorted(v))}}}")

    merge_with_global_features(term_shapes, sum_info, test_info, expr_shapes,
                               global_features)
    print()
    print(f"  term productions (merged): {term_shapes}")
    print(f"  sum loop info (merged): {sum_info}")
    print(f"  test optional (merged): {test_info}")
    print(f"  expr productions (merged): {expr_shapes}")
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
    print("term       ::= [a-z] | [0-9]+ | '(' expr ')'")
    print("sum        ::= term (('+' | '-') term)*")
    print("test       ::= sum ('<' sum)?")
    print("expr       ::= test | [a-z] '=' expr")
    print("paren_expr ::= '(' expr ')'")
    print()

    return ebnf, json_grammar


def main():
    parser = argparse.ArgumentParser(
        description="Extract EBNF grammar from per-test marker replay data"
    )
    parser.add_argument(
        "markers_file",
        help="Path to per_test_markers.txt (output of replay_and_extract.sh)",
    )
    parser.add_argument(
        "--max-tests", type=int, default=5000,
        help="Max test blocks to analyze (default: 5000)",
    )
    args = parser.parse_args()
    analyze(args.markers_file, max_tests=args.max_tests)


if __name__ == "__main__":
    main()
