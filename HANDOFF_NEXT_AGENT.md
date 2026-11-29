## Session 2026-11-29 (Fixed docstring Examples section; next task queued)

### What changed
- `examples/run_monte_carlo.py:73` — added a non-empty `Examples:` section (with parseable `>>>` doctest lines) to `main()`'s docstring. It previously had a docstring with no Examples section and was not in the `_EXAMPLES_ALLOWLIST` (unlike `run_analysis.py`/`run_optimization.py` mains), so `tests/test_repository_integrity.py::test_documented_examples_are_valid` flagged it.
- No logic/behavior change to the script itself.

### What was verified
- `python -m pytest tests/test_repository_integrity.py::test_documented_examples_are_valid -q` -> 1 passed (previously the sole failure of the whole suite).
- `python examples/run_monte_carlo.py` -> exit 0, deterministic output, no tracebacks.
- `python -m pytest tests/test_example_scripts_run.py -k "monte_carlo" -q` -> 1 passed.
- `python -m ruff check .` -> All checks passed.
- `python -m mypy quant_trading/ examples/` -> Success: no issues.
- Prior full-suite run: 6723 passed, 3 skipped, 164 deselected; the only failure was this test, now fixed.

### What remains unresolved
- Nothing. Repository is green on the default suite (`-m "not slow and not network"`).

### Failed approaches
- None.

### Next task
- Run the complete default suite once more to confirm end-to-end green after this fix: `python -m pytest -q -m "not slow and not network"` (takes roughly 10 minutes). If green, the repository has no pending bounded tasks; the next agent should re-inspect and select a new bounded, high-value task if needed (e.g., extending README/CLI command coverage or adding Examples sections wherever the integrity guard requires them).
