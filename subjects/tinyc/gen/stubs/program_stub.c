/*
 * program_stub.c — Stub for program() in compositional analysis.
 * Overrides real program() via llvm-link --override.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>

#define EOI 15

struct node { int kind; struct node * o1; struct node * o2; struct node * o3; int val; };
typedef struct node node;

extern int sym;
extern node * new_node(int k);

#define MAX_PROGRAM_STUB_CALLS 4

int program_stub_kind[MAX_PROGRAM_STUB_CALLS];
int program_stub_sym[MAX_PROGRAM_STUB_CALLS];
static int program_stub_idx = 0;

node * program(void) {
#ifndef __KLEE__
    fprintf(stderr, "CALL:program\n");
#endif
    int idx = program_stub_idx;
    if (idx >= MAX_PROGRAM_STUB_CALLS) exit(1);
    program_stub_idx++;

    node *x = new_node(program_stub_kind[idx]);
    x->val = 0;
    sym = program_stub_sym[idx];
#ifndef __KLEE__
    fprintf(stderr, "SYM:%d\n", sym);
#endif
    return x;
}
