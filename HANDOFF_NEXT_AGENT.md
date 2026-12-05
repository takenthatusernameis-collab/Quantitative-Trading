## Session 2026-12-05 (add dedicated tests for `tsi` strategy) — TENTH SESSION

### What changed (UNCOMMITTED — new file only, not committed per Kilo rule)
- Created `tests/test_strategy_tsi.py` (19 tests) for `TrueStrengthIndexStrategy` (registry key `tsi`), following `test_strategy_rvi.py` / `test_strategy_vol.py` conventions. TSI = 100*smoothed(momentum)/smoothed(|momentum|) with signal line EMA(TSI, signal_period); buy = `bullish_cross` (`prev_tsi <= prev_signal and current_tsi > current_signal`), sell = `bearish_cross` (`prev_tsi >= prev_signal and current_tsi < current_signal`). Defaults long_period=25, short_period=13, signal_period=13, name="True_Strength_Index". Needs `len(df) >= short+long+signal` bars (default 51) and `close` column only; skips on NaN/zero last close or NaN TSI/signal. Metadata keys: `tsi`, `signal_line`, `long_period`, `short_period`, `signal_period`, `signal_type`. Strength = `min(1.0, abs(current_tsi-current_signal)/100.0 + 0.5)`.
- Numeric scenarios pre-verified via scratch script before writing; values hardcoded with `pytest.approx`. Fixed-date range "2023-01-01".

### Tests added in `test_strategy_tsi.py`:
- `test_initialization`, `test_defaults` (long=25, short=13, signal=13, name="True_Strength_Index")
- `test_validate_parameters` (rejects 0 and -5), `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_positive_period`
- `test_generate_signals_insufficient_data` (short=2/long=3/signal=2 -> min_history 7, 6 bars)
- `test_generate_signals_buy_cross` (tsi 76.47, signal 17.65, strength 1.0, bullish_cross), `test_generate_signals_sell_cross` (tsi -76.47, signal -17.65, strength 1.0, bearish_cross)
- `test_generate_signals_no_crossover` (steady uptrend, TSI saturated at +100), `test_generate_signals_flat_no_signal` (TSI NaN), `test_generate_signals_multiple_symbols`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_nan_tsi` (flat -> NaN TSI)
- `test_calculate_tsi_up` (tsi > 0), `test_calculate_tsi_down` (tsi < 0), `test_calculate_tsi_flat` (NaN)
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (short=5/long=10/signal=5, tsi 53.62, signal -48.79, strength 1.0)
- `test_generate_signals_missing_close_column_skips` (silently skips missing column, no KeyError)

### Verified (all green, evidence)
- `pytest tests/test_strategy_tsi.py` -> **19 passed** (0.13s)
- `pytest tests/test_strategies_examples.py -k "TrueStrengthIndex or TSI"` -> **10 passed** (no regression)
- `python -m mypy tests/test_strategy_tsi.py` -> no issues
- `python -m ruff check tests/test_strategy_tsi.py` -> clean
- `python -m black --check tests/test_strategy_tsi.py` -> clean

### Notes / gotchas
- TSI needs only `close`; high/low/volume NOT used, so no missing-volume/high/low tests.
- Monotonic momentum saturates TSI at exactly +/-100, so cross scenarios require a direction change (rise-then-drop for sell, fall-then-rise for buy); verified via scratch scripts.
- `generate_signals` silently skips missing columns (no KeyError) and skips on NaN last close / NaN TSI.
- `metadata["long_period"]` maps to `self.long_period`, `metadata["short_period"]` to `self.short_period` (do not swap).

### Remaining (unresolved / out of scope)
- All registered strategies now have dedicated test files (`smi`, `rvi`, `tsi` complete; `ao`/`vol`/`dpo`/`vortex`/`ultimate_oscillator`/`ma_envelope`/`vpt`/`cmf`/`vroc`/`pvi`/`nvi`/`eom` already done).
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).
- New file `tests/test_strategy_tsi.py` is UNCOMMITTED per the Kilo rule (do not commit without explicit request).

### Failed approaches
- None this session; all checks green on first run after correcting `long_period`/`short_period` metadata key mapping.

### Next task
Pick a NEW bounded task: fix the pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` (run `python -m mypy tests/test_strategy_stoch.py tests/test_strategy_obv.py` to see the errors), then verify with `python -m mypy`, `python -m ruff check`, `python -m black --check` on those files. Do NOT re-add already-done strategy tests. Do NOT commit without explicit request.


## Session 2026-12-05 (add dedicated tests for `rvi` strategy) — NINTH SESSION

### Context correction (repo advanced prior handoff)
- `tests/test_strategy_dpo.py` and `tests/test_strategy_vol.py` were committed in HEAD `c9e0ee3` after session 8, so `dpo` and `vol` are NOW DONE — do NOT re-add.
- `tests/test_strategy_ao.py` (HEAD `45615a0`) is also committed; `ao` is done.
- Working tree was clean at session start; the only change this session is the new UNCOMMITTED file `tests/test_strategy_rvi.py` (19 tests), per the Kilo rule of not committing without explicit request.

### What changed (UNCOMMITTED — new file only, not committed per Kilo rule)
- Created `tests/test_strategy_rvi.py` (19 tests) for `RelativeVigorIndexStrategy` (registry key `rvi`), following `test_strategy_vol.py` conventions. RVI = SMA(num, period)/SMA(den, period) over 4-period symmetric weights of (close-open)/(high-low); Signal line = weighted avg of last 4 RVI values. Buy = `bullish_cross` (`prev_rvi <= prev_signal and current_rvi > current_signal`), sell = `bearish_cross` (`prev_rvi >= prev_signal and current_rvi < current_signal`). Default period=10, name="Relative_Vigor_Index". Needs `len(df) >= period + 3` bars and `open` + `high` + `low` + `close` columns (volume NOT used); skips on NaN last close or NaN RVI/signal. `generate_signals` only inspects the last two bars and silently skips symbols missing required columns (no KeyError). Metadata keys: `rvi`, `signal_line`, `period`, `signal_type`. Strength = `min(1.0, abs(current_rvi-current_signal)/2.0 + 0.5)`.

