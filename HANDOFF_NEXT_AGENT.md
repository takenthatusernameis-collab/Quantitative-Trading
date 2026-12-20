## Session 2026-12-20 (ninety-second) — bounded fix: added `__all__` to mean_variance.py

### What changed

- Added `__all__ = ["MeanVarianceOptimizer", "MeanVarianceResult", "optimize_mean_variance"]` to `quant_trading/portfolio/mean_variance.py:31-35`. This was the only library module in `quant_trading/` missing an `__all__` definition; all three names are re-exported through `quant_trading/portfolio/__init__.py` and were previously not covered by `test_package_reexports_are_listed_in_defining_module_all`.
- No other source changes. Working tree has only this one file modified.

### What was actually verified

- `python3 -m pytest -q -m "not slow and not network" tests/test_repository_integrity.py tests/test_mean_variance.py tests/test_portfolio.py` -> EXIT:0, 772 passed in 21.10s.
- `python3 -m pytest --doctest-modules quant_trading/portfolio/mean_variance.py -q` -> EXIT:0, 7 passed.
- `python3 -m ruff check quant_trading/portfolio/mean_variance.py` -> All checks passed.
- `python3 -m mypy quant_trading/portfolio/mean_variance.py` -> Success: no issues found.
- `python3 -m pytest -q -m "not slow and not network" tests/test_repository_integrity.py::test_package_reexports_are_listed_in_defining_module_all` -> EXIT:0 (now covers mean_variance re-exports).

### What remains unresolved

- No bounded implementation task remains: every module, all 64 registered strategies, README/code sync, integrity guards, type baseline (mypy clean), lint (ruff clean), format (black clean), and slow example scripts are verified green.
- Remaining benchmark hotspots: SuperTrend ~108 ms/call, KAMA ~24 ms/call. NOT cleanly vectorizable in pure numpy. Do not attempt without a concrete exactly-equivalent formulation (handoff constraint).
- Candidate minor cleanup (NOT a blocker, NOT implemented): `examples/cli.py:1558` maps `ema` -> `fast_period=10, slow_period=30` but `EMACrossover.__init__` defaults are `fast_period=12, slow_period=26`. This drift is explicitly allowlisted in `test_repository_integrity.py`. Do not change without a reproduced regression or explicit approval.

### Approaches already failed / do not repeat

- Do NOT regenerate `baseline.json`, add CI/workflows, or commit without explicit approval.
- Do NOT re-touch lrc, ker, or ema unless a specific regression is reproduced.
- Do NOT vectorize CCI (profiled, not a hotspot).
- Do NOT attempt SuperTrend/KAMA vectorization without a clean exact-equivalence formulation.
- Do NOT invent speculative implementation changes: the suite is green and no demonstrated problem exists to solve.

### Precise next task

1. No implementation task is assigned (suite GREEN, workstream complete).
2. If a regression or gap is later reported, reproduce it first with `python3 -m pytest -q -m "not slow and not network"` (EXIT:0 baseline: 15798 passed) plus the slow example smoke tests, then apply the smallest fix.
3. Optional bounded follow-up only if a concrete formulation is proposed: profile SuperTrend/KAMA for an exactly-equivalent speedup (e.g., numba JIT with equivalence trials). Otherwise nothing remains.

### Evidence/constraints

- Source base: HEAD `6988927`; `origin/main` == HEAD; one file modified (`quant_trading/portfolio/mean_variance.py`).
- Verification env: system Python 3.14.4, pandas 3.1.2, numpy 2.5.5, pytest 9.2.0, ruff/mypy installed via `pip install -r requirements.txt`.
- Re-run cmd: `python3 -m pytest -q -m "not slow and not network"`; mypy: `python3 -m mypy quant_trading`; ruff: `python3 -m ruff check quant_trading tests benchmarks`.
