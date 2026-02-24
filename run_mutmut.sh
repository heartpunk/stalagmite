#!/bin/bash
# Wrapper for mutmut with OOM prevention and Unicode filtering
#
# Usage:
#   ./run_mutmut.sh [module]
#   ./run_mutmut.sh replay_parser
#
# Avoids:
# - OOM crash (SIGKILL) by limiting parallelism (-n 4 in pyproject.toml)
# - Unicode/JSON API errors by filtering output to safe ASCII

set -e

MODULE="${1:-.}"
LOGFILE="mutmut-run-$(date +%s).log"

echo "Running mutmut on $MODULE → $LOGFILE"
echo "Filtering output to safe ASCII (emoji→labels, ANSI stripped, non-ASCII dropped)"
echo ""

cd "$(dirname "$0")"

# Clean stale mutmut state for a fresh run
rm -rf mutants/ mutmut-stats.json

# Run mutmut, pipe through Unicode filter, save full log
uv run mutmut run --max-children 4 2>&1 | perl -CSDA -pe '
  BEGIN{$|=1}
  s/\r/\n/g;                             # Convert \r redraws to newlines
  s/\e\[[0-9;?]*[ -\/]*[@-~]//g;         # Strip ANSI color/cursor codes
  s/\e\][^\a]*(?:\a|\e\\)//g;            # Strip OSC escape sequences
  s/⠹\s*/[PROG] /g;                      # Emoji: braille spinner → label
  s/🎉\s*/[OK] /g;                       # Emoji: party popper → label
  s/🫥\s*/[SKIP] /g;                     # Emoji: anxious face → label
  s/⏰\s*/[TIMEOUT] /g;                  # Emoji: alarm → label
  s/🤔\s*/[SUSPECT] /g;                  # Emoji: thinking → label
  s/🙁\s*/[FAIL] /g;                     # Emoji: frown → label
  s/🔇\s*/[MUTED] /g;                    # Emoji: muted speaker → label
  s/🧙\s*/[WIZARD] /g;                   # Emoji: mage → label
  s/[^\x09\x0A\x20-\x7E]+//g;            # Drop all non-ASCII except tab/newline
' | tee "$LOGFILE"

echo ""
echo "Full log saved to: $LOGFILE"
