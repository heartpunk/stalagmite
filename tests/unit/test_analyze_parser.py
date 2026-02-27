"""Unit tests for analyze_parser.py — one test per phase."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import analyze_parser as ap


# ---------------------------------------------------------------------------
# Phase 1: Source file filtering
# ---------------------------------------------------------------------------

class TestFilterToSourceFile:
    def test_filters_by_filename(self):
        ast = {
            "inner": [
                {"kind": "TypedefDecl", "name": "size_t", "loc": {"file": "/usr/include/stddef.h"}},
                {"kind": "EnumDecl", "loc": {"file": "subjects/tinyc/tiny_orig.c"}},
                {"kind": "VarDecl", "name": "sym", "loc": {}},  # inherited
            ]
        }
        result = ap.filter_to_source_file(ast, "subjects/tinyc/tiny_orig.c")
        assert len(result) == 2
        assert result[0]["kind"] == "EnumDecl"
        assert result[1]["kind"] == "VarDecl"

    def test_propagates_file_correctly(self):
        ast = {
            "inner": [
                {"kind": "A", "loc": {"file": "/usr/include/stdio.h"}},
                {"kind": "B", "loc": {}},  # still stdio.h
                {"kind": "C", "loc": {"file": "my_file.c"}},
                {"kind": "D", "loc": {}},  # now my_file.c
                {"kind": "E", "loc": {"file": "/usr/include/stdlib.h"}},
                {"kind": "F", "loc": {}},  # stdlib.h
            ]
        }
        result = ap.filter_to_source_file(ast, "my_file.c")
        assert len(result) == 2
        assert result[0]["kind"] == "C"
        assert result[1]["kind"] == "D"

    def test_empty_ast(self):
        assert ap.filter_to_source_file({"inner": []}, "foo.c") == []


# ---------------------------------------------------------------------------
# Phase 2: Declaration extraction
# ---------------------------------------------------------------------------

class TestExtractFunctions:
    def test_extracts_function_with_body(self):
        nodes = [{
            "kind": "FunctionDecl",
            "name": "foo",
            "type": {"qualType": "int (char *)"},
            "inner": [
                {"kind": "ParmVarDecl", "name": "s", "type": {"qualType": "char *"}},
                {"kind": "CompoundStmt", "inner": []},
            ],
        }]
        funcs = ap.extract_functions(nodes)
        assert "foo" in funcs
        assert funcs["foo"]["return_type"] == "int"
        assert funcs["foo"]["params"] == [{"name": "s", "type": "char *"}]

    def test_skips_forward_declaration(self):
        nodes = [{
            "kind": "FunctionDecl",
            "name": "bar",
            "type": {"qualType": "void ()"},
            "inner": [],  # no CompoundStmt
        }]
        assert ap.extract_functions(nodes) == {}

    def test_extracts_pointer_return_type(self):
        nodes = [{
            "kind": "FunctionDecl",
            "name": "term",
            "type": {"qualType": "node *()"},
            "inner": [{"kind": "CompoundStmt", "inner": []}],
        }]
        funcs = ap.extract_functions(nodes)
        assert funcs["term"]["return_type"] == "node *"


class TestExtractGlobals:
    def test_extracts_globals(self):
        nodes = [
            {"kind": "VarDecl", "name": "sym", "type": {"qualType": "int"}},
            {"kind": "VarDecl", "name": "ch", "type": {"qualType": "int"}},
        ]
        globals_ = ap.extract_globals(nodes)
        assert globals_ == {"sym": "int", "ch": "int"}

    def test_ignores_non_vardecl(self):
        nodes = [{"kind": "FunctionDecl", "name": "foo"}]
        assert ap.extract_globals(nodes) == {}


class TestExtractEnums:
    def test_auto_increment(self):
        nodes = [{
            "kind": "EnumDecl",
            "inner": [
                {"kind": "EnumConstantDecl", "name": "A"},
                {"kind": "EnumConstantDecl", "name": "B"},
                {"kind": "EnumConstantDecl", "name": "C"},
            ],
        }]
        enums = ap.extract_enums(nodes)
        assert len(enums) == 1
        assert enums[0]["constants"] == {"A": 0, "B": 1, "C": 2}

    def test_explicit_value(self):
        nodes = [{
            "kind": "EnumDecl",
            "inner": [
                {"kind": "EnumConstantDecl", "name": "X", "inner": [
                    {"kind": "ConstantExpr", "value": "10"},
                ]},
                {"kind": "EnumConstantDecl", "name": "Y"},
            ],
        }]
        enums = ap.extract_enums(nodes)
        assert enums[0]["constants"] == {"X": 10, "Y": 11}


# ---------------------------------------------------------------------------
# Phase 3: Call graph
# ---------------------------------------------------------------------------

class TestCallGraph:
    def test_simple_call(self):
        functions = {
            "main": {
                "return_type": "int", "params": [],
                "body": {
                    "kind": "CompoundStmt",
                    "inner": [{
                        "kind": "CallExpr",
                        "inner": [{
                            "kind": "ImplicitCastExpr",
                            "inner": [{
                                "kind": "DeclRefExpr",
                                "referencedDecl": {"kind": "FunctionDecl", "name": "foo"},
                            }],
                        }],
                    }],
                },
            },
            "foo": {
                "return_type": "void", "params": [],
                "body": {"kind": "CompoundStmt", "inner": []},
            },
        }
        cg = ap.build_call_graph(functions)
        assert cg["main"] == {"foo"}
        assert cg["foo"] == set()

    def test_ignores_external_calls(self):
        functions = {
            "main": {
                "return_type": "int", "params": [],
                "body": {
                    "kind": "CompoundStmt",
                    "inner": [{
                        "kind": "CallExpr",
                        "inner": [{
                            "kind": "ImplicitCastExpr",
                            "inner": [{
                                "kind": "DeclRefExpr",
                                "referencedDecl": {"kind": "FunctionDecl", "name": "printf"},
                            }],
                        }],
                    }],
                },
            },
        }
        cg = ap.build_call_graph(functions)
        assert cg["main"] == set()


# ---------------------------------------------------------------------------
# Phase 4: Read/write analysis
# ---------------------------------------------------------------------------

class TestGlobalAccess:
    def _make_assign(self, var_name: str, rhs_var: str | None = None):
        """Build an AST node for `var_name = rhs_var` or `var_name = 0`."""
        rhs = (
            {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": rhs_var}}
            if rhs_var else
            {"kind": "IntegerLiteral", "value": "0"}
        )
        return {
            "kind": "BinaryOperator", "opcode": "=",
            "inner": [
                {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": var_name}},
                rhs,
            ],
        }

    def test_write_detected(self):
        functions = {
            "f": {
                "return_type": "void", "params": [],
                "body": {"kind": "CompoundStmt", "inner": [self._make_assign("sym")]},
            },
        }
        reads, writes = ap.analyze_global_access(functions, {"sym": "int"})
        assert "sym" in writes["f"]
        assert "sym" not in reads["f"]

    def test_read_detected(self):
        functions = {
            "f": {
                "return_type": "void", "params": [],
                "body": {
                    "kind": "CompoundStmt",
                    "inner": [{
                        "kind": "DeclRefExpr",
                        "referencedDecl": {"kind": "VarDecl", "name": "sym"},
                    }],
                },
            },
        }
        reads, writes = ap.analyze_global_access(functions, {"sym": "int"})
        assert "sym" in reads["f"]
        assert "sym" not in writes["f"]

    def test_assign_rhs_is_read(self):
        functions = {
            "f": {
                "return_type": "void", "params": [],
                "body": {"kind": "CompoundStmt", "inner": [self._make_assign("x", "sym")]},
            },
        }
        reads, writes = ap.analyze_global_access(functions, {"sym": "int", "x": "int"})
        assert "sym" in reads["f"]
        assert "x" in writes["f"]


# ---------------------------------------------------------------------------
# Phase 5: Token variable + lexer identification
# ---------------------------------------------------------------------------

class TestTokenLexerIdentification:
    def test_identifies_sym_and_next_sym(self):
        functions = {f: {"body": {}} for f in ["next_sym", "term", "sum", "test"]}
        globals_ = {"sym": "int", "ch": "int"}
        reads = {
            "next_sym": {"ch"},
            "term": {"sym"},
            "sum": {"sym"},
            "test": {"sym"},
        }
        writes = {
            "next_sym": {"sym"},
            "term": set(),
            "sum": set(),
            "test": set(),
        }
        call_graph = {
            "next_sym": set(),
            "term": {"next_sym"},
            "sum": {"next_sym", "term"},
            "test": {"next_sym", "sum"},
        }
        result = ap.identify_token_and_lexer(functions, globals_, reads, writes, call_graph)
        assert result is not None
        token_var, lexer, token_type = result
        assert token_var == "sym"
        assert lexer == "next_sym"
        assert token_type == "int"

    def test_excludes_main_as_initializer(self):
        functions = {f: {"body": {}} for f in ["main", "lexer", "nt1", "nt2"]}
        globals_ = {"tok": "int"}
        reads = {"main": set(), "lexer": set(), "nt1": {"tok"}, "nt2": {"tok"}}
        writes = {"main": {"tok"}, "lexer": {"tok"}, "nt1": set(), "nt2": set()}
        # main writes tok but nobody calls main from among tok's readers
        # lexer writes tok and nt1/nt2 call lexer
        call_graph = {
            "main": {"nt1"},
            "lexer": set(),
            "nt1": {"lexer"},
            "nt2": {"lexer"},
        }
        result = ap.identify_token_and_lexer(functions, globals_, reads, writes, call_graph)
        assert result is not None
        assert result[1] == "lexer"

    def test_no_candidate(self):
        functions = {"f": {"body": {}}}
        globals_ = {"x": "int"}
        reads = {"f": set()}
        writes = {"f": {"x"}}
        call_graph = {"f": set()}
        assert ap.identify_token_and_lexer(functions, globals_, reads, writes, call_graph) is None


# ---------------------------------------------------------------------------
# Phase 6: NT identification + SCCs
# ---------------------------------------------------------------------------

class TestNTIdentification:
    def test_identifies_nts(self):
        call_graph = {
            "program": {"next_sym", "statement"},
            "statement": {"next_sym", "expr", "paren_expr", "statement"},
            "expr": {"next_sym", "test", "expr"},
            "test": {"next_sym", "sum"},
            "sum": {"next_sym", "term"},
            "term": {"next_sym", "paren_expr"},
            "paren_expr": {"next_sym", "expr"},
            "next_sym": set(),
            "new_node": set(),
            "syntax_error": set(),
        }
        reads = {
            "program": {"sym"}, "statement": {"sym"}, "expr": {"sym"},
            "test": {"sym"}, "sum": {"sym"}, "term": {"sym"},
            "paren_expr": {"sym"}, "next_sym": set(),
            "new_node": set(), "syntax_error": set(),
        }
        functions = {f: {} for f in call_graph}
        nts = ap.identify_nonterminals(
            functions, call_graph, reads, "program", "sym", "next_sym",
        )
        assert nts == {"program", "statement", "expr", "test", "sum", "term", "paren_expr"}

    def test_excludes_lexer(self):
        call_graph = {"entry": {"lex"}, "lex": set()}
        reads = {"entry": {"tok"}, "lex": {"tok"}}
        functions = {f: {} for f in call_graph}
        nts = ap.identify_nonterminals(functions, call_graph, reads, "entry", "tok", "lex")
        assert "lex" not in nts

    def test_excludes_non_reader(self):
        call_graph = {"entry": {"lex", "helper"}, "lex": set(), "helper": {"lex"}}
        reads = {"entry": {"tok"}, "lex": set(), "helper": set()}
        functions = {f: {} for f in call_graph}
        nts = ap.identify_nonterminals(functions, call_graph, reads, "entry", "tok", "lex")
        assert "helper" not in nts


class TestReachability:
    def test_finds_all_reachable(self):
        cg = {"a": {"b", "c"}, "b": {"d"}, "c": set(), "d": set(), "e": set()}
        assert ap.find_reachable(cg, "a") == {"a", "b", "c", "d"}

    def test_handles_cycles(self):
        cg = {"a": {"b"}, "b": {"a"}}
        assert ap.find_reachable(cg, "a") == {"a", "b"}


class TestTarjanSCC:
    def test_single_scc(self):
        graph = {"a": {"b"}, "b": {"a"}}
        sccs = ap.tarjan_scc(graph)
        assert len(sccs) == 1
        assert sorted(sccs[0]) == ["a", "b"]

    def test_multiple_sccs(self):
        graph = {"a": {"b"}, "b": {"a"}, "c": {"a"}}
        sccs = ap.tarjan_scc(graph)
        assert len(sccs) == 2

    def test_self_loop(self):
        graph = {"a": {"a"}}
        sccs = ap.tarjan_scc(graph)
        assert len(sccs) == 1
        assert sccs[0] == ["a"]

    def test_no_edges(self):
        graph = {"a": set(), "b": set()}
        sccs = ap.tarjan_scc(graph)
        assert len(sccs) == 2


class TestNTSCCs:
    def test_classifies_correctly(self):
        nts = {"a", "b", "c", "d"}
        call_graph = {
            "a": {"b"}, "b": {"a"},  # mutual
            "c": {"c"},               # self-recursive
            "d": set(),               # simple
        }
        sccs = ap.compute_nt_sccs(nts, call_graph)
        types = {scc["type"] for scc in sccs}
        assert "mutual_recursion" in types
        assert "self_recursive" in types
        assert "simple" in types


# ---------------------------------------------------------------------------
# Phase 7: Token enum detection
# ---------------------------------------------------------------------------

class TestMarkGlobalRefs:
    def test_marks_global_var_ref(self):
        node = {
            "kind": "DeclRefExpr",
            "referencedDecl": {"kind": "VarDecl", "name": "sym"},
        }
        target: set[str] = set()
        ap._mark_global_refs(node, {"sym"}, target)
        assert "sym" in target

    def test_ignores_non_global(self):
        node = {
            "kind": "DeclRefExpr",
            "referencedDecl": {"kind": "VarDecl", "name": "local_var"},
        }
        target: set[str] = set()
        ap._mark_global_refs(node, {"sym"}, target)
        assert target == set()

    def test_walks_nested_children(self):
        node = {
            "kind": "CompoundStmt",
            "inner": [{
                "kind": "ImplicitCastExpr",
                "inner": [{
                    "kind": "DeclRefExpr",
                    "referencedDecl": {"kind": "VarDecl", "name": "sym"},
                }],
            }],
        }
        target: set[str] = set()
        ap._mark_global_refs(node, {"sym"}, target)
        assert "sym" in target

    def test_ignores_enum_constant(self):
        node = {
            "kind": "DeclRefExpr",
            "referencedDecl": {"kind": "EnumConstantDecl", "name": "ID"},
        }
        target: set[str] = set()
        ap._mark_global_refs(node, {"ID"}, target)
        assert target == set()


class TestCollectVarRefs:
    def test_collects_var_refs(self):
        node = {
            "kind": "ImplicitCastExpr",
            "inner": [{
                "kind": "DeclRefExpr",
                "referencedDecl": {"kind": "VarDecl", "name": "sym"},
            }],
        }
        assert ap._collect_var_refs(node) == {"sym"}

    def test_collects_multiple(self):
        node = {
            "kind": "BinaryOperator", "opcode": "+",
            "inner": [
                {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": "a"}},
                {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": "b"}},
            ],
        }
        assert ap._collect_var_refs(node) == {"a", "b"}

    def test_ignores_enum_refs(self):
        node = {
            "kind": "DeclRefExpr",
            "referencedDecl": {"kind": "EnumConstantDecl", "name": "FOO"},
        }
        assert ap._collect_var_refs(node) == set()

    def test_empty_node(self):
        assert ap._collect_var_refs({"kind": "IntegerLiteral", "value": "0"}) == set()


class TestFindCaseConstants:
    def test_finds_case_enum_constants(self):
        node = {
            "kind": "CaseStmt",
            "inner": [
                {"kind": "ConstantExpr", "inner": [
                    {"kind": "DeclRefExpr",
                     "referencedDecl": {"kind": "EnumConstantDecl", "name": "IF_SYM"}},
                ]},
                {"kind": "CompoundStmt", "inner": []},
            ],
        }
        const_to_enum = {"IF_SYM": 0, "WHILE_SYM": 0}
        matches: dict[int, set[str]] = {}
        from collections import defaultdict
        matches = defaultdict(set)
        ap._find_case_constants(node, const_to_enum, matches)
        assert "IF_SYM" in matches[0]

    def test_nested_case_stmts(self):
        node = {
            "kind": "CompoundStmt",
            "inner": [
                {"kind": "CaseStmt", "inner": [
                    {"kind": "ImplicitCastExpr", "inner": [
                        {"kind": "DeclRefExpr",
                         "referencedDecl": {"kind": "EnumConstantDecl", "name": "A"}},
                    ]},
                ]},
                {"kind": "CaseStmt", "inner": [
                    {"kind": "ImplicitCastExpr", "inner": [
                        {"kind": "DeclRefExpr",
                         "referencedDecl": {"kind": "EnumConstantDecl", "name": "B"}},
                    ]},
                ]},
            ],
        }
        const_to_enum = {"A": 0, "B": 0}
        from collections import defaultdict
        matches = defaultdict(set)
        ap._find_case_constants(node, const_to_enum, matches)
        assert matches[0] == {"A", "B"}


class TestGetNTTokenComparisons:
    def _make_eq(self, var: str, const: str):
        return {
            "kind": "BinaryOperator", "opcode": "==",
            "inner": [
                {"kind": "ImplicitCastExpr", "inner": [
                    {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": var}},
                ]},
                {"kind": "ImplicitCastExpr", "inner": [
                    {"kind": "DeclRefExpr", "referencedDecl": {"kind": "EnumConstantDecl", "name": const}},
                ]},
            ],
        }

    def test_per_nt_comparisons(self):
        functions = {
            "nt1": {"body": {"kind": "CompoundStmt", "inner": [
                self._make_eq("sym", "ID"),
                self._make_eq("sym", "INT"),
            ]}},
            "nt2": {"body": {"kind": "CompoundStmt", "inner": [
                self._make_eq("sym", "LPAR"),
            ]}},
        }
        const_to_enum = {"ID": 0, "INT": 0, "LPAR": 0}
        result = ap.get_nt_token_comparisons(functions, {"nt1", "nt2"}, "sym", const_to_enum)
        assert set(result["nt1"]) == {"ID", "INT"}
        assert result["nt2"] == ["LPAR"]

    def test_empty_nt_set(self):
        result = ap.get_nt_token_comparisons({}, set(), "sym", {})
        assert result == {}


class TestTokenEnumDetection:
    def _make_eq_comparison(self, var_name: str, const_name: str, const_kind: str = "EnumConstantDecl"):
        """Build an AST node for `var_name == const_name`."""
        return {
            "kind": "BinaryOperator", "opcode": "==",
            "inner": [
                {"kind": "ImplicitCastExpr", "inner": [
                    {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": var_name}},
                ]},
                {"kind": "ImplicitCastExpr", "inner": [
                    {"kind": "DeclRefExpr", "referencedDecl": {"kind": const_kind, "name": const_name}},
                ]},
            ],
        }

    def test_detects_token_enum(self):
        functions = {
            "nt1": {
                "body": {"kind": "CompoundStmt", "inner": [
                    self._make_eq_comparison("sym", "IF_SYM"),
                    self._make_eq_comparison("sym", "WHILE_SYM"),
                ]},
            },
        }
        enums = [{"name": None, "constants": {"IF_SYM": 0, "WHILE_SYM": 1, "LBRA": 2}}]
        result = ap.detect_token_enum(functions, {"nt1"}, enums, "sym")
        assert result is not None
        assert result["count"] == 3
        assert "IF_SYM" in result["matched_constants"]
        assert "WHILE_SYM" in result["matched_constants"]

    def test_no_enums_returns_none(self):
        functions = {"nt1": {"body": {"kind": "CompoundStmt", "inner": []}}}
        assert ap.detect_token_enum(functions, {"nt1"}, [], "sym") is None

    def test_ne_comparison_detected(self):
        functions = {
            "nt1": {
                "body": {"kind": "CompoundStmt", "inner": [{
                    "kind": "BinaryOperator", "opcode": "!=",
                    "inner": [
                        {"kind": "ImplicitCastExpr", "inner": [
                            {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": "sym"}},
                        ]},
                        {"kind": "ImplicitCastExpr", "inner": [
                            {"kind": "DeclRefExpr", "referencedDecl": {"kind": "EnumConstantDecl", "name": "EOI"}},
                        ]},
                    ],
                }]},
            },
        }
        enums = [{"name": None, "constants": {"EOI": 15}}]
        result = ap.detect_token_enum(functions, {"nt1"}, enums, "sym")
        assert result is not None
        assert "EOI" in result["matched_constants"]

    def test_switch_stmt_detected(self):
        """Token comparisons via switch(sym) { case X: ... } are detected."""
        functions = {
            "nt1": {
                "body": {"kind": "CompoundStmt", "inner": [{
                    "kind": "SwitchStmt",
                    "inner": [
                        # condition: sym
                        {"kind": "ImplicitCastExpr", "inner": [
                            {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": "sym"}},
                        ]},
                        # body with CaseStmts
                        {"kind": "CompoundStmt", "inner": [
                            {"kind": "CaseStmt", "inner": [
                                {"kind": "ImplicitCastExpr", "inner": [
                                    {"kind": "DeclRefExpr",
                                     "referencedDecl": {"kind": "EnumConstantDecl", "name": "LBRA"}},
                                ]},
                            ]},
                            {"kind": "CaseStmt", "inner": [
                                {"kind": "ImplicitCastExpr", "inner": [
                                    {"kind": "DeclRefExpr",
                                     "referencedDecl": {"kind": "EnumConstantDecl", "name": "RBRA"}},
                                ]},
                            ]},
                        ]},
                    ],
                }]},
            },
        }
        enums = [{"name": None, "constants": {"LBRA": 4, "RBRA": 5}}]
        result = ap.detect_token_enum(functions, {"nt1"}, enums, "sym")
        assert result is not None
        assert set(result["matched_constants"]) == {"LBRA", "RBRA"}

    def test_picks_enum_with_most_matches(self):
        """When constants come from multiple enums, picks the one with more matches."""
        functions = {
            "nt1": {
                "body": {"kind": "CompoundStmt", "inner": [
                    self._make_eq_comparison("sym", "A"),
                    self._make_eq_comparison("sym", "B"),
                    self._make_eq_comparison("sym", "X"),
                ]},
            },
        }
        enums = [
            {"name": "e1", "constants": {"A": 0, "B": 1}},
            {"name": "e2", "constants": {"X": 0}},
        ]
        result = ap.detect_token_enum(functions, {"nt1"}, enums, "sym")
        assert result is not None
        assert result["constants"] == {"A": 0, "B": 1}


# ---------------------------------------------------------------------------
# Pipeline (analyze) — lightweight unit tests
# ---------------------------------------------------------------------------

class TestAnalyzePipeline:
    def test_analyze_raises_on_no_token_var(self, monkeypatch):
        """analyze() raises ValueError when no token variable is found."""
        monkeypatch.setattr(ap, "parse_clang_ast", lambda f: {"inner": []})
        monkeypatch.setattr(ap, "filter_to_source_file", lambda a, f: [])
        with pytest.raises(ValueError, match="Could not identify token variable"):
            ap.analyze("fake.c", "entry")

    def test_analyze_end_to_end(self, monkeypatch):
        """Lightweight end-to-end test using mock data (no clang)."""
        # Build a minimal parser graph
        body_empty = {"kind": "CompoundStmt", "inner": []}
        eq_node = lambda var, const: {
            "kind": "BinaryOperator", "opcode": "==",
            "inner": [
                {"kind": "ImplicitCastExpr", "inner": [
                    {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": var}},
                ]},
                {"kind": "ImplicitCastExpr", "inner": [
                    {"kind": "DeclRefExpr", "referencedDecl": {"kind": "EnumConstantDecl", "name": const}},
                ]},
            ],
        }
        call_node = lambda name: {
            "kind": "CallExpr",
            "inner": [{"kind": "ImplicitCastExpr", "inner": [
                {"kind": "DeclRefExpr", "referencedDecl": {"kind": "FunctionDecl", "name": name}},
            ]}],
        }
        read_node = lambda name: {
            "kind": "DeclRefExpr",
            "referencedDecl": {"kind": "VarDecl", "name": name},
        }
        write_node = lambda var: {
            "kind": "BinaryOperator", "opcode": "=",
            "inner": [
                {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": var}},
                {"kind": "IntegerLiteral", "value": "0"},
            ],
        }

        nodes = [
            {"kind": "EnumDecl", "inner": [
                {"kind": "EnumConstantDecl", "name": "TOK_A"},
                {"kind": "EnumConstantDecl", "name": "TOK_B"},
            ]},
            {"kind": "VarDecl", "name": "tok", "type": {"qualType": "int"}},
            # lexer: writes tok
            {"kind": "FunctionDecl", "name": "lex", "type": {"qualType": "void ()"},
             "inner": [{"kind": "CompoundStmt", "inner": [write_node("tok")]}]},
            # nt1: reads tok, calls lex, compares tok == TOK_A
            {"kind": "FunctionDecl", "name": "nt1", "type": {"qualType": "int ()"},
             "inner": [{"kind": "CompoundStmt", "inner": [
                 read_node("tok"), call_node("lex"), eq_node("tok", "TOK_A"),
             ]}]},
            # nt2: reads tok, calls lex, compares tok == TOK_B
            {"kind": "FunctionDecl", "name": "nt2", "type": {"qualType": "int ()"},
             "inner": [{"kind": "CompoundStmt", "inner": [
                 read_node("tok"), call_node("lex"), call_node("nt1"),
                 eq_node("tok", "TOK_B"),
             ]}]},
        ]

        monkeypatch.setattr(ap, "parse_clang_ast", lambda f: {"inner": nodes})
        monkeypatch.setattr(ap, "filter_to_source_file", lambda a, f: nodes)

        result = ap.analyze("fake.c", "nt2")
        assert result["lexer"]["function"] == "lex"
        assert result["lexer"]["token_variable"] == "tok"
        assert set(result["nonterminals"].keys()) == {"nt1", "nt2"}
        assert result["token_enum"]["constants"] == {"TOK_A": 0, "TOK_B": 1}


class TestCompoundAssignment:
    def test_compound_assign_is_read_and_write(self):
        """Compound assignment like `sym += 1` should be both read and write."""
        functions = {
            "f": {
                "return_type": "void", "params": [],
                "body": {"kind": "CompoundStmt", "inner": [{
                    "kind": "BinaryOperator", "opcode": "+=",
                    "inner": [
                        {"kind": "DeclRefExpr", "referencedDecl": {"kind": "VarDecl", "name": "sym"}},
                        {"kind": "IntegerLiteral", "value": "1"},
                    ],
                }]},
            },
        }
        reads, writes = ap.analyze_global_access(functions, {"sym": "int"})
        assert "sym" in writes["f"]
        assert "sym" in reads["f"]


class TestUnaryOperator:
    def test_increment_is_read_and_write(self):
        """Unary ++ on a global should be both read and write."""
        functions = {
            "f": {
                "return_type": "void", "params": [],
                "body": {"kind": "CompoundStmt", "inner": [{
                    "kind": "UnaryOperator", "opcode": "++",
                    "inner": [{
                        "kind": "DeclRefExpr",
                        "referencedDecl": {"kind": "VarDecl", "name": "counter"},
                    }],
                }]},
            },
        }
        reads, writes = ap.analyze_global_access(functions, {"counter": "int"})
        assert "counter" in writes["f"]
        assert "counter" in reads["f"]