### Tests added in `test_strategy_rvi.py`:
- `test_initialization`, `test_defaults` (period=10, name="Relative_Vigor_Index")
- `test_validate_parameters` (rejects 0 and -5), `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_positive_period`
- `test_generate_signals_insufficient_data` (period=10, 12 bars < 13)
- `test_generate_signals_buy_cross` (period=4, 12 flat + bullish -> rvi 1/24, signal 1/144, strength 0.51736, bullish_cross), `test_generate_signals_sell_cross` (bearish -> rvi -1/24, strength 0.51736, bearish_cross)
- `test_generate_signals_no_crossover` (steady uptrend, RVI parallel to signal), `test_generate_signals_flat_no_signal` (RVI zero), `test_generate_signals_multiple_symbols`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_nan_rvi` (NaN open -> last RVI NaN)
- `test_calculate_rvi_up` (rvi 1/24 > 0), `test_calculate_rvi_down` (rvi -1/24 < 0), `test_calculate_rvi_flat` (rvi == 0)
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (period=7, rvi 0.035714, strength 0.514881)
- `test_generate_signals_missing_open_column_skips` (RVI silently skips missing columns, no KeyError)
- Numeric scenarios pre-verified via scratch script before writing; values hardcoded with `pytest.approx`. Fixed-date range "2023-01-01".

### Verified (all green, evidence)
- `pytest tests/test_strategy_rvi.py` -> **19 passed** (0.13s)
- `pytest tests/test_strategies_examples.py -k "RelativeVigorIndex or RVI"` -> **14 passed** (no regression)
- `python -m mypy tests/test_strategy_rvi.py` -> no issues
- `python -m ruff check tests/test_strategy_rvi.py` -> clean
- `python -m black --check tests/test_strategy_rvi.py` -> clean

### Notes / gotchas
- RVI needs `open`, `high`, `low`, `close`; volume is NOT used, so no volume tests and no missing-volume test.
- `generate_signals` does NOT raise on missing columns (silently `continue`s) and does NOT skip on zero last close (only NaN). One test locks in the missing-column skip behavior.
- Signal line needs 4 RVI values, so with period=4 at least ~10 bars are needed before a cross can fire; scenarios use 13+ bars.

### Remaining (unresolved / out of scope)
- Strategies STILL lacking dedicated test files: `smi`, `tsi`. (`rvi` now covered; `dpo`/`vol`/`ao`/`vortex`/`ultimate_oscillator`/`ma_envelope`/`vpt`/`cmf`/`vroc`/`pvi`/`nvi`/`eom` already done.)
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- None this session; all checks green on first run.

### Next task
Pick a NEW bounded task: add a dedicated test file for `smi` (StochasticMomentumIndexStrategy) or `tsi` (TrueStrengthIndexStrategy) — the last two strategies lacking dedicated tests — following the same pattern as `test_strategy_rvi.py` / `test_strategy_vol.py`. Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`. Do NOT re-run the full ~7 min suite unless something changed. Do NOT re-add already-done strategy tests.


## Session 2026-12-05 (add dedicated tests for `vol` strategy) — EIGHTH SESSION

### What changed (UNCOMMITTED — new file only, not committed per Kilo rule)
- Created `tests/test_strategy_vol.py` (21 tests) for `VolumeOscillatorStrategy` (registry key `vol`), following `test_strategy_vortex.py` / `test_strategy_ultimate_oscillator.py` conventions. VOL = (fast_vol_ema - slow_vol_ema)/slow_vol_ema * 100 over EMAs of `volume`; buy = `vol_cross_above_zero` (`prev_vol <= 0 and current_vol > 0`), sell = `vol_cross_below_zero` (`prev_vol >= 0 and current_vol < 0`). Defaults fast_period=5, slow_period=13 (fast must be < slow), name="Volume_Oscillator". Needs `len(df) >= slow_period + 2` bars (default 15) and `close` + `volume` columns (high/low NOT used); skips on NaN/zero last close or NaN vol. `generate_signals` only inspects the last two bars. Metadata keys: `vol`, `fast_period`, `slow_period`, `signal_type`. Strength = `min(1.0, abs(vol)/(abs(vol)+100.0))`.

### Tests added in `test_strategy_vol.py`:
- `test_initialization`, `test_defaults` (fast=5, slow=13, name="Volume_Oscillator")
- `test_validate_parameters` (rejects non-positive fast/slow and fast>=slow), `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_positive_period`
- `test_generate_signals_insufficient_data` (14 bars < slow+2=15)
- `test_generate_signals_buy_cross` ([1M]*25 + [2M] -> vol 16.67, buy, strength 1/7), `test_generate_signals_sell_cross` ([1M]*25 + [500k] -> vol -10.26, sell, strength 0.0930)
- `test_generate_signals_no_crossover` (steady volume rise, VOL positive both bars), `test_generate_signals_flat_no_signal` (VOL zero), `test_generate_signals_multiple_symbols`
- `test_generate_signals_missing_volume_column_raises`, `test_generate_signals_missing_close_column_raises`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_zero_last_close`, `test_generate_signals_skips_nan_volume`
- `test_calculate_vol_up` (vol > 0), `test_calculate_vol_down` (vol < 0), `test_calculate_vol_flat` (vol == 0)
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (fast=10, slow=20, vol 7.91)
- Numeric scenarios pre-verified via scratch scripts before writing; values hardcoded with `pytest.approx`. Fixed-date range "2023-01-01".

### Verified (all green, evidence)
- `pytest tests/test_strategy_vol.py` -> **21 passed** (0.12s)
- `pytest tests/test_strategies_examples.py -k "VolumeOscillator or VOL"` -> **83 passed, 632 deselected** (no regression)
- `python -m mypy tests/test_strategy_vol.py` -> no issues
- `python -m ruff check tests/test_strategy_vol.py` -> clean
- `python -m black --check tests/test_strategy_vol.py` -> clean (applied black once; re-verified)

### Notes / gotchas
- VOL needs `close` + `volume`; high/low are NOT used, so no missing-high/low tests (and none should be added).
- `generate_signals` only evaluates the final two bars; craft the fresh zero cross on the last bar. Constant volume -> VOL exactly 0 -> no cross.
- NaN volume does NOT propagate to NaN through ewm in this build (yields 0.0), but still produces no cross signal; the test asserts no signal rather than NaN.

### Remaining (unresolved / out of scope)
- Strategies STILL lacking dedicated test files (at session 8 time): `dpo`, `smi`, `tsi`, `rvi`. (`vol` now covered; `ao`/`vortex`/`ultimate_oscillator`/`ma_envelope`/`vpt`/`cmf`/`vroc`/`pvi`/`nvi`/`eom` already done.) — superseded by session 9: `dpo` and `rvi` are now done; only `smi` and `tsi` remain.
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- None this session; all checks green after a single black reformat.

### Next task
Pick a NEW bounded task: add a dedicated test file for another strategy still lacking one — `dpo`, `smi`, `tsi`, or `rvi` — following the same pattern as `test_strategy_vol.py` / `test_strategy_vortex.py`. Recommended next: `dpo` (DetrendedPriceOscillator) or `rvi` (RelativeVigorIndex) — self-contained, price-derived. Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`. Do NOT re-run the full ~7 min suite unless something changed. Do NOT re-add already-done strategy tests. — superseded by session 9: see session 9 "Next task" (only `smi` and `tsi` remain).


