/*
 * expr_harness_stubbed.c — Compositional harness for expr().
 *
 * test() is provided by test_stub.c and overrides the real test()
 * via llvm-link --override.
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * (NO -Dtest rename — we override at link time)
 *
 * Link order:
 *   llvm-link --override=test_stub.bc \
 *     expr_harness_stubbed.bc tiny_symex_nomain.bc constraint_logger.bc common.bc
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <string.h>

extern int sym;
extern int int_val;
extern char id_name[100];

enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR,
       PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI };

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;
extern node *expr(void);

/* ---- Symbolic token stream ---- */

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

/* ---- Harness ---- */

int main(void) {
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

    /* Force assign path: first token ID, second EQUAL */
    token_buf[0] = ID;
    token_buf[1] = EQUAL;

    next_sym();

    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
