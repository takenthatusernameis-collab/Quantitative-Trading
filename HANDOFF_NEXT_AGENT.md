## Session 2026-12-06 — COMPLETE

### What changed
Deduplicated `create_hull_moving_average_data` (9 sites) in `tests/test_strategies_examples.py` -> `ohlcv_from_closes(..., high_factor=1.0, low_factor=1.0)`. Removed local builder definition.

### Verified
- `pytest tests/test_strategies_examples.py`: 848 passed.

### Next task
Continue dedup of remaining builders mapping to shared helpers, verifying with `pytest tests/test_strategies_examples.py`.
