/*
 * test_stub.c — Stub replacement for test() in compositional analysis.
 *
 * This file defines test() which will override the real test() from
 * tiny_symex.c via llvm-link --override.
 *
 * The stub models test()'s observable behavior:
 * - Returns a node with kind VAR or CST (symbolic choice)
 * - Advances the token stream (calls next_sym once)
 */

#include <klee/klee.h>
#include <stdlib.h>

/* Node kinds from tiny_symex.c */
#define VAR   1
#define CST   2

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern node *new_node(int k);
extern void next_sym(void);

node *test(void) {
    int kind;
    klee_make_symbolic(&kind, sizeof(kind), "test_result_kind");
    klee_assume(kind == VAR || kind == CST);

    node *x = new_node(kind);
    if (kind == VAR) {
        x->val = 0;
    } else {
        x->val = 1;
    }

    /* test() consumed some tokens; advance to next */
    next_sym();

    return x;
}