## Session 2026-12-05 (add dedicated tests for `vortex` strategy) — SEVENTH SESSION

### Context correction (repo advanced past prior handoff)
- The prior handoff's recommended `ma_envelope` was ALREADY DONE and committed: HEAD is `d75e897 tests/test_strategy_ma_envelope.py` (196 lines). `tests/test_strategy_vpt.py` and `tests/test_strategy_ultimate_oscillator.py` are also committed. Working tree was clean at session start. Do NOT re-add ma_envelope/vpt/ultimate_oscillator tests.
- The only change this session is the new UNCOMMITTED file `tests/test_strategy_vortex.py` (per the Kilo rule of not committing without explicit request).

### What changed (UNCOMMITTED — new file only, not committed per Kilo rule)
- Created `tests/test_strategy_vortex.py` (21 tests) for `VortexStrategy` (registry key `vortex`), following `test_strategy_ultimate_oscillator.py` / `test_strategy_vpt.py` conventions. Vortex: `VIP+ = sum(|high - prev_low|)/sum(TrueRange)`, `VIP- = sum(|low - prev_high|)/sum(TrueRange)` over `period` bars; TrueRange = max(high-low, |high-prev_close|, |low-prev_close|). Buy = `vortex_up_cross_above_down` (`prev_plus <= prev_minus and current_plus > current_minus`), sell = `vortex_down_cross_above_up` (`prev_minus <= prev_plus and current_minus > current_plus`). Defaults period=14, name="Vortex". Needs `len(df) >= period + 2` bars and `high` + `low` + `close` columns (volume NOT used); skips on NaN/zero last close or NaN VIP. `generate_signals` only inspects the last two bars. Metadata keys: `vip_plus`, `vip_minus`, `period`, `signal_type`. Strength = buy `min(1.0, (current_plus-current_minus)+0.5)`, sell `min(1.0, (current_minus-current_plus)+0.5)`.

### Tests added in `test_strategy_vortex.py`:
- `test_initialization`, `test_defaults` (period=14, name="Vortex")
- `test_validate_parameters` (rejects 0 and -5), `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_positive_period`
- `test_generate_signals_insufficient_data` (period=14, 15 bars < 16)
- `test_generate_signals_buy_cross` (period=2, rows `[(10,8,9),(9,7,8),(8,6,7),(7,5,6),(20,18,19)]` -> VIP+ 1.0, VIP- 0.875, strength 0.625, price 19)
- `test_generate_signals_sell_cross` (period=2, rows `[(10,8,9),(12,10,11),(14,12,13),(16,14,15),(17,5,11)]` -> VIP+ 0.4667, VIP- 0.7333, strength 0.7667, price 11)
- `test_generate_signals_no_crossover` (steady decline, lines flat), `test_generate_signals_flat_no_signal` (high==low==close -> VIP NaN), `test_generate_signals_multiple_symbols`
- `test_generate_signals_missing_high_column_raises`, `test_generate_signals_missing_low_column_raises`, `test_generate_signals_missing_close_column_raises`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_zero_last_close`
- `test_calculate_vortex_up` (VIP+ 1.0 > VIP- 0.875), `test_calculate_vortex_down` (VIP- 0.7333 > VIP+ 0.4667), `test_calculate_vortex_flat` (NaN)
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (period=3, 5 quiet bars + `(30,18,19)` -> VIP+ 0.9655, VIP- 0.6207, strength 0.8448)

### Verified (all green, evidence)
- `pytest tests/test_strategy_vortex.py` -> **21 passed** (0.13s)
- `pytest tests/test_strategies_examples.py::TestVortexStrategy` -> **8 passed** (no regression)
- `python -m mypy tests/test_strategy_vortex.py` -> no issues
- `python -m ruff check tests/test_strategy_vortex.py` -> clean
- `python -m black --check tests/test_strategy_vortex.py` -> clean (applied black once; re-verified)
- Numeric scenarios pre-verified via a scratch reproduction script before writing the file (script removed after use); values hardcoded with `pytest.approx`.

### Notes / gotchas
- Vortex needs `high`, `low`, `close`; volume is NOT used, so there is no missing-volume test (and none should be added).
- `generate_signals` only evaluates the final two bars; craft the fresh cross on the last bar.
- A constant `(high,low,close)` with high != low gives VIP+ == VIP- == 1.0 (equal, no cross). A TRUE flat (high==low==close) gives zero true range -> VIP NaN -> skipped via the NaN branch. Use high==low==close for the "flat -> NaN" test.
- `_calculate_vortex` returns NaN until `period` bars of history exist.

### Remaining (unresolved / out of scope)
- Strategies STILL lacking dedicated test files (verified against registry vs `tests/`): `ao`, `vol`, `dpo`, `smi`, `tsi`, `rvi`. (`vortex` now covered; `ma_envelope`/`vpt`/`ultimate_oscillator`/`cmf`/`vroc`/`pvi`/`nvi`/`eom` already done.)
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- None this session; all checks green after a single black reformat.

### Next task
Pick a NEW bounded task: add a dedicated test file for another strategy still lacking one — `ao`, `vol`, `dpo`, `smi`, `tsi`, or `rvi` — following the same pattern as `test_strategy_vortex.py` / `test_strategy_ultimate_oscillator.py`. Recommended next: `ao` (AwesomeOscillator) or `vol` (VolumeOscillator) — self-contained, price/volume-derived. Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`. Do NOT re-run the full ~7 min suite unless something changed. Do NOT re-add ma_envelope/vpt/ultimate_oscillator/vortex/cmf/vroc/pvi/nvi/eom tests (already present).

---

