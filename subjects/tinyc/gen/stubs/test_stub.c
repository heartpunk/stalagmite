/*
 * test_stub.c — Stub for test() in compositional analysis.
 * Overrides real test() via llvm-link --override.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node * o1; struct node * o2; struct node * o3; int val; };
typedef struct node node;

extern int sym;
extern node * new_node(int k);

#define MAX_TEST_STUB_CALLS 4

int test_stub_kind[MAX_TEST_STUB_CALLS];
int test_stub_sym[MAX_TEST_STUB_CALLS];
static int test_stub_idx = 0;

node * test(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:test\n");
#endif
    int idx = test_stub_idx;
    if (idx >= MAX_TEST_STUB_CALLS) exit(1);
    test_stub_idx++;

    node *x = new_node(test_stub_kind[idx]);
    x->val = 0;
    sym = test_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
