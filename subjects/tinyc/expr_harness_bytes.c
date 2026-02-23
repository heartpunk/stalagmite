/*
 * expr_harness_bytes.c — Byte-level KLEE harness entering at expr().
 *
 * Unlike term_harness_bytes.c which enters at term(), this harness enters
 * at expr() — the grammar's effective start symbol for expression parsing.
 * This lets KLEE discover the assign branch (expr ::= id '=' expr) directly
 * at depth 1, rather than requiring term → paren_expr → expr at depth 3+.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <string.h>

/* ---- Declarations from tiny_symex.c (linked, not duplicated) ---- */

extern int ch;
extern int sym;
extern int int_val;
extern char id_name[100];
extern char **cursor;

extern void next_sym(void);

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;
extern node *expr(void);

/* ---- Harness ---- */

int main(void) {
    /*
     * 8 bytes of symbolic input. Byte 7 forced to '\0' for EOF.
     * 7 chars is enough for e.g. "a=b+c<d" or "(a=b)\0".
     */
    char input[8];
    klee_make_symbolic(input, sizeof(input), "input");
    input[7] = '\0';

    /*
     * Valid leading bytes for expr():
     *   [a-z]  → ID (could be assign LHS or just a term)
     *   [0-9]  → INT (falls through to test → sum → term)
     *   '('    → paren_expr (falls through to test → sum → term)
     */
    klee_assume(
        (input[0] >= 'a' && input[0] <= 'z') ||
        (input[0] >= '0' && input[0] <= '9') ||
        input[0] == '('
    );

    char *cur = input;
    cursor = &cur;
    ch = ' ';

    next_sym();

    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
