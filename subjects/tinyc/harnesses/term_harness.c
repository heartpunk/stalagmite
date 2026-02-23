/*
 * term_harness.c — Compositional harness for term().
 *
 * paren_expr() is provided by paren_expr_stub.c and overrides the real
 * paren_expr() via llvm-link --override.
 *
 * term() has three branches:
 *   1. sym == ID  → VAR node, consumes token via next_sym()
 *   2. sym == INT → CST node, consumes token via next_sym()
 *   3. else       → calls paren_expr() [stubbed]
 *
 * Entry sym is constrained to {ID(14), INT(13), LPAR(6)} — the valid
 * leading tokens for term.
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * Link: llvm-link --override=paren_expr_stub.bc \
 *         term_harness.bc tiny_symex_nomain.bc constraint_logger.bc common.bc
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
extern node *term(void);

/* paren_expr stub's global arrays */
#define MAX_PAREN_EXPR_STUB_CALLS 4
extern int paren_expr_stub_kind[MAX_PAREN_EXPR_STUB_CALLS];
extern int paren_expr_stub_sym[MAX_PAREN_EXPR_STUB_CALLS];

/* Token buffer for next_sym() calls within term (ID/INT branches) */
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
    /* Symbolic entry token */
    int entry_sym;
    klee_make_symbolic(&entry_sym, sizeof(entry_sym), "entry_sym");
    klee_assume(entry_sym == ID || entry_sym == INT || entry_sym == LPAR);

    /* paren_expr stub arrays */
    klee_make_symbolic(paren_expr_stub_kind, sizeof(paren_expr_stub_kind), "pe_stub_kind");
    klee_make_symbolic(paren_expr_stub_sym, sizeof(paren_expr_stub_sym), "pe_stub_sym");
    for (int i = 0; i < MAX_PAREN_EXPR_STUB_CALLS; i++) {
        klee_assume(paren_expr_stub_kind[i] >= 0 && paren_expr_stub_kind[i] <= 5);
        klee_assume(paren_expr_stub_sym[i] >= 0 && paren_expr_stub_sym[i] <= EOI);
    }

    /* Token buffer for next_sym() calls */
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    /* Set entry state */
    sym = entry_sym;
    if (sym == ID) {
        id_name[0] = 'a';
        id_name[1] = '\0';
    } else if (sym == INT) {
        int_val = 42;
    }

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node *result = term();
    if (result) {
        klee_warning("term() returned successfully");
    }
    return 0;
}
