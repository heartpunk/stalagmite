/*
 * paren_expr_harness.c — Compositional harness for paren_expr().
 *
 * expr() is provided by stubs/expr_stub.c and overrides the real expr()
 * via llvm-link --override.
 *
 * paren_expr() structure:
 *   if (sym == LPAR) next_sym(); else syntax_error();
 *   x = expr()          [stub: sets kind, sets sym]
 *   if (sym == RPAR) next_sym(); else syntax_error();
 *
 * Entry sym = LPAR (concrete, only valid entry).
 * expr_stub_sym[0] must be RPAR for the successful path.
 * KLEE explores both RPAR (success) and non-RPAR (syntax_error).
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * Link: llvm-link --override=expr_stub.bc \
 *         paren_expr_harness.bc tiny_symex_nomain.bc constraint_logger.bc common.bc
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
extern node *paren_expr(void);

/* expr stub's global arrays */
#define MAX_EXPR_STUB_CALLS 4
extern int expr_stub_kind[MAX_EXPR_STUB_CALLS];
extern int expr_stub_sym[MAX_EXPR_STUB_CALLS];

/* Token buffer for next_sym() calls (after LPAR, after RPAR) */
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
    /* expr stub arrays */
    klee_make_symbolic(expr_stub_kind, sizeof(expr_stub_kind), "expr_stub_kind");
    klee_make_symbolic(expr_stub_sym, sizeof(expr_stub_sym), "expr_stub_sym");
    for (int i = 0; i < MAX_EXPR_STUB_CALLS; i++) {
        klee_assume(expr_stub_kind[i] >= 0 && expr_stub_kind[i] <= 5);
        klee_assume(expr_stub_sym[i] >= 0 && expr_stub_sym[i] <= EOI);
    }

    /* Token buffer — first entry consumed after LPAR (before expr stub),
     * second consumed after RPAR */
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    /* Entry: sym = LPAR (only valid entry for paren_expr) */
    sym = LPAR;

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node *result = paren_expr();
    if (result) {
        klee_warning("paren_expr() returned successfully");
    }
    return 0;
}
