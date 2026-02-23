#!/usr/bin/env bash
set -eo pipefail

OUTPUT_DIR="klee-expr-tokens-assign"

echo "[$(date +%H:%M:%S)] === KLEE expr() assign-targeted harness (DFS) ==="

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -eo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Compiling..." &&
clang-11 -emit-llvm -c -g -O0 \
  -Dmain=parser_main \
  -Dnext_sym=_real_next_sym \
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
  expr_harness_tokens_assign.c -o expr_harness_tokens_assign.bc &&

echo "[link] Linking..." &&
llvm-link -o expr_tokens_assign.bc \
  expr_harness_tokens_assign.bc tiny_symex_nomain.bc constraint_logger.bc common.bc &&

echo "[klee] Running DFS --recursion-limit=10 --loop-limit=6 --max-time=120s" &&
rm -rf /stalagmite/data/'"$OUTPUT_DIR"' &&
klee --output-dir=/stalagmite/data/'"$OUTPUT_DIR"' \
  --write-smt2s \
  --libc=uclibc \
  --posix-runtime \
  --max-time=120s \
  --max-memory=20480 \
  --recursion-limit=10 \
  --loop-limit=6 \
  --search=dfs \
  expr_tokens_assign.bc &&

echo "" &&
echo "[results] Test cases:" &&
find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.ktest" | wc -l
'

echo "[$(date +%H:%M:%S)] === KLEE done ==="

# Quick marker check directly from warnings.txt
sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c '
echo "=== Marker summary ===";
grep -oP "\[CONSTRAINT\] \w+" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt 2>/dev/null | sort | uniq -c | sort -rn | head -20;
echo "=== ASSIGN hits ===";
grep "ASSIGN" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt | head -5
'

echo "[$(date +%H:%M:%S)] === Done ==="