## Session 2026-12-05 (add dedicated tests for `ultimate_oscillator` strategy) — SIXTH SESSION

### Context correction (repo advanced past prior handoff)
- `tests/test_strategy_vpt.py` (21 tests) from the prior session remains UNCOMMITTED along with this session's new file `tests/test_strategy_ultimate_oscillator.py` (21 tests), per the Kilo rule of not committing without explicit request. Working tree contains exactly those two new uncommitted files. `cmf`, `vroc`, `pvi`, `nvi`, `eom` tests are already committed and must NOT be re-added.

### What changed (UNCOMMITTED — new file only, not committed per Kilo rule)
- Created `tests/test_strategy_ultimate_oscillator.py` (21 tests) for `UltimateOscillatorStrategy` (registry key `ultimate_oscillator`), following `test_strategy_vpt.py` conventions. UO = 100*(4*avg1+2*avg2+avg3)/7 over buying-pressure/true-range rolling sums for short/medium/long periods. Buy = `ultimate_oversold_rising` (`uo < 30` and `prev_uo < 30` and uo rising), sell = `ultimate_overbought_falling` (`uo > 70` and `prev_uo > 70` and uo falling). Defaults short=7, medium=14, long=28, name="Ultimate_Oscillator". Needs `len(df) >= long_period + 2` bars (default 30) and `high` + `low` + `close` columns (volume is NOT used by the strategy); skips on NaN/zero last close or NaN UO. `generate_signals` only inspects the last two bars. Metadata keys: `uo`, `short_period`, `medium_period`, `long_period`, `signal_type`. Strength = buy `min(1.0, (30-uo)/30)`, sell `min(1.0, (uo-70)/30)` (both bounded 0-1).

### Tests added in `test_strategy_ultimate_oscillator.py`:
- `test_initialization`, `test_defaults` (short=7, medium=14, long=28, name="Ultimate_Oscillator")
- `test_validate_parameters` (rejects non-positive periods and non-increasing short < medium < long), `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_valid_periods`
- `test_generate_signals_insufficient_data` (29 bars < long_period + 2 = 30)
- `test_generate_signals_buy_cross` (29 declining bars + up bar -> uo 18.07, strength 0.3976), `test_generate_signals_sell_cross` (29 rising bars + down bar -> uo 81.93, strength 0.3976)
- `test_generate_signals_no_crossover` (steady rise, uo = 100), `test_generate_signals_flat_no_signal` (uo NaN), `test_generate_signals_multiple_symbols`
- `test_generate_signals_missing_high_column_raises`, `test_generate_signals_missing_low_column_raises`, `test_generate_signals_missing_close_column_raises`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_zero_last_close`
- `test_calculate_ultimate_up` (100), `test_calculate_ultimate_down` (0), `test_calculate_ultimate_flat` (NaN)
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (short=3, med=6, long=10, uo 18.63)

### Verified (all green, evidence)
- `pytest tests/test_strategy_ultimate_oscillator.py` -> **21 passed** (0.13s)
- `pytest tests/test_strategies_examples.py::TestUltimateOscillatorStrategy` -> **5 passed** (no regression)
- `python -m mypy tests/test_strategy_ultimate_oscillator.py` -> no issues
- `python -m ruff check tests/test_strategy_ultimate_oscillator.py` -> clean
- `python -m black --check tests/test_strategy_ultimate_oscillator.py` -> clean
- Numeric scenarios pre-verified via a scratch reproduction script before writing the file (script removed after use); values hardcoded with `pytest.approx`.

### Notes / gotchas
- UO needs `high`, `low`, `close`; volume is NOT used, so there is no missing-volume test (and none should be added).
- `generate_signals` only evaluates the final two bars; craft the fresh condition on the last bar. Flat data -> UO is NaN (zero true range) -> skipped via the NaN branch.
- `_calculate_ultimate` returns NaN for series shorter than the longest rolling window.

### Remaining (unresolved / out of scope)
- Strategies STILL lacking dedicated test files: `ma_envelope`, `ao`, `vol`, `vortex`, `smi`, `tsi`, `rvi`. (`ultimate_oscillator` and `vpt` now covered; `cmf`/`vroc`/`pvi`/`nvi`/`eom` already done.)
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- None this session; all checks green on first run.

### Next task
Pick a NEW bounded task: add a dedicated test file for another strategy still lacking one — `ma_envelope`, `ao`, `vol`, `vortex`, `smi`, `tsi`, or `rvi` — following the same pattern as `test_strategy_ultimate_oscillator.py` / `test_strategy_vpt.py`. Recommended next: `ma_envelope` or `vortex` (self-contained). Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`. Do NOT re-run the full ~7 min suite unless something changed. Do NOT re-add cmf/vroc/pvi/nvi/eom/vpt/ultimate_oscillator tests (already present).

---

## Session 2026-12-05 (add dedicated tests for `vpt` strategy) — FIFTH SESSION

### Context correction (repo advanced past prior handoff)
- The prior handoff's recommended next task (`cmf`) was ALREADY DONE and committed: HEAD is `f1ba668 tests/test_strategy_cmf.py` (160 lines). `tests/test_strategy_vroc.py` also exists in the committed tree. Do NOT re-add cmf/vroc/pvi/nvi/eom tests.
- Working tree was clean at session start; the only change this session is the new uncommitted file `tests/test_strategy_vpt.py`.

### What changed (UNCOMMITTED — new file only, not committed per Kilo rule)
- Created `tests/test_strategy_vpt.py` (21 tests) for `VolumePriceTrendStrategy` (registry key `vpt`), following `test_strategy_cmf.py` / `test_strategy_nvi.py` conventions. VPT = cumulative sum of `volume * (close - prev_close)/prev_close` (first bar 0; prev_close 0 guarded to NaN->0). Signals fire on fast/slow EMA crossovers of the VPT series: buy = `vpt_bullish_crossover` (fast crosses above slow), sell = `vpt_bearish_crossover` (fast crosses below slow). Defaults fast_period=5, slow_period=13 (fast must be < slow), name="Volume_Price_Trend". Needs `len(df) >= slow_period + 2` bars and `close` + `volume` columns; skips on NaN/zero last close. `generate_signals` only inspects the last two bars. Metadata keys: `vpt`, `fast_ema`, `slow_ema`, `fast_period`, `slow_period`, `signal_type`. Strength = `min(1.0, |fast-slow|/(|fast|+|slow|))` (0.5 fallback when both 0).

