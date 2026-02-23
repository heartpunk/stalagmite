#!/usr/bin/env bash
set -eo pipefail

# Compositional symbolic execution for all tinyc NTs.
# Usage: bash run_compositional.sh <nt|all> [max-time-seconds]
#
# For self-recursive NTs (statement, expr), uses an LLVM opt pass to
# redirect recursive call sites to a stub, rather than llvm-link --override
# (which would replace the entire function we're analyzing).

NT="${1:?Usage: $0 <term|sum|test|expr|paren_expr|statement|program|all> [max-time-seconds]}"
MAX_TIME_SEC="${2:-120}"

TINYC="/stalagmite-host/subjects/tinyc"
TOOLS="/stalagmite-host/tools"
COMMON="/stalagmite-host/subjects/__common__"
DATA="/stalagmite/data"
KLEE_INC="/stalagmite/klee/include"

# --- Build the opt plugin (once) ---
gen_plugin_build() {
    cat <<'ENDSCRIPT'

echo "[plugin] Building redirect_recursion.so"
if [ ! -f /stalagmite-host/tools/redirect_recursion.so ]; then
    clang++-11 -shared -fPIC \
        -o /stalagmite-host/tools/redirect_recursion.so \
        /stalagmite-host/tools/redirect_recursion.cpp \
        $(llvm-config-11 --cxxflags --ldflags --libs core) \
        -fno-rtti
    echo "[plugin] Built successfully"
else
    echo "[plugin] Already built, skipping"
fi

ENDSCRIPT
}

# --- Common compilation steps ---
gen_compile_common() {
    cat <<ENDSCRIPT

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
}

# Generate script for a non-self-recursive NT.
# Args: nt_name stub1 [stub2 ...]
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

    # Compile stubs (--override)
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

ENDSCRIPT

    gen_klee_run "${nt}"
}

# Generate script for a self-recursive NT.
# Args: nt_name self_redirect_spec override_stub1 [override_stub2 ...]
# self_redirect_spec is "func:stub_name" for the opt pass.
gen_self_recursive_nt_script() {
    local nt="$1"; shift
    local self_spec="$1"; shift
    local stubs="$*"

    # Parse self_spec to get stub source name
    local self_func="${self_spec%%:*}"
    local self_stub_name="${self_spec##*:}"
    # The stub source file is named after the original function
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

    # Run opt pass to redirect self-recursion
    cat <<ENDSCRIPT
echo "[opt] Redirecting self-recursive calls: ${self_spec}"
opt-11 -load=${TOOLS}/redirect_recursion.so \\
    -redirect-recursion=${self_spec} \\
    ${TINYC}/tiny_symex_nomain.bc \\
    -o ${TINYC}/tiny_symex_redirected.bc

echo "[compile] Self-stub: stubs/${self_stub_src}.c -> ${self_stub_name}()"
clang-11 -emit-llvm -c -g -O0 \\
    -D${self_func}=${self_stub_name} \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/stubs/${self_stub_src}.c -o ${TINYC}/stubs/${self_stub_src}_self.bc

ENDSCRIPT

    # Compile override stubs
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

echo "[link] Linking (--override for callee stubs, normal link for self-stub)..."
llvm-link ${override_args} \\
    ${TINYC}/harnesses/${nt}_harness.bc \\
    ${TINYC}/tiny_symex_redirected.bc \\
    ${TINYC}/stubs/${self_stub_src}_self.bc \\
    ${TINYC}/constraint_logger.bc \\
    ${TINYC}/common.bc \\
    -o ${TINYC}/${nt}_stubbed.bc

ENDSCRIPT

    gen_klee_run "${nt}"
}

# Generate KLEE run + results summary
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

# --- Build the full inner script ---
inner_script="set -eo pipefail; exec 2>&1; "

# Always build the plugin first (needed for self-recursive NTs)
inner_script+="$(gen_plugin_build)"

case "${NT}" in
    term)       inner_script+="$(gen_nt_script term paren_expr_stub)" ;;
    sum)        inner_script+="$(gen_nt_script sum term_stub)" ;;
    test)       inner_script+="$(gen_nt_script test sum_stub)" ;;
    expr)       inner_script+="$(gen_self_recursive_nt_script expr expr:__self_stub_expr test_stub)" ;;
    paren_expr) inner_script+="$(gen_nt_script paren_expr expr_stub)" ;;
    statement)  inner_script+="$(gen_self_recursive_nt_script statement statement:__self_stub_statement paren_expr_stub expr_stub)" ;;
    program)    inner_script+="$(gen_nt_script program statement_stub)" ;;
    all)
        inner_script+="$(gen_nt_script term paren_expr_stub)"
        inner_script+="$(gen_nt_script sum term_stub)"
        inner_script+="$(gen_nt_script test sum_stub)"
        inner_script+="$(gen_self_recursive_nt_script expr expr:__self_stub_expr test_stub)"
        inner_script+="$(gen_nt_script paren_expr expr_stub)"
        inner_script+="$(gen_self_recursive_nt_script statement statement:__self_stub_statement paren_expr_stub expr_stub)"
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
