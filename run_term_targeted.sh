#!/usr/bin/env bash
set -euo pipefail

log() { echo "[$(date +%H:%M:%S)] $*"; }

log "=== Targeted term() PoC ==="

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -euo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Compiling targeted harness with inline term()" &&
clang-11 -emit-llvm -c -g -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  term_harness.c -o term_harness.bc &&

clang-11 -emit-llvm -c -g -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/constraint_logger.c -o constraint_logger_simple.bc &&

llvm-link -o term_test.bc term_harness.bc constraint_logger_simple.bc &&

echo "[klee] Running KLEE on isolated term() function" &&
rm -rf /stalagmite/data/klee-term-targeted &&
klee --output-dir=/stalagmite/data/klee-term-targeted \
  --write-smt2s \
  --max-time=60s \
  term_test.bc &&

echo "[results] Generated test cases:" &&
ls -1 /stalagmite/data/klee-term-targeted/*.ktest 2>/dev/null | wc -l &&
echo "[results] Generated SMT2 files:" &&
ls -1 /stalagmite/data/klee-term-targeted/*.smt2 2>/dev/null | wc -l &&
echo "[results] Test details:" &&
for f in /stalagmite/data/klee-term-targeted/*.ktest; do
  echo "  $f:"
  ktest-tool "$f" | grep -E "(name:|data:|int :)" | head -10
done &&
echo "[results] Constraint logs:" &&
if [ -f /stalagmite/data/klee-term-targeted/warnings.txt ]; then
  grep "\[CONSTRAINT\]" /stalagmite/data/klee-term-targeted/warnings.txt || echo "(none found)"
else
  echo "No warnings.txt"
fi'

log "=== Done - check output_timed_tinyc/klee-term-targeted ==="