### Tests added in `test_strategy_vpt.py`:
- `test_initialization`, `test_defaults` (fast=5, slow=13, name="Volume_Price_Trend")
- `test_validate_parameters` (rejects non-positive fast/slow and fast>=slow), `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_valid_periods`
- `test_generate_signals_insufficient_data` (14 bars < slow+2=15)
- `test_generate_signals_buy_cross` (25 flat + 300 -> vpt 2e6, fast_ema 666666.67, slow_ema 285714.29, strength 0.4)
- `test_generate_signals_sell_cross` (25 flat + 1 -> vpt -990000, fast_ema -330000, slow_ema -141428.57, strength 0.4)
- `test_generate_signals_no_crossover` (steady linear rise), `test_generate_signals_flat_no_signal`, `test_generate_signals_multiple_symbols`
- `test_generate_signals_missing_close_column_raises`, `test_generate_signals_missing_volume_column_raises`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_zero_last_close`
- `test_calculate_vpt_up` (+100), `test_calculate_vpt_down` (-100), `test_calculate_vpt_flat` (0), `test_calculate_vpt_zero_prev_close` (guarded div -> -1000, finite)
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (fast=10, slow=20)

### Verified (all green, evidence)
- `pytest tests/test_strategy_vpt.py` -> **21 passed** (0.13s)
- `pytest tests/test_strategies_examples.py::TestVolumePriceTrendStrategy` -> **8 passed** (no regression)
- `python -m mypy tests/test_strategy_vpt.py` -> no issues
- `python -m ruff check tests/test_strategy_vpt.py` -> clean
- `python -m black --check tests/test_strategy_vpt.py` -> clean (applied black once; re-verified)
- Numeric scenarios reused from the existing `TestVolumePriceTrendStrategy` in `test_strategies_examples.py:4632` (already-verified expected values). Caught an arithmetic slip in the `_calculate_vpt` tests (default volume is 1,000,000, not 1) and fixed by passing `volume=1000.0` before finalizing.

### Notes / gotchas
- VPT needs `close` + `volume`; needs `len(df) >= slow_period + 2` bars (default 13 -> 15 bars).
- `_calculate_vpt` uses `prev_close.replace(0, np.nan)` then `.fillna(0.0)`, so VPT is never NaN; the NaN fast/slow EMA skip branch (examples.py:5531) is `# pragma: no cover` and not reachable via normal data.
- `generate_signals` only evaluates the final two bars; craft the fresh EMA cross on the last bar. Flat price -> VPT all zero -> no cross.
- Signal metadata keys: `vpt`, `fast_ema`, `slow_ema`, `fast_period`, `slow_period`, `signal_type`.

### Remaining (unresolved / out of scope)
- Strategies STILL lacking dedicated test files (verified against `quant_trading/strategies/__init__.py` registry vs `tests/`): `ma_envelope`, `ao`, `vol`, `vortex`, `dpo`, `smi`, `tsi`, `rvi`. (`vpt` and `ultimate_oscillator` now covered; `cmf`/`vroc`/`pvi`/`nvi`/`eom` already done.)
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- One arithmetic slip in the `_calculate_vpt` tests (assumed unit volume; actual default 1,000,000). Fixed by passing `volume=1000.0`; no test/check failures after that.

### Next task
Pick a NEW bounded task: add a dedicated test file for another strategy still lacking one — e.g. `vpt` is DONE, so choose `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`, `vortex`, `ao`, `vol`, or `ma_envelope` — following the same pattern as `test_strategy_vpt.py` / `test_strategy_cmf.py`. Recommended next: `ultimate_oscillator` or `ma_envelope` (self-contained, price/volume-derived). Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`. Do NOT re-run the full ~7 min suite unless something changed. Do NOT re-add cmf/vroc/pvi/nvi/eom/vpt tests (already present).

---

## Session 2026-12-05 (add dedicated tests for `vroc` strategy) — FOURTH SESSION

### Context correction (repo advanced past prior handoff)
- The prior handoff's "next task" (`pvi`) was ALREADY DONE and committed: `tests/test_strategy_pvi.py` (21 tests) and `tests/test_strategy_nvi.py` (21 tests) both exist in the committed tree and pass (42 passed together). `tests/test_strategy_eom.py` was the most recent commit (`63388d9`). The handoff's "UNCOMMITTED" notes are stale — the working tree was clean at session start. Do NOT re-add pvi/nvi/eom tests.

### What changed (UNCOMMITTED — new file only, not committed per Kilo rule)
- Created `tests/test_strategy_vroc.py` (21 tests) for `VolumeRateOfChangeStrategy` (registry key `vroc`), following the `test_strategy_roc.py` / `test_strategy_nvi.py` conventions. VROC = `(volume - volume.shift(period)) / volume.shift(period) * 100` (NaN when prior volume is 0/NaN). Buy when VROC crosses above zero (`vroc_cross_above_zero`), sell when crosses below zero (`vroc_cross_below_zero`). Default period=14, name="Volume_Rate_Of_Change". Needs `len(df) >= period + 2` bars and `close` + `volume` columns; skips on NaN/zero last close or NaN current/prev VROC. `generate_signals` only inspects the last two bars. Metadata keys: `vroc`, `period`, `signal_type`. Strength = `min(1.0, abs(vroc)/(abs(vroc)+100.0))`.

### Tests added in `test_strategy_vroc.py`:
- `test_initialization`, `test_defaults` (period=14, name="Volume_Rate_Of_Change")
- `test_validate_parameters`, `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_positive_period`
- `test_generate_signals_insufficient_data` (period=12, 13 bars < 14)
- `test_generate_signals_buy_cross` (period=2, volumes [100,100,100,200] -> VROC [nan,nan,0,100]; price 110; strength 0.5)
- `test_generate_signals_sell_cross` (period=2, volumes [100,100,200,50] -> VROC [nan,nan,100,-50]; strength 0.3333...)
- `test_generate_signals_no_crossover`, `test_generate_signals_flat_no_signal`, `test_generate_signals_multiple_symbols`
- `test_generate_signals_missing_close_column_raises`, `test_generate_signals_missing_volume_column_raises`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_zero_last_close`, `test_generate_signals_skips_nan_vroc` (NaN volume two bars back -> last VROC NaN, last close valid)
- `test_calculate_vroc_up` (+50), `test_calculate_vroc_down` (-50), `test_calculate_vroc_flat` (0)
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (period=5, 7 flat bars)

