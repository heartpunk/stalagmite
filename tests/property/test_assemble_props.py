"""Property-based tests for assemble_grammar.py."""

import hypothesis.strategies as st
from hypothesis import HealthCheck, given, settings

from assemble_grammar import (
    assemble_grammar,
    assemble_nt,
    classify_consumed,
    extract_spine,
    find_block,
    find_optionality,
    find_repetition,
)
from extract_productions import extract_nt_productions


# --- Strategies ---

# Grammar-terminal SYM values (0-12)
terminal_syms = st.integers(min_value=0, max_value=12)
# Non-terminal SYM values (ID=13, INT=14, EOI=15)
non_terminal_syms = st.integers(min_value=13, max_value=15)
callee_names = st.sampled_from(["term", "sum", "test", "expr", "paren_expr", "statement"])
# Event types for classify_consumed testing
event_types = st.sampled_from(["SYM", "TOKEN", "CALL", "ENTRY"])
sym_values = st.integers(min_value=0, max_value=15)


@st.composite
def event_lists(draw):
    """Generate plausible event lists with SYM, TOKEN, CALL, and ENTRY events."""
    n = draw(st.integers(min_value=0, max_value=12))
    events = []
    for _ in range(n):
        ev_type = draw(event_types)
        ev_val = draw(sym_values) if ev_type in ("SYM", "TOKEN", "ENTRY") else draw(callee_names)
        events.append([ev_type, ev_val])
    return events


def make_rep_spines(callee: str, sep: int, n_calls: list[int]) -> list[list]:
    """Build well-formed repetition spines for `n` calls to `callee` with separator `sep`."""
    spines = []
    for n in n_calls:
        spine = []
        for i in range(n):
            spine.append(("CALL", callee))
            if i < n - 1:
                spine.append(("SYM", sep))
        spines.append(spine)
    return spines


def make_opt_spines(base: list, extra: list) -> list[list]:
    """Build exactly 2 spines: base and base+extra."""
    return [list(base), list(base) + list(extra)]


# --- Properties ---


