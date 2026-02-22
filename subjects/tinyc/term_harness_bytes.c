/*
 * term_harness_bytes.c — Byte-level KLEE harness for term() extraction.
 *
 * Unlike term_harness.c (which makes `sym` symbolic directly at the token
 * level), this harness makes the *input bytes* symbolic and runs the real
 * lexer (next_sym) before calling the instrumented term(). This gives us
 * byte-level path constraints in the .smt2 output: character class ranges
 * like input[0] ∈ [a-z] rather than token-level sym==14.
 *
 * Linked against tiny_symex.c (compiled with -Dmain=parser_main to avoid
 * duplicate main) and constraint_logger.c.
 */

#include <klee/klee.h>
#include <stdlib.h>
#include <string.h>

/* ---- Declarations from tiny_symex.c (linked, not duplicated) ---- */

/* Lexer state */
extern int ch;
extern int sym;
extern int int_val;
extern char id_name[100];
extern char **cursor;

/* Functions */
extern void next_sym(void);

struct node { int kind; struct node *o1, *o2, *o3; int val; };
typedef struct node node;
extern node *term(void);

/* ---- Harness ---- */

int main(void) {
    /*
     * 8 bytes of symbolic input. Byte 7 is forced to '\0' so next_sym()
     * sees EOF after at most 7 characters. This bounds exploration depth
     * while still giving KLEE room for multi-character tokens (identifiers,
     * integers) and the '(' literal.
     */
    char input[8];
    klee_make_symbolic(input, sizeof(input), "input");
    input[7] = '\0';

    /*
     * Constrain the leading byte to the set of characters that can start
     * a term() production. Without this, KLEE wastes most of its time on
     * whitespace / error paths through next_sym().
     *
     * Valid leading bytes for term():
     *   [a-z]  → identifier (ID) or keyword (but single-char ids only)
     *   [0-9]  → integer literal (INT)
     *   '('    → parenthesized expression (LPAR)
     */
    klee_assume(
        (input[0] >= 'a' && input[0] <= 'z') ||
        (input[0] >= '0' && input[0] <= '9') ||
        input[0] == '('
    );

    /*
     * Set up the cursor for the lexer. next_sym() reads via **cursor and
     * advances *cursor. We point cursor at a local pointer into input[].
     */
    char *cur = input;
    cursor = &cur;
    ch = ' ';  /* prime the lexer — space triggers the skip-whitespace loop,
                  then it reads input[0] as the first real character */

    /* Run the real lexer to tokenize the first token from input bytes */
    next_sym();

    /* Run the instrumented term() — branch markers will appear in warnings.txt,
     * and byte-level constraints will appear in the .smt2 files */
    node *result = term();

    /* Force KLEE to keep the result live so it doesn't optimize away the call */
    if (result) {
        klee_warning("term() returned successfully");
    }

    return 0;
}
