## Session 2026-11-29 (yfinance B904 traceback-chaining fix)

### What changed
- `quant_trading/data/yfinance_provider.py`: `_get_yf` now raises `ImportError(...) from err` instead of a bare raise inside `except ImportError`, preserving the original traceback (ruff B904).
- `tests/test_yfinance_provider.py`: `test_get_yf_import_error` now asserts `exc_info.value.__cause__ is not None`.
- `tests/test_examples_smoke.py`: Fixed B904 at line 194 by saving the caught exception to `ps_exc` variable outside the `except` block, then using `raise AssertionError(...) from ps_exc` to preserve traceback chaining.

### What was verified
- `python -m pytest -q tests/test_yfinance_provider.py` -> 32 passed.
- `python -m pytest tests/test_examples_smoke.py -k "cli" -m slow` -> 24 passed.
- `python -m pytest tests/test_examples_smoke.py::test_example_script_imports_cleanly -m slow` -> 61 passed.
- `python -m ruff check quant_trading/ tests/` -> All checks passed.
- `python -m mypy quant_trading` -> Success: no issues found in 39 source files.
- `python -m mypy tests/test_examples_smoke.py` -> Success: no issues found.

### What remains unresolved
- None for the B904 fixes.

### Failed approaches
- None.

### Next task
- No further B904 fixes needed. The codebase is clean for ruff B904 and type checking.

(End of file - total 26 lines)