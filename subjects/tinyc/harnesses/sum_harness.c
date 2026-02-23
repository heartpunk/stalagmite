/*
 * sum_harness.c — Compositional harness for sum().
 *
 * term() is provided by term_stub.c and overrides the real term()
 * via llvm-link --override.
 *
 * sum() structure:
 *   x = term()                       [stub: sets sym = term_stub_sym[0]]
 *   while (sym == PLUS || sym == MINUS) {
 *     next_sym()                     [harness: sym = token_buf[idx]]
 *     x->o2 = term()                [stub: sets sym = term_stub_sym[1], ...]
 *   }
 *
 * The binop loop iterates when term_stub_sym[i] is PLUS or MINUS.
 * KLEE explores: 0 iterations, 1 iteration, 2+ iterations.
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * Link: llvm-link --override=term_stub.bc \
 *         sum_harness.bc tiny_symex_nomain.bc constraint_logger.bc common.bc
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
extern node *sum(void);

/* term stub's global arrays */
#define MAX_TERM_STUB_CALLS 4
extern int term_stub_kind[MAX_TERM_STUB_CALLS];
extern int term_stub_sym[MAX_TERM_STUB_CALLS];

/* Token buffer for next_sym() calls in the binop loop */
#define MAX_TOKENS 4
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
    /* term stub arrays */
    klee_make_symbolic(term_stub_kind, sizeof(term_stub_kind), "term_stub_kind");
    klee_make_symbolic(term_stub_sym, sizeof(term_stub_sym), "term_stub_sym");
    for (int i = 0; i < MAX_TERM_STUB_CALLS; i++) {
        klee_assume(term_stub_kind[i] >= 0 && term_stub_kind[i] <= 5);
        klee_assume(term_stub_sym[i] >= 0 && term_stub_sym[i] <= EOI);
    }

    /* Token buffer */
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    /* Entry sym doesn't matter — sum() calls term() immediately,
     * and the stub ignores sym. Set to a valid value anyway. */
    sym = ID;
    id_name[0] = 'a';
    id_name[1] = '\0';

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node *result = sum();
    if (result) {
        klee_warning("sum() returned successfully");
    }
    return 0;
}
