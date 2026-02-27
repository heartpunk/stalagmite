#!/usr/bin/env bash
set -eo pipefail

# Compositional native replay for tinyc NTs.
#
# Replays KLEE ktest files through natively-compiled binaries, capturing
# ENTRY, TOKEN, CALL, and CONSTRAINT lines from stderr.
#
# Requires: KLEE output dirs (klee-<nt>-stubbed/) from run_compositional.sh
#
# Usage: bash replay_compositional.sh <nt|all>

NT="${1:?Usage: $0 <term|sum|test|expr|paren_expr|statement|program|all>}"

TINYC="/stalagmite-host/subjects/tinyc"
TOOLS="/stalagmite-host/tools"
COMMON="/stalagmite-host/subjects/__common__"
DATA="/stalagmite/data"
KLEE_INC="/stalagmite/klee/include"
KLEE_LIB="/stalagmite/klee/build/lib"
OUTPUT="/stalagmite-host"

# --- Build the opt plugin (once, for self-recursive NTs) ---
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

# --- Common compilation steps (bitcode) ---
gen_compile_common() {
    cat <<ENDSCRIPT

echo "[compile] tiny_symex.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -Dmain=parser_main \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/tiny_symex.c -o ${TINYC}/tiny_symex_nomain.bc

echo "[compile] constraint_logger.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/constraint_logger.c -o ${TINYC}/constraint_logger.bc

echo "[compile] common.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/common.c -o ${TINYC}/common.bc

echo "[compile] klee_replay_stubs.c -> native .o"
clang-11 -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/klee_replay_stubs.c -o ${TINYC}/klee_replay_stubs.o

ENDSCRIPT
}

# --- Generate replay for a non-self-recursive NT ---
# Args: nt_name stub1 [stub2 ...]
gen_nt_replay() {
    local nt="$1"; shift
    local stubs="$*"

    cat <<ENDSCRIPT

echo ""
echo "============================================================"
echo "[\$(date +%H:%M:%S)] === Replay: ${nt}() ==="
echo "  Stubs (override): ${stubs}"
echo "============================================================"

ENDSCRIPT

    # Compile stubs to bitcode
    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/stubs/${stub}.c -o ${TINYC}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${TINYC}/stubs/${stub}.bc"
    done

    # Compile harness to bitcode
    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/harnesses/${nt}_harness.c -o ${TINYC}/harnesses/${nt}_harness.bc

echo "[link] llvm-link with --override..."
llvm-link ${override_args} --override=${TINYC}/harnesses/${nt}_harness.bc \\
    ${TINYC}/tiny_symex_nomain.bc \\
    ${TINYC}/constraint_logger.bc \\
    ${TINYC}/common.bc \\
    -o ${TINYC}/${nt}_stubbed.bc

echo "[native] Compiling to native replay binary..."
clang-11 ${TINYC}/${nt}_stubbed.bc ${TINYC}/klee_replay_stubs.o \\
    -L${KLEE_LIB} -lkleeRuntest \\
    -o ${TINYC}/${nt}_replay

ENDSCRIPT

    gen_replay_loop "${nt}"
}

# --- Generate replay for a self-recursive NT ---
# Args: nt_name self_redirect_spec override_stub1 [override_stub2 ...]
gen_self_recursive_nt_replay() {
    local nt="$1"; shift
    local self_spec="$1"; shift
    local stubs="$*"

    local self_func="${self_spec%%:*}"
    local self_stub_name="${self_spec##*:}"
    local self_stub_src="${self_func}_stub"

    cat <<ENDSCRIPT

echo ""
echo "============================================================"
echo "[\$(date +%H:%M:%S)] === Replay: ${nt}() (self-recursive) ==="
echo "  Self-redirect: ${self_spec}"
echo "  Stubs (override): ${stubs:-none}"
echo "============================================================"

ENDSCRIPT

    # Apply opt pass to redirect self-recursion
    cat <<ENDSCRIPT
echo "[opt] Redirecting self-recursive calls: ${self_spec}"
opt-11 -load=${TOOLS}/redirect_recursion.so \\
    -redirect-recursion -rr-spec=${self_spec} \\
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
echo "[compile] stubs/${stub}.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/stubs/${stub}.c -o ${TINYC}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${TINYC}/stubs/${stub}.bc"
    done

    # Compile harness + link
    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${TINYC}/harnesses/${nt}_harness.c -o ${TINYC}/harnesses/${nt}_harness.bc

echo "[link] llvm-link (--override for harness+stubs, normal for self-stub)..."
llvm-link ${override_args} --override=${TINYC}/harnesses/${nt}_harness.bc \\
    ${TINYC}/tiny_symex_redirected.bc \\
    ${TINYC}/stubs/${self_stub_src}_self.bc \\
    ${TINYC}/constraint_logger.bc \\
    ${TINYC}/common.bc \\
    -o ${TINYC}/${nt}_stubbed.bc

echo "[native] Compiling to native replay binary..."
clang-11 ${TINYC}/${nt}_stubbed.bc ${TINYC}/klee_replay_stubs.o \\
    -L${KLEE_LIB} -lkleeRuntest \\
    -o ${TINYC}/${nt}_replay

ENDSCRIPT

    gen_replay_loop "${nt}"
}

