/*
 * sum_stub.c — Stub for sum() in compositional analysis.
 * Overrides real sum() via llvm-link --override.
 *
 * sum() can return: {VAR, CST, ADD, SUB} = {0..3}, plus anything
 * via term→paren_expr→expr chain. Transitive: {0..5}.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

#define MAX_SUM_STUB_CALLS 4

int sum_stub_kind[MAX_SUM_STUB_CALLS];
int sum_stub_sym[MAX_SUM_STUB_CALLS];
static int sum_stub_idx = 0;

node *sum(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:sum\n");
#endif
    int idx = sum_stub_idx;
    if (idx >= MAX_SUM_STUB_CALLS) idx = MAX_SUM_STUB_CALLS - 1;
    sum_stub_idx++;

    node *x = new_node(sum_stub_kind[idx]);
    x->val = 0;
    sym = sum_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
