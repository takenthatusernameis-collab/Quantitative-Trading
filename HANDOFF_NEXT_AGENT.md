## Session 2026-11-28 (float->int runtime audit: periods_per_year, part 2)

### What changed (this session)
- `quant_trading/regime/detector.py`: `RegimeDetector.__init__` now rejects fractional `periods_per_year` (`ValueError: invalid periods_per_year: the value must be an integer (got ...)`) and coerces an integer-valued float (e.g. `252.0`) to `int`, inserted right after the existing range/finite check (`~line 497`). Docstring + Raises section updated. Mirrors `window` handling above it and `BaseOptimizer`/`WalkForwardOptimizer` pattern.
- `quant_trading/config/settings.py`: `BacktestConfig.__post_init__` now rejects fractional `periods_per_year` and coerces integer-valued floats to `int`, right after the `_validate_init_param` range check (`~line 480`).
- `quant_trading/monte_carlo/simulator.py`: `MonteCarloSimulator.__init__` now rejects fractional `periods_per_year` and coerces integer-valued floats (`~line 798`, after the existing range check, before `risk_free_rate`). Docstring + Raises updated.
- `tests/test_regime.py`: added `test_rejects_fractional_periods_per_year` (252.5, 2.5, 1.5, 252.0001) and `test_coerces_integer_valued_float_periods_per_year` (252.0, 1.0, 4.0) to `TestRegimeDetectorInitValidation`.
- `tests/test_config.py`: added the same two tests to `TestBacktestConfig`.
- `tests/test_monte_carlo.py`: added `test_monte_carlo_rejects_fractional_periods_per_year` and `test_monte_carlo_coerces_integer_valued_float_periods_per_year` (module-level, mirroring the `n_jobs` tests).

### Carried over from prior session (already in HEAD e6cba91, tree clean at session start)
- `quant_trading/optimization/walk_forward.py`: `WalkForwardOptimizer.__init__` fractional-float rejection + coercion (already committed; this session only re-verified).
- `tests/test_walk_forward.py`: corresponding tests (already committed).

### Why (demonstrated problem)
`periods_per_year` is typed `int` and forwarded to annualization (`np.sqrt(...)`/`* periods_per_year`) or backtests where `_validate_periods_per_year` (risk/metrics.py:151, now strict) rejects fractional floats. Without a construction-time check, a fractional value silently produces non-integer annualization (regime) or fails downstream opaquely. Fail fast at construction.

### What was verified
- Probe: detector `252.5` -> raises; `252.0` -> int 252. settings `252.0001` -> raises; `12.0` -> int 12. simulator `252.5` -> raises; `252.0` -> int 252.
- `pytest tests/test_regime.py tests/test_config.py tests/test_monte_carlo.py` -> 501 passed.
- `pytest --doctest-modules` on the three edited modules -> 63 passed.
- `mypy` on the three edited modules -> Success.
- `ruff check` + `black --check` on all six changed files -> clean.

### What remains unresolved
- `quant_trading/backtest/analysis.py` `BacktestRegimeAnalysis.__init__` (~line 217-222): validates `periods_per_year` via `_validate_init_param` (range/finite only) — no fractional-float rejection/coercion.
- `quant_trading/backtest/trade_analysis.py` `analyze_trades` (~line 646): accepts `periods_per_year: int = 252` with NO validation at all.
- Covered already (no gap): `risk/metrics.py:_validate_periods_per_year` (strict, lines 196-201), `backtest/engine.py` `run_backtest` (forwards to the risk validator), `optimization/base.py`, `optimization/walk_forward.py`, `optimization/bayesian`.

### Approaches that already failed
- None this session. Pattern (reject fractional, coerce integer-valued float, fail fast at construction) is now applied to detector, settings, simulator.

### Next task (one precise task)
- Apply the same fractional-float rejection + integer-valued-float coercion to `periods_per_year` in (1) `quant_trading/backtest/analysis.py` `BacktestRegimeAnalysis.__init__` (after the `_validate_init_param` call at ~line 222) and (2) `quant_trading/backtest/trade_analysis.py` `analyze_trades` (add validation at function entry, ~line 646, before forwarding to metrics).
- Add tests mirroring the ones added this session: check the existing validation test classes in `tests/test_backtest_analysis.py` (glob `tests/test_backtest*.py` for the exact file/class names) and add `test_rejects_fractional_periods_per_year` / `test_coerces_integer_valued_float_periods_per_year` there; add a test to `tests/test_trade_analysis.py` (glob for exact file) for `analyze_trades(periods_per_year=252.5)` raising.
- Run `pytest` on the affected test files, `pytest --doctest-modules` on the two edited modules, `mypy` on them, `ruff check`, `black --check`.
- Constraint: follow the exact established pattern (`if isinstance(x, float): if x != int(x): raise ValueError(f"invalid periods_per_year: the value must be an integer (got {x})"); x = int(x)`), keep docstrings/Raises updated, do not touch behavior for int inputs.
