/*
 * test_stub.c — Stub for test() in compositional analysis.
 * Overrides real test() via llvm-link --override.
 *
 * test() can return: everything sum returns + LT(4).
 * Transitive: {0..5}.
 *
 * For expr() specifically, only VAR(0) matters (ASSIGN check),
 * but we keep the full range for generality.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define VAR 0
#define EOI 15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

#define MAX_TEST_STUB_CALLS 4

int test_stub_kind[MAX_TEST_STUB_CALLS];
int test_stub_sym[MAX_TEST_STUB_CALLS];
static int test_stub_idx = 0;

node *test(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:test\n");
#endif
    int idx = test_stub_idx;
    if (idx >= MAX_TEST_STUB_CALLS) idx = MAX_TEST_STUB_CALLS - 1;
    test_stub_idx++;

    node *x = new_node(test_stub_kind[idx]);
    if (test_stub_kind[idx] == VAR) {
        x->val = 0;
    } else {
        x->val = 1;
    }
    sym = test_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
