/*
 * test_stub.c — Stub replacement for test() in compositional analysis.
 *
 * This file defines test() which will override the real test() from
 * tiny_symex.c via llvm-link --override.
 *
 * The stub models test()'s observable behavior:
 * - Returns a node with kind VAR or CST (symbolic choice)
 * - Sets sym to an independently symbolic value (any valid token)
 *
 * The post-call sym is independently symbolic rather than read from a
 * shared token buffer.  This decouples the stub's output from the
 * harness's sequential state.
 *
 * KLEE NOTE: klee_make_symbolic on stack locals can cause aliasing issues
 * when the function is called multiple times (same stack address, different
 * call sites).  We use global arrays indexed by a call counter to give each
 * call a unique memory address — ensuring fresh symbolic variables.
 */

#include <klee/klee.h>
#include <stdlib.h>

/* Node kinds from tiny_symex.c — enum starts at 0:
 * enum { VAR, CST, ADD, SUB, LT, SET, IF1, IF2, WHILE, DO, EMPTY, SEQ, EXPR, PROG }; */
#define VAR   0
#define CST   1
#define EOI   15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

/* Pre-allocated symbolic storage — initialized once in main by the harness.
 * Using globals avoids stack-aliasing across multiple calls to test().
 * The harness calls klee_make_symbolic on these before expr() runs. */
#define MAX_STUB_CALLS 4

int stub_kind[MAX_STUB_CALLS];      /* kind for each test() call */
int stub_sym[MAX_STUB_CALLS];       /* sym-after-test for each call */
static int stub_call_idx = 0;

node *test(void) {
    int idx = stub_call_idx;
    if (idx >= MAX_STUB_CALLS) idx = MAX_STUB_CALLS - 1;  /* clamp */
    stub_call_idx++;

    int kind = stub_kind[idx];
    /* kind is pre-constrained to {VAR, CST} by the harness. */

    node *x = new_node(kind);
    if (kind == VAR) {
        x->val = 0;
    } else {
        x->val = 1;
    }

    /* Model: test() consumed some tokens; sym is now whatever follows.
     * stub_sym[idx] is pre-constrained to [0, EOI] by the harness. */
    sym = stub_sym[idx];

    return x;
}
