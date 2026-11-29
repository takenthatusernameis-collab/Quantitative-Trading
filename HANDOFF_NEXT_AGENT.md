## Session 2026-11-29 (nan/inf warning fix)

### What changed
- `quant_trading/strategies/examples.py`: VWAP guard now uses `np.isfinite` instead of `pd.isna` for current/prev vwap and prices; Parabolic SAR recursion guarded to avoid arithmetic on non-finite inputs.

### What was verified
- `python -m pytest -q -W error::RuntimeWarning tests/test_strategy_nan_inf_robustness.py` -> 620 passed, 0 warnings.
- `python -m ruff check .` -> All checks passed.

### What remains unresolved
- Slow/network-marked tests (151 deselected) not run.

### Failed approaches
- None.

### Next task
- None identified; consider running full non-slow suite if needed.
