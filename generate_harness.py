"""Auto-generate stubs, harnesses, and run scripts from analyzer JSON.

Takes the output of analyze_parser.py and generates all C files + shell
scripts needed for compositional symbolic execution, eliminating the
manual step of writing per-NT harnesses and stubs.

Usage:
    python generate_harness.py <analyzer_json_or_source.c> --output-dir <dir>
    python generate_harness.py subjects/tinyc/tiny_orig.c --entry program --output-dir out/
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Stub generation
# ---------------------------------------------------------------------------

STUB_TEMPLATE = """\
/*
 * {nt}_stub.c — Stub for {nt}() in compositional analysis.
 * Overrides real {nt}() via llvm-link --override.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI {eoi_value}

{struct_definition}
typedef {struct_tag} {typedef_name};

extern {token_type} {token_var};
extern {return_type} new_node(int k);

#define MAX_{NT_UPPER}_STUB_CALLS 4

int {nt}_stub_kind[MAX_{NT_UPPER}_STUB_CALLS];
int {nt}_stub_sym[MAX_{NT_UPPER}_STUB_CALLS];
static int {nt}_stub_idx = 0;

{return_type} {nt}(void) {{
#ifndef __KLEE__
    fprintf(stderr, "CALL:{nt}\\n");
#endif
    int idx = {nt}_stub_idx;
    if (idx >= MAX_{NT_UPPER}_STUB_CALLS) exit(1);
    {nt}_stub_idx++;

    {return_type_no_ptr} *x = new_node({nt}_stub_kind[idx]);
    x->val = 0;
    {token_var} = {nt}_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\\n", {token_var});
#endif
    return x;
}}
"""


def _struct_definition(analysis: dict) -> str:
    """Build C struct definition from return_struct info."""
    rs = analysis.get("return_struct")
    if not rs:
        return "/* no return struct found */"
    return f"struct {rs['name']} {{ " + " ".join(
        f"{f['type']} {f['name']};" for f in rs["fields"]
    ) + " };"


def _struct_tag(analysis: dict) -> str:
    rs = analysis.get("return_struct")
    return rs["tag"] if rs else "void"


def _typedef_name(analysis: dict) -> str:
    rs = analysis.get("return_struct")
    return rs["name"] if rs else "void"


def _eoi_value(analysis: dict) -> int:
    """Get EOI value from token enum constants."""
    te = analysis.get("token_enum", {})
    consts = te.get("constants", {})
    if "EOI" in consts:
        return consts["EOI"]
    return max(consts.values()) if consts else 0


def _return_type_no_ptr(return_type: str) -> str:
    """Strip trailing ' *' from return type."""
    rt = return_type.rstrip()
    if rt.endswith("*"):
        return rt[:-1].rstrip()
    return rt


def generate_stub(analysis: dict, nt_name: str) -> str:
    """Generate a stub C file for the given nonterminal."""
    nt_info = analysis["nonterminals"][nt_name]
    return_type = nt_info["return_type"]
    return STUB_TEMPLATE.format(
        nt=nt_name,
        NT_UPPER=nt_name.upper(),
        eoi_value=_eoi_value(analysis),
        struct_definition=_struct_definition(analysis),
        struct_tag=_struct_tag(analysis),
        typedef_name=_typedef_name(analysis),
        token_type=analysis["lexer"]["token_type"],
        token_var=analysis["lexer"]["token_variable"],
        return_type=return_type,
        return_type_no_ptr=_return_type_no_ptr(return_type),
    )


# ---------------------------------------------------------------------------
# Harness generation
# ---------------------------------------------------------------------------

def _callee_stubs(analysis: dict, nt_name: str) -> list[str]:
    """Get the list of callees that need stubs (calls_nts minus self)."""
    nt_info = analysis["nonterminals"][nt_name]
    return [c for c in nt_info["calls_nts"] if c != nt_name]


def _max_tokens(analysis: dict, nt_name: str) -> int:
    """Compute MAX_TOKENS for this NT's harness.

    Uses direct_lexer_calls * 2 as baseline, minimum 2.
    """
    nt_info = analysis["nonterminals"][nt_name]
    direct = nt_info.get("direct_lexer_calls", 0)
    return max(direct * 2, 2)


def _stub_kind_range(analysis: dict, nt_name: str) -> tuple[int, int]:
    """Get the (min, max) range for stub kind values.

    Default: [0, EOI]. This is a conservative range that covers all
    node kinds. For more precise ranges, manual tuning is needed.
    """
    return (0, _eoi_value(analysis))


def _entry_sym_mode(analysis: dict, nt_name: str) -> str:
    """Determine entry sym mode: 'symbolic', 'concrete', or 'none'.

    - 'symbolic': fully symbolic entry sym over [0, EOI] (no filtering)
    - 'concrete': set entry sym to a concrete default (ID)
    - 'none': entry function calls next_sym itself (e.g., program)

    Uses `calls_first_nt` from the analyzer to detect NTs that call a
    callee before checking sym (sum, test, expr → concrete entry sym).
    """
    nt_info = analysis["nonterminals"][nt_name]

    # If NT is the entry function and calls lexer directly, it sets sym itself
    if nt_name == analysis["entry_function"]:
        if nt_info.get("direct_lexer_calls", 0) > 0:
            return "none"

    # If the analyzer tells us this NT calls another NT first, use concrete
    if nt_info.get("calls_first_nt", False):
        return "concrete"

    return "symbolic"


