/*
 * sum_harness.c — Compositional harness for sum().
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
extern node * sum(void);

#define MAX_TERM_STUB_CALLS 4
extern int term_stub_kind[MAX_TERM_STUB_CALLS];
extern int term_stub_sym[MAX_TERM_STUB_CALLS];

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
    klee_make_symbolic(term_stub_kind, sizeof(term_stub_kind), "term_stub_kind");
    klee_make_symbolic(term_stub_sym, sizeof(term_stub_sym), "term_stub_sym");
    for (int i = 0; i < MAX_TERM_STUB_CALLS; i++) {
        klee_assume(term_stub_kind[i] >= 0 && term_stub_kind[i] <= 15);
        klee_assume(term_stub_sym[i] >= 0 && term_stub_sym[i] <= EOI);
    }

    klee_make_symbolic(token_buf, sizeof(token_buf), "tokens");
    for (int i = 0; i < MAX_TOKENS; i++) {
        klee_assume(token_buf[i] >= 0 && token_buf[i] <= EOI);
    }

    sym = ID;
    id_name[0] = 'a';
    id_name[1] = '\0';

#ifndef __KLEE__
    fprintf(stderr, "ENTRY:%d\n", sym);
#endif
    node * result = sum();
    if (result) {
        klee_warning("sum() returned successfully");
    }
    return 0;
}
