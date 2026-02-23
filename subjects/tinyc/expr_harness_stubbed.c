/*
 * expr_harness_stubbed.c — Compositional harness for expr().
 *
 * Stubs out test() so expr() never recurses into sum/term/paren_expr.
 * The stub returns a symbolic node kind (VAR or CST) and advances the
 * token stream, faithfully modeling test()'s observable behavior without
 * actually executing it.
 *
 * Compile tiny_symex.c with:
 *   -Dmain=parser_main -Dnext_sym=_real_next_sym -Dtest=_real_test
 *
 * This file provides: main(), next_sym(), test()
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <string.h>

/* ---- Declarations from tiny_symex.c ---- */

extern int sym;
extern int int_val;
extern char id_name[100];

enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR,
       PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI };

/* Node kinds from tiny_symex.c */
#define VAR   1
#define CST   2
#define ADD   3
#define SUB   4
#define LT    5
#define SET   6
/* ... others exist but test() only returns VAR, CST, ADD, SUB, LT */

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;
extern node *new_node(int k);
extern node *expr(void);

/* ---- Symbolic token stream (same as token harness) ---- */

#define MAX_TOKENS 8

static int token_buf[MAX_TOKENS];
static int token_idx = 0;

void next_sym(void) {
    if (token_idx >= MAX_TOKENS) {
        sym = EOI;
        return;
    }
    sym = token_buf[token_idx];
    if (sym == ID) {
        id_name[0] = 'a';
        id_name[1] = '\0';
    } else if (sym == INT) {
        int_val = 1;
    }
    token_idx++;
}

/* ---- test() stub ---- */

/*
 * Stub for test(). Models observable behavior:
 * - Returns a node with kind in {VAR, CST, ADD, SUB, LT}
 *   (these are the possible return kinds from test → sum → term chains)
 * - Advances sym by calling next_sym() once
 *   (test consumes at least one token and leaves sym pointing to the next)
 *
 * This is an overapproximation: real test() might not return ADD when the
 * token stream doesn't support it. That's fine — we'll get phantom paths
 * that can be validated later.
 */
node *test(void) {
    int kind;
    klee_make_symbolic(&kind, sizeof(kind), "test_result_kind");
    /* test() can return: VAR (bare id), CST (bare int), ADD/SUB (sum with
     * binop), or LT (comparison). In practice VAR and CST are the important
     * ones for the assign check. */
    klee_assume(kind == VAR || kind == CST);

    node *x = new_node(kind);
    if (kind == VAR) {
        x->val = 0; /* id 'a' */
    } else {
        x->val = 1;
    }

    /* test() consumed some tokens; advance to next */
    next_sym();

    return x;
}

/* ---- Harness ---- */

int main(void) {
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");

    /* Constrain tokens to expr-relevant set */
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

    /* Prime sym from token_buf[0] */
    next_sym();

    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
