## Session 2026-11-29 (synthetic global-RNG side-effect fix)

### What changed
- `quant_trading/data/synthetic.py`: `create_synthetic_data` now seeds a local
  `numpy.random.RandomState(seed)` instead of the legacy global
  `np.random.seed(seed)` + module-level `np.random.*`. Output is byte-identical
  to the previous implementation (verified for seeds 0, 42, 2**32-1) but no
  longer mutates numpy's process-wide RNG state. Docstring updated.
- `tests/test_synthetic.py`: added
  `test_create_synthetic_data_leaves_global_rng_untouched` (regression guard).

### What was verified
- `python -m pytest -q` -> 6666 passed, 151 deselected (was 6665; +1 new test).
- `python -m pytest -q -m "slow and not network"` -> 151 passed (the set the
  prior handoff left unrun; all green, and still green after this change).
- Byte-identity vs. a legacy global-RNG reference implementation confirmed for
  seeds 0 / 42 / 2**32-1 (3 symbols, 20 days).
- `python -m ruff check .` -> All checks passed.
- `python -m mypy quant_trading` -> Success: no issues found in 39 source files.
- Note: the 151 deselected tests are ALL `slow`; there are zero `network`-only
  tests, so the entire 6817-test suite now passes offline.

### What remains unresolved
- No `network`-marked tests exist, so live yfinance/alphavantage paths are not
  exercised by CI (by design).
- Stale `.coverage` file (timestamp before recent commits) reports misleading
  per-module numbers; regenerate before trusting coverage.

### Failed approaches
- Lint-based bug hunting (ruff bugbear/PLW/FURB across the codebase) surfaced
  only style/false positives (e.g. `interval`/`params` loop shadowing that is
  provably benign; intentional `_evaluate_params` reassignment). No real bug.
- Manual review of `risk/metrics.py` and `backtest/metrics.py` degenerate-input
  handling found no defect (already thoroughly tested).

### Next task
- One precise, bounded candidate: `quant_trading/data/yfinance_provider.py:95`
  raises inside an `except` without `from` (ruff B904), which muddles tracebacks.
  Fix with `raise ... from err` / `from None` and add a focused test. Constraints:
  keep it minimal, do not touch the (benign) loop-variable shadowing at
  yfinance_provider.py:4433-4468, and rerun `pytest -q` + `ruff` + `mypy`.