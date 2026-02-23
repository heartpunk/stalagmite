/*
 * expr_harness_stubbed.c — Compositional harness for expr().
 *
 * test() is provided by test_stub.c and overrides the real test()
 * via llvm-link --override.
 *
 * Strategy:
 *  - Set sym = ID concretely before calling expr(), forcing the ASSIGN-path
 *    branch in expr().  (expr() first checks sym != ID; with sym=ID it skips
 *    that branch and calls test().)
 *  - The stub test() then sets sym to a fresh independently-symbolic value.
 *    If that value == EQUAL (12), KLEE takes the ASSIGN sub-branch.
 *    Otherwise it takes the test_only sub-branch.
 *  - next_sym() is also provided here and produces a fresh symbolic token
 *    on each call (used by paren_expr and sum/term inside expr's recursive
 *    descent).  Each call uses a DIFFERENT symbolic name to avoid aliasing.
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
/* Pre-allocated symbolic token buffer — all symbols made concrete upfront
 * in main() before KLEE forks, avoiding aliasing problems. */

/* Two tokens suffice: one for next_sym() after ASSIGN, one for the
 * subsequent next_sym() if the recursive expr() also takes ASSIGN.
 * (All internal next_sym() calls are inside test(), which is stubbed.) */
#define MAX_TOKENS 2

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
    /* Make the follow-on token buffer symbolic.
     * token_buf[0] is what next_sym() returns after test() is done
     * (used inside recursive expr() for the rhs of ASSIGN, or inside
     * sum/term for operators).
     */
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

    /* Force entry via the ID path so KLEE reaches the ASSIGN/test_only fork.
     * sym is set concretely — no symbolic variable, no aliasing.
     * id_name is set to a valid single-char identifier. */
    sym = ID;
    id_name[0] = 'a';
    id_name[1] = '\0';

    /* expr() will:
     *   1. See sym==ID, skip the non_ID branch
     *   2. Call test() — the stub sets sym to a fresh symbolic value and
     *      returns a node with kind VAR or CST
     *   3. Fork on (x->kind == VAR && sym == EQUAL):
     *        - ASSIGN branch: calls next_sym() then recurses into expr()
     *        - test_only branch: done
     */
    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