### Verified (all green, evidence)
- `pytest tests/test_strategy_vroc.py` -> **21 passed** (0.13s)
- `pytest tests/test_strategies_examples.py -k "VolumeRateOfChange or VROC"` -> **18 passed, 697 deselected** (no regression)
- `python -m mypy tests/test_strategy_vroc.py` -> no issues
- `python -m ruff check tests/test_strategy_vroc.py` -> clean
- `python -m black --check tests/test_strategy_vroc.py` -> clean (applied black once; re-verified)
- Numeric scenarios proven via a scratch reproduction script BEFORE writing tests (caught a shift(period) off-by-one in the sell scenario: shift(2) reads index-2, not index-1).

### Notes / gotchas
- VROC needs `close` + `volume`; needs `len(df) >= period + 2` bars (default 14 -> 16 bars).
- `_calculate_vroc` uses `volume.shift(period)` and `prior_volume.replace(0, np.nan)`; first `period` values are NaN.
- `generate_signals` only evaluates the final two bars; craft the fresh zero cross on the last bar. A zero VROC (flat volume) is NOT a cross (needs strict > 0 / < 0).
- Signal metadata keys: `vroc`, `period`, `signal_type` (no separate strength key).

### Remaining (unresolved / out of scope)
- Strategies STILL lacking dedicated test files (verified against `quant_trading/strategies/__init__.py` registry vs `tests/`): `ma_envelope`, `ao`, `vol`, `vortex`, `vpt`, `cmf`, `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`. (`vroc` now covered; `pvi`/`nvi`/`eom` already done.)
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- One arithmetic slip in the sell scenario during scratch verification (used index-1 instead of index-2 for shift(2)); fixed before writing the file. No test/check failures after that.

### Next task
Pick a NEW bounded task: add a dedicated test file for another strategy still lacking one — e.g. `cmf` (ChaikinMoneyFlow), `vpt` (VolumePriceTrend), `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`, `vortex`, `ao`, `vol`, or `ma_envelope` — following the same pattern as `test_strategy_vroc.py` / `test_strategy_roc.py`. Recommended next: `cmf` or `vpt` (both volume/price-derived and self-contained). Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`. Do NOT re-run the full ~7 min suite unless something changed. Do NOT re-add pvi/nvi/eom/vroc tests (already present).

---

## Session 2026-12-05 (add dedicated tests for `nvi` strategy) — THIRD SESSION

### What changed (UNCOMMITTED — working tree only, not committed per Kilo rule)
- Created a new dedicated test file `tests/test_strategy_nvi.py` (21 tests) for the Negative Volume Index strategy (`NegativeVolumeIndexStrategy`, registry key `nvi`), following the conventions established in `test_strategy_mfi.py` / `test_strategy_force_index.py`. Uses fixed date range `2023-01-01` and deterministic close/volume scenarios verified via a scratch reproduction script before writing the tests.
- NVI starts at 1000.0 and only updates on bars where volume strictly decreases: `NVI_t = NVI_{t-1} * (1 + (close_t - close_{t-1}) / close_{t-1})`; otherwise unchanged. Signals fire when NVI crosses its EMA (`span=period`, `adjust=False`): buy on cross above, sell on cross below. Default period=255, name="Negative_Volume_Index". Needs `len(df) >= period + 2` bars and `close`, `volume` columns; skips on NaN/zero last close or NaN NVI/EMA. `generate_signals` only evaluates the final two bars, so crossover scenarios must place the fresh cross exactly on the last bar.

### Tests added in `test_strategy_nvi.py`:
- `test_initialization`, `test_defaults` (period=255, name="Negative_Volume_Index")
- `test_validate_parameters`, `test_validate_parameters_rejects_bool_non_numeric_non_finite`, `test_validate_parameters_accepts_positive_period`
- `test_generate_signals_insufficient_data` (period=5, 6 bars < period+2=7)
- `test_generate_signals_buy_cross` (period=5: 6 flat bars then a down-volume up bar -> NVI 1100 > EMA 1033.33; strength 0.03125; metadata keys `nvi`, `ema`)
- `test_generate_signals_sell_cross` (period=5: 6 flat, up down-volume bar, then down down-volume bar -> NVI 1000 < EMA 1022.22; strength ~0.010989)
- `test_generate_signals_no_crossover`, `test_generate_signals_flat_no_signal`, `test_generate_signals_multiple_symbols`
- `test_generate_signals_missing_close_column_raises`, `test_generate_signals_missing_volume_column_raises`
- `test_generate_signals_skips_nan_last_close`, `test_generate_signals_skips_zero_last_close`, `test_generate_signals_skips_nan_nvi` (NaN second-to-last close -> last NVI NaN while last close valid)
- `test_calculate_nvi_up`, `test_calculate_nvi_volume_increase_unchanged`, `test_calculate_nvi_down`
- `test_generate_signals_strength_calculation`, `test_generate_signals_with_larger_period` (period=20, 22 flat bars)

### Verified (all green, evidence)
- `pytest tests/test_strategy_nvi.py` -> **21 passed** (0.41s)
- `pytest tests/test_strategies_examples.py -k "NegativeVolume or NVI"` -> **12 passed** (no regression)
- `python -m mypy tests/test_strategy_nvi.py` -> no issues
- `python -m ruff check tests/test_strategy_nvi.py` -> clean
- `python -m black --check tests/test_strategy_nvi.py` -> clean (applied black once; re-verified)

### Notes / gotchas
- NVI needs `close` and `volume` columns; needs `len(df) >= period + 2` bars (default 255 -> 257 bars, so tests use a small period like 5).
- `generate_signals` only inspects the last two bars; craft the fresh EMA cross on the final bar.
- Signal metadata keys: `nvi`, `ema` (no `signal_type`/`period` keys, unlike MFI/ForceIndex).
- Strength = `min(1.0, abs(nvi-ema)/(abs(nvi)+abs(ema)+1e-12))` — bounded 0-1.
- Non-decreasing volume keeps NVI flat; flat data -> no cross -> no signal.

### Remaining (unresolved / out of scope)
- Strategies still lacking dedicated test files: `pvi`, `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`, `eom`, `vroc`, `ma_envelope`, `ao`, `vol`, `vortex`, `vpt`, `cmf`. (`nvi` now covered.)
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- None this session; all checks green after a single black reformat.

### Next task
Pick a NEW bounded task: add a dedicated test file for another strategy lacking one (e.g., `pvi`, `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`, `eom`, `vroc`, `ma_envelope`) following the same pattern as `test_strategy_nvi.py` / `test_strategy_mfi.py`. Note `pvi` is the mirror of `nvi` (volume *increases* update PVI) and can reuse the NVI scenarios with the volume comparison flipped. Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`. Do NOT re-run the full ~7 min suite unless something changed.

