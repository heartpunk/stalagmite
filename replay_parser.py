"""
replay_parser.py — Parse compositional replay output into structured data.

Parses the per-NT replay output files produced by replay_compositional.sh.
Each file contains blocks of the form:

    === test000004.ktest ===
    ENTRY:6
    TOKEN:3
    CALL:paren_expr
    KLEE: WARNING: [CONSTRAINT] term_entry: value=6 depth=1
    KLEE: WARNING: term() returned successfully
    EXIT:0

Usage:
    from replay_parser import parse_replay_file, structural_signature
    paths = parse_replay_file(open("replay_compositional_term.txt").read())
    for p in paths:
        print(structural_signature(p), p['success'])
"""

from __future__ import annotations

import re


# --- Regex patterns ---

BLOCK_HEADER_RE = re.compile(r"^=== (.+\.ktest) ===$")
ENTRY_RE = re.compile(r"^ENTRY:(.+)$")
TOKEN_RE = re.compile(r"^TOKEN:(\d+)$")
CALL_RE = re.compile(r"^CALL:(\w+)(?:\((\w+)\))?$")
SYM_RE = re.compile(r"^SYM:(\d+)$")
CONSTRAINT_RE = re.compile(r"\[CONSTRAINT\]\s+(\w+)")
EXIT_RE = re.compile(r"^EXIT:(\d+)$")
SUCCESS_RE = re.compile(r"returned successfully")

# Token enum from tiny_symex.c
# enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR,
#        PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI }
SYM_NAMES = {
    0: "DO_SYM",
    1: "ELSE_SYM",
    2: "IF_SYM",
    3: "WHILE_SYM",
    4: "LBRA",
    5: "RBRA",
    6: "LPAR",
    7: "RPAR",
    8: "PLUS",
    9: "MINUS",
    10: "LESS",
    11: "SEMI",
    12: "EQUAL",
    13: "INT",
    14: "ID",
    15: "EOI",
}

SYM_IDS = {v: k for k, v in SYM_NAMES.items()}


def parse_replay_block(block: str) -> dict:
    """Parse one === testNNNN.ktest === block into structured data.

    Returns dict with keys:
        test_id: str — e.g., "test000004.ktest"
        entry_sym: int | str — entry token value (int for numeric, str for
            literals like "program")
        tokens: list[int] — TOKEN:N values in order of appearance
        calls: list[str] — CALL:func values in order (may include
            "func(self)" for self-recursive stubs)
        syms: list[int] — SYM:N values in order (follow-tokens set by stubs)
        events: list[tuple] — ordered event trace, each element is
            ("ENTRY", value), ("TOKEN", int), ("CALL", str), or ("SYM", int)
        constraints: list[str] — [CONSTRAINT] label names in order
        success: bool — whether "returned successfully" appeared
        exit_code: int | None — EXIT:N value if present
    """
    result = {
        "test_id": None,
        "entry_sym": None,
        "tokens": [],
        "calls": [],
        "syms": [],
        "events": [],
        "constraints": [],
        "success": False,
        "exit_code": None,
    }

    for line in block.strip().splitlines():
        line = line.strip()
        if not line:
            continue

        m = BLOCK_HEADER_RE.match(line)
        if m:
            result["test_id"] = m.group(1)
            continue

        m = ENTRY_RE.match(line)
        if m:
            val = m.group(1)
            try:
                result["entry_sym"] = int(val)
                result["events"].append(("ENTRY", int(val)))
            except ValueError:
                result["entry_sym"] = val
                result["events"].append(("ENTRY", val))
            continue

        m = TOKEN_RE.match(line)
        if m:
            tok = int(m.group(1))
            result["tokens"].append(tok)
            result["events"].append(("TOKEN", tok))
            continue

        m = CALL_RE.match(line)
        if m:
            func = m.group(1)
            qualifier = m.group(2)
            if qualifier:
                call_name = f"{func}({qualifier})"
            else:
                call_name = func
            result["calls"].append(call_name)
            result["events"].append(("CALL", call_name))
            continue

        m = SYM_RE.match(line)
        if m:
            sym_val = int(m.group(1))
            result["syms"].append(sym_val)
            result["events"].append(("SYM", sym_val))
            continue

        if "[CONSTRAINT]" in line:
            m = CONSTRAINT_RE.search(line)
            if m:
                result["constraints"].append(m.group(1))
            continue

        if SUCCESS_RE.search(line):
            result["success"] = True
            continue

        m = EXIT_RE.match(line)
        if m:
            result["exit_code"] = int(m.group(1))
            continue

    return result


def parse_replay_file(text: str) -> list[dict]:
    """Parse a full replay output file into list of test blocks.

    Splits on === testNNNN.ktest === headers and parses each block.
    Returns list of dicts from parse_replay_block.
    """
    blocks = []
    current_lines: list[str] = []

    for line in text.splitlines():
        if BLOCK_HEADER_RE.match(line.strip()):
            if current_lines:
                blocks.append("\n".join(current_lines))
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        blocks.append("\n".join(current_lines))

    parsed = [parse_replay_block(b) for b in blocks if b.strip()]
    return [p for p in parsed if p["test_id"] is not None]


def sym_name(sym_id: int) -> str:
    """Map token enum value to human-readable name."""
    return SYM_NAMES.get(sym_id, f"UNKNOWN({sym_id})")


def structural_signature(path_info: dict) -> tuple:
    """Compute structural signature for grouping equivalent paths.

    Returns (entry_sym, tuple(calls)). Paths with the same signature
    have the same grammar structure — they took the same branch and
    called the same functions in the same order.
    """
    return (path_info["entry_sym"], tuple(path_info["calls"]))


def group_by_signature(paths: list[dict]) -> dict[tuple, list[dict]]:
    """Group successful paths by structural signature.

    Returns dict mapping signature → list of path_info dicts.
    Only includes paths where success=True.
    """
    groups: dict[tuple, list[dict]] = {}
    for p in paths:
        if not p["success"]:
            continue
        sig = structural_signature(p)
        groups.setdefault(sig, []).append(p)
    return groups
