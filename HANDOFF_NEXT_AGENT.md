## Session 2026-11-29 (Monte Carlo example task complete; next task queued)

### What changed
- No source changes in this session. The Monte Carlo example task from the prior handoff was already committed at HEAD (`8cd1d62`, `examples/run_monte_carlo.py` + README docs) and is now verified green.

### What was verified
- `python examples/run_monte_carlo.py` -> exit 0, deterministic output, no tracebacks.
- `python -m pytest -q tests/test_example_scripts_run.py -k "run_monte_carlo"` -> 1 passed.
- `python -m ruff check .` -> All checks passed.
- `python -m mypy quant_trading/ examples/` -> Success: no issues in 102 files.

### What remains unresolved
- None for the Monte Carlo task.

### Failed approaches
- None.

### Next task (bounded, high-value)
**Add an example script demonstrating walk-forward optimization**

The walk-forward module (`quant_trading/optimization/walk_forward.py`) is fully implemented (`run()`, `summary()`, `WalkForwardWindow`, to/from_dict) and the CLI exposes `run_walk_forward`, but there is **no example script** in `examples/` for it (unlike backtest, optimization, sensitivity, monte carlo).

**Task specification:**
1. Create `examples/run_walk_forward.py` that:
   - Uses synthetic data only (deterministic, `seed=42`, no network), same pattern as `examples/run_optimization.py`.
   - Runs walk-forward optimization over a simple strategy (e.g., `MovingAverageCrossover`) with a parameter grid (e.g., fast/slow periods).
   - Prints per-window train/test results and a summary (e.g., average out-of-sample Sharpe / return).
   - Keeps runtime reasonable (< 30s).
2. Add documentation to `README.md` in the "Example Scripts" section following the existing pattern (`python examples/run_walk_forward.py`).
3. Verify:
   - `python examples/run_walk_forward.py` runs successfully (exit 0), no tracebacks.
   - `python -m pytest -q tests/test_example_scripts_run.py -k "run_walk_forward"` passes.
   - `ruff check .` and `mypy quant_trading/ examples/` remain clean.

**Constraints:**
- Must use synthetic data only (no network).
- Must be deterministic (fixed seeds).
- Follow existing example script patterns (section printing, `sys.path` insert, clear output).
- Every example script must be documented in README's Example Scripts section (enforced by `test_repository_integrity.py`).