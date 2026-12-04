## Session 2026-12-04 (fix RED baseline: register `coppock` in CLI BUILTIN_STRATEGY_KEYS)

### What changed (committed this session)
The previous session (commit `78e5058`) added the Coppock Curve strategy
(`CoppockCurveStrategy`, registry key `coppock`, `examples/run_coppock_curve.py`,
README section) but **forgot to add `coppock` to `BUILTIN_STRATEGY_KEYS` in
`examples/cli.py`**. That left the repo RED: `tests/test_repository_integrity.py::
test_cli_strategy_keys_match_registry` failed with
`registry keys missing from BUILTIN_STRATEGY_KEYS: ['coppock']`.

Fix (one line): added `"coppock"` to `BUILTIN_STRATEGY_KEYS` in `examples/cli.py`,
placed right after `"chop"` to mirror the registry order in
`quant_trading/strategies/__init__.py` (`register_strategy("chop", ...)` then
`register_strategy("coppock", ...)`).

### Verified (all green, evidence)
- `pytest tests/test_repository_integrity.py` -> **52 passed** (was 1 failed / 51 passed)
- `pytest tests/test_strategy_registry_coverage.py tests/test_examples_smoke.py -m "not slow and not network"` -> **13 passed**
- `pytest tests/test_strategies_examples.py -k coppock -m "not slow and not network"` -> **36 passed**
- `python examples/run_coppock_curve.py` -> runs clean (0 trades expected on short synthetic series; long-term momentum strategy)
- `python -m ruff check examples/cli.py` -> clean; `black --check` -> unchanged; `mypy examples/cli.py` -> no issues

### Notes / gotchas
- `ruff`/`black`/`mypy` are NOT on PATH; run as `python -m ruff` etc.
- Full `pytest tests/` is ~7 min; default `addopts` already applies `--doctest-modules -m "not slow and not network"`.
- The integrity test parses `examples/cli.py` via AST (does not import it, to avoid the optional yfinance dep), so the fix must be a literal string in the `BUILTIN_STRATEGY_KEYS` list.
- Prior sessions left empty commit messages; this session uses a descriptive message.

### Remaining (unresolved / out of scope)
- Nothing blocking. Full default suite `pytest tests/ -m "not slow and not network"` -> **7153 passed, 0 failed** (was 1 failed: `test_run_combined_all_strategies`).
- README line 8 says "54 registered strategies"; already pinned by `tests/test_readme.py` and verified `len(list_strategies()) == 54`. Out of scope unless a strategy is added/removed.

### Failed approaches
- None this session (single deterministic fix, worked first try).

### Session 2026-12-04 (fix combined-mode coverage gap for `coppock`)
The coppock addition registered the strategy and wired it into `BUILTIN_STRATEGY_KEYS`, but `tests/test_cli.py::TestRunCombined::test_run_combined_all_strategies` hardcodes a `mock_results` list of strategy names that `run_backtest`'s mock recognizes. `Coppock_Curve` was missing, so combined mode raised `ValueError("Unknown strategy")` for coppock and `run_combined` returned 1.

Fix: added `("Coppock_Curve", 12.0)` to the `mock_results` list in `test_run_combined_all_strategies` and `assert "Coppock_Curve" in captured.out` so combined mode actually exercises coppock.

### Next task
Repo is fully green. Pick a NEW bounded task (do NOT re-run the full ~7 min suite unless something changed). Do NOT repeat the coppock CLI, combined-mode, or coppock test additions — done.

### Session 2026-12-04 (add dedicated tests for `coppock` strategy)
The `coppock` strategy (`CoppockCurveStrategy`, registry key `coppock`) was recently added and wired into the CLI and combined mode, but had **no dedicated test file** — only generic coverage via `test_strategy_nan_inf_robustness.py` (`create_strategy("coppock")` with NaN/flat/short frames).

Fix: added `tests/test_strategy_coppock.py` (13 tests) following the `test_strategy_aroon.py` conventions:
- `test_initialization`, `test_defaults`, `test_validate_parameters` (long/short/wma period must be positive)
- `test_generate_signals_insufficient_data` (< long_period + wma_period + 2 bars -> [])
- `test_generate_signals_cross_above_zero` (buy, signal_type `coppock_cross_above_zero`)
- `test_generate_signals_cross_below_zero` (sell, signal_type `coppock_cross_below_zero`)
- `test_generate_signals_no_cross` (steady rise, no signal)
- `test_generate_signals_multiple_symbols`
- `test_rate_of_change`, `test_wma` (private helper math)
- `test_coppock_calculation_flat / rising / falling`

