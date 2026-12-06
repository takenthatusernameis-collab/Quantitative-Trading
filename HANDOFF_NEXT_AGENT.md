## Session 2026-12-06 (signal-timestamp validity property test) — THIRTY-FIFTH SESSION

### What changed
- Added `test_all_strategies_emit_valid_signal_timestamps` property test in `tests/test_strategy_properties.py`. It fuzzes all 62 registered strategies on synthetic random-walk data (50–90 days, 2 symbols) and asserts every emitted signal's timestamp is either `None` or present in the input index, catching strategies that leak fabricated/out-of-range timestamps.

### Verified (all green, evidence)
- `python -m pytest tests/test_strategy_properties.py -q` → **11 passed** (10 pre-existing + 1 new)
- `python -m ruff check tests/test_strategy_properties.py` → clean
- `python -m black --check tests/test_strategy_properties.py` → clean
- `python -m mypy tests/test_strategy_properties.py` → clean

### One precise next task
No critical tasks remain. Optional future work:
- Option A: Add another strategy following the established per-strategy expansion pattern.
- Option B: Extend property-based tests with further invariants (e.g., signal value continuity under parameter drift, performance metric monotonicity).
- Option C: Re-run production-scale benchmarks via `python -m benchmarks.strategy_benchmarks --days 252 --number 50 --repeat 5 --output baseline.json`.
Constraints: preserve the green baseline and follow existing conventions.