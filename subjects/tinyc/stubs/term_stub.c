/*
 * term_stub.c — Stub for term() in compositional analysis.
 * Overrides real term() via llvm-link --override.
 *
 * term() can return: VAR(0), CST(1), or anything paren_expr→expr returns.
 * Transitive closure: {VAR, CST, ADD, SUB, LT, SET} = {0..5}.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

#define MAX_TERM_STUB_CALLS 4

int term_stub_kind[MAX_TERM_STUB_CALLS];
int term_stub_sym[MAX_TERM_STUB_CALLS];
static int term_stub_idx = 0;

node *term(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:term\n");
#endif
    int idx = term_stub_idx;
    if (idx >= MAX_TERM_STUB_CALLS) idx = MAX_TERM_STUB_CALLS - 1;
    term_stub_idx++;

    node *x = new_node(term_stub_kind[idx]);
    x->val = 0;
    sym = term_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
