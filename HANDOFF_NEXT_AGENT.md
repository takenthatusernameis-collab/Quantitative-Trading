## Session 2026-12-02 (Coverage: cover `quant_trading/optimization/bayesian.py:231`)

### What changed
- `tests/test_optimization.py` only (+7 lines, no source changes):
  - Added `test_bayesian_config_rejects_n_initial_points_above_n_calls` — covers `bayesian.py:231`, the `raise ValueError(... "must not exceed n_calls")` branch in `BayesianOptimizerConfig.__post_init__` (executed when `n_initial_points > n_calls`, both valid ints).
  - Test follows existing style: `@skip_if_no_skopt`, `pytest.raises(ValueError, match="must not exceed n_calls")`, `BayesianOptimizerConfig(n_initial_points=10, n_calls=5)`.

### Prior session (already committed)
- Commit `6ea8488`: `tests/test_optimization.py` (+2 non-finite-score verbose tests covering base.py:1318) + `HANDOFF_NEXT_AGENT.md`. Working tree was clean at start of this session.

### Coverage measurement (actually executed, env workaround)
- `coverage run` / `pytest --cov` **CRASH** with `ImportError: cannot load module more than once per process` (numpy C extension, Python 3.14 + numpy 2.5.5). Confirmed failing with both the C tracer and the `timid`/Python tracer — coverage's own startup triggers the double init even before the target imports numpy. **Do not repeat.**
- Working workaround: import `numpy` BEFORE `coverage.start()` in an in-process harness (`coverage.Coverage(source=[...]); cov.start(); pytest.main([...])`), then `cov.report(show_missing=True)`. Temp harness scripts live in `/home/runner/work/_temp/kilo-tmp/kilo/` (outside repo).
- Results from that harness:
  - `quant_trading/optimization/base.py`: **100%** (0 missing, 0 partial branches) with full test suite + its doctests.
  - `quant_trading/optimization/bayesian.py`: was 98% missing [231, 496]; now **99% missing only 496** — this session's test covers 231.
  - `quant_trading/optimization/walk_forward.py`: **100%**.
  - `quant_trading/optimization/grid_search.py:486` and `random_search.py:535` (`except BrokenProcessPool` parallel worker-death fallback) stay missing — those paths fail under coverage with a fork-bootstrapping/pickling error (tracer artifact); they are parallel-infra lines, not a safe target here.
  - `quant_trading/optimization/sensitivity.py`: 28% — large HTML/reporting module, out of scope for a single-line task.

### What was verified (actually executed)
- `python3 -m pytest tests/test_optimization.py tests/test_optimization_input_validation.py -q` -> 494 passed (includes the new test).
- New test alone: `... -k "test_bayesian_config_rejects_n_initial_points_above_n_calls"` -> 1 passed.
- `python3 -m ruff check tests/test_optimization.py` -> All checks passed.
- `python3 -m black --check tests/test_optimization.py` -> 1 file unchanged.
- `python3 -m mypy tests/test_optimization.py` -> Success, no issues.

### What remains unresolved
- The change is **NOT committed** (working tree dirty: `tests/test_optimization.py` only, +7 lines). No commit was requested in this session.
- `bayesian.py:496` — the same `n_initial_points > n_calls` check in the module-level `create_bayesian_optimizer` factory — is still missing (next single missing line).
- Full suite under coverage hangs on multiprocessing tests (fork bootstrapping under the tracer); do not rerun the full `tests/` suite under coverage.

### Failed approaches (do not repeat)
- `coverage run -m pytest ...` with default tracer -> numpy double-load crash.
- `COVERAGE_CORE=trace` / `--timid` -> same crash (coverage startup loads the C extension twice).
- Full `tests/` suite under in-process coverage harness -> hangs on parallel tests (multiprocessing + tracer).

### Next task
1. Add a minimal test covering `quant_trading/optimization/bayesian.py:496` (`create_bayesian_optimizer(...)` with `n_initial_points > n_calls`, expecting `ValueError` matching "must not exceed n_calls"). Verify with `pytest tests/test_optimization.py -q`, `ruff check`, `black --check`, `mypy` on the test file.
2. Commit `tests/test_optimization.py` if the user wants it persisted.

(End of file)
