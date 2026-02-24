"""Property-based tests for refine_loops.py."""

from pathlib import Path

from hypothesis import HealthCheck, given, settings
import hypothesis.strategies as st

from refine_loops import (
    classify_loop_exit,
    count_max_repetitions,
    extract_loop_bound_from_smt2,
    is_bounded_by_limit,
    refine_quantifier,
)

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"

TOKEN_EXIT_SMT2 = (FIXTURES_DIR / "sum_token_exit.smt2").read_text()
COUNTER_EXIT_SMT2 = (FIXTURES_DIR / "counter_bounded_exit.smt2").read_text()

# Hypothesis settings shared across tests
_settings = settings(
    max_examples=50,
    suppress_health_check=[HealthCheck.differing_executors],
)


# ---------------------------------------------------------------------------
# Properties for classify_loop_exit
# ---------------------------------------------------------------------------


class TestClassifyLoopExitProperties:
    @given(content=st.text(min_size=0, max_size=500))
    @_settings
    def test_always_returns_valid_classification(self, content):
        result = classify_loop_exit(content, [])
        assert result in ("token", "counter", "unknown")

    @given(content=st.text(min_size=0, max_size=500))
    @_settings
    def test_deterministic_on_arbitrary_input(self, content):
        r1 = classify_loop_exit(content, [])
        r2 = classify_loop_exit(content, [])
        assert r1 == r2

    @given(names=st.lists(st.text(min_size=1, max_size=20), max_size=5))
    @_settings
    def test_result_independent_of_unknown_array_names(self, names):
        # Token-exit SMT2 contains term_stub_sym; passing other names should
        # not cause a crash, result is still valid
        result = classify_loop_exit(TOKEN_EXIT_SMT2, names)
        assert result in ("token", "counter", "unknown")


# ---------------------------------------------------------------------------
# Properties for count_max_repetitions
# ---------------------------------------------------------------------------


class TestCountMaxRepetitionsProperties:
    @given(
        prods=st.lists(
            st.fixed_dictionaries(
                {"calls": st.lists(st.text(min_size=1, max_size=8), max_size=10)}
            ),
            max_size=10,
        )
    )
    @_settings
    def test_result_is_non_negative(self, prods):
        assert count_max_repetitions(prods) >= 0

    @given(
        prods=st.lists(
            st.fixed_dictionaries(
                {"calls": st.lists(st.text(min_size=1), max_size=5)}
            ),
            min_size=1,
            max_size=10,
        )
    )
    @_settings
    def test_result_bounded_by_max_call_count(self, prods):
        result = count_max_repetitions(prods)
        max_possible = max(len(p["calls"]) for p in prods)
        assert result <= max_possible

    @given(
        prods=st.lists(
            st.fixed_dictionaries(
                {"calls": st.lists(st.text(min_size=1), max_size=5)}
            ),
            min_size=1,
            max_size=10,
        )
    )
    @_settings
    def test_result_is_achievable(self, prods):
        result = count_max_repetitions(prods)
        assert any(len(p["calls"]) == result for p in prods)


# ---------------------------------------------------------------------------
# Properties for is_bounded_by_limit
# ---------------------------------------------------------------------------


class TestIsBoundedByLimitProperties:
    @given(
        max_iter=st.integers(min_value=0, max_value=100),
        loop_limit=st.integers(min_value=1, max_value=100),
    )
    @_settings
    def test_max_ge_limit_not_bounded(self, max_iter, loop_limit):
        if max_iter >= loop_limit:
            assert is_bounded_by_limit(max_iter, loop_limit) is False

    @given(
        max_iter=st.integers(min_value=0, max_value=100),
        loop_limit=st.integers(min_value=1, max_value=100),
    )
    @_settings
    def test_max_lt_limit_is_bounded(self, max_iter, loop_limit):
        if max_iter < loop_limit:
            assert is_bounded_by_limit(max_iter, loop_limit) is True

    @given(n=st.integers(min_value=1, max_value=50))
    @_settings
    def test_symmetric_at_boundary(self, n):
        # At limit: not bounded; one below: bounded
        assert is_bounded_by_limit(n, n) is False
        assert is_bounded_by_limit(n - 1, n) is True


# ---------------------------------------------------------------------------
# Properties for refine_quantifier
# ---------------------------------------------------------------------------


class TestRefineQuantifierProperties:
    @given(rule=st.text(min_size=5, max_size=50).filter(lambda s: ")*" not in s))
    @_settings
    def test_rule_without_star_always_unchanged(self, rule):
        result = refine_quantifier(rule, TOKEN_EXIT_SMT2)
        assert result == rule

    @given(rule=st.text(min_size=5, max_size=50))
    @_settings
    def test_deterministic(self, rule):
        r1 = refine_quantifier(rule, TOKEN_EXIT_SMT2)
        r2 = refine_quantifier(rule, TOKEN_EXIT_SMT2)
        assert r1 == r2

    def test_token_smt2_never_adds_brace_quantifier(self):
        rule = "term ((PLUS | MINUS) term)*"
        result = refine_quantifier(rule, TOKEN_EXIT_SMT2, ["term_stub_sym"])
        assert "{" not in result

    def test_counter_smt2_always_adds_brace_quantifier(self):
        rule = "base (SEP base)*"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2, [])
        assert "{" in result

    @given(min_obs=st.integers(min_value=0, max_value=10))
    @_settings
    def test_counter_refinement_bound_is_positive(self, min_obs):
        rule = "base (SEP base)*"
        result = refine_quantifier(rule, COUNTER_EXIT_SMT2, [], min_observed=min_obs)
        if "{" in result:
            # Extract the bound from {m,N} or {N}
            import re
            m = re.search(r"\{(\d+)(?:,(\d+))?\}", result)
            if m:
                bound = int(m.group(2) or m.group(1))
                assert bound > 0


# ---------------------------------------------------------------------------
# Properties for extract_loop_bound_from_smt2
# ---------------------------------------------------------------------------


class TestExtractLoopBoundProperties:
    @given(content=st.text(min_size=0, max_size=500))
    @_settings
    def test_returns_none_or_positive_int(self, content):
        result = extract_loop_bound_from_smt2(content, [])
        assert result is None or (isinstance(result, int) and result > 0)

    @given(content=st.text(min_size=0, max_size=500))
    @_settings
    def test_deterministic(self, content):
        r1 = extract_loop_bound_from_smt2(content, [])
        r2 = extract_loop_bound_from_smt2(content, [])
        assert r1 == r2
