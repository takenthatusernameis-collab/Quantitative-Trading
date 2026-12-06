## Session 2026-12-06 (create_*_data dedup batch 6) — COMPLETE

### What changed
Deduplicated two identical multiplicative-wick builders in `tests/test_strategies_examples.py`:
- `create_donchian_data` (146 call sites) and `create_lrc_data` (8 call sites) both built
  `open=close, high=close*1.001, low=close*0.999, volume=1_000_000`.
- Replaced all call sites with `ohlcv_from_closes(symbol, closes, high_factor=1.001, low_factor=0.999)`
  and removed both local builder definitions. Added `ohlcv_from_closes` to the existing
  `from tests.test_helpers import ...` line.

### Verified
- `pytest tests/test_strategies_examples.py`: 848 passed.
- No remaining references to the removed builders in `tests/*.py`.
- Full-suite collection only fails on pre-existing `test_strategy_properties.py`
  (`ModuleNotFoundError: hypothesis`) — unrelated to this change.
- `ruff`/`mypy`/`black` are NOT installed in this environment (pre-existing); could not run them.

### Next task
Continue dedup of remaining simple close-only/OHLCV builders in
`tests/test_strategies_examples.py` (e.g. `create_macd_histogram_data`, `create_kama_data`,
`create_vwap_data`, `create_adx_data`, `create_obv_data`, `create_cmf_data`) and the
per-strategy `test_strategy_*.py` modules, mapping each to the shared helpers in
`tests/test_helpers.py` (`close_only`, `ohlcv_from_closes`, `ohlcv_from_closes_absolute`,
`ohlcv_with_volume`, `flat_data`). Prefer builders whose body is a pure fixed-offset/factor
transform of the close series. Verify with `pytest tests/test_strategies_examples.py`.