/*
 * expr_harness.c — Compositional harness for expr().
 *
 * Callee stub (--override): test_stub.c
 * Self-recursion: handled by the redirect_recursion opt pass, which
 * rewrites recursive call @expr -> call @__self_stub_expr.
 * The self-stub is compiled from stubs/expr_stub.c with
 * -Dexpr=__self_stub_expr.
 *
 * expr() structure:
 *   if (sym != ID) -> non_ID branch: calls test() and returns
 *   else -> calls test():
 *     if (x->kind == VAR && sym == EQUAL) -> ASSIGN branch:
 *       calls next_sym() then recursive expr() [-> self-stub]
 *     else -> test_only branch
 *
 * Entry sym = ID (concrete) to force KLEE into the interesting fork.
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * Then: opt -load=redirect_recursion.so -redirect-recursion=expr:__self_stub_expr
 * Link: llvm-link --override=test_stub.bc
 *         expr_harness.bc tiny_symex_redirected.bc
 *         expr_stub_self.bc constraint_logger.bc common.bc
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
extern node *expr(void);

/* test stub's global arrays (--override) */
#define MAX_TEST_STUB_CALLS 4
extern int test_stub_kind[MAX_TEST_STUB_CALLS];
extern int test_stub_sym[MAX_TEST_STUB_CALLS];

/* Self-recursion stub arrays (via opt pass redirect).
 * Defined in expr_stub.c compiled with -Dexpr=__self_stub_expr. */
#define MAX_EXPR_STUB_CALLS 4
extern int expr_stub_kind[MAX_EXPR_STUB_CALLS];
extern int expr_stub_sym[MAX_EXPR_STUB_CALLS];

/* Token buffer for next_sym() calls (ASSIGN branch) */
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
    /* test stub arrays */
    klee_make_symbolic(test_stub_kind, sizeof(test_stub_kind), "test_stub_kind");
    klee_make_symbolic(test_stub_sym, sizeof(test_stub_sym), "test_stub_sym");
    for (int i = 0; i < MAX_TEST_STUB_CALLS; i++) {
        klee_assume(test_stub_kind[i] >= 0 && test_stub_kind[i] <= 5);
        klee_assume(test_stub_sym[i] >= 0 && test_stub_sym[i] <= EOI);
    }

    /* Self-recursion stub arrays (populated by __self_stub_expr) */
    klee_make_symbolic(expr_stub_kind, sizeof(expr_stub_kind), "expr_stub_kind");
    klee_make_symbolic(expr_stub_sym, sizeof(expr_stub_sym), "expr_stub_sym");
    for (int i = 0; i < MAX_EXPR_STUB_CALLS; i++) {
        klee_assume(expr_stub_kind[i] >= 0 && expr_stub_kind[i] <= 5);
        klee_assume(expr_stub_sym[i] >= 0 && expr_stub_sym[i] <= EOI);
    }

    /* Token buffer */
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(
            token_buf[i] == ID    ||
            token_buf[i] == INT   ||
            token_buf[i] == LPAR  ||
            token_buf[i] == RPAR  ||
            token_buf[i] == PLUS  ||
            token_buf[i] == MINUS ||
            token_buf[i] == LESS  ||
            token_buf[i] == EQUAL ||
            token_buf[i] == EOI
        );
    }

    /* Set entry sym = ID to reach the ASSIGN/test_only fork. */
    sym = ID;
    id_name[0] = 'a';
    id_name[1] = '\0';

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node *result = expr();
    if (result) {
        klee_warning("expr() returned successfully");
    }
    return 0;
}
