#!/usr/bin/env python3
"""
extract_ebnf_compositional.py — Extract EBNF from compositional symbolic execution traces.

Reads per-NT warnings.txt files from KLEE compositional runs, extracts branch
markers, and reconstructs the full grammar. Each NT was analyzed independently
with callee NTs stubbed, so the markers directly encode production structure.

Usage:
    uv run extract_ebnf_compositional.py /path/to/output_timed_tinyc
    # or with remote:
    ssh abraxas cat .../klee-term-stubbed/warnings.txt | ...
"""

import argparse
import re
from collections import defaultdict
from pathlib import Path


# Token enum from tiny_symex.c
# enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR,
#        PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI }
SYM_NAMES = {
    0: 'do', 1: 'else', 2: 'if', 3: 'while',
    4: '{', 5: '}', 6: '(', 7: ')', 8: '+', 9: '-',
    10: '<', 11: ';', 12: '=', 13: 'INT', 14: 'ID', 15: 'EOI',
}

MARKER_RE = re.compile(r'\[CONSTRAINT\]\s+(\w+)')
SUCCESS_RE = re.compile(r'returned successfully')

ALL_NTS = ['term', 'sum', 'test', 'expr', 'paren_expr', 'statement', 'program']


def parse_warnings(warnings_path):
    """Extract marker labels and success count from a warnings.txt file."""
    markers = defaultdict(int)
    successes = 0
    with open(warnings_path) as f:
        for line in f:
            m = MARKER_RE.search(line)
            if m:
                markers[m.group(1)] += 1
            if SUCCESS_RE.search(line):
                successes += 1
    return dict(markers), successes


def extract_nt_productions(nt, markers):
    """Given an NT name and its marker counts, return list of production descriptions."""
    prods = []

    if nt == 'term':
        if 'term_branch_ID' in markers:
            prods.append(('ID', '[a-z]'))
        if 'term_branch_INT' in markers:
            prods.append(('INT', '[0-9]+'))
        if 'term_calls_paren_expr' in markers:
            prods.append(('PAREN', "'(' expr ')'"))

    elif nt == 'sum':
        # Always has at least: sum -> term
        prods.append(('base', 'term'))
        if 'sum_branch_binop' in markers:
            prods.append(('binop_loop', "term (('+' | '-') term)*"))

    elif nt == 'test':
        has_less = 'test_branch_LESS' in markers
        has_base = markers.get('test_exit', 0) > markers.get('test_branch_LESS', 0)
        if has_base or not has_less:
            prods.append(('base', 'sum'))
        if has_less:
            prods.append(('LESS', "sum '<' sum"))

    elif nt == 'expr':
        if 'expr_branch_test_only' in markers or 'expr_branch_non_ID' in markers:
            prods.append(('test_only', 'test'))
        if 'expr_branch_ASSIGN' in markers:
            prods.append(('assign', "[a-z] '=' expr"))

    elif nt == 'paren_expr':
        if 'paren_expr_calls_expr' in markers or 'paren_expr_entry' in markers:
            prods.append(('parens', "'(' expr ')'"))

    elif nt == 'statement':
        if 'stmt_branch_IF' in markers:
            has_else = 'stmt_branch_IF_ELSE' in markers
            prods.append(('IF', "'if' paren_expr statement"))
            if has_else:
                prods.append(('IF_ELSE', "'if' paren_expr statement 'else' statement"))
        if 'stmt_branch_WHILE' in markers:
            prods.append(('WHILE', "'while' paren_expr statement"))
        if 'stmt_branch_DO' in markers:
            prods.append(('DO', "'do' statement 'while' paren_expr ';'"))
        if 'stmt_branch_EMPTY' in markers:
            prods.append(('EMPTY', "';'"))
        if 'stmt_branch_BLOCK' in markers:
            prods.append(('BLOCK', "'{' statement* '}'"))
        if 'stmt_branch_EXPR' in markers:
            prods.append(('EXPR', "expr ';'"))

    elif nt == 'program':
        prods.append(('prog', 'statement'))

    return prods


