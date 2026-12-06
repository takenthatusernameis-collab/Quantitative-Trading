## Session 2026-12-06 (create_*_data dedup batch 7) — COMPLETE

### What changed
Deduplicated four close-only/OHLCV builders in `tests/test_strategies_examples.py`:
- `create_macd_histogram_data` (8 sites) and `create_kama_data` (12 sites) -> `close_only`
- `create_obv_data` (8 sites) -> `ohlcv_from_closes(..., high_factor=1.001, low_factor=0.999)`
- `create_vwap_data` (7 sites) -> `ohlcv_from_closes(..., high_factor=1.0, low_factor=1.0)`
Removed all four local builder definitions.

### Verified
- `pytest tests/test_strategies_examples.py`: 848 passed.

### Next task
Continue dedup of remaining builders (`create_adx_data`, `create_cmf_data`, `create_mfi_data`, etc.) mapping to shared helpers, verifying with `pytest tests/test_strategies_examples.py`.
