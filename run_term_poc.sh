#!/usr/bin/env bash
set -euo pipefail

log() { echo "[$(date +%H:%M:%S)] $*"; }
die() { log "ERROR: $*"; exit 1; }

log "=== term() PoC - KLEE constraint extraction ==="

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -euo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Building with Makefile" &&
make clean && make &&

echo "[klee] Running KLEE with --write-smt2s and --entry-point=kw_ep" &&
rm -rf /stalagmite/data/klee-term-poc &&
klee --output-dir=/stalagmite/data/klee-term-poc \
  --write-smt2s \
  --posix-runtime \
  --libc=uclibc \
  --entry-point=kw_ep \
  --max-time=120s \
  combined.bc 50 &&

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
