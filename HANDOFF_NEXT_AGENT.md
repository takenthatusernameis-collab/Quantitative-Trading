## Session 2026-12-02 (Added README references to examples/run_regime.py)

### What changed
- `README.md` — Added references to `examples/run_regime.py` in two sections:
  1. **Market Regime Analysis** (line ~1673): Added a dedicated example script
     reference after the CLI example, following the pattern used for other
     features.
  2. **Example Scripts** (line ~911): Added a focused market regime analysis
     demo entry after `run_analysis.py`, describing the script's purpose and
     providing the run command.

### Why this area
- The previous session added `examples/run_regime.py` but the README's
  "Market Regime Analysis" section documented only the library API and CLI,
  unlike other feature sections that cross-reference their example script.
  This closes the documentation gap for consistency.

### What was verified (actually executed)
- `python3 examples/run_regime.py` → runs cleanly, prints backtest summary +
  regime analysis (current regime, volatility, segments, periods per year).
- `python3 -m ruff check examples/run_regime.py` → All checks passed.
- `python3 -m black --check examples/run_regime.py` → 1 file unchanged.
- `python3 -m mypy examples/run_regime.py` → Success, no issues found.
- `python3 -m pytest "tests/test_example_scripts_run.py::test_example_script_runs_documented_invocation[run_regime.py]"` → PASSED.
- `python3 -m pytest tests/test_cli.py -k "regime" -v` → 18 passed.
- `python3 -m pytest tests/test_readme_cli_commands.py -q` → 121 passed, 5 skipped.

### What remains unresolved
- Nothing for this task. The README now consistently references the regime
  example script in both relevant sections.

### Failed approaches (do not repeat)
- None. The change was a simple documentation update with no code modifications.

### Next task
- Repository green. All quality checks pass. If continuing, pick a genuinely
  different bounded area (a real feature or demonstrable bug elsewhere) or
  verify-and-hand-off.
- Verify any change with `pytest`, `ruff`, `black`, `mypy` (all via
  `python -m ...`). Working tree changes (README.md and this
  HANDOFF_NEXT_AGENT.md) are left uncommitted for the CI controller to stage,
  commit, and push.

(End of file)