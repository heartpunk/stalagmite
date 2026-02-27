"""
extract_productions.py — Extract per-NT productions from compositional replay output.

Uses replay_parser.py to parse replay files, groups paths by structural
signature, and converts each group into a production dict suitable for
grammar assembly.

Usage:
    python extract_productions.py replay_compositional_term.txt --nt term
    python extract_productions.py --data-dir ./output  # all NTs
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def _read_text_maybe_zst(path: Path) -> str:
    """Read a text file, transparently decompressing .zst if needed."""
    if path.suffix == ".zst":
        return subprocess.run(
            ["zstd", "-dqc", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout
    return path.read_text()

from replay_parser import (
    group_by_signature,
    parse_replay_file,
    sym_name,
)

ALL_NTS = ["term", "sum", "test", "expr", "paren_expr", "statement", "program"]


def extract_nt_productions(replay_text: str, nt_name: str) -> list[dict]:
    """Extract production tuples from replay output for one nonterminal.

    Each production represents one structural branch of the NT, identified
    by its entry token and callee sequence.  Productions are sorted by
    path count (most common first).

    Args:
        replay_text: Raw text from replay_compositional_<nt>.txt
        nt_name: Name of the nonterminal (e.g., "term")

    Returns:
        List of production dicts with keys:
            nt: str — nonterminal name
            entry_sym: int | str — entry token value
            entry_name: str — human-readable entry token name
            calls: list[str] — callee function names in order
            tokens: list[int] — representative token sequence
            token_names: list[str] — human-readable names for tokens
            path_count: int — number of KLEE paths with this signature
            all_token_sequences: list[list[int]] — all distinct token
                sequences observed (for assembler pattern analysis)
            events: list[tuple] — representative event trace (ordered
                ENTRY/TOKEN/CALL/SYM events)
            all_event_patterns: list[list[tuple]] — all distinct event
                patterns observed
    """
    paths = parse_replay_file(replay_text)
    groups = group_by_signature(paths)

    productions = []
    for sig, paths_in_group in groups.items():
        entry_sym, calls_tuple = sig

        if isinstance(entry_sym, int):
            entry_name = sym_name(entry_sym)
        else:
            entry_name = str(entry_sym)

        # Collect all distinct token sequences and their frequencies
        seq_counts: dict[tuple[int, ...], int] = {}
        for p in paths_in_group:
            seq = tuple(p["tokens"])
            seq_counts[seq] = seq_counts.get(seq, 0) + 1

        # Representative: most common token sequence
        # seq_counts is never empty — group_by_signature only creates groups
        # for successful paths, each of which has a tokens list.
        rep_seq = max(seq_counts, key=seq_counts.get)

        # Collect all distinct event patterns and their frequencies
        event_counts: dict[tuple[tuple, ...], int] = {}
        for p in paths_in_group:
            ev_pattern = tuple(tuple(e) for e in p.get("events", []))
            event_counts[ev_pattern] = event_counts.get(ev_pattern, 0) + 1

        # Representative events: most common event pattern
        rep_events = max(event_counts, key=event_counts.get) if event_counts else ()

        production = {
            "nt": nt_name,
            "entry_sym": entry_sym,
            "entry_name": entry_name,
            "calls": list(calls_tuple),
            "tokens": list(rep_seq),
            "token_names": [sym_name(t) for t in rep_seq],
            "path_count": len(paths_in_group),
            "all_token_sequences": sorted(list(s) for s in seq_counts),
            "events": [list(e) for e in rep_events],
            "all_event_patterns": sorted(
                [list(list(e) for e in pat) for pat in event_counts]
            ),
        }
        productions.append(production)

    productions.sort(key=lambda p: p["path_count"], reverse=True)
    return productions


def extract_all_productions(data_dir: str | Path) -> dict[str, list[dict]]:
    """Extract productions for all NTs from a directory of replay files.

    Looks for files named replay_compositional_<nt>.txt in data_dir.

    Args:
        data_dir: Directory containing replay output files

    Returns:
        Dict mapping NT name -> list of productions
    """
    data_dir = Path(data_dir)
    results = {}
    for nt in ALL_NTS:
        # Try .zst first, fall back to uncompressed
        replay_file = data_dir / f"replay_compositional_{nt}.txt.zst"
        if not replay_file.exists():
            replay_file = data_dir / f"replay_compositional_{nt}.txt"
        if replay_file.exists():
            text = _read_text_maybe_zst(replay_file)
            results[nt] = extract_nt_productions(text, nt)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract productions from compositional replay output"
    )
    parser.add_argument(
        "replay_file",
        nargs="?",
        help="Single replay file (requires --nt)",
    )
    parser.add_argument(
        "--nt",
        help="Nonterminal name (required with single file)",
    )
    parser.add_argument(
        "--data-dir",
        help="Directory with replay_compositional_<nt>.txt files (extracts all)",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Compact JSON output (no indentation)",
    )
    args = parser.parse_args()

    if args.data_dir:
        result = extract_all_productions(args.data_dir)
    elif args.replay_file:
        if not args.nt:
            parser.error("--nt is required when providing a single replay file")
        text = _read_text_maybe_zst(Path(args.replay_file))
        result = {args.nt: extract_nt_productions(text, args.nt)}
    else:
        parser.error("Provide either a replay file or --data-dir")

    indent = None if args.compact else 2
    json.dump(result, sys.stdout, indent=indent)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
