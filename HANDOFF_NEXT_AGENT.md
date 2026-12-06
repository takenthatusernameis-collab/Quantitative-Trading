## Session 2026-12-06 — COMPLETE

### What changed
Deduplicated `create_momentum_data` in `tests/test_strategies_examples.py` -> `ohlcv_from_closes(..., high_factor=1.001, low_factor=0.999)`. Removed local builder definition.

### Verified
- `pytest tests/test_strategies_examples.py`: 848 passed.

### Next task
Continue dedup of remaining builders mapping to shared helpers, verifying with `pytest tests/test_strategies_examples.py`.

---

## Session 2026-12-06 (this session) — COMPLETE

### What changed
Deduplicated 5 remaining local builders in `tests/test_strategies_examples.py` into the shared helpers already imported from `tests/test_helpers.py`, and removed their local definitions:
- `create_stochrsi_flat_data(symbol, days=40)` -> `ohlcv_from_closes("AAPL", [100.0] * 40, high_factor=1.001, low_factor=0.999)` (1 call site)
- `create_vwap_bands_data(symbol, closes)` -> `ohlcv_from_closes_absolute(symbol, closes)` (defaults `high_offset=1.0, low_offset=1.0` match; 7 call sites)
- `create_volume_price_trend_data(symbol, closes, volume=1e6)` -> `ohlcv_from_closes(symbol, closes, high_factor=1.0, low_factor=1.0)` (7 call sites)
- `create_klinger_oscillator_data(symbol, closes, volume=1e6)` -> `ohlcv_from_closes(symbol, closes, high_factor=1.0, low_factor=1.0)` (7 call sites)
- `create_average_true_range_data(symbol, closes[, highs, lows])` -> `ohlcv_from_closes(symbol, closes, high_factor=1.0, low_factor=1.0)` (all call sites passed only `closes`, so `highs`/`lows` defaulted; 9 call sites)

Ruff import ordering was auto-fixed (`tests.test_helpers` import block moved after the `quant_trading` import).

### Verified
- `pytest tests/test_strategies_examples.py`: 848 passed (same count as baseline).
- `ruff check tests/test_strategies_examples.py`: all checks passed.
- No remaining references to the 5 removed builders.

### What remains unresolved
Several builders still exist that could map to shared helpers but have structural differences to evaluate case-by-case:
- `create_stochrsi_ohlcv(closes)` — takes only `closes` (no `symbol`), `high_factor=1.005, low_factor=0.995` (2 call sites)
- `create_cmf_data` / `create_mfi_data` — `(close, high, low)` tuple input (CMF: 7 call sites)
- `create_volume_oscillator_data(symbol, volumes, close=100)` — constant close, custom volumes (4 call sites)
- `create_vwma_data(symbol, closes, volumes=None)` — custom or constant volumes (~20 call sites)
- `create_ease_of_movement_data`, `create_vortex_data` — `(high, low, volume)` / `(high, low, close)` tuple input
- `create_negative_volume_index_data`, `create_positive_volume_index_data` — custom volumes
- `create_bollinger_percent_b_data(symbol, closes)` — no `volume` column (8 call sites)
- `create_anchored_vwap_data(symbol, closes)` — no `open` column (4 call sites)
- `create_connors_rsi_data(symbol, closes)` — check definition
- Complex builders: `create_macd_data`, `create_macd_falling_data`, `create_macd_zero_line_data`, `create_ppo_pvo_zero_line_data`, `create_stochrsi_midline_data`, `create_stochastic_*` class methods, `create_parabolic_data`/`SAR_SCENARIOS`, `create_trending_data`, `create_mean_reverting_data`, `create_supertrend_data`, `create_keltner_data`, `create_lrc_trending_data`

### Next task
Continue dedup of the remaining builders above into `ohlcv_from_closes` / `ohlcv_from_closes_absolute` / `ohlcv_with_volume` where the output is identical (same columns, same values), verifying with `pytest tests/test_strategies_examples.py` (must stay at 848 passed) and `ruff check`. Skip builders whose output columns differ (e.g. missing `open`/`volume`) unless a test confirms the extra column is harmless; prefer smallest reversible changes.
