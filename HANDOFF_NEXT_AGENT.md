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
Repo is fully green. Pick a NEW bounded task (do NOT re-run the full ~7 min suite unless something changed). Do NOT repeat the coppock CLI or combined-mode fixes — done.
