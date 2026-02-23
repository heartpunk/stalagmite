/*
 * expr_harness_tokens_assign.c — Targeted harness for the assign branch.
 *
 * Forces the first two tokens to ID EQUAL so KLEE must take the assign
 * branch in expr(). The remaining tokens are fully symbolic so KLEE
 * explores all possible RHS expressions.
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

#define MAX_TOKENS 6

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

int main(void) {
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");

    /* Force assign: first token ID, second token EQUAL */
    token_buf[0] = ID;
    token_buf[1] = EQUAL;

    /* Constrain remaining tokens to valid expr set */
    for (int i = 2; i < MAX_TOKENS; i++) {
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

    next_sym();

    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
