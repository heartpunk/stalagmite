#!/usr/bin/env bash
set -eo pipefail

# Compare KLEE/replay results between manual and generated pipelines.
#
# Usage: bash compare_pipelines.sh [manual_data_dir] [gen_data_dir]
#
# Defaults:
#   manual: output_timed_tinyc/
#   gen:    output_timed_tinyc_gen/
#
# For each NT, compares:
#   - Path count (number of .ktest files)
#   - Marker coverage (unique [CONSTRAINT] markers in warnings.txt)
#   - Success count ("returned successfully" lines)

MANUAL_DIR="${1:-output_timed_tinyc}"
GEN_DIR="${2:-output_timed_tinyc_gen}"

NTS="term sum test expr paren_expr statement program"

# --- Helpers ---

count_ktests() {
    local dir="$1"
    if [ -d "$dir" ]; then
        find "$dir" -name "*.ktest" -type f | wc -l | tr -d ' '
    else
        echo "-"
    fi
}

count_successes() {
    local dir="$1"
    if [ -f "$dir/warnings.txt" ]; then
        grep -c "returned successfully" "$dir/warnings.txt" 2>/dev/null || echo "0"
    else
        echo "-"
    fi
}

count_markers() {
    local dir="$1"
    if [ -f "$dir/warnings.txt" ]; then
        { grep -oE '\[CONSTRAINT\] [A-Za-z_][A-Za-z_0-9]*' "$dir/warnings.txt" 2>/dev/null || true; } \
            | sort -u | wc -l | tr -d ' '
    else
        echo "-"
    fi
}

list_markers() {
    local dir="$1"
    if [ -f "$dir/warnings.txt" ]; then
        { grep -oE '\[CONSTRAINT\] [A-Za-z_][A-Za-z_0-9]*' "$dir/warnings.txt" 2>/dev/null || true; } \
            | sort -u
    fi
}

# --- Header ---

printf "\n=== Pipeline Comparison: manual vs generated ===\n"
printf "  Manual: %s\n" "$MANUAL_DIR"
printf "  Gen:    %s\n\n" "$GEN_DIR"

# --- Summary table ---

printf "%-14s  %8s %8s  %8s %8s  %8s %8s\n" \
    "NT" "Paths_M" "Paths_G" "Succ_M" "Succ_G" "Mkrs_M" "Mkrs_G"
printf "%-14s  %8s %8s  %8s %8s  %8s %8s\n" \
    "--------------" "--------" "--------" "--------" "--------" "--------" "--------"

for nt in $NTS; do
    m_dir="$MANUAL_DIR/klee-${nt}-stubbed"
    g_dir="$GEN_DIR/klee-${nt}-stubbed"

    m_paths=$(count_ktests "$m_dir")
    g_paths=$(count_ktests "$g_dir")
    m_succ=$(count_successes "$m_dir")
    g_succ=$(count_successes "$g_dir")
    m_mkrs=$(count_markers "$m_dir")
    g_mkrs=$(count_markers "$g_dir")

    printf "%-14s  %8s %8s  %8s %8s  %8s %8s\n" \
        "$nt" "$m_paths" "$g_paths" "$m_succ" "$g_succ" "$m_mkrs" "$g_mkrs"
done

# --- Marker diff per NT ---

printf "\n=== Marker Diff (manual-only / gen-only) ===\n"

for nt in $NTS; do
    m_dir="$MANUAL_DIR/klee-${nt}-stubbed"
    g_dir="$GEN_DIR/klee-${nt}-stubbed"

    m_markers=$(list_markers "$m_dir")
    g_markers=$(list_markers "$g_dir")

    if [ -z "$m_markers" ] && [ -z "$g_markers" ]; then
        continue
    fi

    manual_only=$(comm -23 <(echo "$m_markers") <(echo "$g_markers") 2>/dev/null | head -10)
    gen_only=$(comm -13 <(echo "$m_markers") <(echo "$g_markers") 2>/dev/null | head -10)

    if [ -n "$manual_only" ] || [ -n "$gen_only" ]; then
        printf "\n  %s:\n" "$nt"
        if [ -n "$manual_only" ]; then
            printf "    manual-only: %s\n" "$manual_only"
        fi
        if [ -n "$gen_only" ]; then
            printf "    gen-only:    %s\n" "$gen_only"
        fi
    fi
done

printf "\n=== Done ===\n"