class TestFindRepetitionProperties:
    @given(
        callee=callee_names,
        sep=terminal_syms,
        extra_counts=st.lists(
            st.integers(min_value=2, max_value=6),
            min_size=2,
            max_size=4,
            unique=True,
        ),
    )
    @settings(
        max_examples=60,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_well_formed_repetition_detected(self, callee, sep, extra_counts):
        """Spines with counts 1 + some extras ≥2 are always detected as repetition."""
        counts = sorted(set([1] + extra_counts))
        if len(counts) < 3:
            return  # skip if not enough distinct counts after dedup
        spines = make_rep_spines(callee, sep, counts)
        result = find_repetition(spines)
        assert result is not None

    @given(
        callee=callee_names,
        sep=terminal_syms,
        n=st.integers(min_value=1, max_value=6),
    )
    @settings(
        max_examples=40,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_fewer_than_three_spines_not_repetition(self, callee, sep, n):
        """Two distinct call counts is not enough for repetition."""
        counts = [1, n + 1]
        spines = make_rep_spines(callee, sep, counts)
        assert len(spines) == 2
        assert find_repetition(spines) is None

    @given(
        callee=callee_names,
        sep=terminal_syms,
        extra_counts=st.lists(
            st.integers(min_value=2, max_value=6),
            min_size=2,
            max_size=4,
            unique=True,
        ),
    )
    @settings(
        max_examples=40,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_result_contains_callee(self, callee, sep, extra_counts):
        """When repetition is detected, the result string contains the callee."""
        counts = sorted(set([1] + extra_counts))
        if len(counts) < 3:
            return
        spines = make_rep_spines(callee, sep, counts)
        result = find_repetition(spines)
        if result is not None:
            assert callee in result


class TestFindOptionalityProperties:
    @given(
        base=st.lists(
            st.tuples(st.just("CALL"), callee_names),
            min_size=1,
            max_size=3,
        ),
        extra=st.lists(
            st.tuples(st.just("CALL"), callee_names),
            min_size=1,
            max_size=2,
        ),
    )
    @settings(
        max_examples=60,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_prefix_pair_always_detected(self, base, extra):
        """Exactly 2 spines where one is strict prefix of other → optionality detected."""
        spines = make_opt_spines(base, extra)
        result = find_optionality(spines)
        assert result is not None
        found_base, found_opt = result
        assert found_base == base
        assert found_opt == extra

    @given(
        spines=st.lists(
            st.lists(
                st.tuples(st.just("CALL"), callee_names),
                min_size=0,
                max_size=3,
            ),
            min_size=3,
            max_size=5,
        )
    )
    @settings(
        max_examples=40,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_more_than_two_spines_not_optionality(self, spines):
        """3+ spines are never detected as optionality."""
        assert find_optionality(spines) is None


class TestAssembleGrammarProperties:
    @given(
        replay_text=st.just(
            (
                "=== test000001.ktest ===\n"
                "ENTRY:14\nTOKEN:15\n"
                "KLEE: WARNING: test_nt() returned successfully\n"
                "EXIT:0\n"
                "=== test000002.ktest ===\n"
                "ENTRY:14\nTOKEN:8\n"
                "EXIT:1\n"
            )
        )
    )
    @settings(
        max_examples=3,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_assembly_is_deterministic(self, replay_text):
        """Assembling the same productions twice gives identical output."""
        prods = {"x": extract_nt_productions(replay_text, "x")}
        r1 = assemble_nt("x", prods["x"])
        r2 = assemble_nt("x", prods["x"])
        assert r1 == r2

    def test_full_grammar_no_empty_alternatives(
        self,
        sample_term_replay,
        sample_sum_replay,
        sample_test_replay,
        sample_expr_replay,
        sample_paren_expr_replay,
        sample_statement_replay,
        sample_program_replay,
    ):
        """No rule has an empty alternative (bare ' | ' with nothing before/after)."""
        from extract_productions import extract_nt_productions

        all_prods = {
            "term": extract_nt_productions(sample_term_replay, "term"),
            "sum": extract_nt_productions(sample_sum_replay, "sum"),
            "test": extract_nt_productions(sample_test_replay, "test"),
            "expr": extract_nt_productions(sample_expr_replay, "expr"),
            "paren_expr": extract_nt_productions(sample_paren_expr_replay, "paren_expr"),
            "statement": extract_nt_productions(sample_statement_replay, "statement"),
            "program": extract_nt_productions(sample_program_replay, "program"),
        }
        grammar = assemble_grammar(all_prods)
        for line in grammar.splitlines():
            rhs = line.split("::=", 1)[1] if "::=" in line else ""
            for alt in rhs.split(" | "):
                assert alt.strip() != "", f"Empty alternative in: {line!r}"

    def test_full_grammar_contains_all_nt_names(
        self,
        sample_term_replay,
        sample_sum_replay,
        sample_test_replay,
        sample_expr_replay,
        sample_paren_expr_replay,
        sample_statement_replay,
        sample_program_replay,
    ):
        """Every NT in NT_ORDER (that has productions) appears in the output."""
        from assemble_grammar import NT_ORDER
        from extract_productions import extract_nt_productions

        all_prods = {
            "term": extract_nt_productions(sample_term_replay, "term"),
            "sum": extract_nt_productions(sample_sum_replay, "sum"),
            "test": extract_nt_productions(sample_test_replay, "test"),
            "expr": extract_nt_productions(sample_expr_replay, "expr"),
            "paren_expr": extract_nt_productions(sample_paren_expr_replay, "paren_expr"),
            "statement": extract_nt_productions(sample_statement_replay, "statement"),
            "program": extract_nt_productions(sample_program_replay, "program"),
        }
        grammar = assemble_grammar(all_prods)
        for nt in NT_ORDER:
            if nt in all_prods and all_prods[nt]:
                # Aligned output pads nt name; check line starts with nt name
                assert any(
                    line.startswith(nt) and "::=" in line
                    for line in grammar.splitlines()
                ), f"{nt} not found in grammar"


class TestAllPatternSpines:
    @given(
        callee=callee_names,
        sep1=terminal_syms,
        sep2=terminal_syms,
    )
    @settings(
        max_examples=60,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_all_pattern_spines_superset_of_representative(self, callee, sep1, sep2):
        """Spines from all event patterns are a superset of the representative spine."""
        rep_events = [
            ["ENTRY", 14], ["CALL", callee], ["SYM", sep1], ["TOKEN", sep1],
            ["CALL", callee], ["SYM", 15],
        ]
        alt_events = [
            ["ENTRY", 14], ["CALL", callee], ["SYM", sep2], ["TOKEN", sep2],
            ["CALL", callee], ["SYM", 15],
        ]
        prod = {
            "events": rep_events,
            "all_event_patterns": [rep_events, alt_events],
        }
        rep_spine = extract_spine({"events": rep_events})
        all_spines = []
        seen: set[tuple] = set()
        for pat in prod["all_event_patterns"]:
            spine = extract_spine({"events": pat})
            key = tuple(spine)
            if key not in seen:
                seen.add(key)
                all_spines.append(spine)
        assert rep_spine in all_spines


class TestClassifyConsumedProperties:
    @given(events=event_lists())
    @settings(
        max_examples=100,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_consumed_syms_always_have_token_following(self, events):
        """For every consumed index i, TOKEN follows before any CALL in (i, ...)."""
        consumed = classify_consumed(events)
        for i in consumed:
            found_token = False
            for j in range(i + 1, len(events)):
                if events[j][0] == "TOKEN":
                    found_token = True
                    break
                elif events[j][0] == "CALL":
                    break
            assert found_token, f"index {i} in consumed but no TOKEN before CALL"

    @given(events=event_lists())
    @settings(
        max_examples=100,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_non_consumed_syms_have_call_or_end(self, events):
        """For every SYM not in consumed, either CALL follows before TOKEN or it's at trace end."""
        consumed = classify_consumed(events)
        for i, ev in enumerate(events):
            if ev[0] != "SYM" or i in consumed:
                continue
            # Must have CALL before TOKEN, or no TOKEN/CALL at all
            for j in range(i + 1, len(events)):
                if events[j][0] == "TOKEN":
                    assert False, f"SYM at {i} not consumed but TOKEN at {j} with no CALL"
                elif events[j][0] == "CALL":
                    break  # CALL found before TOKEN — correct

    @given(events=event_lists())
    @settings(
        max_examples=100,
        suppress_health_check=[HealthCheck.differing_executors],
    )
    def test_only_sym_indices_in_consumed(self, events):
        """Every index in consumed points to a SYM event."""
        consumed = classify_consumed(events)
        for i in consumed:
            assert i < len(events), f"index {i} out of range"
            assert events[i][0] == "SYM", f"index {i} is {events[i][0]}, not SYM"
