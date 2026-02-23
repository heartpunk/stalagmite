#include <klee/klee.h>
#include <stdio.h>
#include "constraint_logger.h"

int __nt_depth = 0;

void klee_log_constraint(const char* label, int value) {
  /* KLEE does not expose path constraints directly to guest code.
   * We use klee_warning() with a concrete static string (just the label)
   * to mark execution points — klee_warning requires a concrete string.
   *
   * CRITICAL: do NOT pass symbolic values (sym, kind, etc.) to any external
   * function call (fprintf, printf, etc.).  KLEE concretizes symbolic args
   * before external calls, pinning symbolic values to concrete constants and
   * suppressing subsequent path forks (e.g., sym==EQUAL for the ASSIGN branch).
   *
   * The label alone is sufficient to identify the constraint point; numeric
   * values can be recovered from the ktest files post-hoc.
   */
  char marker[256];
  /* Build "[CONSTRAINT] <label>" — label is always a string literal (concrete). */
  snprintf(marker, sizeof(marker), "[CONSTRAINT] %s", label);
  klee_warning(marker);
  /* NOTE: value is intentionally unused — passing it to any external call
   * would concretize the symbolic value and corrupt the path condition. */
  (void)value;
}

void klee_log_constraint_2(const char* label, int val1, int val2) {
  char marker[256];
  snprintf(marker, sizeof(marker), "[CONSTRAINT] %s", label);
  klee_warning(marker);
  (void)val1;
  (void)val2;
}