def _enum_definition(analysis: dict) -> str:
    """Build the C enum definition from token_enum constants."""
    te = analysis.get("token_enum", {})
    consts = te.get("constants", {})
    if not consts:
        return "/* no token enum */"
    # Sort by value to get canonical order
    sorted_consts = sorted(consts.items(), key=lambda x: x[1])
    names = [name for name, _ in sorted_consts]
    return "enum { " + ", ".join(names) + " };"


def _parser_globals(analysis: dict) -> dict[str, str]:
    """Filter globals to those relevant to the parser (read/written by NTs).

    The harness only needs extern declarations for globals that the parser
    NTs and lexer actually reference: token variable, id_name, int_val, etc.
    Code generation globals (object, here, globals, etc.) are excluded.
    """
    all_globals = analysis.get("globals", {})
    token_var = analysis["lexer"]["token_variable"]
    lexer_func = analysis["lexer"]["function"]

    # Always include the token variable
    relevant = {token_var}

    # Include globals referenced in the analyzer's read/write analysis
    # Since the full read/write sets aren't in the JSON output, use a
    # heuristic: include common parser side-effect globals
    common_parser_globals = {"int_val", "id_name", token_var}
    relevant |= common_parser_globals & set(all_globals)

    return {k: v for k, v in all_globals.items() if k in relevant}


def _globals_externs(analysis: dict) -> str:
    """Build extern declarations for parser-relevant global variables."""
    globals_ = _parser_globals(analysis)
    lines = []
    for name, type_str in sorted(globals_.items()):
        # Array types: "char[100]" -> "extern char name[100];"
        if "[" in type_str:
            base = type_str[:type_str.index("[")]
            dims = type_str[type_str.index("["):]
            lines.append(f"extern {base} {name}{dims};")
        else:
            lines.append(f"extern {type_str} {name};")
    return "\n".join(lines)


def _next_sym_function(analysis: dict) -> str:
    """Generate the next_sym() override function."""
    token_var = analysis["lexer"]["token_variable"]
    te = analysis.get("token_enum", {})
    consts = te.get("constants", {})
    eoi = _eoi_value(analysis)

    # Find ID and INT constants
    id_name = None
    int_name = None
    for name, val in consts.items():
        if name == "ID":
            id_name = name
        elif name == "INT":
            int_name = name

    lines = [
        f"void next_sym(void) {{",
        f"    if (token_idx >= MAX_TOKENS) {{",
        f"        {token_var} = EOI;",
        f"#ifndef __KLEE__",
        f'        fprintf(stderr, "TOKEN:%d\\n", {token_var});',
        f"#endif",
        f"        return;",
        f"    }}",
        f"    {token_var} = token_buf[token_idx];",
    ]
    if id_name:
        lines.extend([
            f"    if ({token_var} == {id_name}) {{",
            f"        id_name[0] = 'a';",
            f"        id_name[1] = '\\0';",
        ])
        if int_name:
            lines.extend([
                f"    }} else if ({token_var} == {int_name}) {{",
                f"        int_val = 1;",
                f"    }}",
            ])
        else:
            lines.append(f"    }}")
    elif int_name:
        lines.extend([
            f"    if ({token_var} == {int_name}) {{",
            f"        int_val = 1;",
            f"    }}",
        ])
    lines.extend([
        f"#ifndef __KLEE__",
        f'    fprintf(stderr, "TOKEN:%d\\n", {token_var});',
        f"#endif",
        f"    token_idx++;",
        f"}}",
    ])
    return "\n".join(lines)


