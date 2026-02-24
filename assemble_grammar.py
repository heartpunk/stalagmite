"""
assemble_grammar.py — Assemble EBNF grammar from per-NT production dicts.

Takes JSON output from extract_productions.py and emits token-enum EBNF.
Discovers grammar structure from replay traces: repetition, optionality,
dispatch (multiple entry tokens), and block patterns.

Usage:
    python assemble_grammar.py productions.json
    python assemble_grammar.py < productions.json
    python assemble_grammar.py --data-dir ./output
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from replay_parser import SYM_NAMES

# Grammar terminal tokens: keywords and punctuation (values 0-12).
# ID=13, INT=14, EOI=15 are NOT grammar terminals for spine purposes —
# they are data values that the NT reads but does not dispatch on structurally.
GRAMMAR_TERMINALS: frozenset[int] = frozenset(range(0, 13))

# Standard NT output order
NT_ORDER = ["term", "sum", "test", "expr", "paren_expr", "statement", "program"]


def is_grammar_terminal(v: object) -> bool:
    """True if token value is a keyword or punctuation (integer 0-12)."""
    return isinstance(v, int) and v in GRAMMAR_TERMINALS


def render_sym(v: int) -> str:
    """Human-readable name for a token enum value."""
    return SYM_NAMES.get(v, f"SYM_{v}")


def _all_structural_patterns(all_event_patterns: list) -> list[list]:
    """Extract structural sequences from all event patterns.

    A structural sequence contains only CALL events (with (self) stripped)
    and grammar-terminal SYM events (values 0-12).
    """
    result = []
    for pattern in all_event_patterns:
        struct: list[tuple] = []
        for ev in pattern:
            ev_type, ev_val = ev[0], ev[1]
            if ev_type == "CALL":
                struct.append(("CALL", str(ev_val).split("(")[0]))
            elif ev_type == "SYM" and is_grammar_terminal(ev_val):
                struct.append(("SYM", int(ev_val)))
        result.append(struct)
    return result


def _trailing_sym_consistent(sym_value: int, struct_patterns: list[list]) -> bool:
    """True if ALL structural patterns end with (SYM, sym_value)."""
    if not struct_patterns:
        return False
    for sp in struct_patterns:
        if not sp or sp[-1] != ("SYM", sym_value):
            return False
    return True


def entry_dispatched(events: list) -> bool:
    """True if the NT's first action after ENTRY is TOKEN.

    Indicates the NT consumed its entry token via next_sym() before
    calling any callee — the entry token is grammar syntax.
    """
    for ev in events:
        ev_type = ev[0]
        if ev_type == "ENTRY":
            continue
        return ev_type == "TOKEN"
    return False


def extract_spine(prod: dict) -> list[tuple]:
    """Extract grammar spine from a production dict.

    The spine contains CALL events and grammar-terminal SYM events that are
    either:
      (a) separators — a grammar-terminal SYM with a CALL following it in
          the structural sequence, OR
      (b) consumed terminals — a grammar-terminal SYM that is consistently
          the last structural element across ALL event patterns for this
          production (meaning the NT always consumes it before returning).

    Self-recursive call suffixes like (self) are stripped.
    """
    events = prod["events"]
    all_patterns = prod.get("all_event_patterns") or [prod["events"]]
    struct_patterns = _all_structural_patterns(all_patterns)

    # Build structural sequence from representative events
    struct: list[tuple] = []
    for ev in events:
        ev_type, ev_val = ev[0], ev[1]
        if ev_type == "CALL":
            struct.append(("CALL", str(ev_val).split("(")[0]))
        elif ev_type == "SYM" and is_grammar_terminal(ev_val):
            struct.append(("SYM", int(ev_val)))

    spine: list[tuple] = []
    for i, ev in enumerate(struct):
        if ev[0] == "CALL":
            spine.append(ev)
        elif ev[0] == "SYM":
            # Include as separator if a CALL follows in the structural sequence
            call_follows = any(
                struct[j][0] == "CALL" for j in range(i + 1, len(struct))
            )
            if call_follows:
                spine.append(ev)
            # Include as consumed terminal if consistently last across all patterns
            elif _trailing_sym_consistent(ev[1], struct_patterns):
                spine.append(ev)

    return spine


def find_repetition(spines: list[list]) -> str | None:
    """Detect sum-style repetition: callee ((sep | sep) callee)*.

    Fires when all spines follow CALL (SYM CALL)* with the same callee,
    and there are 3+ distinct call counts starting from 1.

    Returns EBNF body string or None.
    """
    if len(spines) < 3:
        return None

    callee: str | None = None
    call_counts: set[int] = set()
    separators: set[int] = set()

    for spine in spines:
        calls = [e for e in spine if e[0] == "CALL"]
        syms = [e for e in spine if e[0] == "SYM"]

        if not calls:
            return None

        if callee is None:
            callee = calls[0][1]

        if not all(c[1] == callee for c in calls):
            return None

        call_count = len(calls)
        call_counts.add(call_count)

        # Expect exactly (call_count - 1) separator SYMs
        if len(syms) != call_count - 1:
            return None

        for sym in syms:
            separators.add(sym[1])

    if len(call_counts) < 3 or min(call_counts) != 1:
        return None

    assert callee is not None
    if not separators:
        return f"{callee}*"
    elif len(separators) == 1:
        sep = render_sym(next(iter(separators)))
        return f"{callee} ({sep} {callee})*"
    else:
        seps = " | ".join(render_sym(s) for s in sorted(separators))
        return f"{callee} (({seps}) {callee})*"


def find_block(spines: list[list]) -> tuple[str, str] | None:
    """Detect LBRA block pattern: (callee)* terminal_sym.

    Fires when all spines end with the same grammar-terminal SYM, and the
    bodies (spine minus terminal) are 0+ calls to the same callee, with at
    least one 0-call body.

    Returns (callee, terminal_sym_name) or None.
    """
    if len(spines) < 2:
        return None

    if not all(s and s[-1][0] == "SYM" for s in spines):
        return None

    terminal_sym = spines[0][-1][1]
    if not all(s[-1] == ("SYM", terminal_sym) for s in spines):
        return None

    bodies = [s[:-1] for s in spines]

    if not all(all(e[0] == "CALL" for e in body) for body in bodies):
        return None

    callees: set[str] = set()
    for body in bodies:
        for e in body:
            callees.add(e[1])

    if len(callees) > 1:
        return None

    if not any(len(body) == 0 for body in bodies):
        return None

    callee = callees.pop() if callees else None
    if callee is None:
        return None

    return (callee, render_sym(terminal_sym))


def find_optionality(spines: list[list]) -> tuple[list, list] | None:
    """Detect optionality: shorter spine is a prefix of a longer spine.

    Requires exactly 2 distinct spines (by length).
    Returns (base_spine, optional_part) or None.
    """
    if len(spines) != 2:
        return None

    s1, s2 = list(spines[0]), list(spines[1])
    if len(s1) > len(s2):
        s1, s2 = s2, s1

    if len(s1) >= len(s2):
        return None

    if s2[: len(s1)] != s1:
        return None

    return (s1, s2[len(s1) :])


def _spine_to_str(spine: list) -> str:
    """Render a spine as a space-separated EBNF string."""
    return " ".join(e[1] if e[0] == "CALL" else render_sym(e[1]) for e in spine)


def assemble_entry_group(entry_sym: object, prods: list[dict]) -> str:
    """Assemble EBNF for one group of productions sharing the same entry_sym."""
    spines = [extract_spine(p) for p in prods]
    dispatched = any(entry_dispatched(p["events"]) for p in prods)
    prefix = (
        render_sym(entry_sym) + " "
        if dispatched and isinstance(entry_sym, int)
        else ""
    )

    if len(prods) == 1:
        return (prefix + _spine_to_str(spines[0])).strip()

    # Try sum-style repetition: callee ((sep | sep) callee)*
    rep = find_repetition(spines)
    if rep is not None:
        return (prefix + rep).strip()

    # Try block: prefix callee* terminal
    blk = find_block(spines)
    if blk is not None:
        callee, terminal = blk
        return f"{prefix}{callee}* {terminal}".strip()

    # Try optionality: base (optional_part)?
    opt = find_optionality(spines)
    if opt is not None:
        base_spine, optional_spine = opt
        base_str = _spine_to_str(base_spine)
        opt_str = _spine_to_str(optional_spine)
        return f"{prefix}{base_str} ({opt_str})?".strip()

    # Fallback: separate alternatives (e.g. two unrelated same-entry productions)
    alts = [(prefix + _spine_to_str(s)).strip() for s in spines]
    return " | ".join(alts)


def assemble_nt(nt_name: str, prods: list[dict]) -> str:
    """Assemble EBNF rule for one nonterminal."""
    if not prods:
        return f"{nt_name} ::= ∅"

    # Group by entry_sym
    groups: dict[object, list[dict]] = {}
    for p in prods:
        groups.setdefault(p["entry_sym"], []).append(p)

    if len(groups) == 1:
        entry_sym, group_prods = next(iter(groups.items()))
        rhs = assemble_entry_group(entry_sym, group_prods)
    else:
        # Dispatch NT: multiple entry tokens → alternatives sorted by entry_sym
        alts = []
        for entry_sym in sorted(
            groups.keys(), key=lambda x: x if isinstance(x, int) else 999
        ):
            alts.append(assemble_entry_group(entry_sym, groups[entry_sym]))
        rhs = " | ".join(alts)

    return f"{nt_name} ::= {rhs}"


def assemble_grammar(all_prods: dict[str, list[dict]]) -> str:
    """Assemble complete EBNF grammar from per-NT production dicts.

    NTs are output in NT_ORDER.  The ::= signs are column-aligned.
    """
    rules = []
    for nt in NT_ORDER:
        if nt in all_prods and all_prods[nt]:
            rules.append(assemble_nt(nt, all_prods[nt]))

    if not rules:
        return ""

    max_nt_len = max(line.index(" ::=") for line in rules)
    aligned = []
    for line in rules:
        nt, rest = line.split(" ::= ", 1)
        aligned.append(f"{nt:<{max_nt_len}} ::= {rest}")

    return "\n".join(aligned)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Assemble EBNF grammar from production dicts"
    )
    parser.add_argument(
        "productions_file",
        nargs="?",
        help="JSON file from extract_productions (default: stdin)",
    )
    parser.add_argument(
        "--data-dir",
        help="Directory with replay_compositional_<nt>.txt files (runs full pipeline)",
    )
    args = parser.parse_args()

    if args.data_dir:
        from extract_productions import extract_all_productions

        all_prods = extract_all_productions(args.data_dir)
    elif args.productions_file:
        with open(args.productions_file) as f:
            all_prods = json.load(f)
    else:
        all_prods = json.load(sys.stdin)

    grammar = assemble_grammar(all_prods)
    print(grammar)
    return 0


if __name__ == "__main__":
    sys.exit(main())
