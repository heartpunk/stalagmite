#!/usr/bin/env bash
set -eo pipefail

OUTPUT_DIR="klee-expr-stubbed"

echo "[$(date +%H:%M:%S)] === KLEE expr() with test() stubbed via --override ==="

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -eo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] tiny_symex.c (next_sym renamed, test kept)" &&
clang-11 -emit-llvm -c -g -O0 \
  -Dmain=parser_main \
  -Dnext_sym=_real_next_sym \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  tiny_symex.c -o tiny_symex_nomain.bc &&

echo "[compile] constraint_logger.c" &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/constraint_logger.c -o constraint_logger.bc &&

echo "[compile] common.c" &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/common.c -o common.bc &&

echo "[compile] test_stub.c" &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  test_stub.c -o test_stub.bc &&

echo "[compile] expr_harness_stubbed.c" &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  expr_harness_stubbed.c -o expr_harness_stubbed.bc &&

echo "[link] Linking with --override for test_stub..." &&
llvm-link --override=test_stub.bc \
  expr_harness_stubbed.bc tiny_symex_nomain.bc constraint_logger.bc common.bc \
  -o expr_stubbed.bc &&

echo "[klee] Running DFS --recursion-limit=10 --loop-limit=6 --max-time=120s" &&
rm -rf /stalagmite/data/'"$OUTPUT_DIR"' &&
klee --output-dir=/stalagmite/data/'"$OUTPUT_DIR"' \
  --write-smt2s \
  --libc=uclibc \
  --posix-runtime \
  --max-time=120s \
  --max-memory=8192 \
  --recursion-limit=10 \
  --loop-limit=6 \
  --search=random-path \
  expr_stubbed.bc &&

echo "" &&
echo "[results] Test cases:" &&
find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.ktest" | wc -l &&

echo "" &&
echo "[results] Marker summary:" &&
grep -oP "\[CONSTRAINT\] \w+" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt 2>/dev/null | sort | uniq -c | sort -rn | head -20 &&

echo "" &&
echo "[results] ASSIGN hits:" &&
grep "ASSIGN" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt | head -5 &&

echo "" &&
echo "[results] expr_exit hits:" &&
grep "expr_exit" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt | head -5 &&

echo "" &&
echo "[results] returned successfully:" &&
grep -c "returned successfully" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt
'

echo "[$(date +%H:%M:%S)] === Done ==="
