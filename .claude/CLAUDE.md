# STALAGMITE — Learnability Framework PoC

## Version Control
- Use `jj` (Jujutsu), not `git`, for all VCS operations
- Incremental commits: one logical change at a time
- Push to **both** remotes after each commit:
  - `jj git push --remote abraxas` (build/test server)
  - `jj git push --remote fork` (GitHub fork: heartpunk/stalagmite)
- Do NOT push to `origin` (upstream: leonbett/stalagmite)

## Python
- Use `uv` for dependency management, not pip
- Scripts live in repo root: `parse_smt2.py`, `extract_ebnf.py`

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

## KLEE Environment
- Docker image: `symbolic-grammar-mining`
- KLEE runs inside Docker on abraxas (SSH host)
- Output dirs: `output_timed_tinyc/klee-term-bytes/`
- Branch: `explore/learnability-framework`
