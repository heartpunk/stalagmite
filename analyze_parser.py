"""Automatic recursive-descent parser structure analysis.

Given a C source file and entry function, identifies the complete structure
of a recursive-descent parser: token variable, lexer, nonterminals, SCCs,
and token enum — using structural predicates on the call graph and data flow.

Usage:
    python analyze_parser.py <source.c> --entry <function>
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path


# ---------------------------------------------------------------------------
# Phase 1: Parse clang AST
# ---------------------------------------------------------------------------

def parse_clang_ast(source_file: str) -> dict:
    """Run clang -ast-dump=json and return the parsed JSON."""
    result = subprocess.run(
        ["clang", "-Xclang", "-ast-dump=json", "-fsyntax-only", source_file],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"clang failed: {result.stderr}")
    return json.loads(result.stdout)


def filter_to_source_file(ast: dict, source_file: str) -> list[dict]:
    """Filter top-level AST nodes to those from the given source file.

    clang propagates file locations: only the first node from a file
    has an explicit 'file' field; subsequent nodes inherit it.
    """
    source_path = str(Path(source_file).resolve())
    source_name = Path(source_file).name
    current_file = ""
    result = []
    for node in ast.get("inner", []):
        loc = node.get("loc", {})
        file = (
            loc.get("file", "")
            or loc.get("spellingLoc", {}).get("file", "")
            or loc.get("expansionLoc", {}).get("file", "")
        )
        if file:
            current_file = file
        # Match either the resolved path or the basename
        if source_name in current_file or source_path in current_file:
            result.append(node)
    return result


# ---------------------------------------------------------------------------
# Phase 2: Extract declarations
# ---------------------------------------------------------------------------

def extract_functions(nodes: list[dict]) -> dict[str, dict]:
    """Extract function declarations with bodies.

    Returns {name: {"return_type": str, "params": list, "body": dict}}.
    A FunctionDecl with 'inner' containing a CompoundStmt has a body.
    Forward declarations (no CompoundStmt) are skipped.
    """
    functions = {}
    for node in nodes:
        if node.get("kind") != "FunctionDecl":
            continue
        name = node.get("name", "")
        if not name:
            continue
        # Check for body: look for CompoundStmt in inner
        body = None
        params = []
        for child in node.get("inner", []):
            if child.get("kind") == "CompoundStmt":
                body = child
            elif child.get("kind") == "ParmVarDecl":
                params.append({
                    "name": child.get("name", ""),
                    "type": child.get("type", {}).get("qualType", ""),
                })
        if body is None:
            continue
        qual_type = node.get("type", {}).get("qualType", "")
        # Extract return type from qualType like "node *()" or "void ()"
        ret_type = qual_type.rsplit("(", 1)[0].strip() if "(" in qual_type else qual_type
        functions[name] = {
            "return_type": ret_type,
            "params": params,
            "body": body,
        }
    return functions


def extract_globals(nodes: list[dict]) -> dict[str, str]:
    """Extract global variable declarations.

    Returns {name: type_string}.
    """
    globals_ = {}
    for node in nodes:
        if node.get("kind") != "VarDecl":
            continue
        name = node.get("name", "")
        if not name:
            continue
        globals_[name] = node.get("type", {}).get("qualType", "")
    return globals_


def extract_enums(nodes: list[dict]) -> list[dict]:
    """Extract enum declarations with their constants.

    Returns list of {"name": str|None, "constants": {name: value}}.
    Values are auto-incremented from 0 if not explicit.
    """
    enums = []
    for node in nodes:
        if node.get("kind") != "EnumDecl":
            continue
        enum_name = node.get("name") or None
        constants = {}
        next_val = 0
        for child in node.get("inner", []):
            if child.get("kind") != "EnumConstantDecl":
                continue
            const_name = child.get("name", "")
            # Check for explicit init value
            init_children = child.get("inner", [])
            if init_children:
                val = _find_constant_value(init_children[0])
                if val is not None:
                    next_val = val
            constants[const_name] = next_val
            next_val += 1
        if constants:
            enums.append({"name": enum_name, "constants": constants})
    return enums


def _find_constant_value(node: dict) -> int | None:
    """Recursively find an integer constant value in an AST node."""
    if node.get("kind") == "ConstantExpr":
        val = node.get("value")
        if val is not None:
            return int(val)
    if node.get("kind") == "IntegerLiteral":
        val = node.get("value")
        if val is not None:
            return int(val)
    for child in node.get("inner", []):
        val = _find_constant_value(child)
        if val is not None:
            return val
    return None


# ---------------------------------------------------------------------------
# Phase 3: Build call graph
# ---------------------------------------------------------------------------

def build_call_graph(
    functions: dict[str, dict],
) -> dict[str, set[str]]:
    """Build caller→callees mapping from function bodies.

    Only includes calls to user-defined functions (those in `functions`).
    """
    call_graph: dict[str, set[str]] = {name: set() for name in functions}
    for name, info in functions.items():
        callees = set()
        _find_calls(info["body"], functions, callees)
        call_graph[name] = callees
    return call_graph


def _find_calls(
    node: dict, functions: dict[str, dict], callees: set[str],
) -> None:
    """Recursively find CallExpr nodes and extract callee names."""
    if node.get("kind") == "CallExpr":
        children = node.get("inner", [])
        if children:
            callee_name = _extract_callee_name(children[0])
            if callee_name and callee_name in functions:
                callees.add(callee_name)
    for child in node.get("inner", []):
        _find_calls(child, functions, callees)


def _extract_callee_name(node: dict) -> str | None:
    """Extract function name from a CallExpr's first child.

    The callee is typically DeclRefExpr (direct call) or wrapped in
    ImplicitCastExpr → DeclRefExpr.
    """
    if node.get("kind") == "DeclRefExpr":
        ref = node.get("referencedDecl", {})
        if ref.get("kind") == "FunctionDecl":
            return ref.get("name")
        return None
    # Walk through implicit casts
    for child in node.get("inner", []):
        result = _extract_callee_name(child)
        if result is not None:
            return result
    return None


# ---------------------------------------------------------------------------
# Phase 4: Global variable read/write analysis
# ---------------------------------------------------------------------------

def analyze_global_access(
    functions: dict[str, dict], globals_: dict[str, str],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Analyze which functions read/write which global variables.

    Returns (reads, writes) where each is {func_name: set_of_global_names}.
    """
    reads: dict[str, set[str]] = {name: set() for name in functions}
    writes: dict[str, set[str]] = {name: set() for name in functions}
    global_names = set(globals_)
    for name, info in functions.items():
        _analyze_body_access(info["body"], global_names, reads[name], writes[name])
    return reads, writes


