#!/usr/bin/env bash
set -eo pipefail

# Compositional symbolic execution for all tinyc NTs.
# Usage: bash run_compositional.sh <nt|all> [max-time-seconds]
#
# Examples:
#   bash run_compositional.sh term
#   bash run_compositional.sh all
#   bash run_compositional.sh statement 300

NT="${1:?Usage: $0 <term|sum|test|expr|paren_expr|statement|program|all> [max-time-seconds]}"
MAX_TIME_SEC="${2:-120}"

TINYC="/stalagmite-host/subjects/tinyc"
COMMON="/stalagmite-host/subjects/__common__"
DATA="/stalagmite/data"
KLEE_INC="/stalagmite/klee/include"

# Generate the inner Docker script for one NT.
# Args: nt_name stub1 [stub2 ...] -- (stubs separated by spaces)
gen_nt_script() {
    local nt="$1"; shift
    local stubs="$*"

    cat <<ENDSCRIPT

echo ""
echo "============================================================"
echo "[\$(date +%H:%M:%S)] === Compositional symex: ${nt}() ==="
echo "  Stubs: ${stubs}"
echo "============================================================"

echo "[compile] tiny_symex.c"
clang-11 -emit-llvm -c -g -O0 \\
    -Dmain=parser_main -Dnext_sym=_real_next_sym \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/tiny_symex.c -o ${TINYC}/tiny_symex_nomain.bc

echo "[compile] constraint_logger.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/constraint_logger.c -o ${TINYC}/constraint_logger.bc

echo "[compile] common.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/common.c -o ${TINYC}/common.bc

ENDSCRIPT

    # Compile each stub
    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/stubs/${stub}.c -o ${TINYC}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${TINYC}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/harnesses/${nt}_harness.c -o ${TINYC}/harnesses/${nt}_harness.bc

echo "[link] Linking with --override..."
llvm-link ${override_args} \\
    ${TINYC}/harnesses/${nt}_harness.bc \\
    ${TINYC}/tiny_symex_nomain.bc \\
    ${TINYC}/constraint_logger.bc \\
    ${TINYC}/common.bc \\
    -o ${TINYC}/${nt}_stubbed.bc

echo "[klee] Running --search=random-path --recursion-limit=10 --loop-limit=6 --max-time=${MAX_TIME_SEC}s"
rm -rf ${DATA}/klee-${nt}-stubbed
klee --output-dir=${DATA}/klee-${nt}-stubbed \\
    --write-smt2s \\
    --libc=uclibc \\
    --posix-runtime \\
    --max-time=${MAX_TIME_SEC}s \\
    --max-memory=8192 \\
    --recursion-limit=10 \\
    --loop-limit=6 \\
    --search=random-path \\
    ${TINYC}/${nt}_stubbed.bc

echo ""
echo "[results] === ${nt}() ==="
echo "[results] Test cases:"
find ${DATA}/klee-${nt}-stubbed -name "*.ktest" | wc -l

echo ""
echo "[results] Marker summary:"
grep -oP "\\[CONSTRAINT\\] \\w+" ${DATA}/klee-${nt}-stubbed/warnings.txt 2>/dev/null \\
    | sort | uniq -c | sort -rn | head -30 || echo "(no markers)"

echo ""
echo "[results] returned successfully:"
grep -c "returned successfully" ${DATA}/klee-${nt}-stubbed/warnings.txt 2>/dev/null || echo "0"
echo "[\$(date +%H:%M:%S)] === ${nt}() done ==="

ENDSCRIPT
}

# Build the full inner script
inner_script="set -eo pipefail; exec 2>&1; "

case "${NT}" in
    term)       inner_script+="$(gen_nt_script term paren_expr_stub)" ;;
    sum)        inner_script+="$(gen_nt_script sum term_stub)" ;;
    test)       inner_script+="$(gen_nt_script test sum_stub)" ;;
    expr)       inner_script+="$(gen_nt_script expr test_stub)" ;;
    paren_expr) inner_script+="$(gen_nt_script paren_expr expr_stub)" ;;
    statement)  inner_script+="$(gen_nt_script statement paren_expr_stub expr_stub statement_stub)" ;;
    program)    inner_script+="$(gen_nt_script program statement_stub)" ;;
    all)
        inner_script+="$(gen_nt_script term paren_expr_stub)"
        inner_script+="$(gen_nt_script sum term_stub)"
        inner_script+="$(gen_nt_script test sum_stub)"
        inner_script+="$(gen_nt_script expr test_stub)"
        inner_script+="$(gen_nt_script paren_expr expr_stub)"
        inner_script+="$(gen_nt_script statement paren_expr_stub expr_stub statement_stub)"
        inner_script+="$(gen_nt_script program statement_stub)"
        ;;
    *)
        echo "Unknown NT: ${NT}"
        echo "Usage: $0 <term|sum|test|expr|paren_expr|statement|program|all> [max-time-seconds]"
        exit 1
        ;;
esac

echo "[$(date +%H:%M:%S)] === Compositional Symbolic Execution: ${NT} ==="

sudo docker run --rm --entrypoint /bin/bash \
    -v /home/heartpunk/code/stalagmite:/stalagmite-host \
    -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
    symbolic-grammar-mining -c "${inner_script}"

echo ""
echo "[$(date +%H:%M:%S)] === All done ==="
