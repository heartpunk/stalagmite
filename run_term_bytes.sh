#!/usr/bin/env bash
set -euo pipefail

log() { echo "[$(date +%H:%M:%S)] $*"; }
die() { log "ERROR: $*"; exit 1; }

OUTPUT_DIR="klee-term-bytes"

log "=== Byte-level term() extraction ==="
log "This harness makes input bytes symbolic and runs the real lexer + parser."
log "Expect byte-level constraints (character classes) in the .smt2 output."

sudo docker run --rm --entrypoint /bin/bash \
  -v /home/heartpunk/code/stalagmite:/stalagmite-host \
  -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
  symbolic-grammar-mining -c 'set -euo pipefail; exec 2>&1;
cd /stalagmite-host/subjects/tinyc &&

echo "[compile] Compiling tiny_symex.c with -Dmain=parser_main" &&
clang-11 -emit-llvm -c -g -O0 \
  -Dmain=parser_main \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  tiny_symex.c -o tiny_symex_nomain.bc &&

echo "[compile] Compiling constraint_logger.c" &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/constraint_logger.c -o constraint_logger.bc &&

echo "[compile] Compiling common.c" &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  ../__common__/common.c -o common.bc &&

echo "[compile] Compiling term_harness_bytes.c" &&
clang-11 -emit-llvm -c -g -O0 \
  -I/stalagmite-host/subjects/__common__ \
  -I/stalagmite/klee/include \
  term_harness_bytes.c -o term_harness_bytes.bc &&

echo "[link] Linking all bitcode files" &&
llvm-link -o term_bytes.bc \
  term_harness_bytes.bc \
  tiny_symex_nomain.bc \
  constraint_logger.bc \
  common.bc &&

echo "[klee] Running KLEE on byte-level harness" &&
rm -rf /stalagmite/data/'"$OUTPUT_DIR"' &&
klee --output-dir=/stalagmite/data/'"$OUTPUT_DIR"' \
  --write-smt2s \
  --libc=uclibc \
  --posix-runtime \
  --max-time=120s \
  --recursion-limit=3 \
  --loop-limit=4 \
  --search=bfs \
  term_bytes.bc &&

echo "" &&
echo "========================================" &&
echo "[results] Generated test cases:" &&
find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.ktest" | wc -l &&
echo "[results] Generated SMT2 files:" &&
find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.smt2" | wc -l &&

echo "" &&
echo "[results] Sample test cases (first 10):" &&
for f in $(find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.ktest" | sort | head -10); do
  echo "--- $(basename "$f") ---"
  ktest-tool "$f" 2>/dev/null | head -15
done &&

echo "[results] Constraint log markers:" &&
if [ -f /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt ]; then
  echo "Total constraint markers:"
  grep -c "\[CONSTRAINT\]" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt || echo "0"
  echo ""
  echo "Unique marker labels:"
  grep -oP "\[CONSTRAINT\] \w+" /stalagmite/data/'"$OUTPUT_DIR"'/warnings.txt | sort | uniq -c | sort -rn
else
  echo "No warnings.txt found"
fi &&

echo "" &&
echo "[results] SMT2 file sizes (top 10 largest):" &&
find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.smt2" -exec ls -lhS {} + 2>/dev/null | head -10 &&

echo "" &&
echo "[results] Sample .smt2 files (first 5):" &&
for f in $(find /stalagmite/data/'"$OUTPUT_DIR"' -name "*.smt2" | sort | head -5); do
  echo "=== $(basename "$f") ==="
  cat "$f"
  echo ""
done'

log "=== Done — output at output_timed_tinyc/$OUTPUT_DIR ==="
log "Next: run parse_smt2.py on the .smt2 files to extract terminal classifications."
