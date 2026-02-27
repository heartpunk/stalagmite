#!/usr/bin/env bash
set -eo pipefail

# Auto-generated compositional symbolic execution script.
# NTs: expr paren_expr program statement sum term test

NT="${1:?Usage: $0 <expr| paren_expr| program| statement| sum| term| test|all> [max-time-seconds]}"
MAX_TIME_SEC="${2:-120}"

SUBJECT="/stalagmite-host/subjects/tinyc/gen"
TOOLS="/stalagmite-host/tools"
COMMON="/stalagmite-host/subjects/__common__"
DATA="/stalagmite/data"
KLEE_INC="/stalagmite/klee/include"

gen_plugin_build() {
    cat <<'ENDSCRIPT'

echo "[plugin] Building redirect_recursion.so"
if [ ! -f /stalagmite-host/tools/redirect_recursion.so ]; then
    clang++-11 -shared -fPIC \
        -o /stalagmite-host/tools/redirect_recursion.so \
        /stalagmite-host/tools/redirect_recursion.cpp \
        $(llvm-config-11 --cxxflags) \
        -fno-rtti
    echo "[plugin] Built successfully"
else
    echo "[plugin] Already built, skipping"
fi

ENDSCRIPT
}

gen_compile_common() {
    cat <<ENDSCRIPT

echo "[compile] tiny_symex.c"
clang-11 -emit-llvm -c -g -O0 \\
    -Dmain=parser_main \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/tiny_symex.c -o ${SUBJECT}/tiny_symex_nomain.bc

echo "[compile] constraint_logger.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/constraint_logger.c -o ${SUBJECT}/constraint_logger.bc

echo "[compile] common.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/common.c -o ${SUBJECT}/common.bc

ENDSCRIPT
}

gen_nt_script() {
    local nt="$1"; shift
    local stubs="$*"

    cat <<ENDSCRIPT

echo ""
echo "============================================================"
echo "[\$(date +%H:%M:%S)] === Compositional symex: ${nt}() ==="
echo "  Stubs (override): ${stubs}"
echo "============================================================"

ENDSCRIPT

    gen_compile_common

    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] Linking with --override..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\
    ${SUBJECT}/tiny_symex_nomain.bc \\
    ${SUBJECT}/constraint_logger.bc \\
    ${SUBJECT}/common.bc \\
    -o ${SUBJECT}/${nt}_stubbed.bc

ENDSCRIPT

    gen_klee_run "${nt}"
}

gen_self_recursive_nt_script() {
    local nt="$1"; shift
    local self_spec="$1"; shift
    local stubs="$*"

    local self_func="${self_spec%%:*}"
    local self_stub_name="${self_spec##*:}"
    local self_stub_src="${self_func}_stub"

    cat <<ENDSCRIPT

echo ""
echo "============================================================"
echo "[\$(date +%H:%M:%S)] === Compositional symex: ${nt}() (self-recursive) ==="
echo "  Self-redirect: ${self_spec}"
echo "  Stubs (override): ${stubs:-none}"
echo "============================================================"

ENDSCRIPT

    gen_compile_common

    cat <<ENDSCRIPT
echo "[opt] Redirecting self-recursive calls: ${self_spec}"
opt-11 -load=${TOOLS}/redirect_recursion.so \\
    -redirect-recursion -rr-spec=${self_spec} \\
    ${SUBJECT}/tiny_symex_nomain.bc \\
    -o ${SUBJECT}/tiny_symex_redirected.bc

echo "[compile] Self-stub: stubs/${self_stub_src}.c -> ${self_stub_name}()"
clang-11 -emit-llvm -c -g -O0 \\
    -D${self_func}=${self_stub_name} \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/stubs/${self_stub_src}.c -o ${SUBJECT}/stubs/${self_stub_src}_self.bc

ENDSCRIPT

    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] Linking (--override for harness+stubs, normal link for self-stub)..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\
    ${SUBJECT}/tiny_symex_redirected.bc \\
    ${SUBJECT}/stubs/${self_stub_src}_self.bc \\
    ${SUBJECT}/constraint_logger.bc \\
    ${SUBJECT}/common.bc \\
    -o ${SUBJECT}/${nt}_stubbed.bc

ENDSCRIPT

    gen_klee_run "${nt}"
}

gen_klee_run() {
    local nt="$1"

    cat <<ENDSCRIPT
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
    ${SUBJECT}/${nt}_stubbed.bc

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

# --- Build the full inner script ---
inner_script="set -eo pipefail; exec 2>&1; "

inner_script+="$(gen_plugin_build)"

case "${NT}" in
    expr) inner_script+="$(gen_self_recursive_nt_script expr expr:__self_stub_expr test_stub)" ;;
    paren_expr) inner_script+="$(gen_nt_script paren_expr expr_stub)" ;;
    program) inner_script+="$(gen_nt_script program statement_stub)" ;;
    statement) inner_script+="$(gen_self_recursive_nt_script statement statement:__self_stub_statement expr_stub paren_expr_stub)" ;;
    sum) inner_script+="$(gen_nt_script sum term_stub)" ;;
    term) inner_script+="$(gen_nt_script term paren_expr_stub)" ;;
    test) inner_script+="$(gen_nt_script test sum_stub)" ;;
    all)
        inner_script+="$(gen_self_recursive_nt_script expr expr:__self_stub_expr test_stub)"
        inner_script+="$(gen_nt_script paren_expr expr_stub)"
        inner_script+="$(gen_nt_script program statement_stub)"
        inner_script+="$(gen_self_recursive_nt_script statement statement:__self_stub_statement expr_stub paren_expr_stub)"
        inner_script+="$(gen_nt_script sum term_stub)"
        inner_script+="$(gen_nt_script term paren_expr_stub)"
        inner_script+="$(gen_nt_script test sum_stub)"
        ;;
    *)
        echo "Unknown NT: ${NT}"
        echo "Usage: $0 <expr| paren_expr| program| statement| sum| term| test|all> [max-time-seconds]"
        exit 1
        ;;
esac

echo "[$(date +%H:%M:%S)] === Compositional Symbolic Execution: ${NT} ==="

sudo docker run --rm --entrypoint /bin/bash \
    -v /home/heartpunk/code/stalagmite:/stalagmite-host \
    -v /home/heartpunk/code/stalagmite/output_timed_tinyc_gen:/stalagmite/data \
    symbolic-grammar-mining -c "${inner_script}"

echo ""
echo "[$(date +%H:%M:%S)] === All done ==="
