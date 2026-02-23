#ifndef CONSTRAINT_LOGGER_H
#define CONSTRAINT_LOGGER_H

/* Global NT call depth — incremented on entry, decremented on exit */
extern int __nt_depth;

/* Log a single symbolic value at an instrumentation point */
void klee_log_constraint(const char* label, int value);

/* Log two symbolic values at an instrumentation point */
void klee_log_constraint_2(const char* label, int val1, int val2);

#endif