def _analyze_body_access(
    node: dict,
    global_names: set[str],
    reads: set[str],
    writes: set[str],
    is_assign_lhs: bool = False,
) -> None:
    """Walk AST node to find global reads and writes.

    A global reference on the LHS of '=' is a write.
    A global reference on the LHS of compound assignment (+=, etc.) is both.
    All other global references are reads.
    """
    kind = node.get("kind", "")

    if kind == "BinaryOperator":
        opcode = node.get("opcode", "")
        children = node.get("inner", [])
        if opcode == "=" and len(children) >= 2:
            # LHS is a write target
            _analyze_body_access(children[0], global_names, reads, writes,
                                 is_assign_lhs=True)
            # RHS is a read context
            for child in children[1:]:
                _analyze_body_access(child, global_names, reads, writes)
            return
        if opcode in ("+=", "-=", "*=", "/=", "%=", "<<=", ">>=",
                       "&=", "|=", "^=") and len(children) >= 2:
            # Compound assignment: LHS is both read and write
            _analyze_body_access(children[0], global_names, reads, writes,
                                 is_assign_lhs=True)
            # Also mark LHS as read for compound assignments
            _mark_global_refs(children[0], global_names, reads)
            for child in children[1:]:
                _analyze_body_access(child, global_names, reads, writes)
            return

    if kind == "UnaryOperator":
        opcode = node.get("opcode", "")
        if opcode in ("++", "--"):
            # Pre/post increment/decrement: both read and write
            children = node.get("inner", [])
            for child in children:
                _analyze_body_access(child, global_names, reads, writes,
                                     is_assign_lhs=True)
                _mark_global_refs(child, global_names, reads)
            return

    if kind == "DeclRefExpr":
        ref = node.get("referencedDecl", {})
        ref_name = ref.get("name", "")
        ref_kind = ref.get("kind", "")
        if ref_name in global_names and ref_kind == "VarDecl":
            if is_assign_lhs:
                writes.add(ref_name)
            else:
                reads.add(ref_name)
        return

    for child in node.get("inner", []):
        _analyze_body_access(child, global_names, reads, writes)


