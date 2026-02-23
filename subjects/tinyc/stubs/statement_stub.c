/*
 * statement_stub.c — Stub for statement() in compositional analysis.
 * Overrides real statement() via llvm-link --override.
 *
 * statement() returns node kinds: IF1(6), IF2(7), WHILE(8), DO(9),
 * EMPTY(10), SEQ(11), EXPR(12).
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

#define MAX_STMT_STUB_CALLS 4

int stmt_stub_kind[MAX_STMT_STUB_CALLS];
int stmt_stub_sym[MAX_STMT_STUB_CALLS];
static int stmt_stub_idx = 0;

node *statement(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:statement\n");
#endif
    int idx = stmt_stub_idx;
    if (idx >= MAX_STMT_STUB_CALLS) idx = MAX_STMT_STUB_CALLS - 1;
    stmt_stub_idx++;

    node *x = new_node(stmt_stub_kind[idx]);
    sym = stmt_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
