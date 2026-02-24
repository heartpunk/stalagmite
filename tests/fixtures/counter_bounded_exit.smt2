; KLEE SMT2 for a counter-bounded loop exit.
;
; Hypothetical subject: parse_hex4() — parses exactly 4 hex digits for a
; Unicode escape sequence like \uHHHH.  The loop exits when hex_count >= 4.
;
; This represents the lexer-level pattern [0-9A-Fa-f]{4} where the bound
; comes from a counter, not from a token-type test.
;
; Constraint: hex_count >= 4  (i.e. (bvsle (_ bv4 32) hex_count))
;
; refine_loops.py should classify this as "counter" and extract bound=4,
; yielding the refinement `{0,4}` instead of `*`.

(set-logic QF_ABV)
(set-info :source "KLEE compositional analysis — parse_hex4() counter exit")
(set-info :smt-lib-version 2.0)

; Symbolic variables
(declare-fun hex_count () (_ BitVec 32))
(declare-fun hex_buf_0 () (Array (_ BitVec 32) (_ BitVec 8)))

; Constraint: hex_count >= 4 (loop hit counter bound)
(assert (bvsle (_ bv4 32) hex_count))

(check-sat)