def generate_harness(analysis: dict, nt_name: str) -> str:
    """Generate a harness C file for the given nonterminal."""
    nt_info = analysis["nonterminals"][nt_name]
    return_type = nt_info["return_type"]
    token_var = analysis["lexer"]["token_variable"]
    eoi = _eoi_value(analysis)
    is_self_recursive = nt_info["self_recursive"]
    callees = _callee_stubs(analysis, nt_name)
    max_tokens = _max_tokens(analysis, nt_name)
    entry_mode = _entry_sym_mode(analysis, nt_name)
    kind_min, kind_max = _stub_kind_range(analysis, nt_name)

    lines = []

    # Header comment
    lines.append(f"/*")
    lines.append(f" * {nt_name}_harness.c — Compositional harness for {nt_name}().")
    if is_self_recursive:
        lines.append(f" * Self-recursion handled by redirect_recursion opt pass.")
    lines.append(f" */")
    lines.append(f"")

    # Includes
    lines.append(f"#include <klee/klee.h>")
    lines.append(f"#include <stdlib.h>")
    lines.append(f"#include <stdio.h>")
    lines.append(f"#include <string.h>")
    lines.append(f"")

    # Extern globals
    lines.append(_globals_externs(analysis))
    lines.append(f"")

    # Token enum
    lines.append(_enum_definition(analysis))
    lines.append(f"")

    # Struct + target NT extern
    rs = analysis.get("return_struct")
    if rs:
        fields_str = " ".join(f"{f['type']} {f['name']};" for f in rs["fields"])
        lines.append(f"struct {rs['name']} {{ {fields_str} }};")
        lines.append(f"typedef struct {rs['name']} {rs['name']};")
    lines.append(f"extern {return_type} {nt_name}(void);")
    lines.append(f"")

    # Per-callee stub array externs
    for callee in callees:
        callee_upper = callee.upper()
        lines.append(f"#define MAX_{callee_upper}_STUB_CALLS 4")
        lines.append(f"extern int {callee}_stub_kind[MAX_{callee_upper}_STUB_CALLS];")
        lines.append(f"extern int {callee}_stub_sym[MAX_{callee_upper}_STUB_CALLS];")
        lines.append(f"")

    # Self-stub array externs (if self-recursive)
    if is_self_recursive:
        nt_upper = nt_name.upper()
        lines.append(f"#define MAX_{nt_upper}_STUB_CALLS 4")
        lines.append(f"extern int {nt_name}_stub_kind[MAX_{nt_upper}_STUB_CALLS];")
        lines.append(f"extern int {nt_name}_stub_sym[MAX_{nt_upper}_STUB_CALLS];")
        lines.append(f"")

    # Token buffer
    lines.append(f"#define MAX_TOKENS {max_tokens}")
    lines.append(f"static int token_buf[MAX_TOKENS];")
    lines.append(f"static int token_idx = 0;")
    lines.append(f"")

    # next_sym() override
    lines.append(_next_sym_function(analysis))
    lines.append(f"")

    # main()
    lines.append(f"int main(void) {{")

    # Entry sym setup
    te = analysis.get("token_enum", {})
    consts = te.get("constants", {})

    if entry_mode == "symbolic":
        lines.append(f"    int entry_sym;")
        lines.append(f'    klee_make_symbolic(&entry_sym, sizeof(entry_sym), "entry_sym");')
        lines.append(f"    klee_assume(entry_sym >= 0 && entry_sym <= EOI);")
        lines.append(f"")

    # Callee stub symbolic arrays
    for callee in callees:
        callee_upper = callee.upper()
        lines.append(f'    klee_make_symbolic({callee}_stub_kind, sizeof({callee}_stub_kind), "{callee}_stub_kind");')
        lines.append(f'    klee_make_symbolic({callee}_stub_sym, sizeof({callee}_stub_sym), "{callee}_stub_sym");')
        lines.append(f"    for (int i = 0; i < MAX_{callee_upper}_STUB_CALLS; i++) {{")
        lines.append(f"        klee_assume({callee}_stub_kind[i] >= {kind_min} && {callee}_stub_kind[i] <= {kind_max});")
        lines.append(f"        klee_assume({callee}_stub_sym[i] >= 0 && {callee}_stub_sym[i] <= EOI);")
        lines.append(f"    }}")
        lines.append(f"")

    # Self-stub symbolic arrays
    if is_self_recursive:
        nt_upper = nt_name.upper()
        lines.append(f'    klee_make_symbolic({nt_name}_stub_kind, sizeof({nt_name}_stub_kind), "{nt_name}_stub_kind");')
        lines.append(f'    klee_make_symbolic({nt_name}_stub_sym, sizeof({nt_name}_stub_sym), "{nt_name}_stub_sym");')
        lines.append(f"    for (int i = 0; i < MAX_{nt_upper}_STUB_CALLS; i++) {{")
        lines.append(f"        klee_assume({nt_name}_stub_kind[i] >= {kind_min} && {nt_name}_stub_kind[i] <= {kind_max});")
        lines.append(f"        klee_assume({nt_name}_stub_sym[i] >= 0 && {nt_name}_stub_sym[i] <= EOI);")
        lines.append(f"    }}")
        lines.append(f"")

    # Token buffer symbolic
    lines.append(f'    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");')
    lines.append(f"    for (int i = 0; i < MAX_TOKENS; i++) {{")
    lines.append(f"        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);")
    lines.append(f"    }}")
    lines.append(f"")

    # Set entry state
    if entry_mode == "symbolic":
        lines.append(f"    {token_var} = entry_sym;")
        # Set side-effect globals based on entry sym
        if "ID" in consts:
            lines.append(f"    if ({token_var} == ID) {{")
            lines.append(f"        id_name[0] = 'a';")
            lines.append(f"        id_name[1] = '\\0';")
            if "INT" in consts:
                lines.append(f"    }} else if ({token_var} == INT) {{")
                lines.append(f"        int_val = 42;")
            lines.append(f"    }}")
    elif entry_mode == "concrete":
        # Default to ID
        default_sym = "ID" if "ID" in consts else next(iter(consts), "0")
        lines.append(f"    {token_var} = {default_sym};")
        if default_sym == "ID":
            lines.append(f"    id_name[0] = 'a';")
            lines.append(f"    id_name[1] = '\\0';")
    # entry_mode == "none": don't set sym (e.g., program calls next_sym itself)

    lines.append(f"")
    lines.append(f"#ifndef __KLEE__")
    if entry_mode == "none":
        lines.append(f'    fprintf(stderr, "ENTRY:{nt_name}\\n");')
    else:
        lines.append(f'    fprintf(stderr, "ENTRY:%d\\n", {token_var});')
    lines.append(f"#endif")

    # Call target NT
    lines.append(f"    {return_type} result = {nt_name}();")
    lines.append(f"    if (result) {{")
    lines.append(f'        klee_warning("{nt_name}() returned successfully");')
    lines.append(f"    }}")
    lines.append(f"    return 0;")
    lines.append(f"}}")

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Script generation
# ---------------------------------------------------------------------------

def _nt_callee_stub_names(analysis: dict, nt_name: str) -> list[str]:
    """Get stub file basenames for an NT's callees (e.g., ['term_stub'])."""
    callees = _callee_stubs(analysis, nt_name)
    return [f"{c}_stub" for c in callees]


