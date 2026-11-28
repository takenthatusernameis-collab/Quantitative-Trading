## Session 2026-11-28 (n_jobs float crash in parallel runners)

### What changed
- `quant_trading/optimization/base.py` (`BaseOptimizer.__init__`):
  - After the existing finite-number check, `n_jobs` is now required to be
    integer-valued: a fractional float (e.g. `2.5`, `3.0001`) raises
    `ValueError: invalid n_jobs: the value must be an integer (got ...)`; an
    integer-valued float (e.g. `2.0`) is coerced to `int`.
  - Docstring for `n_jobs` updated to state the integer requirement.
- `quant_trading/monte_carlo/simulator.py` (`MonteCarloSimulator.__init__`):
  - Same integer-valued coercion / fractional rejection for `n_jobs`.
  - Docstring for `n_jobs` updated likewise.
- `tests/test_optimization.py`:
  - `TestBaseOptimizerInitValidation`: added `test_rejects_fractional_n_jobs`
    (2.5, 1.5, 0.5, -0.5, 3.0001 -> ValueError) and
    `test_coerces_integer_valued_float_n_jobs` (2.0/1.0/4.0 -> stored as int).
  - Added end-to-end `test_grid_search_parallel_integer_valued_float_n_jobs`
    (GridSearch with `n_jobs=2.0` runs the parallel path, 4 results).
- `tests/test_monte_carlo.py`:
  - Added `test_monte_carlo_rejects_fractional_n_jobs`,
    `test_monte_carlo_coerces_integer_valued_float_n_jobs`, and
    `TestMonteCarloParallelExecution.test_monte_carlo_parallel_integer_valued_float_n_jobs`
    (parallel bootstrap with `n_jobs=2.0` produces 20 simulations).

### What was actually verified (evidence)
- Root cause reproduced before the fix (scripts in /tmp, not committed):
  - `GridSearch(..., n_jobs=2.0).run()` -> `TypeError: 'float' object cannot be
    interpreted as an integer` from `ProcessPoolExecutor(max_workers=2.0)`.
  - `run_monte_carlo(..., n_jobs=2.0)` -> same `TypeError`.
  - `ProcessPoolExecutor(max_workers=2.0)` and `max_workers=2.5` both raise the
    `TypeError` in this Python (3.14) runtime.
- After fix: `n_jobs=2.0` is stored as `int` 2 and the parallel run completes
  (GridSearch -> 4 results; MonteCarlo -> 20 simulations); `n_jobs=2.5` raises a
  clear `ValueError`.
- `pytest tests/test_monte_carlo.py tests/test_optimization.py -k "n_jobs or
  integer_valued_float"` -> 64 passed.
- `pytest tests/test_repository_integrity.py::test_repository_is_mypy_clean` -> passed.
- `ruff check` / `black --check` / `mypy` on all four changed files -> clean.
- Full suite: `pytest -q` -> 6343 passed, 170 skipped, 151 deselected, 0 failures
  (baseline before this session was 6325 passed; +18 new tests).

### What remains unresolved
- None. Suite is green.

### Approaches that already failed / rejected
- Using `n_jobs.is_integer()` was rejected: the constructor param is typed `int`,
  so mypy flags `int.is_integer` as an attr-defined error. Used
  `n_jobs != int(n_jobs)` instead (mypy-clean, same semantics).
- Rejecting all floats (including `2.0`) was rejected as too strict; an
  integer-valued float is a legitimate worker count and is now coerced.
- Passing float `n_jobs` in tests without `cast(int, ...)` failed the
  repository mypy test (`arg-type`); all new float literals are wrapped in
  `cast(int, ...)` to match the existing convention.

### Next task
- The optimization/monte_carlo per-call numeric-arg validation is now complete
  (sample_random `n`/`rng` from the prior session, plus `n_jobs` here). A precise
  bounded next candidate: audit `WalkForwardOptimizer` / `RandomSearch` /
  `GridSearch` for any remaining *runtime* (not construction) arg that reaches a
  third-party API with a type it rejects (the `n_jobs` pattern), and add a
  regression test for each. Constraint: verify with full suite (expect ~6343
  passed / 0 failures) + `ruff` / `black --check` / `mypy`
  (`tests/test_repository_integrity.py::test_repository_is_mypy_clean`).