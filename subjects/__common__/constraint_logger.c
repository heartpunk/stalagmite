#include <klee/klee.h>
#include <stdio.h>
#include "constraint_logger.h"

void klee_log_constraint(const char* label, int value) {
  /* KLEE does not expose path constraints directly to guest code.
   * We use klee_warning() to mark execution points with labels.
   * The actual path constraints will be extracted from KLEE's
   * --write-smt2s output (.smt2 files in klee-out-*/ directory).
   */
  klee_warning("[CONSTRAINT] %s: value=%d", label, value);
}

void klee_log_constraint_2(const char* label, int val1, int val2) {
  klee_warning("[CONSTRAINT] %s: val1=%d val2=%d", label, val1, val2);
}
