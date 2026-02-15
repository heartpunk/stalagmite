# Learnability Framework Applied to STALAGMITE: Concrete Analysis

## The Controllability Check IS a ∀∃ Hyperproperty

Our `extractionDims_controllable` theorem says:

```
∀ s₁ s₂ ℓ,  relevant(s₁) →
  project(X, s₁) = project(X, s₂) →
  (∃ s₁', behavior(s₁, ℓ, s₁')) →
  (∃ s₂', behavior(s₂, ℓ, s₂'))
```

Negated (what a disagreement looks like):

```
∃ s₁ s₂ ℓ,
  relevant(s₁) ∧
  project(X, s₁) = project(X, s₂) ∧
  (∃ s₁', behavior(s₁, ℓ, s₁')) ∧
  (∀ s₂', ¬behavior(s₂, ℓ, s₂'))     ← the ∀ is the hard part
```

That inner `∀ s₂'` is what makes this a ∀∃ hyperproperty problem
(Correnson et al., OOPSLA 2024). Finding a disagreement requires:
- ∃ finding a trace where s₁ takes ℓ  (existential — KLEE can do this)
- ∀ proving no trace from s₂ takes ℓ  (universal — need exhaustiveness)

## What "State" Concretely IS in STALAGMITE

A KLEE trace for a parser gives, for each input position i:

```python
trace[i] = {
    "executioncontext": [
        {"callsite": "0xABC", "callee": "parse_statement", "loopiterations": [0]},
        {"callsite": "0xDEF", "callee": "parse_program",   "loopiterations": []}
    ],
    "solutions": [105, 119, 100, ...],  # feasible ASCII values
    "readorders": [1.0, 3.0]            # when this position was read
}
```

A "state" in our framework = (input_position, execution_context) within a specific KLEE path.

But we don't have access to arbitrary states. We have access to KLEE-EXPLORED states only.

## The Algorithm I Claimed (and where it breaks)

```
CLAIMED ALGORITHM:
  1. Start with X = ∅
  2. Group KLEE states by projected context
  3. Find disagreement within a group
  4. Add distinguishing dimension
  5. Repeat until fixpoint
```

### WHERE THIS BREAKS: Step 3

"Find disagreement within a group" means: find s₁, s₂ in the same
equivalence class where s₁ can take token c but s₂ cannot.

With KLEE data, we KNOW what tokens each explored state can take
(the "solutions" field). So we can check:

```python
# For each equivalence class (nonterminal N):
for class_key, states in classes.items():
    # Compute the union of all solution sets
    all_solutions = set()
    per_state_solutions = {}
    for state in states:
        sols = set(state["solutions"])
        per_state_solutions[state] = sols
        all_solutions |= sols

    # Check: does every state in the class accept every token
    # that ANY state in the class accepts?
    for state in states:
        missing = all_solutions - per_state_solutions[state]
        if missing:
            # DISAGREEMENT: state can't take tokens that others can
            ...
```

**PROBLEM**: This only checks states KLEE explored. If KLEE missed a
state in this equivalence class that CAN'T take token c, we won't find
the disagreement.

### The ∀ Side of the Hyperproperty

The question "can s₂ take token c?" is really asking:
"does there exist ANY KLEE path from s₂ that consumes c?"

If KLEE explored ALL paths from s₂: we know the answer exactly.
If KLEE DIDN'T explore all paths (bounded recursion/loops): we don't.

For STALAGMITE's bounded parser (recursion ≤ 3, loops ≤ 4):
KLEE explores all paths of the bounded parser. So within the bounded
parser, we DO have complete information about each state's behavior.

**But**: Two states might be in the same equivalence class even though
one was explored at recursion depth 1 and the other at depth 3.
The deeper one might have different behavior due to the recursion limit.

## Actually Concrete: Tiny-C Worked Example

### KLEE Data (simplified)

KLEE explores the Tiny-C parser with symbolic input. Some paths:

```
Path 1: input = ";"
  pos 0: ctx=[parse_statement@top], solutions={';'}

Path 2: input = "if(a);"
  pos 0: ctx=[parse_statement@top], solutions={'i'}
  pos 1: ctx=[parse_statement@top], solutions={'f'}
  pos 2: ctx=[parse_statement@top], solutions={'('}
  pos 3: ctx=[expr@paren_expr, parse_statement@top], solutions={'a'..'z'}
  pos 4: ctx=[parse_statement@top], solutions={')'}
  pos 5: ctx=[parse_statement@if_body], solutions={';','i','w','d','{'}
  pos 6: ctx=[parse_statement@if_body], solutions -- depends on pos 5

Path 3: input = "if(a)if(b);"
  pos 5: ctx=[parse_statement@if_body], solutions={'i'}
  pos 7: ctx=[parse_statement@if_body2], solutions={';','i','w','d','{'}
```

### Step-by-step with X = ∅

X = ∅ means: project onto NOTHING. All states with the same callee
function are equivalent.

Equivalence classes:
- parse_statement: {pos0/path1, pos0/path2, pos5/path2, pos5/path3, pos7/path3, ...}
- expr: {pos3/path2, ...}
- etc.

