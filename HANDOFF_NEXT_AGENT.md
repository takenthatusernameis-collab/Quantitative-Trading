## Session 2026-11-29 (yfinance network doctest skip)

### What changed
- `quant_trading/data/yfinance_provider.py`: Marked the 3 network-backed doctests (`YFinanceProvider.fetch`, `fetch_many`, `fetch_latest`) with `# doctest: +SKIP`. These doctests call real Yahoo Finance via `yfinance` and fail in environments without the `yfinance` package or network access (ImportError/ModuleNotFoundError). The underlying fetch logic remains covered by the offline, mocked unit tests in `tests/test_yfinance_provider.py`.

### What was verified
- `python -m ruff check .` -> All checks passed.
- `python -m mypy quant_trading/ examples/` -> Success: no issues found in 100 source files.
- `python -m pytest -q -m "not network and not slow"` -> 6366 passed, 300 skipped, 0 failed (previously 3 failed on the yfinance doctests).

### What remains unresolved
- None for this change. The yfinance doctests are intentionally skipped (network-dependent); real Yahoo Finance behavior is not exercised by doctests in this repo.

### Failed approaches
- None.

### Next task
- Consider installing `yfinance` and running the network test subset (`-m network`) plus slow smoke tests (`-m slow`) in an environment with network access to confirm end-to-end provider behavior, if network becomes available. Otherwise no further work needed; suite is green.
