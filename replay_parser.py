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

import subprocess
from pathlib import Path

from lark import Lark, Transformer


def read_text_maybe_zst(path: Path) -> str:
    """Read a text file, transparently decompressing .zst if needed."""
    if path.suffix == ".zst":
        return subprocess.run(
            ["zstd", "-dqc", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout
    return path.read_text()


# --- Lark grammar for replay blocks ---

REPLAY_BLOCK_GRAMMAR = r"""
    start: header? entry? _item*

    header: BLOCK_HEADER
    entry: ENTRY_LINE
    _item: token | call | sym | constraint | success | exit
    token: TOKEN_LINE
    call: CALL_LINE
    sym: SYM_LINE
    constraint: CONSTRAINT_LINE
    success: SUCCESS_LINE
    exit: EXIT_LINE

    BLOCK_HEADER: /=== .+\.ktest ===/
    ENTRY_LINE: /ENTRY:\S+/
    TOKEN_LINE: /TOKEN:\d+/
    CALL_LINE: /CALL:\w+(\(\w+\))?/
    SYM_LINE: /SYM:\d+/
    CONSTRAINT_LINE: /KLEE:[^\n]*\[CONSTRAINT\][ \t]+\w+[^\n]*/
    SUCCESS_LINE: /KLEE:[^\n]*returned successfully[^\n]*/
    EXIT_LINE: /EXIT:\d+/

    %ignore NEWLINE
    %ignore NOISE_LINE
    NEWLINE: /\n/
    NOISE_LINE.-1: /[^\n]+/
"""

_parser = Lark(REPLAY_BLOCK_GRAMMAR, parser="lalr", start="start")


def _empty_result() -> dict:
    """Return a default empty result dict."""
    return {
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


class ReplayBlockTransformer(Transformer):
    """Transform a parsed replay block tree into a structured dict."""

    def header(self, items):
        text = str(items[0])
        return ("header", text[4:-4])

    def entry(self, items):
        text = str(items[0])
        val_str = text[6:]
        try:
            return ("entry", int(val_str))
        except ValueError:
            return ("entry", val_str)

    def token(self, items):
        return ("token", int(str(items[0])[6:]))

    def call(self, items):
        return ("call", str(items[0])[5:])

    def sym(self, items):
        return ("sym", int(str(items[0])[4:]))

    def constraint(self, items):
        text = str(items[0])
        tag = "[CONSTRAINT]"
        idx = text.index(tag)
        pos = idx + len(tag)
        while pos < len(text) and text[pos] in " \t":
            pos += 1
        start = pos
        while pos < len(text) and (text[pos].isalnum() or text[pos] == "_"):
            pos += 1
        return ("constraint", text[start:pos])

    def success(self, items):
        return ("success", True)

    def exit(self, items):
        return ("exit", int(str(items[0])[5:]))

    def start(self, items):
        result = _empty_result()
        exit_seen = False
        for tagged in items:
            tag, val = tagged
            if tag == "header":
                result["test_id"] = val
                continue
            if exit_seen:
                continue
            if tag == "entry":
                result["entry_sym"] = val
                result["events"].append(("ENTRY", val))
            elif tag == "token":
                result["tokens"].append(val)
                result["events"].append(("TOKEN", val))
            elif tag == "call":
                result["calls"].append(val)
                result["events"].append(("CALL", val))
            elif tag == "sym":
                result["syms"].append(val)
                result["events"].append(("SYM", val))
            elif tag == "constraint":
                result["constraints"].append(val)
            elif tag == "success":
                result["success"] = val
            elif tag == "exit":
                result["exit_code"] = val
                exit_seen = True
        return result


_transformer = ReplayBlockTransformer()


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


def _is_block_header(line: str) -> bool:
    """Check if a line is a block header."""
    s = line.strip()
    return s.startswith("=== ") and s.endswith(".ktest ===")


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
    if not block or not block.strip():
        return _empty_result()
    try:
        cleaned = "\n".join(line.strip() for line in block.splitlines())
        tree = _parser.parse(cleaned)
        return _transformer.transform(tree)
    except Exception:
        # Fallback for malformed blocks — extract at least the test_id
        result = _empty_result()
        for line in block.strip().splitlines():
            s = line.strip()
            if _is_block_header(s):
                result["test_id"] = s[4:-4]
                break
        return result


def parse_replay_file(text: str) -> list[dict]:
    """Parse a full replay output file into list of test blocks.

    Splits on === testNNNN.ktest === headers and parses each block.
    Returns list of dicts from parse_replay_block.
    """
    blocks = []
    current_lines: list[str] = []

    for line in text.splitlines():
        if _is_block_header(line):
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
