/*
 * expr_harness_tokens.c — Token-level KLEE harness entering at expr().
 *
 * Instead of making input *bytes* symbolic (which explodes in the lexer),
 * this harness makes the *token sequence* symbolic and overrides next_sym()
 * to deliver tokens from a symbolic array. This lets KLEE explore parser
 * structure directly without wasting time in lexer branching.
 *
 * We link against tiny_symex.c (with -Dmain=parser_main AND
 * -Dnext_sym=_real_next_sym to hide the real lexer's next_sym).
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <string.h>

/* ---- Declarations from tiny_symex.c ---- */

extern int sym;
extern int int_val;
extern char id_name[100];

/* Token constants (must match tiny_symex.c enum) */
enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR,
       PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI };

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;
extern node *expr(void);

/* ---- Symbolic token stream ---- */

#define MAX_TOKENS 6

static int token_buf[MAX_TOKENS];
static int token_idx = 0;

/*
 * Override next_sym(): deliver the next token from the symbolic buffer.
 * Also set id_name and int_val for ID/INT tokens so the parser works.
 */
void next_sym(void) {
    if (token_idx >= MAX_TOKENS) {
        sym = EOI;
        return;
    }
    sym = token_buf[token_idx];
    /* Set auxiliary data for ID and INT tokens */
    if (sym == ID) {
        id_name[0] = 'a'; /* concrete; parser only uses id_name[0]-'a' */
        id_name[1] = '\0';
    } else if (sym == INT) {
        int_val = 1; /* concrete; value doesn't affect grammar structure */
    }
    token_idx++;
}

/* ---- Harness ---- */

int main(void) {
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");

    /* Constrain each token to the set relevant to expressions:
     * ID, INT, LPAR, RPAR, PLUS, MINUS, LESS, EQUAL, EOI
     * (skip DO/ELSE/IF/WHILE/LBRA/RBRA/SEMI — not in expr grammar) */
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

    /* Prime: first call to next_sym() sets sym from token_buf[0] */
    next_sym();

    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