### Verified (all green, evidence)
- `pytest tests/test_strategy_coppock.py` -> **13 passed**
- `pytest tests/test_repository_integrity.py::test_repository_is_black_formatted tests/test_strategy_registry_coverage.py tests/test_strategy_nan_inf_robustness.py -m "not slow and not network"` -> **passed** (black-format integrity check now green after `black` on the new file)
- `python -m ruff check tests/test_strategy_coppock.py` -> clean; `black --check` -> unchanged; `mypy` -> no issues

### Notes / gotchas
- `ruff`/`black`/`mypy` are NOT on PATH; run as `python -m ruff` etc.
- The falling-price calculation test uses a positive decaying series (`100 * exp(-x*0.05)`); a linear decline that crosses zero breaks ROC division and must be avoided.

### Remaining (unresolved / out of scope)
- None blocking.

### Failed approaches
- `test_coppock_calculation_falling` initially used `100 - arange(60)*5` (prices go negative) -> ROC division by negative/near-zero previous close produced a positive coppock; fixed by using a positive decaying series.

### Session 2026-12-04 (add dedicated tests for `fisher` strategy)
The `fisher` strategy (`FisherTransformStrategy`, registry key `fisher`) had **no dedicated test file** — only generic coverage via `test_strategy_nan_inf_robustness.py` and shared tests in `test_strategies_examples.py`.

Fix: added `tests/test_strategy_fisher.py` (15 tests) following the `test_strategy_aroon.py` / `test_strategy_coppock.py` conventions:
- `test_initialization`, `test_defaults`, `test_validate_parameters` (period must be positive)
- `test_generate_signals_insufficient_data` (< period + 2 bars -> [])
- `test_generate_signals_bullish_cross` (buy, signal_type `bullish_cross`)
- `test_generate_signals_bearish_cross` (sell, signal_type `bearish_cross`)
- `test_generate_signals_no_cross` (no signal when no crossover)
- `test_generate_signals_multiple_symbols`
- `test_generate_signals_skips_missing_columns` (high/low/close)
- `test_generate_signals_skips_nan_last_close`
- `test_generate_signals_skips_when_fisher_is_nan` (flat data)
- `test_generate_signals_skips_nan_previous_fisher`
- `test_calculate_fisher_transform` (internal helper with rising prices)
- `test_calculate_fisher_transform_flat` (flat prices -> all NaN)
- `test_calculate_fisher_transform_oscillating` (sine wave -> alternating signs)

### Verified (all green, evidence)
- `pytest tests/test_strategy_fisher.py` -> **15 passed**
- `pytest tests/test_repository_integrity.py` -> **52 passed** (includes black/ruff/mypy checks)
- `pytest tests/test_strategy_registry_coverage.py tests/test_examples_smoke.py tests/test_strategy_nan_inf_robustness.py -m "not slow and not network"` -> **1473 passed**
- `pytest tests/test_strategies_examples.py -k "Fisher" -m "not slow and not network"` -> **12 passed**
- `python examples/run_fisher_transform.py` -> runs clean (0 trades expected on synthetic data)
- `python -m ruff check tests/test_strategy_fisher.py` -> clean; `black --check` -> unchanged; `mypy` -> no issues

### Notes / gotchas
- `ruff`/`black`/`mypy` are NOT on PATH; run as `python -m ruff` etc.
- The oscillating test data uses a sine wave with period 20; slices `[:19]` and `[:29]` produce bullish/bearish crosses respectively (validated against existing `TestFisherTransformStrategy` in `test_strategies_examples.py`).
- Flat prices produce NaN Fisher values (zero span -> division by zero guarded by `.replace(0.0, np.nan)`), which the strategy correctly skips.

### Remaining (unresolved / out of scope)
- Many other registered strategies still lack dedicated test files (e.g., `donchian`, `eom`, `kst`, `lrc`, `stoch`, `ichimoku`, `hma`, `vwap`, `vroc`, `vwma`, `ao`, `vol`, `vortex`, `vpt`, `ppo`, `pvo`, `adx`, `adl`, `williamsr`, `obv`, `cmf`, `cho`, `cmo`, `elder_ray`, `roc`, `force_index`, `mfi`, `nvi`, `pvi`, `trix`, `ultimate_oscillator`, `dpo`, `smi`, `fisher` now done, `tsi`, `rvi`). This is a systematic pattern for future work.

### Failed approaches
- None this session (all tests passed first try following established conventions).
