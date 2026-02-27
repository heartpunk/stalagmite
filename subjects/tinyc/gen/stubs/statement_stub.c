/*
 * statement_stub.c — Stub for statement() in compositional analysis.
 * Overrides real statement() via llvm-link --override.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node * o1; struct node * o2; struct node * o3; int val; };
typedef struct node node;

extern int sym;
extern node * new_node(int k);

#define MAX_STATEMENT_STUB_CALLS 4

int statement_stub_kind[MAX_STATEMENT_STUB_CALLS];
int statement_stub_sym[MAX_STATEMENT_STUB_CALLS];
static int statement_stub_idx = 0;

node * statement(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:statement\n");
#endif
    int idx = statement_stub_idx;
    if (idx >= MAX_STATEMENT_STUB_CALLS) exit(1);
    statement_stub_idx++;

    node *x = new_node(statement_stub_kind[idx]);
    x->val = 0;
    sym = statement_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
