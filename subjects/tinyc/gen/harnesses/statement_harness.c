/*
 * statement_harness.c — Compositional harness for statement().
 * Self-recursion handled by redirect_recursion opt pass.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

extern char id_name[100];
extern int int_val;
extern int sym;

enum { DO_SYM, ELSE_SYM, IF_SYM, WHILE_SYM, LBRA, RBRA, LPAR, RPAR, PLUS, MINUS, LESS, SEMI, EQUAL, INT, ID, EOI };

struct node { int kind; struct node * o1; struct node * o2; struct node * o3; int val; };
typedef struct node node;
extern node * statement(void);

#define MAX_EXPR_STUB_CALLS 4
extern int expr_stub_kind[MAX_EXPR_STUB_CALLS];
extern int expr_stub_sym[MAX_EXPR_STUB_CALLS];

#define MAX_PAREN_EXPR_STUB_CALLS 4
extern int paren_expr_stub_kind[MAX_PAREN_EXPR_STUB_CALLS];
extern int paren_expr_stub_sym[MAX_PAREN_EXPR_STUB_CALLS];

#define MAX_STATEMENT_STUB_CALLS 4
extern int statement_stub_kind[MAX_STATEMENT_STUB_CALLS];
extern int statement_stub_sym[MAX_STATEMENT_STUB_CALLS];

#define MAX_TOKENS 20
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
    int entry_sym;
    klee_make_symbolic(&entry_sym, sizeof(entry_sym), "entry_sym");
    klee_assume(entry_sym >= 0 && entry_sym <= EOI);

    klee_make_symbolic(expr_stub_kind, sizeof(expr_stub_kind), "expr_stub_kind");
    klee_make_symbolic(expr_stub_sym, sizeof(expr_stub_sym), "expr_stub_sym");
    for (int i = 0; i < MAX_EXPR_STUB_CALLS; i++) {
        klee_assume(expr_stub_kind[i] >= 0 && expr_stub_kind[i] <= 15);
        klee_assume(expr_stub_sym[i] >= 0 && expr_stub_sym[i] <= EOI);
    }

    klee_make_symbolic(paren_expr_stub_kind, sizeof(paren_expr_stub_kind), "paren_expr_stub_kind");
    klee_make_symbolic(paren_expr_stub_sym, sizeof(paren_expr_stub_sym), "paren_expr_stub_sym");
    for (int i = 0; i < MAX_PAREN_EXPR_STUB_CALLS; i++) {
        klee_assume(paren_expr_stub_kind[i] >= 0 && paren_expr_stub_kind[i] <= 15);
        klee_assume(paren_expr_stub_sym[i] >= 0 && paren_expr_stub_sym[i] <= EOI);
    }

    klee_make_symbolic(statement_stub_kind, sizeof(statement_stub_kind), "statement_stub_kind");
    klee_make_symbolic(statement_stub_sym, sizeof(statement_stub_sym), "statement_stub_sym");
    for (int i = 0; i < MAX_STATEMENT_STUB_CALLS; i++) {
        klee_assume(statement_stub_kind[i] >= 0 && statement_stub_kind[i] <= 15);
        klee_assume(statement_stub_sym[i] >= 0 && statement_stub_sym[i] <= EOI);
    }

    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    sym = entry_sym;
    if (sym == ID) {
        id_name[0] = 'a';
        id_name[1] = '\0';
    } else if (sym == INT) {
        int_val = 42;
    }

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node * result = statement();
    if (result) {
        klee_warning("statement() returned successfully");
    }
    return 0;
}