Within the parse_statement class:
- pos0/path1 has solutions={';'}  (only semicolon on this path)
- pos0/path2 has solutions={'i'}  (only 'i' on this path)
- pos5/path2 has solutions={';','i','w','d','{'}

Wait. This is wrong. The "solutions" at a position are the feasible
values FOR THAT POSITION ON THAT PATH. They're not "what tokens can
the parser accept at this state" in general — they're "what value does
this specific input byte take on this specific path."

### THE ACTUAL PROBLEM

KLEE traces don't give us "what tokens can the parser accept at state s."
They give us "on path P, position i has these feasible byte values."

A single KLEE path constrains ALL positions simultaneously. The
solutions at position i depend on the constraints accumulated from
ALL other positions.

So we can't just look at the solutions for one position in isolation
and call that "the behavior of state s." The solutions are entangled
across positions.

### What We Actually Have

What KLEE gives us per path:
- A sequence of (context, solutions) pairs — one per input position
- These form ONE valid parse

What we'd NEED for the framework:
- For each (context, projected_context), the set of ALL tokens that
  could appear at that point across ALL valid parses

We can APPROXIMATE this by taking the union of solutions across all
KLEE paths that share the same projected context at a given position.
But this union is NOT the true set of feasible tokens — it's the set
that KLEE happened to explore.

### Revised Understanding

The actual data flow is:

```
KLEE paths ──→ per-position (context, solutions) ──→ grammar rules
```

Each path contributes one grammar rule per function call:
"function f, called from context C, consumes terminals t1 t2 ...
and calls functions g1, g2, ..."

The grammar nonterminal for f at context C is determined by the
projection of C onto X.

The grammar RULE is: the sequence of terminals and nonterminal
references observed on that specific path.

STALAGMITE's grammar is the UNION of all rules observed across
all paths. This union is sound (every rule comes from a real path)
but may not be controllable (combining rules from different paths
may create invalid derivations).

### The Actual Disagreement Check

A "disagreement" in grammar terms is:

  Path P₁ says: at nonterminal N, rule r₁ applies
  Path P₂ says: at nonterminal N, rule r₂ applies

  But r₁ and r₂ are alternatives for N. Both are valid individually.
  The question is: can they BOTH appear in the same derivation context?

If N appears at two different points in a derivation, r₁ might be
valid at point A but not at point B. This is the interprocedural
overapproximation problem.

### Concrete Example: Why Tiny-C has 30.1% precision

The initial grammar has `<statement@0>` through `<statement@5>` —
six copies of statement. But wait, that's with CTX_COARSE (splitting
by caller). The 30.1% precision is DESPITE this splitting.

The actual precision problem comes from token generalization:
- `<lower_ascii_str>` accepts "abc" but Tiny-C identifiers are single chars
- `<toknt14>` accepts "\xff" (KLEE artifact)

These are NOT controllability issues. They're OBSERVATION FAITHFULNESS
issues. The observe function (execution context) can't distinguish
"parser reading 1-char identifier" from "parser reading multi-char
identifier" because they're in the same function at the same context.

This means: `faithful` DOESN'T HOLD for this choice of Dim/Value.

## The Honest Conclusion

### What the framework CAN do (if you get the preconditions right):

1. Given a correct instantiation of (State, Label, Dim, Value, observe),
   the refinement procedure provably converges to the minimal dimension
   set for controllability.

2. The fixpoint has formal soundness + controllability guarantees.

3. Every tracked dimension has a necessity certificate.

### What the framework CANNOT do:

1. It doesn't tell you WHAT Dim, Value, observe should be.
   For STALAGMITE, the execution context is one choice. Token patterns
   are another. The framework is parametric in this choice.

2. It requires `faithful` to hold, which means the observation function
   must distinguish all relevant states. For parsers, this means the
   execution context + token values must uniquely identify the parser
   state. This is nontrivial — the token generalization in STALAGMITE
   may violate it.

3. The refinement step requires finding disagreements, which is a
   ∀∃ problem (Correnson et al.):
   - Finding s₁ that CAN take ℓ: ∃ — KLEE does this
   - Proving s₂ CANNOT take ℓ: ∀ — needs complete path exploration

   For bounded parsers with complete KLEE coverage: feasible.
   For unbounded/incomplete exploration: need Correnson-style dual
   symbolic execution.

### The Sequence Diagram (what would actually happen)

```
┌──────────┐     ┌──────┐     ┌───────────┐     ┌─────────┐
│  Parser   │     │ KLEE │     │ Refinement│     │ Grammar │
│  (C code) │     │      │     │   Loop    │     │  Output │
└────┬──────┘     └──┬───┘     └─────┬─────┘     └────┬────┘
     │                │               │                │
     │  compile to    │               │                │
     │  LLVM bitcode  │               │                │
     ├───────────────►│               │                │
     │                │               │                │
     │                │ explore all   │                │
     │                │ bounded paths │                │
     │                ├──────────┐    │                │
     │                │          │    │                │
     │                │◄─────────┘    │                │
     │                │               │                │
     │                │  traces       │                │
     │                ├──────────────►│                │
     │                │               │                │
     │                │               │ X := ∅         │
     │                │               │ partition states│
     │                │               │ by project(X)  │
     │                │               ├──────┐         │
     │                │               │      │ find    │
     │                │               │      │ disagree│
     │                │               │      │ ment    │
     │                │               │◄─────┘         │
     │                │               │                │
     │                │               │ IF disagree:   │
     │                │               │   X := X∪{d}   │
     │                │               │   goto partition│
     │                │               │                │
     │                │               │ IF no disagree:│
     │                │               │   FIXPOINT     │
     │                │               │                │
     │                │               │  build grammar │
     │                │               │  from classes  │
     │                │               ├───────────────►│
     │                │               │                │
```

