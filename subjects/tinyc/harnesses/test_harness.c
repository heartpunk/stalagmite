/*
 * test_harness.c — Compositional harness for test().
 *
 * sum() is provided by sum_stub.c and overrides the real sum()
 * via llvm-link --override.
 *
 * test() structure:
 *   x = sum()                    [stub: sets sym = sum_stub_sym[0]]
 *   if (sym == LESS) {
 *     next_sym()                 [harness: sym = token_buf[idx]]
 *     x->o2 = sum()             [stub: sets sym = sum_stub_sym[1]]
 *   }
 *
 * KLEE explores: LESS branch (sum_stub_sym[0] == LESS) and
 * no-LESS branch (sum_stub_sym[0] != LESS).
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * Link: llvm-link --override=sum_stub.bc \
 *         test_harness.bc tiny_symex_nomain.bc constraint_logger.bc common.bc
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

extern int sym;
extern int int_val;
extern char id_name[100];

enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR,
       PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI };

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;
extern node *test(void);

/* sum stub's global arrays */
#define MAX_SUM_STUB_CALLS 4
extern int sum_stub_kind[MAX_SUM_STUB_CALLS];
extern int sum_stub_sym[MAX_SUM_STUB_CALLS];

/* Token buffer for next_sym() call after LESS */
#define MAX_TOKENS 2
static int token_buf[MAX_TOKENS];
static int token_idx = 0;

void next_sym(void) {
    if (token_idx >= MAX_TOKENS) {
        sym = EOI;
#ifndef __KLEE__
        fprintf(stderr, "TOKEN:%d\n", sym);
#endif
        return;
    }
    sym = token_buf[token_idx];
    if (sym == ID) {
        id_name[0] = 'a';
        id_name[1] = '\0';
    } else if (sym == INT) {
        int_val = 1;
    }
#ifndef __KLEE__
    fprintf(stderr, "TOKEN:%d\n", sym);
#endif
    token_idx++;
}

int main(void) {
    /* sum stub arrays */
    klee_make_symbolic(sum_stub_kind, sizeof(sum_stub_kind), "sum_stub_kind");
    klee_make_symbolic(sum_stub_sym, sizeof(sum_stub_sym), "sum_stub_sym");
    for (int i = 0; i < MAX_SUM_STUB_CALLS; i++) {
        klee_assume(sum_stub_kind[i] >= 0 && sum_stub_kind[i] <= 5);
        klee_assume(sum_stub_sym[i] >= 0 && sum_stub_sym[i] <= EOI);
    }

    /* Token buffer */
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    /* Entry sym doesn't matter — test() calls sum() immediately,
     * and the stub ignores sym. */
    sym = ID;
    id_name[0] = 'a';
    id_name[1] = '\0';

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node *result = test();
    if (result) {
        klee_warning("test() returned successfully");
    }
    return 0;
}
