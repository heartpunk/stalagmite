/*
 * test_stub.c — Stub replacement for test() in compositional analysis.
 *
 * This file defines test() which will override the real test() from
 * tiny_symex.c via llvm-link --override.
 *
 * The stub models test()'s observable behavior:
 * - Returns a node with kind VAR or CST (symbolic choice)
 * - Sets sym to an independently symbolic value (any valid token)
 *
 * The post-call sym is independently symbolic rather than read from a
 * shared token buffer.  This decouples the stub's output from the
 * harness's sequential state, giving KLEE 2 × 16 = 32 states instead
 * of 9^N combinatorial explosion through the buffer.
 */

#include <klee/klee.h>
#include <stdlib.h>

/* Node kinds from tiny_symex.c */
#define VAR   1
#define CST   2
#define EOI   15

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;

extern int sym;
extern node *new_node(int k);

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

    /* Model: test() consumed some tokens, sym is now whatever follows.
     * Use a fresh symbolic value — NOT next_sym() from shared buffer. */
    int next_tok;
    klee_make_symbolic(&next_tok, sizeof(next_tok), "sym_after_test");
    klee_assume(next_tok >= 0 && next_tok <= EOI);
    sym = next_tok;

    return x;
}