# --- Generate the ktest replay loop for one NT ---
gen_replay_loop() {
    local nt="$1"

    cat <<ENDSCRIPT

export LD_LIBRARY_PATH=${KLEE_LIB}:\${LD_LIBRARY_PATH:-}

KTEST_DIR="${DATA}/klee-${nt}-stubbed"
OUTFILE="${OUTPUT}/replay_compositional_${nt}.txt.zst"

if [ ! -d "\$KTEST_DIR" ]; then
    echo "[replay] ERROR: \$KTEST_DIR does not exist. Run run_compositional.sh first."
    exit 1
fi

# Stream through zstd for ~99% compression on repetitive trace data
ZSTD_PID=""
FIFO="/tmp/${nt}_replay_fifo"
rm -f "\$FIFO"
mkfifo "\$FIFO"
zstd -q -o "\$OUTFILE" < "\$FIFO" &
ZSTD_PID=\$!
exec 3>"\$FIFO"

# Use find+sort for ARG_MAX safety (handles large test directories)
find "\$KTEST_DIR" -name "*.ktest" -type f | sort > /tmp/${nt}_ktests.txt
TOTAL=\$(wc -l < /tmp/${nt}_ktests.txt)
echo "[replay] Found \$TOTAL .ktest files for ${nt}"

COUNT=0
SUCCESS=0
FAIL=0
ERROR=0

while IFS= read -r ktest; do
    COUNT=\$((COUNT + 1))
    TESTNAME=\$(basename "\$ktest")

    # Replay: libkleeRuntest feeds ktest values into klee_make_symbolic buffers.
    # Stubs log CALL:func, harness logs ENTRY:N and TOKEN:N to stderr.
    # klee_warning (via klee_replay_stubs.c) logs [CONSTRAINT] markers to stderr.
    EXIT_CODE=0
    OUTPUT_BLOCK=\$(KTEST_FILE="\$ktest" timeout 5 ${TINYC}/${nt}_replay 2>&1) || EXIT_CODE=\$?

    echo "=== \$TESTNAME ===" >&3
    if [ -n "\$OUTPUT_BLOCK" ]; then
        echo "\$OUTPUT_BLOCK" >&3
    fi
    echo "EXIT:\$EXIT_CODE" >&3

    if echo "\$OUTPUT_BLOCK" | grep -q "returned successfully"; then
        SUCCESS=\$((SUCCESS + 1))
    elif [ \$EXIT_CODE -ne 0 ]; then
        ERROR=\$((ERROR + 1))
    else
        FAIL=\$((FAIL + 1))
    fi

    if [ \$((COUNT % 50)) -eq 0 ]; then
        echo "[replay] Progress: \$COUNT / \$TOTAL (\$SUCCESS ok, \$FAIL fail, \$ERROR error)"
    fi
done < /tmp/${nt}_ktests.txt

rm -f /tmp/${nt}_ktests.txt

# Close the write fd and wait for zstd to finish
exec 3>&-
wait \$ZSTD_PID
rm -f "\$FIFO"

echo ""
echo "[replay] === ${nt}() ==="
echo "[replay] Total: \$TOTAL | Success: \$SUCCESS | Fail: \$FAIL | Error: \$ERROR"
echo "[replay] Output: replay_compositional_${nt}.txt.zst"

ENDSCRIPT
}

# --- Build the full inner script ---
inner_script="set -eo pipefail; exec 2>&1; "

inner_script+="$(gen_plugin_build)"
inner_script+="$(gen_compile_common)"

case "${NT}" in
    term)       inner_script+="$(gen_nt_replay term paren_expr_stub)" ;;
    sum)        inner_script+="$(gen_nt_replay sum term_stub)" ;;
    test)       inner_script+="$(gen_nt_replay test sum_stub)" ;;
    expr)       inner_script+="$(gen_self_recursive_nt_replay expr expr:__self_stub_expr test_stub)" ;;
    paren_expr) inner_script+="$(gen_nt_replay paren_expr expr_stub)" ;;
    statement)  inner_script+="$(gen_self_recursive_nt_replay statement statement:__self_stub_statement paren_expr_stub expr_stub)" ;;
    program)    inner_script+="$(gen_nt_replay program statement_stub)" ;;
    all)
        inner_script+="$(gen_nt_replay term paren_expr_stub)"
        inner_script+="$(gen_nt_replay sum term_stub)"
        inner_script+="$(gen_nt_replay test sum_stub)"
        inner_script+="$(gen_self_recursive_nt_replay expr expr:__self_stub_expr test_stub)"
        inner_script+="$(gen_nt_replay paren_expr expr_stub)"
        inner_script+="$(gen_self_recursive_nt_replay statement statement:__self_stub_statement paren_expr_stub expr_stub)"
        inner_script+="$(gen_nt_replay program statement_stub)"
        ;;
    *)
        echo "Unknown NT: ${NT}"
        echo "Usage: $0 <term|sum|test|expr|paren_expr|statement|program|all>"
        exit 1
        ;;
esac

echo "[$(date +%H:%M:%S)] === Compositional Replay: ${NT} ==="

sudo docker run --rm --entrypoint /bin/bash \
    -v /home/heartpunk/code/stalagmite:/stalagmite-host \
    -v /home/heartpunk/code/stalagmite/output_timed_tinyc:/stalagmite/data \
    symbolic-grammar-mining -c "${inner_script}"

echo ""
echo "[$(date +%H:%M:%S)] === Replay complete ==="
