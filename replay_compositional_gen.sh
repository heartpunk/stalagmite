#!/usr/bin/env bash
set -eo pipefail

# Auto-generated compositional native replay script.
# NTs: expr paren_expr program statement sum term test

NT="${1:?Usage: $0 <expr| paren_expr| program| statement| sum| term| test|all>}"

SUBJECT="/stalagmite-host/subjects/tinyc/gen"
TOOLS="/stalagmite-host/tools"
COMMON="/stalagmite-host/subjects/__common__"
DATA="/stalagmite/data"
KLEE_INC="/stalagmite/klee/include"
KLEE_LIB="/stalagmite/klee/build/lib"
OUTPUT="/stalagmite-host/output_timed_tinyc_gen"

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

echo "[compile] tiny_symex.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -Dmain=parser_main \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/tiny_symex.c -o ${SUBJECT}/tiny_symex_nomain.bc

echo "[compile] constraint_logger.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/constraint_logger.c -o ${SUBJECT}/constraint_logger.bc

echo "[compile] common.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/common.c -o ${SUBJECT}/common.bc

echo "[compile] klee_replay_stubs.c -> native .o"
clang-11 -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${COMMON}/klee_replay_stubs.c -o ${SUBJECT}/klee_replay_stubs.o

ENDSCRIPT
}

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

    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] llvm-link with --override..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\
    ${SUBJECT}/tiny_symex_nomain.bc \\
    ${SUBJECT}/constraint_logger.bc \\
    ${SUBJECT}/common.bc \\
    -o ${SUBJECT}/${nt}_stubbed.bc

echo "[native] Compiling to native replay binary..."
clang-11 ${SUBJECT}/${nt}_stubbed.bc ${SUBJECT}/klee_replay_stubs.o \\
    -L${KLEE_LIB} -lkleeRuntest \\
    -o ${SUBJECT}/${nt}_replay

ENDSCRIPT

    gen_replay_loop "${nt}"
}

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
echo "[compile] stubs/${stub}.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\
    -I${COMMON} -I${KLEE_INC} \\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] llvm-link (--override for harness+stubs, normal for self-stub)..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\
    ${SUBJECT}/tiny_symex_redirected.bc \\
    ${SUBJECT}/stubs/${self_stub_src}_self.bc \\
    ${SUBJECT}/constraint_logger.bc \\
    ${SUBJECT}/common.bc \\
    -o ${SUBJECT}/${nt}_stubbed.bc

echo "[native] Compiling to native replay binary..."
clang-11 ${SUBJECT}/${nt}_stubbed.bc ${SUBJECT}/klee_replay_stubs.o \\
    -L${KLEE_LIB} -lkleeRuntest \\
    -o ${SUBJECT}/${nt}_replay

ENDSCRIPT

    gen_replay_loop "${nt}"
}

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

ZSTD_PID=""
FIFO="/tmp/${nt}_replay_fifo"
rm -f "\$FIFO"
mkfifo "\$FIFO"
zstd -qf -o "\$OUTFILE" < "\$FIFO" &
ZSTD_PID=\$!
exec 3>"\$FIFO"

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

    EXIT_CODE=0
    OUTPUT_BLOCK=\$(KTEST_FILE="\$ktest" timeout 5 ${SUBJECT}/${nt}_replay 2>&1) || EXIT_CODE=\$?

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
inner_script="set -eo pipefail; exec 2>&1; which zstd >/dev/null 2>&1 || { apt-get update -qq >/dev/null 2>&1 && apt-get install -y -qq zstd >/dev/null 2>&1; }; "

inner_script+="$(gen_plugin_build)"
inner_script+="$(gen_compile_common)"

case "${NT}" in
    expr) inner_script+="$(gen_self_recursive_nt_replay expr expr:__self_stub_expr test_stub)" ;;
    paren_expr) inner_script+="$(gen_nt_replay paren_expr expr_stub)" ;;
    program) inner_script+="$(gen_nt_replay program statement_stub)" ;;
    statement) inner_script+="$(gen_self_recursive_nt_replay statement statement:__self_stub_statement expr_stub paren_expr_stub)" ;;
    sum) inner_script+="$(gen_nt_replay sum term_stub)" ;;
    term) inner_script+="$(gen_nt_replay term paren_expr_stub)" ;;
    test) inner_script+="$(gen_nt_replay test sum_stub)" ;;
    all)
        inner_script+="$(gen_self_recursive_nt_replay expr expr:__self_stub_expr test_stub)"
        inner_script+="$(gen_nt_replay paren_expr expr_stub)"
        inner_script+="$(gen_nt_replay program statement_stub)"
        inner_script+="$(gen_self_recursive_nt_replay statement statement:__self_stub_statement expr_stub paren_expr_stub)"
        inner_script+="$(gen_nt_replay sum term_stub)"
        inner_script+="$(gen_nt_replay term paren_expr_stub)"
        inner_script+="$(gen_nt_replay test sum_stub)"
        ;;
    *)
        echo "Unknown NT: ${NT}"
        echo "Usage: $0 <expr| paren_expr| program| statement| sum| term| test|all>"
        exit 1
        ;;
esac

echo "[$(date +%H:%M:%S)] === Compositional Replay: ${NT} ==="

sudo docker run --rm --entrypoint /bin/bash \
    -v /home/heartpunk/code/stalagmite:/stalagmite-host \
    -v /home/heartpunk/code/stalagmite/output_timed_tinyc_gen:/stalagmite/data \
    symbolic-grammar-mining -c "${inner_script}"

echo ""
echo "[$(date +%H:%M:%S)] === Replay complete ==="