But the "find disagreement" box hides the ∀∃ problem:

```
find_disagreement(classes, klee_traces):
    for each class C:
        # Collect all rules observed for this nonterminal
        rules_per_state = {}
        for (path, pos) in states_of(C):
            rule = extract_rule(path, pos)  # what does this function call produce?
            rules_per_state[(path, pos)] = rule

        # All states in C should have the SAME set of available rules
        # (controllability). If not, we have a disagreement.

        all_rules = union(rules_per_state.values())
        for (path, pos), rules in rules_per_state.items():
            if rules != all_rules:
                # State (path, pos) is MISSING some rules that
                # other states in this class have.
                #
                # BUT: is it truly missing, or did KLEE just not
                # explore that path?
                #
                # For bounded-complete KLEE: truly missing ✓
                # For incomplete KLEE: UNSOUND — might be false alarm
                #
                # This is where Correnson et al.'s ∀∃ approach
                # would help: use SMT to PROVE the rule is unreachable.

                missing_rule = (all_rules - rules).pop()
                # Find dimension that distinguishes this state from
                # one that HAS the missing rule
                other = find_state_with_rule(C, missing_rule)
                dim = find_distinguishing_dim(state, other)
                return Disagreement(state, other, dim)

    return None  # fixpoint
```

### The REAL gap: rules_per_state is wrong

Actually, each KLEE path gives ONE rule for each function call on
that path. A function called at the same context on different paths
may produce different rules. The "rules available at this state"
is the union across all paths that pass through this (context, position).

But a state in the parser doesn't "have multiple rules available."
A deterministic parser at a given state takes ONE path based on
the next input character. The "available rules" are really "available
first characters" — which next characters lead to valid parses.

So the actual check is:

```python
for each class C (nonterminal):
    # What first-characters lead to valid rules?
    first_chars_per_ctx = {}
    for path in klee_paths:
        for (pos, ctx) in function_entries(path):
            projected_ctx = project(ctx, X)
            if projected_ctx matches C:
                first_char = path[pos].solutions[0]  # what char this path takes
                first_chars_per_ctx.setdefault(ctx, set()).add(first_char)

    # For controllability: every full context mapping to C should
    # have the same set of available first characters
    all_first = union(first_chars_per_ctx.values())
    for ctx, chars in first_chars_per_ctx.items():
        if chars != all_first:
            # This specific context has fewer options
            # Is this real? (∀ problem)
            ...
```

Wait, this is STILL wrong. The "first characters" of different paths
at the same context ARE different — that's what makes them different
paths! The parser branches on the first character.

The right question is: at nonterminal N, can every possible first
character that leads to a valid parse from ANY state in N also lead
to a valid parse from EVERY state in N?

For `<statement>`:
- From top-level: can start with 'i'(if), 'w'(while), 'd'(do), '{'(block), ';', or any expr char
- From if-body: same options
- From else-body: same options

All the same → no disagreement → no split needed. ✓

For a hypothetical parser where `statement` inside a `while` body
can't use `break` but `statement` inside a `for` body can:
- From while-body: can't start with 'b'(break)
- From for-body: can start with 'b'(break)

Disagreement → add "is parent a while or for?" as dimension → split. ✓

## Summary

The framework is the RIGHT theoretical lens. But "just apply refineStep"
glosses over:

1. **What are the states?** Not arbitrary program states — they're
   function call entries across KLEE paths.

2. **What is the disagreement check?** NOT "for all state pairs" in the
   abstract state space. It's "for all KLEE-explored function call entries
   at the same projected context, do they have the same available
   behavior?" This is O(klee_paths × function_calls_per_path).

3. **Is the check sound?** Only if KLEE coverage is complete for the
   bounded parser. Otherwise, we might miss disagreements (thinking
   the grammar is controllable when it isn't) OR find false disagreements
   (thinking behavior is unavailable when KLEE just didn't explore it).

4. **The ∀∃ connection (Correnson et al.):** When KLEE coverage is
   incomplete, proving "no path from s₂ takes ℓ" becomes a ∀ problem.
   Correnson et al.'s dual symbolic execution (one engine to find π₁,
   another to encode ¬∃π₂) is exactly what you'd need.

5. **Token generalization is a separate problem.** Our framework is
   parametric in (Dim, Value, observe). Token generalization is about
   choosing the right Value abstraction. The framework doesn't solve
   this — it assumes `faithful` holds.
