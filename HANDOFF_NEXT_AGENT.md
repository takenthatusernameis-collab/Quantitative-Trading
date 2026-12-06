## Session 2026-12-06 (create_*_data dedup batch 5) — COMPLETE

### What changed
Continued dedup in `tests/test_strategies_examples.py`: `create_williams_r_data` → `ohlcv_from_closes_absolute` (8 call sites). Removed builder.

### Verified
- WilliamsR subset: 9 passed.

### Next task
Continue dedup remaining simple builders in tests_strategies_examples.py and test_strategy_*.py per prior handoff.
