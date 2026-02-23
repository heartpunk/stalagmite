/*
 * expr_harness_stubbed.c — Compositional harness for expr().
 *
 * test() is provided by test_stub.c and overrides the real test()
 * via llvm-link --override.
 *
 * Every token value (sym) is independently symbolic — both the initial
 * sym and any next_sym() calls within expr() produce fresh symbolic
 * values constrained to [0, EOI].  No shared token buffer needed.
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

extern int sym;
extern int int_val;
extern char id_name[100];

enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR,
       PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI };

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;
extern node *expr(void);

/* ---- Independently symbolic next_sym ---- */

void next_sym(void) {
    int tok;
    klee_make_symbolic(&tok, sizeof(tok), "next_sym_tok");
    klee_assume(tok >= 0 && tok <= EOI);
    sym = tok;
    if (sym == ID) {
        id_name[0] = 'a';
        id_name[1] = '\0';
    } else if (sym == INT) {
        int_val = 1;
    }
}

/* ---- Harness ---- */

int main(void) {
    /* Initial sym: independently symbolic, same pattern as next_sym() */
    next_sym();

    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
