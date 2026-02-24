; KLEE SMT2 for sum() first loop-exit path.
;
; Constraint: term_stub_sym[0] (int32, little-endian in 4 bytes) != 8 (PLUS)
;             term_stub_sym[0] != 9 (MINUS)
;
; This is the path where the while(sym == PLUS || sym == MINUS) loop is never
; entered: term() set sym to a non-PLUS/non-MINUS token (e.g. EOI=15).
; The loop exit is token-dependent → repetition quantifier is `*`.
;
; In KLEE's QF_ABV encoding, int32 arrays are represented as 8-bit byte
; arrays.  term_stub_sym is 16 bytes (4 int32 values).  Each int32 is
; assembled as a little-endian concat of 4 bytes.

(set-logic QF_ABV)
(set-info :source "KLEE compositional analysis — sum() loop exit")
(set-info :smt-lib-version 2.0)

; Symbolic arrays
(declare-fun term_stub_sym_0 () (Array (_ BitVec 32) (_ BitVec 8)))
(declare-fun term_stub_kind_0 () (Array (_ BitVec 32) (_ BitVec 8)))
(declare-fun token_buf_0 () (Array (_ BitVec 32) (_ BitVec 8)))

; Constraint: term_stub_sym[0] (int32) != PLUS (8)
(assert
  (not (= (concat (select term_stub_sym_0 (_ bv3 32))
                  (concat (select term_stub_sym_0 (_ bv2 32))
                          (concat (select term_stub_sym_0 (_ bv1 32))
                                  (select term_stub_sym_0 (_ bv0 32)))))
         (_ bv8 32))))

; Constraint: term_stub_sym[0] (int32) != MINUS (9)
(assert
  (not (= (concat (select term_stub_sym_0 (_ bv3 32))
                  (concat (select term_stub_sym_0 (_ bv2 32))
                          (concat (select term_stub_sym_0 (_ bv1 32))
                                  (select term_stub_sym_0 (_ bv0 32)))))
         (_ bv9 32))))

(check-sat)