---

## Session 2026-12-05 (add dedicated tests for `force_index` strategy)

### What changed (UNCOMMITTED — working tree only, not committed per Kilo rule)
- Created a new dedicated test file `tests/test_strategy_force_index.py` (21 tests) for the Force Index strategy (`ForceIndexStrategy`, registry key `force_index`), following the conventions established in `test_strategy_adl.py`, `test_strategy_ichimoku.py`, `test_strategy_hma.py`, `test_strategy_vwma.py`, `test_strategy_ppo.py`, `test_strategy_pvo.py`, `test_strategy_cmo.py`, and `test_strategy_elder_ray.py`. Uses fixed date range `2023-01-01` and deterministic close/volume scenarios proven via the existing `TestForceIndexStrategy` in `tests/test_strategies_examples.py`.
- Force Index = (Close - Close_prev) * Volume; smoothed with EMA(span=period). Buy when smoothed FI crosses above zero (`force_index_cross_above_zero`), sell when crosses below zero (`force_index_cross_below_zero`). Default period=13, name="Force_Index". Needs `len(df) >= period + 2` bars and `close`, `volume` columns; skips on NaN/zero last close or NaN Force Index.

### Tests added in `test_strategy_force_index.py`:
- `test_initialization` - Strategy initialization with custom parameters
- `test_defaults` - Default parameter values (period=13, name="Force_Index")
- `test_validate_parameters` - Parameter validation (positive period, rejects 0, negative, nan)
- `test_validate_parameters_rejects_bool_non_numeric_non_finite` - Rejects booleans, strings, None, NaN, Inf
- `test_validate_parameters_accepts_positive_period` - Accepts positive integer period
- `test_generate_signals_insufficient_data` - Returns empty list when data < period + 2 (14 bars insufficient for period=13)
- `test_generate_signals_buy_cross` - Detects FI crossing above zero -> buy (period=2, 5 flat bars at 100 then jump to 110)
- `test_generate_signals_sell_cross` - Detects FI crossing below zero -> sell (period=2, 5 flat bars at 100 then drop to 90)
- `test_generate_signals_no_crossover` - No signal on steady rise with no fresh cross
- `test_generate_signals_flat_no_signal` - No signal on flat data (FI = 0 throughout)
- `test_generate_signals_multiple_symbols` - Independent evaluation per symbol
- `test_generate_signals_missing_close_column_raises` - Raises KeyError when close column is missing
- `test_generate_signals_missing_volume_column_raises` - Raises KeyError when volume column is missing
- `test_generate_signals_skips_nan_last_close` - Skips when last close is NaN
- `test_generate_signals_skips_zero_last_close` - Skips when last close is zero
- `test_generate_signals_skips_nan_force_index` - Skips when Force Index calculation produces NaN (NaN in volume)
- `test_calculate_force_index` - Tests internal FI calculation with all up moves (FI > 0)
- `test_calculate_force_index_all_down` - Tests internal FI calculation with all down moves (FI < 0)
- `test_calculate_force_index_flat` - Tests FI with flat prices (all zero)
- `test_generate_signals_strength_calculation` - Signal strength bounded 0-1
- `test_generate_signals_with_larger_period` - Works with custom period=20

### Verified (all green, evidence)
- `pytest tests/test_strategy_force_index.py` -> **21 passed** (0.43s)
- `pytest tests/test_strategies_examples.py::TestForceIndexStrategy` -> **16 passed** (no regression)
- `python -m mypy tests/test_strategy_force_index.py` -> no issues
- `python -m black --check tests/test_strategy_force_index.py` -> clean
- `python -m ruff check tests/test_strategy_force_index.py` -> clean

### Prior session (already committed, green)
- `tests/test_strategy_ichimoku.py` (12 tests) for `IchimokuCloudStrategy` — see git history.
- `tests/test_strategy_adl.py` (16 tests) for `AccumulationDistributionStrategy` — see git history.
- `tests/test_strategy_hma.py` (12 tests) for `HullMovingAverageStrategy` — see git history.
- `tests/test_strategy_vwma.py` (17 tests) for `VolumeWeightedMovingAverageCrossover` — see git history.
- `tests/test_strategy_ppo.py` (14 tests) for `PercentagePriceOscillatorStrategy` — see git history.
- `tests/test_strategy_pvo.py` (15 tests) for `PercentageVolumeOscillatorStrategy` — see git history.
- `tests/test_strategy_cho.py` (24 tests) for `ChaikinOscillatorStrategy` — see git history.
- `tests/test_strategy_cmo.py` (18 tests) for `ChandeMomentumOscillatorStrategy` — see git history.
- `tests/test_strategy_elder_ray.py` (19 tests) for `ElderRayStrategy` — see git history.
- `tests/test_strategy_roc.py` (14 tests) for `RateOfChangeStrategy` — committed but left dirty (mypy `no-any-return` on `create_roc_data`, black reformat). Cleaned in previous session: added `# type: ignore[no-any-return]` to the `return pd.DataFrame(...)` line and applied black. Now fully green.
- `tests/test_strategy_force_index.py` (21 tests) for `ForceIndexStrategy` — see git history.

### Notes / gotchas
- Force Index requires `close` and `volume` columns; needs `len(df) >= period + 2` bars.
- `generate_signals` skips when last close is NaN or zero, or when Force Index values are NaN.
- Signal metadata keys: `force_index`, `period`, `signal_type` (`force_index_cross_above_zero`, `force_index_cross_below_zero`).
- Strength formula: `min(1.0, abs(force_index) / (abs(force_index) + 1.0))` — bounded 0-1.
- Deterministic scenarios reuse closes/volumes from `TestForceIndexStrategy` in `test_strategies_examples.py`; 5 flat bars establish baseline (FI = 0), then price jump/drop with volume creates zero-line crossover.
- Flat data produces no signals because FI = 0 (no price change).