def generate_run_script(
    analysis: dict,
    subject_dir: str = "/stalagmite-host/subjects/tinyc",
    tools_dir: str = "/stalagmite-host/tools",
    common_dir: str = "/stalagmite-host/subjects/__common__",
    data_dir: str = "/stalagmite/data",
    klee_inc: str = "/stalagmite/klee/include",
    docker_image: str = "symbolic-grammar-mining",
    host_mount: str = "/home/heartpunk/code/stalagmite",
    output_mount: str = "/home/heartpunk/code/stalagmite/output_timed_tinyc",
    symex_source: str | None = None,
) -> str:
    """Generate run_compositional.sh orchestration script."""
    source_name = symex_source if symex_source else Path(analysis["source_file"]).stem + "_symex"
    nts = sorted(analysis["nonterminals"].keys())

    lines = []
    lines.append('#!/usr/bin/env bash')
    lines.append('set -eo pipefail')
    lines.append('')
    lines.append('# Auto-generated compositional symbolic execution script.')
    lines.append(f'# NTs: {" ".join(nts)}')
    lines.append('')
    lines.append(f'NT="${{1:?Usage: $0 <{"| ".join(nts)}|all> [max-time-seconds]}}"')
    lines.append('MAX_TIME_SEC="${2:-120}"')
    lines.append('')
    lines.append(f'SUBJECT="{subject_dir}"')
    lines.append(f'TOOLS="{tools_dir}"')
    lines.append(f'COMMON="{common_dir}"')
    lines.append(f'DATA="{data_dir}"')
    lines.append(f'KLEE_INC="{klee_inc}"')
    lines.append('')

    # Include the function definitions inline
    lines.append(_gen_plugin_build_func(tools_dir))
    lines.append(_gen_compile_common_func(subject_dir, common_dir, klee_inc, source_name))
    lines.append(_gen_nt_script_func(subject_dir, common_dir, klee_inc, source_name))
    lines.append(_gen_self_recursive_nt_script_func(subject_dir, tools_dir, common_dir, klee_inc, source_name))
    lines.append(_gen_klee_run_func(data_dir, subject_dir))

    # Case dispatch
    lines.append('# --- Build the full inner script ---')
    lines.append('inner_script="set -eo pipefail; exec 2>&1; "')
    lines.append('')
    lines.append('inner_script+="$(gen_plugin_build)"')
    lines.append('')

    # Individual NT cases
    lines.append('case "${NT}" in')
    for nt in nts:
        nt_info = analysis["nonterminals"][nt]
        stubs = _nt_callee_stub_names(analysis, nt)
        if nt_info["self_recursive"]:
            self_spec = f"{nt}:__self_stub_{nt}"
            stub_args = " ".join(stubs)
            lines.append(f'    {nt}) inner_script+="$(gen_self_recursive_nt_script {nt} {self_spec} {stub_args})" ;;')
        else:
            stub_args = " ".join(stubs) if stubs else ""
            lines.append(f'    {nt}) inner_script+="$(gen_nt_script {nt} {stub_args})" ;;')

    # all case
    lines.append('    all)')
    for nt in nts:
        nt_info = analysis["nonterminals"][nt]
        stubs = _nt_callee_stub_names(analysis, nt)
        if nt_info["self_recursive"]:
            self_spec = f"{nt}:__self_stub_{nt}"
            stub_args = " ".join(stubs)
            lines.append(f'        inner_script+="$(gen_self_recursive_nt_script {nt} {self_spec} {stub_args})"')
        else:
            stub_args = " ".join(stubs) if stubs else ""
            lines.append(f'        inner_script+="$(gen_nt_script {nt} {stub_args})"')
    lines.append('        ;;')

    # default case
    lines.append('    *)')
    lines.append('        echo "Unknown NT: ${NT}"')
    lines.append(f'        echo "Usage: $0 <{"| ".join(nts)}|all> [max-time-seconds]"')
    lines.append('        exit 1')
    lines.append('        ;;')
    lines.append('esac')
    lines.append('')
    lines.append('echo "[$(date +%H:%M:%S)] === Compositional Symbolic Execution: ${NT} ==="')
    lines.append('')
    lines.append(f'sudo docker run --rm --entrypoint /bin/bash \\')
    lines.append(f'    -v {host_mount}:/stalagmite-host \\')
    lines.append(f'    -v {output_mount}:{data_dir} \\')
    lines.append(f'    {docker_image} -c "${{inner_script}}"')
    lines.append('')
    lines.append('echo ""')
    lines.append('echo "[$(date +%H:%M:%S)] === All done ==="')

    return "\n".join(lines) + "\n"


def _gen_plugin_build_func(tools_dir: str) -> str:
    return f"""\
gen_plugin_build() {{
    cat <<'ENDSCRIPT'

echo "[plugin] Building redirect_recursion.so"
if [ ! -f {tools_dir}/redirect_recursion.so ]; then
    clang++-11 -shared -fPIC \\
        -o {tools_dir}/redirect_recursion.so \\
        {tools_dir}/redirect_recursion.cpp \\
        $(llvm-config-11 --cxxflags) \\
        -fno-rtti
    echo "[plugin] Built successfully"
else
    echo "[plugin] Already built, skipping"
fi

ENDSCRIPT
}}
"""


def _gen_compile_common_func(
    subject_dir: str, common_dir: str, klee_inc: str, source_name: str,
) -> str:
    return f"""\
gen_compile_common() {{
    cat <<ENDSCRIPT

echo "[compile] {source_name}.c"
clang-11 -emit-llvm -c -g -O0 \\\\
    -Dmain=parser_main \\\\
    -I${{COMMON}} -I${{KLEE_INC}} \\\\
    ${{SUBJECT}}/{source_name}.c -o ${{SUBJECT}}/{source_name}_nomain.bc

echo "[compile] constraint_logger.c"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${{COMMON}} -I${{KLEE_INC}} \\\\
    ${{COMMON}}/constraint_logger.c -o ${{SUBJECT}}/constraint_logger.bc

echo "[compile] common.c"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${{COMMON}} -I${{KLEE_INC}} \\\\
    ${{COMMON}}/common.c -o ${{SUBJECT}}/common.bc

ENDSCRIPT
}}
"""


