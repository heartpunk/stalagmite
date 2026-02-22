#!/usr/bin/env bash
set -euo pipefail

log() { echo "[$(date +%H:%M:%S)] $*"; }
die() { log "ERROR: $*"; exit 1; }

log "=== term() PoC - KLEE constraint extraction ==="

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -euo pipefail; exec 2>&1;
echo "[sync] Syncing local changes into container" &&
rsync -a /stalagmite-host/subjects/ /stalagmite/subjects/ &&
cd /stalagmite/subjects/tinyc &&

echo "[compile] Compiling instrumented code with constraint logger" &&
clang-11 -emit-llvm -c -g -I/stalagmite/subjects/__common__ \
  tiny_symex.c \
  ../__common__/common.c \
  ../__common__/constraint_logger.c \
  -o tinyc_instrumented.bc &&

echo "[klee] Running KLEE with --write-smt2s" &&
rm -rf /stalagmite/data/klee-term-poc &&
klee --output-dir=/stalagmite/data/klee-term-poc \
  --write-smt2s \
  --posix-runtime \
  --libc=uclibc \
  --max-time=120s \
  tinyc_instrumented.bc &&

echo "[results] Generated test cases:" &&
ls -1 /stalagmite/data/klee-term-poc/*.ktest 2>/dev/null | wc -l &&
echo "[results] Generated SMT2 files:" &&
ls -1 /stalagmite/data/klee-term-poc/*.smt2 2>/dev/null | wc -l &&
echo "[results] First few files:" &&
ls -lh /stalagmite/data/klee-term-poc/ | head -20 &&
echo "[results] Checking for constraint logs in warnings:" &&
if [ -f /stalagmite/data/klee-term-poc/warnings.txt ]; then
  grep -c "\[CONSTRAINT\]" /stalagmite/data/klee-term-poc/warnings.txt || echo "No constraint markers found"
  echo "Sample constraint logs:" &&
  grep "\[CONSTRAINT\]" /stalagmite/data/klee-term-poc/warnings.txt | head -10 || echo "(none)"
else
  echo "No warnings.txt found"
fi'

log "=== Check output at output_timed_tinyc/klee-term-poc ==="
