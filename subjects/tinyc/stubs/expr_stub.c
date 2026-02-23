/*
 * expr_stub.c — Stub for expr() in compositional analysis.
 * Overrides real expr() via llvm-link --override.
 *
 * expr() can return: everything test returns + SET(5).
 * Transitive: {0..5}.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

#define MAX_EXPR_STUB_CALLS 4

int expr_stub_kind[MAX_EXPR_STUB_CALLS];
int expr_stub_sym[MAX_EXPR_STUB_CALLS];
static int expr_stub_idx = 0;

node *expr(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:expr\n");
#endif
    int idx = expr_stub_idx;
    if (idx >= MAX_EXPR_STUB_CALLS) idx = MAX_EXPR_STUB_CALLS - 1;
    expr_stub_idx++;

    node *x = new_node(expr_stub_kind[idx]);
    x->val = 0;
    sym = expr_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