def _gen_nt_script_func(subject_dir: str, common_dir: str, klee_inc: str, source_name: str) -> str:
    return """\
gen_nt_script() {
    local nt="$1"; shift
    local stubs="$*"

    cat <<ENDSCRIPT

echo ""
echo "============================================================"
echo "[\\$(date +%H:%M:%S)] === Compositional symex: ${nt}() ==="
echo "  Stubs (override): ${stubs}"
echo "============================================================"

ENDSCRIPT

    gen_compile_common

    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] Linking with --override..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\\\
    ${SUBJECT}/""" + source_name + """_nomain.bc \\\\
    ${SUBJECT}/constraint_logger.bc \\\\
    ${SUBJECT}/common.bc \\\\
    -o ${SUBJECT}/${nt}_stubbed.bc

ENDSCRIPT

    gen_klee_run "${nt}"
}
"""


def _gen_self_recursive_nt_script_func(
    subject_dir: str, tools_dir: str, common_dir: str, klee_inc: str,
    source_name: str,
) -> str:
    return """\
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
echo "[\\$(date +%H:%M:%S)] === Compositional symex: ${nt}() (self-recursive) ==="
echo "  Self-redirect: ${self_spec}"
echo "  Stubs (override): ${stubs:-none}"
echo "============================================================"

ENDSCRIPT

    gen_compile_common

    cat <<ENDSCRIPT
echo "[opt] Redirecting self-recursive calls: ${self_spec}"
opt-11 -load=${TOOLS}/redirect_recursion.so \\\\
    -redirect-recursion -rr-spec=${self_spec} \\\\
    ${SUBJECT}/""" + source_name + """_nomain.bc \\\\
    -o ${SUBJECT}/""" + source_name + """_redirected.bc

echo "[compile] Self-stub: stubs/${self_stub_src}.c -> ${self_stub_name}()"
clang-11 -emit-llvm -c -g -O0 \\\\
    -D${self_func}=${self_stub_name} \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/stubs/${self_stub_src}.c -o ${SUBJECT}/stubs/${self_stub_src}_self.bc

ENDSCRIPT

    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] Linking (--override for harness+stubs, normal link for self-stub)..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\\\
    ${SUBJECT}/""" + source_name + """_redirected.bc \\\\
    ${SUBJECT}/stubs/${self_stub_src}_self.bc \\\\
    ${SUBJECT}/constraint_logger.bc \\\\
    ${SUBJECT}/common.bc \\\\
    -o ${SUBJECT}/${nt}_stubbed.bc

ENDSCRIPT

    gen_klee_run "${nt}"
}
"""


def _gen_klee_run_func(data_dir: str, subject_dir: str) -> str:
    return """\
gen_klee_run() {
    local nt="$1"

    cat <<ENDSCRIPT
echo "[klee] Running --search=random-path --recursion-limit=10 --loop-limit=6 --max-time=${MAX_TIME_SEC}s"
rm -rf ${DATA}/klee-${nt}-stubbed
klee --output-dir=${DATA}/klee-${nt}-stubbed \\\\
    --write-smt2s \\\\
    --libc=uclibc \\\\
    --posix-runtime \\\\
    --max-time=${MAX_TIME_SEC}s \\\\
    --max-memory=8192 \\\\
    --recursion-limit=10 \\\\
    --loop-limit=6 \\\\
    --search=random-path \\\\
    ${SUBJECT}/${nt}_stubbed.bc

echo ""
echo "[results] === ${nt}() ==="
echo "[results] Test cases:"
find ${DATA}/klee-${nt}-stubbed -name "*.ktest" | wc -l

echo ""
echo "[results] Marker summary:"
grep -oP "\\\\[CONSTRAINT\\\\] \\\\w+" ${DATA}/klee-${nt}-stubbed/warnings.txt 2>/dev/null \\\\
    | sort | uniq -c | sort -rn | head -30 || echo "(no markers)"

echo ""
echo "[results] returned successfully:"
grep -c "returned successfully" ${DATA}/klee-${nt}-stubbed/warnings.txt 2>/dev/null || echo "0"
echo "[\\$(date +%H:%M:%S)] === ${nt}() done ==="

ENDSCRIPT
}
"""


