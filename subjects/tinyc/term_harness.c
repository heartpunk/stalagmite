#include <klee/klee.h>
#include <stdio.h>
#include <stdlib.h>
#include "constraint_logger.h"

/* Minimal Tiny-C declarations needed for term() */
typedef struct node {
  int kind;
  int val;
  struct node *o1, *o2;
} node;

#define VAR 1
#define CST 2

/* Symbol constants from tiny_symex.c */
#define ID  14
#define INT 13

int sym;
char id_name[100];
int int_val;

node *new_node(int k) {
  node *x = (node*)malloc(sizeof(node));
  x->kind = k;
  return x;
}

void next_sym() {
  /* For PoC, just clear the sym */
  sym = 0;
}

node *paren_expr() {
  /* Simplified: just return a node */
  node *x = new_node(VAR);
  x->val = 0;
  return x;
}

/* Instrumented term() function from tiny_symex.c */
node *term() {
  node *x;

  // [1] Entry
  klee_log_constraint("term_entry", sym);

  if (sym == ID) {
    // [2] Branch
    klee_log_constraint("term_branch_ID", sym);
    x=new_node(VAR);
    x->val=id_name[0]-'a';
    next_sym();
  }
  else if (sym == INT) {
    // [2] Branch
    klee_log_constraint("term_branch_INT", sym);
    x=new_node(CST);
    x->val=int_val;
    next_sym();
  }
  else {
    // [3] Call NT
    klee_log_constraint("term_calls_paren_expr", sym);
    x = paren_expr();
    // [4] Return from NT
    klee_log_constraint("term_returns_from_paren_expr", x->kind);
  }

  // [5] Exit
  klee_log_constraint("term_exit", x->kind);
  return x;
}

int main() {
  /* Make sym symbolic - this is the branch condition for term() */
  klee_make_symbolic(&sym, sizeof(sym), "sym");

  /* Constrain sym to valid values for term(): ID, INT, or other (for paren_expr) */
  klee_assume(sym == ID || sym == INT || sym == 7); /* 7 = LPAR */

  /* Make input data symbolic for ID and INT cases */
  klee_make_symbolic(&id_name, sizeof(id_name), "id_name");
  klee_make_symbolic(&int_val, sizeof(int_val), "int_val");

  /* Call term() - this should explore 3 paths */
  node *result = term();

  return 0;
}
