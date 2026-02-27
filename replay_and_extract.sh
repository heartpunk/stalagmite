#!/usr/bin/env bash
set -euo pipefail

log() { echo "[$(date +%H:%M:%S)] $*"; }
die() { log "ERROR: $*"; exit 1; }

KLEE_OUTPUT_DIR="klee-term-bytes"
REPLAY_MARKERS_FILE="per_test_markers.txt.zst"

log "=== Native replay via libkleeRuntest ==="
log "Replays each .ktest through the real parser, capturing per-test markers."

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -euo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Compiling tiny_symex.c natively with -Dmain=parser_main" &&
gcc -g -O0 \
  -Dmain=parser_main \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  -c tiny_symex.c -o tiny_symex_nomain.o &&

echo "[compile] Compiling constraint_logger.c natively" &&
gcc -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  -c ../__common__/constraint_logger.c -o constraint_logger.o &&

echo "[compile] Compiling common.c natively" &&
gcc -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  -c ../__common__/common.c -o common.o &&

echo "[compile] Compiling term_harness_bytes.c natively" &&
gcc -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  -c term_harness_bytes.c -o term_harness_bytes.o &&

echo "[compile] Compiling klee_replay_stubs.c (klee_warning etc.)" &&
gcc -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  -c ../__common__/klee_replay_stubs.c -o klee_replay_stubs.o &&

echo "[link] Linking against libkleeRuntest + stubs" &&
gcc -g -O0 \
  term_harness_bytes.o \
  tiny_symex_nomain.o \
  constraint_logger.o \
  common.o \
  klee_replay_stubs.o \
  -L/stalagmite/klee/build/lib \
  -lkleeRuntest \
  -o replay &&

echo "[link] Success: ./replay built" &&

export LD_LIBRARY_PATH=/stalagmite/klee/build/lib:${LD_LIBRARY_PATH:-} &&

echo "[replay] Replaying .ktest files..." &&
KTEST_DIR="/stalagmite/data/'"$KLEE_OUTPUT_DIR"'" &&
OUTFILE_ZST="/stalagmite-host/'"$REPLAY_MARKERS_FILE"'" &&
OUTFILE="/tmp/per_test_markers_raw.txt" &&
> "$OUTFILE" &&

TOTAL=$(ls "$KTEST_DIR"/*.ktest 2>/dev/null | wc -l) &&
echo "[replay] Found $TOTAL .ktest files" &&

COUNT=0 &&
VALID=0 &&
for ktest in "$KTEST_DIR"/*.ktest; do
  COUNT=$((COUNT + 1))
  TESTNAME=$(basename "$ktest")

  # Replay: libkleeRuntest reads concrete values from .ktest,
  # klee_warning prints markers to stderr
  MARKERS=$(KTEST_FILE="$ktest" timeout 5 ./replay 2>&1 | grep "\[CONSTRAINT\]" || true)

  if [ -n "$MARKERS" ]; then
    echo "=== $TESTNAME ===" >> "$OUTFILE"
    echo "$MARKERS" >> "$OUTFILE"
    VALID=$((VALID + 1))
  fi

  if [ $((COUNT % 5000)) -eq 0 ]; then
    echo "[replay] Progress: $COUNT / $TOTAL ($VALID with markers)"
  fi
done &&

echo "" &&
echo "[replay] Done: $VALID / $TOTAL tests produced markers" &&
echo "[replay] Output: '"$REPLAY_MARKERS_FILE"'" &&

echo "" &&
echo "[results] Marker label counts:" &&
grep "\[CONSTRAINT\]" "$OUTFILE" | sed "s/.*\[CONSTRAINT\] //" | sed "s/:.*//" | sort | uniq -c | sort -rn &&

echo "" &&
echo "[results] Sample (first 3 tests):" &&
head -30 "$OUTFILE" &&

echo "" &&
echo "[compress] Compressing to .zst..." &&
zstd -q --rm -o "$OUTFILE_ZST" "$OUTFILE" &&
echo "[compress] Done: '"$REPLAY_MARKERS_FILE"'"'

log "=== Done — per-test markers at $REPLAY_MARKERS_FILE ==="
log "Next: run extract_ebnf.py on $REPLAY_MARKERS_FILE"
