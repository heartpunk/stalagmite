"""
refine_loops.py — Refine loop repetition quantifiers using KLEE SMT2 path constraints.

After the grammar assembler assigns `*` to all repetition patterns, this module
determines whether loops are truly unbounded (token-dependent exit → `*`) or
bounded by a counter (counter-dependent exit → `{m,n}`).

Activation:
  For each NT with a `)*` repetition pattern, compare max observed iterations
  from replay against KLEE's loop limit:
    - max_iterations >= loop_limit  →  token-controlled, keep `*`
    - max_iterations < loop_limit   →  ambiguous, parse loop-exit SMT2 to check

SMT2 classification heuristics:
  - Token-dependent:  an (assert ...) block contains both the stub_sym array
    name and a `(not` negation → loop exited because sym was not a separator.
  - Counter-dependent: an (assert ...) block contains a `(bvsle (_ bvN 32) var)`
    or `(bvsge var (_ bvN 32))` pattern where `var` is not a stub_sym array.
    The bound N is returned and used to emit `{m,N}`.

Usage:
    # Single-file classification
    python refine_loops.py --smt2 test000001.smt2 [--max-iter 3 --loop-limit 6]

    # Full grammar refinement
    python refine_loops.py --grammar rules.json --productions prods.json \\
                           [--nt sum --klee-dir klee-sum-stubbed]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


# Grammar terminal token values (keywords + punctuation): DO_SYM(0)..EQUAL(12).
# ID=13, INT=14, EOI=15 are data values, not grammar-structural terminals.
GRAMMAR_TERMINAL_VALUES: frozenset[int] = frozenset(range(0, 13))


# ---------------------------------------------------------------------------
# Production statistics from replay data
# ---------------------------------------------------------------------------


def count_max_repetitions(productions: list[dict]) -> int:
    """Return the maximum number of callee calls observed across productions.

    For repetition NTs, each production's call list length is one observed
    iteration depth.  Returns 0 for empty input.
    """
    if not productions:
        return 0
    return max((len(p.get("calls", [])) for p in productions), default=0)


def is_bounded_by_limit(max_iter: int, loop_limit: int) -> bool:
    """True if max observed iterations may indicate a counter-bounded loop.

    max_iter >= loop_limit → KLEE exhausted the iteration budget, so the loop
    is token-controlled (token exit happens before hitting the limit).
    max_iter < loop_limit → KLEE could have looped deeper but didn't →
    the loop may be counter-bounded; check SMT2 to confirm.
    """
    return max_iter < loop_limit


# ---------------------------------------------------------------------------
# SMT2 parsing helpers
# ---------------------------------------------------------------------------


def _iter_assert_blocks(smt2_content: str):
    """Yield each top-level (assert ...) block string from SMT2 content."""
    depth = 0
    start = -1
    for i, ch in enumerate(smt2_content):
        if ch == "(":
            if depth == 0:
                start = i
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and start != -1:
                block = smt2_content[start : i + 1]
                if block.lstrip().startswith("(assert"):
                    yield block
                start = -1


def _auto_detect_sym_arrays(smt2_content: str) -> list[str]:
    """Detect stub_sym symbolic array names from (declare-fun ...) lines."""
    pattern = re.compile(r"\(declare-fun\s+(\w+_stub_sym(?:_\d+)?)\b")
    return list(set(pattern.findall(smt2_content)))


def _has_sym_not_equal_constraint(smt2_content: str, array_name: str) -> bool:
    """True if an (assert ...) block contains both array_name and (not.

    This pattern indicates the loop exited because the stub's sym value
    was NOT equal to one of the separator tokens.
    """
    for block in _iter_assert_blocks(smt2_content):
        if array_name in block and "(not" in block:
            return True
    return False


# Compiled patterns for counter-bound detection
_COUNTER_GE_PAT = re.compile(r"\(bvsle\s+\(_\s+bv(\d+)\s+32\)\s+(\w+)\s*\)")
_COUNTER_GE_PAT2 = re.compile(r"\(bvsge\s+(\w+)\s+\(_\s+bv(\d+)\s+32\)\s*\)")


def _find_counter_bound(smt2_content: str, sym_array_names: list[str]) -> int | None:
    """Find counter bound N from SMT2 constraints.

    Looks for:
      (bvsle (_ bvN 32) var)  →  var >= N
      (bvsge var (_ bvN 32))  →  var >= N

    Excludes stub_sym array names and bv-prefixed variable names.
    Returns the first positive N found, or None.
    """
    sym_set = set(sym_array_names)

    for m in _COUNTER_GE_PAT.finditer(smt2_content):
        n, var = int(m.group(1)), m.group(2)
        if var not in sym_set and not var.startswith("bv") and n > 0:
            return n

    for m in _COUNTER_GE_PAT2.finditer(smt2_content):
        var, n = m.group(1), int(m.group(2))
        if var not in sym_set and not var.startswith("bv") and n > 0:
            return n

    return None


# ---------------------------------------------------------------------------
# Public classification API
# ---------------------------------------------------------------------------


def classify_loop_exit(
    smt2_content: str, sym_array_names: list[str] | None = None
) -> str:
    """Classify why a KLEE loop-exit path terminated.

    Args:
        smt2_content: Content of a KLEE .smt2 file for a loop-exit path.
        sym_array_names: Names of stub_sym arrays to check (e.g.,
            ["term_stub_sym"]).  If None, uses auto-detection via
            declare-fun lines.

    Returns:
        "token"   — loop exited because a stub_sym value was NOT a separator
        "counter" — loop exited because a counter exceeded a bound
        "unknown" — cannot determine from the available constraints
    """
    if sym_array_names is None:
        sym_array_names = _auto_detect_sym_arrays(smt2_content)

    # Token-dependent: stub_sym array appears in a NOT assertion
    for name in sym_array_names:
        if _has_sym_not_equal_constraint(smt2_content, name):
            return "token"

    # Counter-dependent: (bvsle (_ bvN 32) non-sym-var)
    bound = _find_counter_bound(smt2_content, sym_array_names)
    if bound is not None:
        return "counter"

    return "unknown"


def extract_loop_bound_from_smt2(
    smt2_content: str, sym_array_names: list[str] | None = None
) -> int | None:
    """Extract the loop bound N if a counter-dependent exit is present.

    Returns the bound N (positive integer) if found, else None.
    """
    if sym_array_names is None:
        sym_array_names = _auto_detect_sym_arrays(smt2_content)
    return _find_counter_bound(smt2_content, sym_array_names or [])


# ---------------------------------------------------------------------------
# Rule refinement
# ---------------------------------------------------------------------------


def refine_quantifier(
    rule_rhs: str,
    smt2_content: str,
    sym_array_names: list[str] | None = None,
    min_observed: int = 0,
) -> str:
    """Refine `)*` in a grammar rule RHS using SMT2 path constraints.

    Args:
        rule_rhs: Grammar rule RHS string, e.g. "term ((PLUS | MINUS) term)*"
        smt2_content: Content of the loop-exit path's .smt2 file.
        sym_array_names: Stub sym array names for token-dependence check.
        min_observed: Minimum observed iterations (0 for `*`, 1 for at-least-once).

    Returns:
        Original rule_rhs if token-dependent or classification fails.
        rule_rhs with `){m,N}` replacing `)*` if counter-dependent and N found.
        `){N}` if min_observed == N.
    """
    if ")*" not in rule_rhs:
        return rule_rhs

    classification = classify_loop_exit(smt2_content, sym_array_names)
    if classification != "counter":
        return rule_rhs  # token or unknown → keep `*` (correct or conservative)

    bound = extract_loop_bound_from_smt2(smt2_content, sym_array_names)
    if bound is None:
        return rule_rhs  # counter but no bound found → conservative

    if min_observed >= bound:
        replacement = f"{{{bound}}}"
    else:
        replacement = f"{{{min_observed},{bound}}}"
    return rule_rhs.replace(")*", f"){replacement}")


def _get_sym_array_name(nt: str, productions: list[dict]) -> str | None:
    """Infer stub_sym array name for an NT from its callee names.

    For sum (which calls term), the sym array is "term_stub_sym".
    Returns None if no callee can be determined.
    """
    for prod in productions:
        calls = prod.get("calls", [])
        if calls:
            callee = calls[0].split("(")[0]  # strip (self) suffix
            return f"{callee}_stub_sym"
    return None


def refine_grammar_loops(
    grammar_rules: dict[str, str],
    klee_dirs: dict[str, Path],
    productions: dict[str, list[dict]],
    loop_limit: int = 6,
) -> dict[str, str]:
    """Refine all `)*` repetition patterns in assembled grammar rules.

    For each NT with `)*` in its rule:
      1. Count max observed callee calls from productions.
      2. If max_iter >= loop_limit → token-controlled, keep `*`.
      3. If max_iter < loop_limit → load first .smt2 from klee_dir and check.
      4. If counter bound found → replace `)*` with `){m,N}`.

    Args:
        grammar_rules: Dict nt → rule string, e.g. from assemble_grammar.
        klee_dirs: Dict nt → Path to KLEE output directory with .smt2 files.
        productions: Dict nt → list of production dicts from extract_productions.
        loop_limit: KLEE's --loop-limit value (default 6 from run_compositional.sh).

    Returns:
        Dict nt → possibly-refined rule string.
    """
    refined: dict[str, str] = {}
    for nt, rule in grammar_rules.items():
        if ")*" not in rule:
            refined[nt] = rule
            continue

        nt_prods = productions.get(nt, [])
        max_iter = count_max_repetitions(nt_prods)

        if not is_bounded_by_limit(max_iter, loop_limit):
            # max_iter >= loop_limit → KLEE hit the budget → token-dependent
            refined[nt] = rule
            continue

        # max_iter < loop_limit → check SMT2
        klee_dir = klee_dirs.get(nt)
        if klee_dir is None or not Path(klee_dir).exists():
            refined[nt] = rule
            continue

        smt2_files = sorted(Path(klee_dir).glob("*.smt2"))
        if not smt2_files:
            refined[nt] = rule
            continue

        # Use first SMT2 as the representative loop-exit path
        smt2_content = smt2_files[0].read_text()
        sym_array_name = _get_sym_array_name(nt, nt_prods)
        sym_names = [sym_array_name] if sym_array_name else None

        if "::=" in rule:
            nt_label, rhs = rule.split("::=", 1)
            rhs = rhs.strip()
        else:
            nt_label, rhs = "", rule

        refined_rhs = refine_quantifier(rhs, smt2_content, sym_names)
        if nt_label:
            refined[nt] = f"{nt_label.strip()} ::= {refined_rhs}"
        else:
            refined[nt] = refined_rhs

    return refined


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Refine grammar loop quantifiers using KLEE SMT2 constraints"
    )
    parser.add_argument("--nt", help="Nonterminal to analyse (e.g. sum)")
    parser.add_argument("--smt2", help="Path to a loop-exit .smt2 file")
    parser.add_argument(
        "--max-iter", type=int, help="Max observed iterations from replay"
    )
    parser.add_argument(
        "--loop-limit",
        type=int,
        default=6,
        help="KLEE --loop-limit value (default: 6)",
    )
    parser.add_argument(
        "--productions", help="JSON file from extract_productions"
    )
    parser.add_argument(
        "--klee-dir", help="KLEE output directory containing .smt2 files"
    )
    parser.add_argument(
        "--grammar", help="JSON file mapping nt → assembled rule string"
    )
    args = parser.parse_args()

    if args.smt2:
        smt2_content = Path(args.smt2).read_text()

        # If max-iter is at or above the loop limit, we already know it's token
        if args.max_iter is not None and not is_bounded_by_limit(
            args.max_iter, args.loop_limit
        ):
            print(
                f"token (max_iter={args.max_iter} >= loop_limit={args.loop_limit})"
            )
            return 0

        classification = classify_loop_exit(smt2_content)
        bound = (
            extract_loop_bound_from_smt2(smt2_content)
            if classification == "counter"
            else None
        )
        if classification == "token":
            print("token → use *")
        elif classification == "counter" and bound is not None:
            print(f"counter → use {{0,{bound}}}")
        else:
            print(f"{classification} → use * (conservative)")
        return 0

    if args.grammar and args.productions:
        with open(args.grammar) as f:
            grammar_rules = json.load(f)
        with open(args.productions) as f:
            all_prods = json.load(f)

        klee_dirs: dict[str, Path] = {}
        if args.klee_dir and args.nt:
            klee_dirs[args.nt] = Path(args.klee_dir)

        refined = refine_grammar_loops(
            grammar_rules, klee_dirs, all_prods, loop_limit=args.loop_limit
        )
        json.dump(refined, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    parser.error("Provide --smt2, or both --grammar and --productions")
    return 1


if __name__ == "__main__":
    sys.exit(main())
