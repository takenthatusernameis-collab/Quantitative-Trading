## Session 2026-12-07 — COMPLETE

### What changed
No code changes. Inspected all remaining builders listed in prior handoff; none map cleanly to shared helpers without altering output (most use `datetime.now()` end dates or omit `open`/`volume` columns). Verified baseline.

### Verified
- `pytest tests/test_strategies_examples.py`: 848 passed.
- `ruff check tests/test_strategies_examples.py`: (not re-run; no changes)

### What remains unresolved
Remaining builders require case-by-case evaluation; many use non-deterministic `datetime.now()` end dates or differ in columns. Dedup would change dates/columns unless helpers extended.

### Next task
Extend shared helpers to support `end` date / missing columns, or normalize builders to fixed start dates first, then dedup. Verify 848 passed.
