#include <klee/klee.h>
#include <stdio.h>
#include "constraint_logger.h"

int __nt_depth = 0;

void klee_log_constraint(const char* label, int value) {
  /* KLEE does not expose path constraints directly to guest code.
   * We use klee_warning() with a concrete static string (just the label)
   * to mark execution points — klee_warning requires a concrete string.
   * Symbolic values (sym, kind, etc.) are printed to stderr separately
   * so KLEE's string-reader never sees symbolic bytes.
   */
  char marker[256];
  /* Build "[CONSTRAINT] <label>" — label is always a string literal, so concrete. */
  snprintf(marker, sizeof(marker), "[CONSTRAINT] %s", label);
  klee_warning(marker);
  /* Print the numeric values to stderr for post-processing; KLEE ignores stderr. */
  fprintf(stderr, "[CONSTRAINT] %s: value=%d depth=%d\n", label, value, __nt_depth);
}

void klee_log_constraint_2(const char* label, int val1, int val2) {
  char marker[256];
  snprintf(marker, sizeof(marker), "[CONSTRAINT] %s", label);
  klee_warning(marker);
  fprintf(stderr, "[CONSTRAINT] %s: val1=%d val2=%d depth=%d\n", label, val1, val2, __nt_depth);
}