def _mark_global_refs(
    node: dict, global_names: set[str], target: set[str],
) -> None:
    """Mark all global DeclRefExpr in node as belonging to target set."""
    if node.get("kind") == "DeclRefExpr":
        ref = node.get("referencedDecl", {})
        if ref.get("name", "") in global_names and ref.get("kind") == "VarDecl":
            target.add(ref["name"])
        return
    for child in node.get("inner", []):
        _mark_global_refs(child, global_names, target)


# ---------------------------------------------------------------------------
# Phase 5: Identify token variable + lexer
# ---------------------------------------------------------------------------

def identify_token_and_lexer(
    functions: dict[str, dict],
    globals_: dict[str, str],
    reads: dict[str, set[str]],
    writes: dict[str, set[str]],
    call_graph: dict[str, set[str]],
) -> tuple[str, str, str] | None:
    """Identify the token variable, lexer function, and token type.

    Returns (token_var, lexer_func, token_type) or None if not found.

    For each global v:
    1. writers(v) = functions that write v
    2. readers(v) = functions that read v
    3. Exclude one-shot initializers (writers not called by any reader)
    4. Check: |writers| == 1, |readers| >= 2, |readers ∩ callers(writer)| >= 2
    """
    # Invert call graph: for each function, who calls it?
    callers_of: dict[str, set[str]] = defaultdict(set)
    for caller, callees in call_graph.items():
        for callee in callees:
            callers_of[callee].add(caller)

    best_candidate = None
    best_cycle_size = -1

    for var_name in globals_:
        # Compute writers and readers
        var_writers = {f for f, ws in writes.items() if var_name in ws}
        var_readers = {f for f, rs in reads.items() if var_name in rs}

        # Exclude one-shot initializers: a writer that is not called
        # by any reader of v is an initializer, not the lexer
        active_writers = set()
        for w in var_writers:
            if var_readers & callers_of.get(w, set()):
                active_writers.add(w)

        if len(active_writers) != 1:
            continue
        if len(var_readers) < 2:
            continue

        writer = next(iter(active_writers))
        # Readers that also call the writer (producer-consumer cycle)
        cycle_participants = var_readers & callers_of.get(writer, set())
        if len(cycle_participants) < 2:
            continue

        cycle_size = len(cycle_participants)
        if cycle_size > best_cycle_size:
            best_cycle_size = cycle_size
            best_candidate = (var_name, writer, globals_[var_name])

    return best_candidate


# ---------------------------------------------------------------------------
# Phase 6: Identify NTs + SCCs
# ---------------------------------------------------------------------------

def find_reachable(
    call_graph: dict[str, set[str]], entry: str,
) -> set[str]:
    """BFS to find all functions reachable from entry."""
    visited = set()
    queue = [entry]
    while queue:
        func = queue.pop()
        if func in visited:
            continue
        visited.add(func)
        for callee in call_graph.get(func, set()):
            if callee not in visited:
                queue.append(callee)
    return visited


def transitively_calls(
    call_graph: dict[str, set[str]], source: str, target: str,
) -> bool:
    """Check if source transitively calls target (BFS)."""
    visited = set()
    queue = [source]
    while queue:
        func = queue.pop()
        if func == target:
            return True
        if func in visited:
            continue
        visited.add(func)
        for callee in call_graph.get(func, set()):
            if callee not in visited:
                queue.append(callee)
    return False


