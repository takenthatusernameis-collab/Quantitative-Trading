## Session 2026-11-29 (yfinance B904 traceback-chaining fix)

### What changed
- `quant_trading/data/yfinance_provider.py`: `_get_yf` now raises `ImportError(...) from err` instead of a bare raise inside `except ImportError`, preserving the original traceback (ruff B904).
- `tests/test_yfinance_provider.py`: `test_get_yf_import_error` now asserts `exc_info.value.__cause__ is not None`.

### What was verified
- `python -m pytest -q tests/test_yfinance_provider.py` -> 32 passed.
- `python -m ruff check quant_trading/` -> All checks passed.
- `python -m mypy quant_trading` -> Success: no issues found in 39 source files.

### What remains unresolved
- `tests/test_examples_smoke.py:194` still has a B904 (raises AssertionError inside except). Out of scope per handoff; left untouched.

### Failed approaches
- None.

### Next task
- One precise, bounded candidate: fix the remaining B904 in `tests/test_examples_smoke.py:194` with `raise ... from exc` / `from None`, rerun pytest + ruff + mypy. Keep change minimal.