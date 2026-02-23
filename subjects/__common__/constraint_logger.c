#include <klee/klee.h>
#include <stdio.h>
#include "constraint_logger.h"

int __nt_depth = 0;

void klee_log_constraint(const char* label, int value) {
  /* KLEE does not expose path constraints directly to guest code.
   * We use klee_warning() to mark execution points with labels.
   * The actual path constraints will be extracted from KLEE output.
   */
  char buf[256];
  snprintf(buf, sizeof(buf), "[CONSTRAINT] %s: value=%d depth=%d", label, value, __nt_depth);
  klee_warning(buf);
}

void klee_log_constraint_2(const char* label, int val1, int val2) {
  char buf[256];
  snprintf(buf, sizeof(buf), "[CONSTRAINT] %s: val1=%d val2=%d depth=%d", label, val1, val2, __nt_depth);
  klee_warning(buf);
}