def identify_nonterminals(
    functions: dict[str, dict],
    call_graph: dict[str, set[str]],
    reads: dict[str, set[str]],
    entry: str,
    token_var: str,
    lexer: str,
) -> set[str]:
    """Identify nonterminal functions.

    A function f is an NT iff:
    1. f is reachable from entry
    2. f reads the token variable
    3. f transitively calls the lexer
    4. f is not the lexer
    """
    reachable = find_reachable(call_graph, entry)
    nts = set()
    for func in reachable:
        if func == lexer:
            continue
        if token_var not in reads.get(func, set()):
            continue
        if not transitively_calls(call_graph, func, lexer):
            continue
        nts.add(func)
    return nts


def tarjan_scc(graph: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan's algorithm for strongly connected components.

    Returns SCCs in reverse topological order (leaves first).
    Only considers nodes present as keys in graph.
    """
    index_counter = [0]
    stack: list[str] = []
    on_stack: set[str] = set()
    index: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    result: list[list[str]] = []

    def strongconnect(v: str) -> None:
        index[v] = index_counter[0]
        lowlink[v] = index_counter[0]
        index_counter[0] += 1
        stack.append(v)
        on_stack.add(v)

        for w in graph.get(v, set()):
            if w not in index:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], index[w])

        if lowlink[v] == index[v]:
            component: list[str] = []
            while True:
                w = stack.pop()
                on_stack.discard(w)
                component.append(w)
                if w == v:
                    break
            result.append(sorted(component))

    for v in sorted(graph):
        if v not in index:
            strongconnect(v)

    return result


def compute_nt_sccs(
    nts: set[str],
    call_graph: dict[str, set[str]],
) -> list[dict]:
    """Compute SCCs among nonterminals and classify them.

    Returns list of {"id": int, "functions": [...], "type": str}.
    Types: "mutual_recursion", "self_recursive", "simple".
    """
    # Restrict call graph to NTs
    nt_graph: dict[str, set[str]] = {}
    for nt in nts:
        nt_graph[nt] = call_graph.get(nt, set()) & nts

    raw_sccs = tarjan_scc(nt_graph)
    result = []
    for i, scc in enumerate(raw_sccs):
        if len(scc) > 1:
            scc_type = "mutual_recursion"
        elif len(scc) == 1 and scc[0] in nt_graph.get(scc[0], set()):
            scc_type = "self_recursive"
        else:
            scc_type = "simple"
        result.append({"id": i, "functions": scc, "type": scc_type})
    return result


# ---------------------------------------------------------------------------
# Phase 6b: Return struct extraction
# ---------------------------------------------------------------------------

def extract_return_struct(
    nodes: list[dict], functions: dict[str, dict], nts: set[str],
) -> dict | None:
    """Extract the struct definition matching NT return types.

    Walks top-level RecordDecl nodes and matches against the return types
    of nonterminal functions. Returns {"name", "tag", "fields"} or None.
    """
    # Collect NT return types
    nt_return_types = {functions[nt]["return_type"] for nt in nts}

    for node in nodes:
        if node.get("kind") != "RecordDecl":
            continue
        struct_name = node.get("name", "")
        if not struct_name:
            continue
        tag = f"struct {struct_name}"
        # Check if any NT returns this struct (as pointer or direct)
        matches = any(
            tag in rt or struct_name == rt or f"{struct_name} *" in rt
            for rt in nt_return_types
        )
        if not matches:
            continue
        # Check this is a definition (has FieldDecl children), not a forward decl
        fields = []
        for child in node.get("inner", []):
            if child.get("kind") == "FieldDecl":
                fields.append({
                    "name": child.get("name", ""),
                    "type": child.get("type", {}).get("qualType", ""),
                })
        if not fields:
            continue
        return {"name": struct_name, "tag": tag, "fields": fields}
    return None


# ---------------------------------------------------------------------------
# Phase 6c: Direct lexer call counting
# ---------------------------------------------------------------------------

def count_direct_lexer_calls(
    functions: dict[str, dict], nts: set[str], lexer: str,
) -> dict[str, int]:
    """Count direct calls to the lexer function within each NT's body.

    Returns {nt_name: count}. Only counts direct CallExpr to lexer,
    not transitive calls through other functions.
    """
    result = {}
    for nt_name in nts:
        count = _count_calls_to(functions[nt_name]["body"], lexer)
        result[nt_name] = count
    return result


def _count_calls_to(node: dict, target: str) -> int:
    """Count CallExpr nodes targeting a specific function in a subtree."""
    count = 0
    if node.get("kind") == "CallExpr":
        children = node.get("inner", [])
        if children:
            callee_name = _extract_callee_name(children[0])
            if callee_name == target:
                count += 1
    for child in node.get("inner", []):
        count += _count_calls_to(child, target)
    return count


# ---------------------------------------------------------------------------
# Phase 6d: Detect whether NT calls a callee before checking token variable
# ---------------------------------------------------------------------------

def detect_calls_first_nt(
    functions: dict[str, dict],
    nts: set[str],
    token_var: str,
) -> dict[str, bool]:
    """For each NT, determine if it calls another NT before comparing token_var.

    Returns {nt_name: True if the NT's first action is calling another NT}.
    This is used by the harness generator to decide entry sym mode:
    NTs that call a callee first don't need symbolic entry sym.

    Walks the body's statement list looking for the first "significant"
    action: either a CallExpr to another NT, or a comparison involving
    the token variable (if/switch on sym).
    """
    result = {}
    for nt_name in nts:
        body = functions[nt_name]["body"]
        result[nt_name] = _first_action_is_nt_call(
            body, nts - {nt_name}, token_var,
        )
    return result


def _first_action_is_nt_call(
    node: dict,
    other_nts: set[str],
    token_var: str,
) -> bool:
    """Check if the first significant action in node is calling another NT.

    Walks through CompoundStmt children sequentially. For each child:
    - If it's a DeclStmt containing an NT call → return True (e.g., x = sum())
    - If it's a DeclStmt with no NT call → skip (e.g., node *x;)
    - If it contains a CallExpr to another NT (no token check) → return True
    - If it contains a comparison with token_var → return False
    """
    kind = node.get("kind", "")

    if kind == "CompoundStmt":
        for child in node.get("inner", []):
            child_kind = child.get("kind", "")
            # Skip declarations (e.g., node *x = new_node(...))
            if child_kind == "DeclStmt":
                # But check if the DeclStmt contains a call to another NT
                if _contains_nt_call(child, other_nts):
                    return True
                continue
            # Check this statement
            has_nt_call = _contains_nt_call(child, other_nts)
            has_token_check = _contains_token_check(child, token_var)
            if has_nt_call and not has_token_check:
                return True
            if has_token_check:
                return False
            # If neither, continue to next statement
        return False

    return False


def _contains_nt_call(node: dict, other_nts: set[str]) -> bool:
    """Check if a subtree contains a CallExpr to any function in other_nts."""
    if node.get("kind") == "CallExpr":
        children = node.get("inner", [])
        if children:
            callee = _extract_callee_name(children[0])
            if callee in other_nts:
                return True
    for child in node.get("inner", []):
        if _contains_nt_call(child, other_nts):
            return True
    return False


def _contains_token_check(node: dict, token_var: str) -> bool:
    """Check if a subtree contains a comparison or switch on the token var."""
    kind = node.get("kind", "")
    if kind == "BinaryOperator" and node.get("opcode") in ("==", "!="):
        refs = _collect_var_refs(node)
        if token_var in refs:
            return True
    if kind == "SwitchStmt":
        children = node.get("inner", [])
        if children:
            refs = _collect_var_refs(children[0])
            if token_var in refs:
                return True
    if kind in ("IfStmt", "WhileStmt"):
        # Check the condition (first child)
        children = node.get("inner", [])
        if children:
            refs = _collect_var_refs(children[0])
            if token_var in refs:
                return True
    for child in node.get("inner", []):
        if _contains_token_check(child, token_var):
            return True
    return False


# ---------------------------------------------------------------------------
# Phase 7: Token enum detection
# ---------------------------------------------------------------------------

def detect_token_enum(
    functions: dict[str, dict],
    nts: set[str],
    enums: list[dict],
    token_var: str,
) -> dict | None:
    """Detect the token enum by finding == / != comparisons with the token var.

    Walks NT bodies for BinaryOperator == or != where one operand references
    the token variable and the other is an EnumConstantDecl. Groups by
    parent enum; the enum with the most matches wins.
    """
    # Build enum constant → (enum_index, value) mapping
    const_to_enum: dict[str, int] = {}
    for i, enum in enumerate(enums):
        for const_name in enum["constants"]:
            const_to_enum[const_name] = i

    # Count matches per enum
    enum_matches: dict[int, set[str]] = defaultdict(set)

    for nt_name in nts:
        body = functions[nt_name]["body"]
        _find_token_comparisons(body, token_var, const_to_enum, enum_matches)

    if not enum_matches:
        return None

    # Pick enum with most matches
    best_enum_idx = max(enum_matches, key=lambda i: len(enum_matches[i]))
    return {
        "constants": enums[best_enum_idx]["constants"],
        "count": len(enums[best_enum_idx]["constants"]),
        "matched_constants": sorted(enum_matches[best_enum_idx]),
    }


def _find_token_comparisons(
    node: dict,
    token_var: str,
    const_to_enum: dict[str, int],
    enum_matches: dict[int, set[str]],
) -> None:
    """Find == / != comparisons involving the token variable and enum constants."""
    kind = node.get("kind", "")
    if kind == "BinaryOperator" and node.get("opcode") in ("==", "!="):
        children = node.get("inner", [])
        if len(children) >= 2:
            refs = []
            for child in children:
                ref_info = _extract_ref_info(child)
                if ref_info:
                    refs.append(ref_info)
            # Check if one ref is the token var and the other is an enum constant
            has_token = any(
                name == token_var and kind == "VarDecl"
                for name, kind in refs
            )
            if has_token:
                for name, ref_kind in refs:
                    if ref_kind == "EnumConstantDecl" and name in const_to_enum:
                        enum_matches[const_to_enum[name]].add(name)

    # Also check SwitchStmt case values (switch(sym) { case X: ... })
    if kind == "SwitchStmt":
        children = node.get("inner", [])
        # First child of SwitchStmt is the condition
        if children:
            cond_refs = _collect_var_refs(children[0])
            if token_var in cond_refs:
                # Find CaseStmt children and extract their constant values
                _find_case_constants(node, const_to_enum, enum_matches)

    for child in node.get("inner", []):
        _find_token_comparisons(child, token_var, const_to_enum, enum_matches)


def _extract_ref_info(node: dict) -> tuple[str, str] | None:
    """Extract (name, kind) from a DeclRefExpr, walking through casts."""
    if node.get("kind") == "DeclRefExpr":
        ref = node.get("referencedDecl", {})
        return (ref.get("name", ""), ref.get("kind", ""))
    if node.get("kind") in ("ImplicitCastExpr", "ConstantExpr"):
        for child in node.get("inner", []):
            result = _extract_ref_info(child)
            if result:
                return result
    return None


def _collect_var_refs(node: dict) -> set[str]:
    """Collect all VarDecl reference names in a subtree."""
    result = set()
    if node.get("kind") == "DeclRefExpr":
        ref = node.get("referencedDecl", {})
        if ref.get("kind") == "VarDecl":
            result.add(ref.get("name", ""))
    for child in node.get("inner", []):
        result |= _collect_var_refs(child)
    return result


def _find_case_constants(
    node: dict,
    const_to_enum: dict[str, int],
    enum_matches: dict[int, set[str]],
) -> None:
    """Find EnumConstantDecl references in CaseStmt children."""
    if node.get("kind") == "CaseStmt":
        children = node.get("inner", [])
        if children:
            # First child of CaseStmt is the case value
            ref = _extract_ref_info(children[0])
            if ref:
                name, ref_kind = ref
                if ref_kind == "EnumConstantDecl" and name in const_to_enum:
                    enum_matches[const_to_enum[name]].add(name)
    for child in node.get("inner", []):
        _find_case_constants(child, const_to_enum, enum_matches)


# ---------------------------------------------------------------------------
# Phase 7b: Per-NT token comparisons
# ---------------------------------------------------------------------------

def get_nt_token_comparisons(
    functions: dict[str, dict],
    nts: set[str],
    token_var: str,
    const_to_enum: dict[str, int],
) -> dict[str, list[str]]:
    """For each NT, find which token constants it compares against."""
    result = {}
    for nt_name in nts:
        matches: dict[int, set[str]] = defaultdict(set)
        _find_token_comparisons(
            functions[nt_name]["body"], token_var, const_to_enum, matches,
        )
        all_consts: set[str] = set()
        for consts in matches.values():
            all_consts |= consts
        result[nt_name] = sorted(all_consts)
    return result


# ---------------------------------------------------------------------------
# Top-level pipeline
# ---------------------------------------------------------------------------

def analyze(source_file: str, entry: str) -> dict:
    """Run the full analysis pipeline and return results as a dict."""
    # Phase 1
    ast = parse_clang_ast(source_file)
    nodes = filter_to_source_file(ast, source_file)

    # Phase 2
    functions = extract_functions(nodes)
    globals_ = extract_globals(nodes)
    enums = extract_enums(nodes)

    # Phase 3
    call_graph = build_call_graph(functions)

    # Phase 4
    reads, writes = analyze_global_access(functions, globals_)

    # Phase 5
    token_info = identify_token_and_lexer(
        functions, globals_, reads, writes, call_graph,
    )
    if token_info is None:
        raise ValueError("Could not identify token variable and lexer")
    token_var, lexer, token_type = token_info

    # Phase 6
    nts = identify_nonterminals(
        functions, call_graph, reads, entry, token_var, lexer,
    )
    sccs = compute_nt_sccs(nts, call_graph)

    # Build SCC id mapping
    func_to_scc: dict[str, int] = {}
    for scc in sccs:
        for func in scc["functions"]:
            func_to_scc[func] = scc["id"]

    # Phase 6b: Return struct
    return_struct = extract_return_struct(nodes, functions, nts)

    # Phase 6c: Direct lexer calls
    direct_lexer_calls = count_direct_lexer_calls(functions, nts, lexer)

    # Phase 6d: Calls-first-NT detection
    calls_first_nt = detect_calls_first_nt(functions, nts, token_var)

    # Phase 7
    token_enum_info = detect_token_enum(functions, nts, enums, token_var)

    # Build const_to_enum for per-NT comparisons
    const_to_enum: dict[str, int] = {}
    for i, enum in enumerate(enums):
        for const_name in enum["constants"]:
            const_to_enum[const_name] = i
    nt_comparisons = get_nt_token_comparisons(
        functions, nts, token_var, const_to_enum,
    )

    # Assemble output
    nonterminals = {}
    for nt_name in sorted(nts):
        info = functions[nt_name]
        nt_callees = call_graph.get(nt_name, set())
        nonterminals[nt_name] = {
            "return_type": info["return_type"],
            "params": [p["name"] for p in info["params"]],
            "calls_lexer": lexer in nt_callees or transitively_calls(
                call_graph, nt_name, lexer,
            ),
            "calls_nts": sorted(nt_callees & nts),
            "self_recursive": nt_name in nt_callees,
            "scc_id": func_to_scc.get(nt_name),
            "token_comparisons": nt_comparisons.get(nt_name, []),
            "direct_lexer_calls": direct_lexer_calls.get(nt_name, 0),
            "calls_first_nt": calls_first_nt.get(nt_name, False),
        }

    serializable_call_graph = {
        k: sorted(v) for k, v in sorted(call_graph.items())
    }

    result = {
        "source_file": source_file,
        "entry_function": entry,
        "lexer": {
            "function": lexer,
            "token_variable": token_var,
            "token_type": token_type,
        },
        "globals": globals_,
        "nonterminals": nonterminals,
        "call_graph": serializable_call_graph,
        "sccs": sccs,
    }
    if token_enum_info:
        result["token_enum"] = {
            "constants": token_enum_info["constants"],
            "count": token_enum_info["count"],
        }
    if return_struct:
        result["return_struct"] = return_struct
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Analyze recursive-descent parser structure from C source",
    )
    parser.add_argument("source_file", help="C source file to analyze")
    parser.add_argument("--entry", required=True, help="Entry function name")
    args = parser.parse_args()

    result = analyze(args.source_file, args.entry)
    json.dump(result, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