def generate_replay_script(
    analysis: dict,
    subject_dir: str = "/stalagmite-host/subjects/tinyc",
    tools_dir: str = "/stalagmite-host/tools",
    common_dir: str = "/stalagmite-host/subjects/__common__",
    data_dir: str = "/stalagmite/data",
    klee_inc: str = "/stalagmite/klee/include",
    klee_lib: str = "/stalagmite/klee/build/lib",
    output_dir: str = "/stalagmite-host",
    docker_image: str = "symbolic-grammar-mining",
    host_mount: str = "/home/heartpunk/code/stalagmite",
    output_mount: str = "/home/heartpunk/code/stalagmite/output_timed_tinyc",
    symex_source: str | None = None,
) -> str:
    """Generate replay_compositional.sh script."""
    source_name = symex_source if symex_source else Path(analysis["source_file"]).stem + "_symex"
    nts = sorted(analysis["nonterminals"].keys())

    lines = []
    lines.append('#!/usr/bin/env bash')
    lines.append('set -eo pipefail')
    lines.append('')
    lines.append('# Auto-generated compositional native replay script.')
    lines.append(f'# NTs: {" ".join(nts)}')
    lines.append('')
    lines.append(f'NT="${{1:?Usage: $0 <{"| ".join(nts)}|all>}}"')
    lines.append('')
    lines.append(f'SUBJECT="{subject_dir}"')
    lines.append(f'TOOLS="{tools_dir}"')
    lines.append(f'COMMON="{common_dir}"')
    lines.append(f'DATA="{data_dir}"')
    lines.append(f'KLEE_INC="{klee_inc}"')
    lines.append(f'KLEE_LIB="{klee_lib}"')
    lines.append(f'OUTPUT="{output_dir}"')
    lines.append('')

    # Function definitions
    lines.append(_gen_plugin_build_func(tools_dir))
    lines.append(_gen_replay_compile_common_func(subject_dir, common_dir, klee_inc, source_name))
    lines.append(_gen_nt_replay_func(subject_dir, common_dir, klee_inc, klee_lib, source_name))
    lines.append(_gen_self_recursive_nt_replay_func(subject_dir, tools_dir, common_dir, klee_inc, klee_lib, source_name))
    lines.append(_gen_replay_loop_func(data_dir, output_dir, subject_dir, klee_lib))

    # Case dispatch
    lines.append('# --- Build the full inner script ---')
    lines.append('inner_script="set -eo pipefail; exec 2>&1; "')
    lines.append('')
    lines.append('inner_script+="$(gen_plugin_build)"')
    lines.append('inner_script+="$(gen_compile_common)"')
    lines.append('')

    lines.append('case "${NT}" in')
    for nt in nts:
        nt_info = analysis["nonterminals"][nt]
        stubs = _nt_callee_stub_names(analysis, nt)
        if nt_info["self_recursive"]:
            self_spec = f"{nt}:__self_stub_{nt}"
            stub_args = " ".join(stubs)
            lines.append(f'    {nt}) inner_script+="$(gen_self_recursive_nt_replay {nt} {self_spec} {stub_args})" ;;')
        else:
            stub_args = " ".join(stubs) if stubs else ""
            lines.append(f'    {nt}) inner_script+="$(gen_nt_replay {nt} {stub_args})" ;;')

    # all case
    lines.append('    all)')
    for nt in nts:
        nt_info = analysis["nonterminals"][nt]
        stubs = _nt_callee_stub_names(analysis, nt)
        if nt_info["self_recursive"]:
            self_spec = f"{nt}:__self_stub_{nt}"
            stub_args = " ".join(stubs)
            lines.append(f'        inner_script+="$(gen_self_recursive_nt_replay {nt} {self_spec} {stub_args})"')
        else:
            stub_args = " ".join(stubs) if stubs else ""
            lines.append(f'        inner_script+="$(gen_nt_replay {nt} {stub_args})"')
    lines.append('        ;;')

    lines.append('    *)')
    lines.append('        echo "Unknown NT: ${NT}"')
    lines.append(f'        echo "Usage: $0 <{"| ".join(nts)}|all>"')
    lines.append('        exit 1')
    lines.append('        ;;')
    lines.append('esac')
    lines.append('')
    lines.append('echo "[$(date +%H:%M:%S)] === Compositional Replay: ${NT} ==="')
    lines.append('')
    lines.append(f'sudo docker run --rm --entrypoint /bin/bash \\')
    lines.append(f'    -v {host_mount}:/stalagmite-host \\')
    lines.append(f'    -v {output_mount}:{data_dir} \\')
    lines.append(f'    {docker_image} -c "${{inner_script}}"')
    lines.append('')
    lines.append('echo ""')
    lines.append('echo "[$(date +%H:%M:%S)] === Replay complete ==="')

    return "\n".join(lines) + "\n"


def _gen_replay_compile_common_func(
    subject_dir: str, common_dir: str, klee_inc: str, source_name: str,
) -> str:
    return f"""\
gen_compile_common() {{
    cat <<ENDSCRIPT

echo "[compile] {source_name}.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\\\
    -Dmain=parser_main \\\\
    -I${{COMMON}} -I${{KLEE_INC}} \\\\
    ${{SUBJECT}}/{source_name}.c -o ${{SUBJECT}}/{source_name}_nomain.bc

echo "[compile] constraint_logger.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${{COMMON}} -I${{KLEE_INC}} \\\\
    ${{COMMON}}/constraint_logger.c -o ${{SUBJECT}}/constraint_logger.bc

echo "[compile] common.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${{COMMON}} -I${{KLEE_INC}} \\\\
    ${{COMMON}}/common.c -o ${{SUBJECT}}/common.bc

echo "[compile] klee_replay_stubs.c -> native .o"
clang-11 -c -g -O0 \\\\
    -I${{COMMON}} -I${{KLEE_INC}} \\\\
    ${{COMMON}}/klee_replay_stubs.c -o ${{SUBJECT}}/klee_replay_stubs.o

ENDSCRIPT
}}
"""


