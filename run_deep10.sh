#!/usr/bin/env bash
set -eo pipefail

OUTPUT_DIR="klee-expr-covnew"

echo "[$(date +%H:%M:%S)] === KLEE expr() harness, recursion-limit=10, search=nurs:covnew ==="

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -eo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Compiling..." &&
clang-11 -emit-llvm -c -g -O0 \
  -Dmain=parser_main \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  tiny_symex.c -o tiny_symex_nomain.bc &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/constraint_logger.c -o constraint_logger.bc &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/common.c -o common.bc &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  expr_harness_bytes.c -o expr_harness_bytes.bc &&
llvm-link -o expr_bytes.bc \
  expr_harness_bytes.bc tiny_symex_nomain.bc constraint_logger.bc common.bc &&

echo "[klee] Running with --recursion-limit=10 --loop-limit=10 --max-time=300s --search=nurs:covnew" &&
rm -rf /stalagmite/data/'"$OUTPUT_DIR"' &&
klee --output-dir=/stalagmite/data/'"$OUTPUT_DIR"' \
  --write-smt2s \
  --libc=uclibc \
  --posix-runtime \
  --max-time=300s \
  --recursion-limit=10 \
  --loop-limit=10 \
  --search=nurs:covnew \
  expr_bytes.bc &&

echo "" &&
echo "[results] Test cases:" &&
find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.ktest" | wc -l
'

echo "[$(date +%H:%M:%S)] === KLEE done, starting replay ==="

# Need to rebuild replay binary for expr harness too
sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -eo pipefail;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Building native replay binary for expr harness..." &&
gcc -O2 -o replay_expr \
  -Dmain=parser_main \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  tiny_symex.c \
  ../__common__/constraint_logger.c \
  ../__common__/common.c \
  expr_harness_bytes.c \
  /stalagmite-host/subjects/tinyc/klee_replay_stubs.c \
  -L/stalagmite/klee/lib -lkleeRuntest &&

echo "[replay] Starting replay..." &&
REPLAY=/stalagmite-host/subjects/tinyc/replay_expr
KTEST_DIR=/stalagmite/data/'"$OUTPUT_DIR"'
OUTFILE=/stalagmite-host/per_test_markers_expr.txt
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