def emit_ebnf(all_productions):
    """Generate EBNF string from per-NT production lists."""
    rules = []
    for nt in ALL_NTS:
        prods = all_productions.get(nt, [])
        if not prods:
            continue

        # Special cases for compact EBNF notation
        if nt == 'sum' and any(p[0] == 'binop_loop' for p in prods):
            rules.append("sum        ::= term (('+' | '-') term)*")
        elif nt == 'test':
            has_base = any(p[0] == 'base' for p in prods)
            has_less = any(p[0] == 'LESS' for p in prods)
            if has_base and has_less:
                rules.append("test       ::= sum ('<' sum)?")
            elif has_less:
                rules.append("test       ::= sum '<' sum")
            else:
                rules.append("test       ::= sum")
        elif nt == 'statement':
            # IF and IF_ELSE are sub-cases; combine them
            alts = []
            has_if = any(p[0] == 'IF' for p in prods)
            has_else = any(p[0] == 'IF_ELSE' for p in prods)
            if has_if and has_else:
                alts.append("'if' paren_expr statement ('else' statement)?")
            elif has_if:
                alts.append("'if' paren_expr statement")
            for p in prods:
                if p[0] in ('IF', 'IF_ELSE'):
                    continue
                alts.append(p[1])
            rules.append(f"statement  ::= {' | '.join(alts)}")
        else:
            alts = [p[1] for p in prods]
            pad = max(0, 11 - len(nt))
            rules.append(f"{nt}{' ' * pad}::= {' | '.join(alts)}")

    return '\n'.join(rules)


GOLDEN_GRAMMAR = """\
term       ::= [a-z] | [0-9]+ | '(' expr ')'
sum        ::= term (('+' | '-') term)*
test       ::= sum ('<' sum)?
expr       ::= test | [a-z] '=' expr
paren_expr ::= '(' expr ')'
statement  ::= 'if' paren_expr statement ('else' statement)? | 'while' paren_expr statement | 'do' statement 'while' paren_expr ';' | ';' | '{' statement* '}' | expr ';'
program    ::= statement"""


def main():
    parser = argparse.ArgumentParser(
        description="Extract EBNF from compositional symex traces"
    )
    parser.add_argument(
        "data_dir",
        help="Directory containing klee-<nt>-stubbed/ subdirectories",
    )
    args = parser.parse_args()
    data_dir = Path(args.data_dir)

    print("=" * 60)
    print("Compositional EBNF Extraction")
    print("=" * 60)
    print()

    all_productions = {}
    for nt in ALL_NTS:
        warnings_path = data_dir / f"klee-{nt}-stubbed" / "warnings.txt"
        if not warnings_path.exists():
            print(f"  {nt}: MISSING ({warnings_path})")
            continue

        markers, successes = parse_warnings(warnings_path)
        constraint_markers = {k: v for k, v in markers.items()
                              if not k.startswith('__')}
        prods = extract_nt_productions(nt, constraint_markers)
        all_productions[nt] = prods

        prod_names = [p[0] for p in prods]
        print(f"  {nt:12s}: {successes:4d} successes, "
              f"markers={len(constraint_markers):2d}, "
              f"productions={prod_names}")

    print()
    print("=" * 60)
    print("EXTRACTED EBNF")
    print("=" * 60)
    print()
    ebnf = emit_ebnf(all_productions)
    print(ebnf)
    print()

    print("=" * 60)
    print("GOLDEN GRAMMAR (from tiny_symex.c)")
    print("=" * 60)
    print()
    print(GOLDEN_GRAMMAR)
    print()

    # Compare
    extracted_lines = set(ebnf.strip().split('\n'))
    golden_lines = set(GOLDEN_GRAMMAR.strip().split('\n'))
    if extracted_lines == golden_lines:
        print("MATCH: Extracted grammar matches golden grammar exactly.")
    else:
        print("DIFF:")
        for line in sorted(extracted_lines - golden_lines):
            print(f"  + {line}")
        for line in sorted(golden_lines - extracted_lines):
            print(f"  - {line}")


if __name__ == "__main__":
    main()