def _gen_nt_replay_func(
    subject_dir: str, common_dir: str, klee_inc: str, klee_lib: str,
    source_name: str,
) -> str:
    return """\
gen_nt_replay() {
    local nt="$1"; shift
    local stubs="$*"

    cat <<ENDSCRIPT

echo ""
echo "============================================================"
echo "[\\$(date +%H:%M:%S)] === Replay: ${nt}() ==="
echo "  Stubs (override): ${stubs}"
echo "============================================================"

ENDSCRIPT

    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] llvm-link with --override..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\\\
    ${SUBJECT}/""" + source_name + """_nomain.bc \\\\
    ${SUBJECT}/constraint_logger.bc \\\\
    ${SUBJECT}/common.bc \\\\
    -o ${SUBJECT}/${nt}_stubbed.bc

echo "[native] Compiling to native replay binary..."
clang-11 ${SUBJECT}/${nt}_stubbed.bc ${SUBJECT}/klee_replay_stubs.o \\\\
    -L${KLEE_LIB} -lkleeRuntest \\\\
    -o ${SUBJECT}/${nt}_replay

ENDSCRIPT

    gen_replay_loop "${nt}"
}
"""


def _gen_self_recursive_nt_replay_func(
    subject_dir: str, tools_dir: str, common_dir: str, klee_inc: str, klee_lib: str,
    source_name: str,
) -> str:
    return """\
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
echo "[\\$(date +%H:%M:%S)] === Replay: ${nt}() (self-recursive) ==="
echo "  Self-redirect: ${self_spec}"
echo "  Stubs (override): ${stubs:-none}"
echo "============================================================"

ENDSCRIPT

    cat <<ENDSCRIPT
echo "[opt] Redirecting self-recursive calls: ${self_spec}"
opt-11 -load=${TOOLS}/redirect_recursion.so \\\\
    -redirect-recursion -rr-spec=${self_spec} \\\\
    ${SUBJECT}/""" + source_name + """_nomain.bc \\\\
    -o ${SUBJECT}/""" + source_name + """_redirected.bc

echo "[compile] Self-stub: stubs/${self_stub_src}.c -> ${self_stub_name}()"
clang-11 -emit-llvm -c -g -O0 \\\\
    -D${self_func}=${self_stub_name} \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/stubs/${self_stub_src}.c -o ${SUBJECT}/stubs/${self_stub_src}_self.bc

ENDSCRIPT

    local override_args=""
    for stub in ${stubs}; do
        cat <<ENDSCRIPT
echo "[compile] stubs/${stub}.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/stubs/${stub}.c -o ${SUBJECT}/stubs/${stub}.bc

ENDSCRIPT
        override_args="${override_args} --override=${SUBJECT}/stubs/${stub}.bc"
    done

    cat <<ENDSCRIPT
echo "[compile] harnesses/${nt}_harness.c -> bitcode"
clang-11 -emit-llvm -c -g -O0 \\\\
    -I${COMMON} -I${KLEE_INC} \\\\
    ${SUBJECT}/harnesses/${nt}_harness.c -o ${SUBJECT}/harnesses/${nt}_harness.bc

echo "[link] llvm-link (--override for harness+stubs, normal for self-stub)..."
llvm-link ${override_args} --override=${SUBJECT}/harnesses/${nt}_harness.bc \\\\
    ${SUBJECT}/""" + source_name + """_redirected.bc \\\\
    ${SUBJECT}/stubs/${self_stub_src}_self.bc \\\\
    ${SUBJECT}/constraint_logger.bc \\\\
    ${SUBJECT}/common.bc \\\\
    -o ${SUBJECT}/${nt}_stubbed.bc

echo "[native] Compiling to native replay binary..."
clang-11 ${SUBJECT}/${nt}_stubbed.bc ${SUBJECT}/klee_replay_stubs.o \\\\
    -L${KLEE_LIB} -lkleeRuntest \\\\
    -o ${SUBJECT}/${nt}_replay

ENDSCRIPT

    gen_replay_loop "${nt}"
}
"""


def _gen_replay_loop_func(
    data_dir: str, output_dir: str, subject_dir: str, klee_lib: str,
) -> str:
    return """\
gen_replay_loop() {
    local nt="$1"

    cat <<ENDSCRIPT

export LD_LIBRARY_PATH=${KLEE_LIB}:\\${LD_LIBRARY_PATH:-}

KTEST_DIR="${DATA}/klee-${nt}-stubbed"
OUTFILE="${OUTPUT}/replay_compositional_${nt}.txt.zst"

if [ ! -d "\\$KTEST_DIR" ]; then
    echo "[replay] ERROR: \\$KTEST_DIR does not exist. Run run_compositional.sh first."
    exit 1
fi

ZSTD_PID=""
FIFO="/tmp/${nt}_replay_fifo"
rm -f "\\$FIFO"
mkfifo "\\$FIFO"
zstd -qf -o "\\$OUTFILE" < "\\$FIFO" &
ZSTD_PID=\\$!
exec 3>"\\$FIFO"

find "\\$KTEST_DIR" -name "*.ktest" -type f | sort > /tmp/${nt}_ktests.txt
TOTAL=\\$(wc -l < /tmp/${nt}_ktests.txt)
echo "[replay] Found \\$TOTAL .ktest files for ${nt}"

COUNT=0
SUCCESS=0
FAIL=0
ERROR=0

while IFS= read -r ktest; do
    COUNT=\\$((COUNT + 1))
    TESTNAME=\\$(basename "\\$ktest")

    EXIT_CODE=0
    OUTPUT_BLOCK=\\$(KTEST_FILE="\\$ktest" timeout 5 ${SUBJECT}/${nt}_replay 2>&1) || EXIT_CODE=\\$?

    echo "=== \\$TESTNAME ===" >&3
    if [ -n "\\$OUTPUT_BLOCK" ]; then
        echo "\\$OUTPUT_BLOCK" >&3
    fi
    echo "EXIT:\\$EXIT_CODE" >&3

    if echo "\\$OUTPUT_BLOCK" | grep -q "returned successfully"; then
        SUCCESS=\\$((SUCCESS + 1))
    elif [ \\$EXIT_CODE -ne 0 ]; then
        ERROR=\\$((ERROR + 1))
    else
        FAIL=\\$((FAIL + 1))
    fi

    if [ \\$((COUNT % 50)) -eq 0 ]; then
        echo "[replay] Progress: \\$COUNT / \\$TOTAL (\\$SUCCESS ok, \\$FAIL fail, \\$ERROR error)"
    fi
done < /tmp/${nt}_ktests.txt

rm -f /tmp/${nt}_ktests.txt

exec 3>&-
wait \\$ZSTD_PID
rm -f "\\$FIFO"

echo ""
echo "[replay] === ${nt}() ==="
echo "[replay] Total: \\$TOTAL | Success: \\$SUCCESS | Fail: \\$FAIL | Error: \\$ERROR"
echo "[replay] Output: replay_compositional_${nt}.txt.zst"

ENDSCRIPT
}
"""


