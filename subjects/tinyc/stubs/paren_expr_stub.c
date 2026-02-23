/*
 * paren_expr_stub.c — Stub for paren_expr() in compositional analysis.
 * Overrides real paren_expr() via llvm-link --override.
 *
 * paren_expr() returns whatever expr() returns: {0..5}.
 * It also consumes "(" expr ")" so sym advances past ")".
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

#define MAX_PAREN_EXPR_STUB_CALLS 4

int paren_expr_stub_kind[MAX_PAREN_EXPR_STUB_CALLS];
int paren_expr_stub_sym[MAX_PAREN_EXPR_STUB_CALLS];
static int paren_expr_stub_idx = 0;

node *paren_expr(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:paren_expr\n");
#endif
    int idx = paren_expr_stub_idx;
    if (idx >= MAX_PAREN_EXPR_STUB_CALLS) idx = MAX_PAREN_EXPR_STUB_CALLS - 1;
    paren_expr_stub_idx++;

    node *x = new_node(paren_expr_stub_kind[idx]);
    x->val = 0;
    sym = paren_expr_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
