/*
 * statement_harness.c — Compositional harness for statement().
 *
 * Callee stubs (--override): paren_expr_stub.c, expr_stub.c
 * Self-recursion: handled by the redirect_recursion opt pass, which
 * rewrites recursive call @statement -> call @__self_stub_statement.
 * The self-stub is compiled from stubs/statement_stub.c with
 * -Dstatement=__self_stub_statement.
 *
 * statement() branches on entry sym:
 *   IF_SYM(2)    -> IF1/IF2 (with optional ELSE)
 *   WHILE_SYM(3) -> WHILE
 *   DO_SYM(0)    -> DO (needs WHILE_SYM and SEMI tokens)
 *   SEMI(11)     -> EMPTY
 *   LBRA(4)      -> BLOCK (loop until RBRA)
 *   else          -> EXPR (calls expr, then expects SEMI)
 *
 * Entry sym is symbolic, constrained to the 6 interesting values.
 *
 * Compile tiny_symex.c with: -Dmain=parser_main -Dnext_sym=_real_next_sym
 * Then: opt -load=redirect_recursion.so
 *         -redirect-recursion=statement:__self_stub_statement
 * Link: llvm-link --override=paren_expr_stub.bc --override=expr_stub.bc
 *         statement_harness.bc tiny_symex_redirected.bc
 *         statement_stub_self.bc constraint_logger.bc common.bc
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
extern node *statement(void);

/* Stub arrays — paren_expr (--override) */
#define MAX_PAREN_EXPR_STUB_CALLS 4
extern int paren_expr_stub_kind[MAX_PAREN_EXPR_STUB_CALLS];
extern int paren_expr_stub_sym[MAX_PAREN_EXPR_STUB_CALLS];

/* Stub arrays — expr (--override) */
#define MAX_EXPR_STUB_CALLS 4
extern int expr_stub_kind[MAX_EXPR_STUB_CALLS];
extern int expr_stub_sym[MAX_EXPR_STUB_CALLS];

/* Stub arrays — self-recursion (via opt pass redirect).
 * These are defined in statement_stub.c compiled with
 * -Dstatement=__self_stub_statement, which also renames
 * stmt_stub_kind/sym/idx via the same global names. */
#define MAX_STMT_STUB_CALLS 4
extern int stmt_stub_kind[MAX_STMT_STUB_CALLS];
extern int stmt_stub_sym[MAX_STMT_STUB_CALLS];

/* Token buffer for next_sym() calls within statement.
 * Max tokens consumed per branch: DO=3, IF+ELSE=2, BLOCK=2.
 * 6 tokens is sufficient for single-level analysis. */
#define MAX_TOKENS 6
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
    /* Symbolic entry token — constrained to valid statement-leading tokens */
    int entry_sym;
    klee_make_symbolic(&entry_sym, sizeof(entry_sym), "entry_sym");
    klee_assume(
        entry_sym == DO_SYM    ||   /* do-while */
        entry_sym == IF_SYM    ||   /* if / if-else */
        entry_sym == WHILE_SYM ||   /* while */
        entry_sym == LBRA      ||   /* compound block */
        entry_sym == SEMI      ||   /* empty statement */
        entry_sym == ID              /* expression statement */
    );

    /* paren_expr stub arrays */
    klee_make_symbolic(paren_expr_stub_kind, sizeof(paren_expr_stub_kind), "pe_stub_kind");
    klee_make_symbolic(paren_expr_stub_sym, sizeof(paren_expr_stub_sym), "pe_stub_sym");
    for (int i = 0; i < MAX_PAREN_EXPR_STUB_CALLS; i++) {
        klee_assume(paren_expr_stub_kind[i] >= 0 && paren_expr_stub_kind[i] <= 5);
        klee_assume(paren_expr_stub_sym[i] >= 0 && paren_expr_stub_sym[i] <= EOI);
    }

    /* expr stub arrays */
    klee_make_symbolic(expr_stub_kind, sizeof(expr_stub_kind), "expr_stub_kind");
    klee_make_symbolic(expr_stub_sym, sizeof(expr_stub_sym), "expr_stub_sym");
    for (int i = 0; i < MAX_EXPR_STUB_CALLS; i++) {
        klee_assume(expr_stub_kind[i] >= 0 && expr_stub_kind[i] <= 5);
        klee_assume(expr_stub_sym[i] >= 0 && expr_stub_sym[i] <= EOI);
    }

    /* Self-recursion stub arrays (populated by __self_stub_statement) */
    klee_make_symbolic(stmt_stub_kind, sizeof(stmt_stub_kind), "stmt_stub_kind");
    klee_make_symbolic(stmt_stub_sym, sizeof(stmt_stub_sym), "stmt_stub_sym");
    for (int i = 0; i < MAX_STMT_STUB_CALLS; i++) {
        /* Statement returns kinds 6..12 (IF1..EXPR) */
        klee_assume(stmt_stub_kind[i] >= 6 && stmt_stub_kind[i] <= 12);
        klee_assume(stmt_stub_sym[i] >= 0 && stmt_stub_sym[i] <= EOI);
    }

    /* Token buffer */
    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    /* Set entry state */
    sym = entry_sym;
    if (sym == ID) {
        id_name[0] = 'a';
        id_name[1] = '\0';
    }

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node *result = statement();
    if (result) {
        klee_warning("statement() returned successfully");
    }
    return 0;
}
