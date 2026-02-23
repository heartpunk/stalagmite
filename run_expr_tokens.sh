#!/usr/bin/env bash
set -eo pipefail

OUTPUT_DIR="klee-expr-tokens"

echo "[$(date +%H:%M:%S)] === KLEE expr() token-level harness ==="

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -eo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Compiling tiny_symex.c with next_sym renamed..." &&
clang-11 -emit-llvm -c -g -O0 \
  -Dmain=parser_main \
  -Dnext_sym=_real_next_sym \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  tiny_symex.c -o tiny_symex_nomain.bc &&

echo "[compile] Compiling constraint_logger.c..." &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/constraint_logger.c -o constraint_logger.bc &&

echo "[compile] Compiling common.c..." &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/common.c -o common.bc &&

echo "[compile] Compiling expr_harness_tokens.c..." &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  expr_harness_tokens.c -o expr_harness_tokens.bc &&

echo "[link] Linking..." &&
llvm-link -o expr_tokens.bc \
  expr_harness_tokens.bc tiny_symex_nomain.bc constraint_logger.bc common.bc &&

echo "[klee] Running with --recursion-limit=10 --loop-limit=10 --max-time=300s --search=nurs:covnew" &&
rm -rf /stalagmite/data/'"$OUTPUT_DIR"' &&
klee --output-dir=/stalagmite/data/'"$OUTPUT_DIR"' \
  --write-smt2s \
  --libc=uclibc \
  --posix-runtime \
  --max-time=300s \
  --max-memory=20480 \
  --recursion-limit=10 \
  --loop-limit=6 \
  --search=nurs:covnew \
  expr_tokens.bc &&

echo "" &&
echo "[results] Test cases:" &&
find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.ktest" | wc -l
'

echo "[$(date +%H:%M:%S)] === KLEE done, starting replay ==="

# Replay: build native binary with same next_sym override
sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -eo pipefail;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Building native replay binary..." &&
gcc -O2 -o replay_expr_tokens \
  -Dmain=parser_main \
  -Dnext_sym=_real_next_sym \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  tiny_symex.c \
  ../__common__/constraint_logger.c \
  ../__common__/common.c \
  expr_harness_tokens.c \
  /stalagmite-host/subjects/tinyc/klee_replay_stubs.c \
  -L/stalagmite/klee/lib -lkleeRuntest &&

echo "[replay] Starting replay..." &&
REPLAY=/stalagmite-host/subjects/tinyc/replay_expr_tokens
KTEST_DIR=/stalagmite/data/'"$OUTPUT_DIR"'
OUTFILE=/stalagmite-host/per_test_markers_expr_tokens.txt
export LD_LIBRARY_PATH=/stalagmite/klee/lib:${LD_LIBRARY_PATH:-}

KTEST_LIST=/tmp/ktest_list.txt
find "$KTEST_DIR" -name "*.ktest" | sort > "$KTEST_LIST"
TOTAL=$(wc -l < "$KTEST_LIST")
echo "Replaying $TOTAL .ktest files..."

> "$OUTFILE"
COUNT=0
WITH_MARKERS=0
while IFS= read -r ktest; do
  COUNT=$((COUNT + 1))
  BASENAME=$(basename "$ktest")
  OUTPUT=$(KTEST_FILE="$ktest" "$REPLAY" 2>&1 || true)
  MARKERS=$(echo "$OUTPUT" | grep "\[CONSTRAINT\]" || true)
  if [ -n "$MARKERS" ]; then
    echo "=== $BASENAME ===" >> "$OUTFILE"
    echo "$MARKERS" >> "$OUTFILE"
    WITH_MARKERS=$((WITH_MARKERS + 1))
  fi
  if [ $((COUNT % 5000)) -eq 0 ]; then
    echo "  ... $COUNT/$TOTAL done ($WITH_MARKERS with markers)"
  fi
done < "$KTEST_LIST"

echo "Done: $COUNT tests replayed, $WITH_MARKERS with markers"
'

echo "[$(date +%H:%M:%S)] === All done ==="
