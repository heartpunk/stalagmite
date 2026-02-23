# Compositional Symbolic Execution for Grammar Extraction

## Core Idea

When symbolically executing a recursive descent parser to extract its grammar,
**stub out sub-nonterminals** instead of actually executing them. Each NT is
analyzed in isolation; its *summary* (what it can return, what tokens it
consumes) is used as a stub when analyzing parent NTs.

This eliminates the fundamental problem: recursive descent parsers have mutually
recursive functions (`expr → test → sum → term → paren_expr → expr → ...`), and
KLEE's bounded exploration (recursion limits, memory caps, timeouts) prevents it
from completing deep paths. No search strategy (BFS, DFS, covnew) solves this —
BFS drowns in breadth, DFS gets stuck in one deep branch, covnew stops
terminating paths once instructions are "covered."

## The Problem (Concrete)

For `tinyc`'s `expr()`:

```
expr ::= test | id '=' expr
```

The assign branch requires:
1. `expr()` calls `test()` (which calls `sum()` → `term()`)
2. `test()` must fully **complete and return**
3. Back in `expr()`, check `sym == EQUAL`
4. If yes, recursively call `expr()` for the RHS — which must also complete

With KLEE at recursion-limit=10, DFS explores the first symbolic branch at each
fork and dives into `term → paren_expr → expr → ...` chains, never backtracking
to try the simple INT case. With BFS, the combinatorial explosion of shallow
states prevents reaching assign within any timeout. We empirically confirmed:

- BFS + byte-level + limit 6: 0 assign hits in 10 minutes (50k+ tests)
- BFS + byte-level + limit 10: 0 assign hits in 10 minutes (stuck in lexer)
- covnew + token-level: 0 completed paths at all (112k tests, 4GB OOM)
- DFS + token-level: 0 completed paths (stuck in paren_expr recursion)
- DFS + targeted (force ID EQUAL prefix): 1 ASSIGN marker but 0 completions

## The Solution: NT Stubs

Instead of calling the real `test()` from `expr()`, replace it with:

```c
node *test(void) {
    int kind;
    klee_make_symbolic(&kind, sizeof(kind), "test_kind");
    klee_assume(kind == VAR || kind == CST);
    node *x = new_node(kind);
    next_sym();  // advance token stream (test consumed some tokens)
    return x;
}
```

Now `expr()` calls this stub, gets back immediately, and checks `sym == EQUAL`.
KLEE explores 2×9 = 18 states (2 kinds × 9 possible next tokens) instead of
billions. The assign branch is reachable in **2 stack frames**.

## General Pattern

For any NT `A` that calls NT `B`:

1. **Analyze `B` in isolation** — run KLEE on `B()` directly, extract:
   - What node kinds it can return
   - How many tokens it consumes (or: it advances `sym` to some symbolic value)
   - Side effects on global state (e.g., `id_name`, `int_val`)

2. **Generate a stub for `B`** — a function that:
   - `klee_make_symbolic` over the return kind
   - `klee_assume` constrains kind to values observed in step 1
   - Calls `next_sym()` to advance the token stream
   - Returns a node with the symbolic kind

3. **Analyze `A` with `B` stubbed** — compile with `-DB=_real_B`, link with stub.
   KLEE explores only `A`'s own branching logic, never recursing into `B`.

4. **Merge results** — grammar rules from all NT analyses combine into the full
   grammar.

## This IS the Co-Refinement Loop

This directly instantiates the paper's oracle/co-refinement framework:

- **Oracle** = the stub for NT `B`, derived from a previous KLEE run on `B`
- **Refinement** = when analysis of `A` reveals that `B`'s stub was
  over-approximate (returns kinds that can't actually appear in `A`'s context),
  tighten the stub and re-run
- **Convergence** = when no new grammar rules are discovered in any NT's
  analysis, the extraction is complete

The key insight: **each KLEE run is shallow and fast** (no deep recursion),
but the composition of all runs covers the full grammar. The co-refinement
loop handles the feedback between NTs.

## Implementation Sketch

```python
def extract_grammar(parser_source, entry_nt, all_nts):
    """Iterative compositional grammar extraction."""
    summaries = {}  # NT name → {return_kinds, token_advance}
    grammar = {}    # NT name → set of productions

    # Phase 1: analyze each NT in isolation with all sub-NTs stubbed
    for nt in topological_sort(all_nts):  # leaves first
        stubs = {dep: make_stub(summaries[dep]) for dep in deps(nt)}
        klee_output = run_klee(nt, stubs)
        summaries[nt] = extract_summary(klee_output)
        grammar[nt] = extract_productions(klee_output)

    # Phase 2: refine until convergence
    changed = True
    while changed:
        changed = False
        for nt in all_nts:
            stubs = {dep: make_stub(summaries[dep]) for dep in deps(nt)}
            klee_output = run_klee(nt, stubs)
            new_productions = extract_productions(klee_output)
            if new_productions != grammar[nt]:
                grammar[nt] = new_productions
                summaries[nt] = extract_summary(klee_output)
                changed = True

    return grammar
```

## Comparison with STALAGMITE

STALAGMITE operates at the byte level and uses its own loop/recursion analysis
pass. It works but is slow (4 hours on tinyc on the same hardware where our
marker-based extraction takes minutes). The compositional approach could be
layered on top of either system:

- **STALAGMITE + composition**: stub out recursive calls at the LLVM bitcode
  level, let STALAGMITE's analysis handle each NT in isolation
- **Marker-based + composition**: what we're implementing here — stub at source
  level with `-D` renames, use constraint markers for production extraction

The compositional approach is orthogonal to the extraction mechanism. It's a
strategy for *how to drive* symbolic execution, not *how to interpret* the
results.

## Status

- [x] Byte-level harness entering at `term()` — works, extracts full grammar
      with global feature scan for deep productions
- [x] Token-level harness entering at `expr()` — confirms search strategy
      limitations empirically
- [x] Targeted harness (force assign prefix) — confirms recursion limit is the
      bottleneck, not search strategy
- [ ] NT-stub approach for `expr()` with `test()` stubbed — **next step**
- [ ] Generalized stub generation from KLEE summaries
- [ ] Multi-phase scheduler orchestrating all strategies
