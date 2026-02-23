/*
 * expr_harness_stubbed.c — Compositional harness for expr().
 *
 * test() is provided by test_stub.c and overrides the real test()
 * via llvm-link --override.
 *
 * Strategy:
 *  - Make all symbolic data concrete upfront in main() BEFORE any forks.
 *    - stub_kind[i]: VAR or CST for each test() call (symbolic, 2 choices each)
 *    - stub_sym[i]: sym value after test() returns (symbolic, 0..EOI)
 *    - token_buf[j]: token values for next_sym() calls after ASSIGN
 *  - Set sym = ID concretely before calling expr(), forcing the ASSIGN-path
 *    branch in expr().  (expr() first checks sym != ID; with sym=ID it skips
 *    that branch and calls test().)
 *  - The stub test() sets sym = stub_sym[call_idx] (symbolic 0..15).
 *    If stub_sym[0] == EQUAL (12) AND stub_kind[0] == VAR:
 *      KLEE takes the ASSIGN branch.
 *    Otherwise: test_only branch.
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

/* Stub's global symbolic arrays — declared extern here, defined in test_stub.c */
#define MAX_STUB_CALLS 4
extern int stub_kind[MAX_STUB_CALLS];
extern int stub_sym[MAX_STUB_CALLS];

/* ---- Symbolic token stream for next_sym() calls after ASSIGN ---- */
/* Only used when ASSIGN is taken and recursive expr() calls next_sym(). */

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
    /* Initialize stub's symbolic arrays — all symbolic data made upfront
     * BEFORE any KLEE forks, using global arrays (no stack aliasing). */

    klee_make_symbolic(stub_kind, sizeof(stub_kind), "stub_kind");
    klee_make_symbolic(stub_sym, sizeof(stub_sym), "stub_sym");

    for (int i = 0; i < MAX_STUB_CALLS; i++) {
        klee_assume(stub_kind[i] == 0 || stub_kind[i] == 1);  /* VAR=0, CST=1 */
        klee_assume(stub_sym[i] >= 0 && stub_sym[i] <= EOI);
    }

    /* Symbolic follow-on tokens for next_sym() calls within the ASSIGN branch. */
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
     *   2. Call test() [stub call 0]:
     *        - sets x->kind = stub_kind[0] (VAR or CST)
     *        - sets sym     = stub_sym[0]  (0..15, symbolic)
     *   3. Fork on (x->kind == VAR && sym == EQUAL):
     *        - ASSIGN branch (stub_kind[0]==VAR && stub_sym[0]==12):
     *            calls next_sym() then recurses into expr()
     *            → expr() calls test() [stub call 1] → stub_kind[1], stub_sym[1]
     *        - test_only branch (else): done
     */
    node *result = expr();

    if (result) {
        klee_warning("expr() returned successfully");
    }

    return 0;
}