# ---------------------------------------------------------------------------
# File output
# ---------------------------------------------------------------------------

def generate_all(
    analysis: dict, output_dir: Path, **script_kwargs,
) -> dict[str, Path]:
    """Generate all stubs, harnesses, and scripts to output_dir.

    Returns a mapping of logical name -> output path.

    Any extra keyword arguments are forwarded to generate_run_script()
    and generate_replay_script() (e.g. symex_source, subject_dir, …).
    """
    stubs_dir = output_dir / "stubs"
    harnesses_dir = output_dir / "harnesses"
    stubs_dir.mkdir(parents=True, exist_ok=True)
    harnesses_dir.mkdir(parents=True, exist_ok=True)

    generated = {}

    for nt_name in sorted(analysis["nonterminals"]):
        # Stubs: one per NT (used by other NTs that call this one)
        stub_path = stubs_dir / f"{nt_name}_stub.c"
        stub_path.write_text(generate_stub(analysis, nt_name))
        generated[f"stub:{nt_name}"] = stub_path

        # Harnesses: one per NT
        harness_path = harnesses_dir / f"{nt_name}_harness.c"
        harness_path.write_text(generate_harness(analysis, nt_name))
        generated[f"harness:{nt_name}"] = harness_path

    # Filter kwargs to those accepted by each script generator
    import inspect
    run_params = set(inspect.signature(generate_run_script).parameters) - {"analysis"}
    replay_params = set(inspect.signature(generate_replay_script).parameters) - {"analysis"}

    run_kwargs = {k: v for k, v in script_kwargs.items() if k in run_params}
    replay_kwargs = {k: v for k, v in script_kwargs.items() if k in replay_params}

    # Run script
    run_path = output_dir / "run_compositional.sh"
    run_path.write_text(generate_run_script(analysis, **run_kwargs))
    generated["run_script"] = run_path

    # Replay script
    replay_path = output_dir / "replay_compositional.sh"
    replay_path.write_text(generate_replay_script(analysis, **replay_kwargs))
    generated["replay_script"] = replay_path

    return generated


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate compositional symex stubs, harnesses, and scripts",
    )
    parser.add_argument(
        "input",
        help="Analyzer JSON file or C source file",
    )
    parser.add_argument(
        "--output-dir", required=True,
        help="Output directory for generated files",
    )
    parser.add_argument(
        "--entry",
        help="Entry function name (required if input is a C source file)",
    )
    parser.add_argument(
        "--symex-source",
        help="Stem of the instrumented C source file (e.g. 'tiny_symex'). "
             "Default: <source_stem>_symex",
    )
    parser.add_argument(
        "--subject-dir",
        help="Docker-side subject directory (default: /stalagmite-host/subjects/tinyc)",
    )
    parser.add_argument(
        "--host-mount",
        help="Host path to mount as /stalagmite-host (default: /home/heartpunk/code/stalagmite)",
    )
    parser.add_argument(
        "--output-mount",
        help="Host path for KLEE output (default: /home/heartpunk/code/stalagmite/output_timed_tinyc)",
    )
    parser.add_argument(
        "--docker-image",
        help="Docker image name (default: symbolic-grammar-mining)",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    if input_path.suffix == ".json":
        with open(input_path) as f:
            analysis = json.load(f)
    elif input_path.suffix == ".c":
        if not args.entry:
            print("Error: --entry is required when input is a C source file",
                  file=sys.stderr)
            sys.exit(1)
        import analyze_parser
        analysis = analyze_parser.analyze(str(input_path), args.entry)
    else:
        print(f"Error: unrecognized input file type: {input_path.suffix}",
              file=sys.stderr)
        sys.exit(1)

    # Build script kwargs from CLI flags
    script_kwargs: dict[str, str] = {}
    if args.symex_source:
        script_kwargs["symex_source"] = args.symex_source
    if args.subject_dir:
        script_kwargs["subject_dir"] = args.subject_dir
    if args.host_mount:
        script_kwargs["host_mount"] = args.host_mount
    if args.output_mount:
        script_kwargs["output_mount"] = args.output_mount
    if args.docker_image:
        script_kwargs["docker_image"] = args.docker_image

    output_dir = Path(args.output_dir)
    generated = generate_all(analysis, output_dir, **script_kwargs)

    print(f"Generated {len(generated)} files in {output_dir}:")
    for name, path in sorted(generated.items()):
        print(f"  {name}: {path}")


if __name__ == "__main__":
    main()
