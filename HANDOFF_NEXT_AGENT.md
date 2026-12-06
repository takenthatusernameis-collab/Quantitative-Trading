## Session 2026-12-06 — COMPLETE

### What changed
Deduplicated `create_momentum_data` in `tests/test_strategies_examples.py` -> `ohlcv_from_closes(..., high_factor=1.001, low_factor=0.999)`. Removed local builder definition.

### Verified
- `pytest tests/test_strategies_examples.py`: 848 passed.

### Next task
Continue dedup of remaining builders mapping to shared helpers, verifying with `pytest tests/test_strategies_examples.py`.
