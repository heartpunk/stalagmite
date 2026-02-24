# STALAGMITE — Learnability Framework PoC

## Version Control
- Use `jj` (Jujutsu), not `git`, for all VCS operations
- Incremental commits: one logical change at a time
- Push to **both** remotes after each commit:
  - `jj git push --remote abraxas` (build/test server)
  - `jj git push --remote fork` (GitHub fork: heartpunk/stalagmite)
- Do NOT push to `origin` (upstream: leonbett/stalagmite)

## Python
- Use `uv run` (not `python` directly or `pip`) for all test execution and scripts
  - `uv run pytest tests/unit/` — run unit tests
  - `uv run pytest tests/property/` — run property-based tests
  - Scripts like `parse_smt2.py`, `extract_ebnf.py` live in repo root
- **Sandbox bypass**: uv may need `dangerouslyDisableSandbox: true` for cache initialization
  (it requires system configuration access not available in sandbox)
- Modern type hints: all Python 3.9+ code uses `from __future__ import annotations`
  to enable `list[...]`, `dict[...]`, `str | None` syntax in Python 3.9

## Commit Review Policy
After each `jj commit`, spawn **one background opus subagent** that:
1. Pushes to abraxas via `jj git push --remote abraxas`
2. SSHs to abraxas and runs the Docker build:
   ```
   ssh abraxas "cd /home/heartpunk/code/stalagmite && sudo docker run --rm -v $(pwd):/stalagmite-host symbolic-grammar-mining bash -c 'cd /stalagmite-host && <build command>'"
   ```
3. Verifies the build succeeds (no compile errors)
4. Reviews the diff for correctness
5. Reports back: PASS or FAIL with details

The build command depends on what changed:
- C files: compile with `clang-11 -emit-llvm` and `llvm-link` per `run_term_bytes.sh`
- Python files: run with `--help` or a small smoke test inside Docker

## Mutation Testing
**ALWAYS use the wrapper script to prevent OOM crashes and Unicode corruption:**
```bash
cd ~/code/stalagmite
./run_mutmut.sh
```

**Why the wrapper?** Mutmut crashes with:
1. **SIGKILL (OOM)** — pytest parallelism exhausts memory. Fix: `pyproject.toml` limits to `-n 4` (4 workers)
2. **API 400 "invalid high surrogate"** — mutmut output contains emoji/ANSI/broken Unicode that breaks JSON serialization. Fix: wrapper filters to safe ASCII + labels

**How it works:**
- Runs mutmut, pipes output through Perl Unicode filter
- Strips ANSI codes, converts emoji to `[LABEL]`, drops non-ASCII
- Saves full log to `mutmut-run-<timestamp>.log` for inspection
- Only safe ASCII reaches Claude (avoids transcript corruption)

**If output is still huge:** Check the log file, or `tail -n 200 mutmut-run-<timestamp>.log`

## KLEE Environment
- Docker image: `symbolic-grammar-mining`
- KLEE runs inside Docker on abraxas (SSH host)
- Output dirs: `output_timed_tinyc/klee-term-bytes/`
- Branch: `explore/learnability-framework`
