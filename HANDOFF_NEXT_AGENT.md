## Session 2026-11-29 (baseline re-verification, no changes)

### What changed
- No source changes. Re-verified baseline is green.

### What was verified
- `python -m ruff check .` -> All checks passed.
- `python -m mypy quant_trading/ examples/` -> Success: no issues in 101 files.
- `python -m pytest -q tests/test_repository_integrity.py` -> 51 passed.
- Core test subsets (strategies, backtest, portfolio, optimization, data providers, monte carlo, regime, risk) all pass.
- CLI works correctly offline with synthetic data.
- `--list-strategy-params` flag works for all registered strategies.
- All 53 built-in strategies have corresponding example scripts (via registry key/alias mapping).

### What remains unresolved
- None. Full suite previously verified green (offline + slow + network) with all declared extras installed.
- The `network` marker selects 7 tests in `tests/test_yfinance_network.py` (deselected by default CI).
- The `slow` marker selects 153 tests (deselected by default CI; require `scikit-optimize`, `matplotlib`).

### Failed approaches
- None. No code change was warranted; no approach was attempted.

### Next task (bounded, high-value)
**Add an example script demonstrating Monte Carlo simulation feature**

The Monte Carlo module (`quant_trading/monte_carlo/simulator.py`) is fully implemented with:
- `MonteCarloSimulator` class and `run_monte_carlo()` convenience function
- Two methods: `"bootstrap"` (non-parametric resampling) and `"parametric"` (normal distribution sampling)
- Parallel execution support via `n_jobs`
- Rich result analysis: `probability_of_profit()`, `get_confidence_interval()`, `expected_shortfall()`, `summary()`, `to_dataframe()`, `to_dict()`/`from_dict()`

But there is **no example script** in `examples/` demonstrating this feature (unlike backtest, optimization, sensitivity, regime, trade analysis, rebalancer, risk attribution).

**Task specification:**
1. Create `examples/run_monte_carlo.py` that:
   - Uses synthetic data (deterministic, no network dependency, same pattern as other examples)
   - Runs a backtest with a simple strategy (e.g., MA crossover)
   - Demonstrates both `method="bootstrap"` and `method="parametric"`
   - Shows key result analyses: probability of profit, confidence intervals for key metrics (total_return_pct, max_drawdown_pct, sharpe_ratio), expected shortfall
   - Prints a clear summary table
2. Add documentation to `README.md` in the "Example Scripts" section following the existing pattern
3. Verify:
   - `python examples/run_monte_carlo.py` runs successfully (exit 0)
   - `python -m pytest -q tests/test_example_scripts_run.py -k "run_monte_carlo"` passes
   - `ruff check .` and `mypy quant_trading/ examples/` remain clean

**Constraints:**
- Must use synthetic data only (no network)
- Must be deterministic (use fixed seeds)
- Follow existing example script patterns (section printing, clear output)
- Keep runtime reasonable (< 30s for default n_simulations=200)

This is a self-contained, verifiable task that adds user-facing documentation value without modifying core logic.