### Remaining (unresolved / out of scope)
- Many other registered strategies still lack dedicated test files (e.g., `mfi`, `nvi`, `pvi`, `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`, `eom`, `vroc`, `ma_envelope`, `klinger`). `ema`, `kst`, `lrc`, `ichimoku`, `adl`, `hma`, `vwma`, `ppo`, `pvo`, `cho`, `cmo`, `elder_ray`, `roc`, `force_index` now have dedicated tests.
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- None this session; all checks green on first run.

### Next task
Repo is fully green for `tests/test_strategy_mfi.py` (this session) and `tests/test_strategy_force_index.py` (prior session). Do NOT re-run the full ~7 min suite unless something changed. Pick a NEW bounded task: add a dedicated test file for another strategy lacking one (e.g., `nvi`, `pvi`, `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`, `eom`, `vroc`, `ma_envelope`, `klinger`) following the same pattern as `test_strategy_cmo.py` / `test_strategy_elder_ray.py` / `test_strategy_force_index.py` / `test_strategy_mfi.py`. Verify with `pytest tests/test_strategy_<X>.py`, `python -m mypy tests/test_strategy_<X>.py`, `python -m ruff check tests/test_strategy_<X>.py`, `python -m black --check tests/test_strategy_<X>.py`.

---


## Session 2026-12-05 (add dedicated tests for `mfi` strategy) — SECOND SESSION

### What changed (UNCOMMITTED — working tree only, not committed per Kilo rule)
- Created a new dedicated test file `tests/test_strategy_mfi.py` (21 tests) for the Money Flow Index strategy (`MoneyFlowIndexStrategy`, registry key `mfi`), following the conventions established in `test_strategy_force_index.py`. Uses fixed date range `2023-01-01` and deterministic OHLCV scenarios proven via the existing `TestMoneyFlowIndexStrategy` in `tests/test_strategies_examples.py:4136`.
- MFI = volume-weighted typical-price oscillator bounded (in this implementation's quirk) beyond [0,100] when negative money flow sums are negative. Buy when MFI crosses above 50 (`mfi_cross_above_50`), sell when crosses below 50 (`mfi_cross_below_50`). Default period=14, name="Money_Flow_Index". Needs `len(df) >= period + 1` bars and `high`, `low`, `close`, `volume` columns; skips on NaN/zero last close or NaN MFI. Raises KeyError on missing OHLCV column. Strength = `min(1.0, abs(mfi - 50) / 50)` — bounded 0-1. Metadata keys: `mfi`, `period`, `signal_type`.

### Tests added in `test_strategy_mfi.py`:
- `test_initialization` - Strategy initialization with custom parameters
- `test_defaults` - Default parameter values (period=14, name="Money_Flow_Index")
- `test_validate_parameters` - Parameter validation (positive period, rejects 0, negative, nan)
- `test_validate_parameters_rejects_bool_non_numeric_non_finite` - Rejects booleans, strings, None, NaN, Inf
- `test_validate_parameters_accepts_positive_period` - Accepts positive integer period
- `test_generate_signals_insufficient_data` - Returns empty list when data < period + 1 (5 bars insufficient for period=5)
- `test_generate_signals_buy_cross` - Detects MFI crossing above 50 -> buy (period=5, 4 down then 3 up bars)
- `test_generate_signals_sell_cross` - Detects MFI crossing below 50 -> sell (period=5, 4 up then 3 down bars)
- `test_generate_signals_no_crossover` - No signal on steady decline with no fresh cross
- `test_generate_signals_flat_no_signal` - No signal on flat data (zero range -> NaN MFI)
- `test_generate_signals_multiple_symbols` - Independent evaluation per symbol
- `test_generate_signals_missing_high_column_raises` - Raises KeyError when high column is missing
- `test_generate_signals_missing_low_column_raises` - Raises KeyError when low column is missing
- `test_generate_signals_missing_close_column_raises` - Raises KeyError when close column is missing
- `test_generate_signals_missing_volume_column_raises` - Raises KeyError when volume column is missing
- `test_generate_signals_skips_nan_last_close` - Skips when last close is NaN
- `test_generate_signals_skips_zero_last_close` - Skips when last close is zero
- `test_generate_signals_skips_nan_mfi` - Skips when MFI calculation produces NaN (zero range on last bar)
- `test_calculate_mfi` - Tests internal MFI calculation with buy pressure (MFI > 50)
- `test_generate_signals_strength_calculation` - Signal strength bounded 0-1
- `test_generate_signals_with_larger_period` - Works with custom period=20

### Verified (all green, evidence)
- `pytest tests/test_strategy_mfi.py` -> **21 passed** (0.50s)
- `pytest tests/test_strategies_examples.py::TestMoneyFlowIndexStrategy` -> **16 passed** (no regression)
- `python -m mypy tests/test_strategy_mfi.py` -> no issues
- `python -m black --check tests/test_strategy_mfi.py` -> clean
- `python -m ruff check tests/test_strategy_mfi.py` -> clean

### Notes / gotchas
- MFI requires `high`, `low`, `close`, `volume` columns; needs `len(df) >= period + 1` bars.
- `generate_signals` skips when last close is NaN or zero, or when MFI values are NaN.
- Signal metadata keys: `mfi`, `period`, `signal_type` (`mfi_cross_above_50`, `mfi_cross_below_50`).
- Strength formula: `min(1.0, abs(mfi - 50) / 50)` — bounded 0-1.
- Deterministic scenarios reuse closes/highs/lows from `TestMoneyFlowIndexStrategy` in `test_strategies_examples.py`; 7-bar up/down sequences produce a 50-line crossover on the final bar.
- Flat data produces no signals because high==low makes the money-flow multiplier NaN.

### Remaining (unresolved / out of scope)
- Many other registered strategies still lack dedicated test files (e.g., `nvi`, `pvi`, `ultimate_oscillator`, `dpo`, `smi`, `tsi`, `rvi`, `eom`, `vroc`, `ma_envelope`, `klinger`). `ema`, `kst`, `lrc`, `ichimoku`, `adl`, `hma`, `vwma`, `ppo`, `pvo`, `cho`, `cmo`, `elder_ray`, `roc`, `force_index`, `mfi` now have dedicated tests.
- Pre-existing mypy failures in `tests/test_strategy_stoch.py` and `tests/test_strategy_obv.py` remain unfixed (out of scope).

### Failed approaches
- None this session; all checks green on first run.

(End of file)