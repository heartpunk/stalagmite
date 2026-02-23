/*
 * program_harness.c — Compositional harness for program().
 *
 * statement() is provided by statement_stub.c and overrides the real
 * statement() via llvm-link --override.
 *
 * program() structure:
 *   x = new_node(PROG);
 *   next_sym();              [harness: sym = token_buf[0]]
 *   x->o1 = statement();    [stub: sets sym = stmt_stub_sym[0]]
 *   if (sym != EOI) syntax_error();
 *
 * For success: stmt_stub_sym[0] must be EOI.
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * Link: llvm-link --override=statement_stub.bc \
 *         program_harness.bc tiny_symex_nomain.bc constraint_logger.bc common.bc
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
extern node *program(void);

/* statement stub's global arrays */
#define MAX_STMT_STUB_CALLS 4
extern int stmt_stub_kind[MAX_STMT_STUB_CALLS];
extern int stmt_stub_sym[MAX_STMT_STUB_CALLS];

/* Token buffer for next_sym() — program calls next_sym() once before
 * statement(), and maybe once more if needed. */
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
    /* statement stub arrays */
    klee_make_symbolic(stmt_stub_kind, sizeof(stmt_stub_kind), "stmt_stub_kind");
    klee_make_symbolic(stmt_stub_sym, sizeof(stmt_stub_sym), "stmt_stub_sym");
    for (int i = 0; i < MAX_STMT_STUB_CALLS; i++) {
        klee_assume(stmt_stub_kind[i] >= 6 && stmt_stub_kind[i] <= 12);
        klee_assume(stmt_stub_sym[i] >= 0 && stmt_stub_sym[i] <= EOI);
    }

    /* Token buffer — first token consumed by program()'s next_sym() call */
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    /* program() calls next_sym() itself, so no entry sym setup needed */
#ifndef __KLEE__
    fprintf(stderr, "ENTRY:program\n");
#endif
    node *result = program();
    if (result) {
        klee_warning("program() returned successfully");
    }
    return 0;
}
