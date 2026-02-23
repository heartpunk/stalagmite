/*
 * klee_replay_stubs.c — Stubs for KLEE intrinsics not in libkleeRuntest.
 *
 * libkleeRuntest provides klee_make_symbolic, klee_assume, etc. but NOT
 * klee_warning or the STALAGMITE-specific token functions. This file
 * provides minimal implementations for native replay.
 */

#include <stdio.h>

/* klee_warning: print to stderr (same as KLEE does internally) */
void klee_warning(const char *message) {
    fprintf(stderr, "KLEE: WARNING: %s\n", message);
}

/* STALAGMITE-specific functions from common.h — not needed for our harness,
   but linked from tiny_symex.c's kw_next_sym and common.c */
void klee_pass_token(long val) {
    /* no-op in replay mode */
}

long klee_get_next_token_ctr(void) {
    return 0;  /* no-op in replay mode */
}
