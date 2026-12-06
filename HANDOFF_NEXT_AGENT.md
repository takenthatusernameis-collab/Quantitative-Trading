## Session 2026-12-06 (create_*_data dedup batch 4) — COMPLETE

### What changed
Continued dedup: `tests/test_strategies_examples.py` `create_bbw_data` → `close_only` (close-only builder, 8 call sites). Removed builder. Net small reduction.

### Verified
- bbw subset: 10 passed.
- Full suite: 9011 passed, 220 skipped, 186 deselected, 1 failed (pre-existing walk_forward doctest missing skopt).

### Next task
Continue dedup remaining simple builders in tests_strategies_examples.py and test_strategy_*.py per prior handoff.
