"""Tests for the regime detector."""

from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.regime import (
    Regime,
    RegimeDetector,
    RegimeResult,
    RegimeSegment,
    detect_regimes,
)


def _make_series(n: int = 100, trend: float = 0.0, vol: float = 0.01, seed: int = 0) -> pd.Series:
    """Build a synthetic price series of length n with given trend and vol."""
    rng = np.random.default_rng(seed)
    returns = rng.normal(loc=trend, scale=vol, size=n - 1)
    prices = 100.0 * np.cumprod(1 + returns)
    prices = np.concatenate([[100.0], prices])
    dates = pd.date_range("2024-01-01", periods=n, freq="D")
    return pd.Series(prices, index=dates)  # type: ignore[no-any-return]


def test_regime_detector_defaults() -> None:
    detector = RegimeDetector()
    assert detector.window == 20
    assert detector.vol_threshold == 0.0
    assert detector.return_threshold == 0.0
    assert detector.periods_per_year == 252


def test_detect_regimes_returns_result() -> None:
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=42)
    result = detect_regimes(prices, window=20)

    assert isinstance(result, RegimeResult)
    assert result.n_segments >= 1
    assert isinstance(result.current_regime, Regime)
    assert result.total_volatility >= 0.0
    assert isinstance(result.total_return_pct, float)


def test_detect_regimes_up_series_is_bull() -> None:
    prices = _make_series(n=150, trend=0.003, vol=0.005, seed=1)
    result = detect_regimes(prices, window=30)

    assert result.n_segments >= 1
    assert result.total_return_pct > 0
    bull_count = sum(1 for r in result.regimes if r in (Regime.BULL_LOW_VOL, Regime.BULL_HIGH_VOL))
    assert bull_count >= 1


def test_detect_regimes_down_series_is_bear() -> None:
    prices = _make_series(n=150, trend=-0.003, vol=0.005, seed=2)
    result = detect_regimes(prices, window=30)

    assert result.n_segments >= 1
    assert result.total_return_pct < 0
    bear_count = sum(1 for r in result.regimes if r in (Regime.BEAR_LOW_VOL, Regime.BEAR_HIGH_VOL))
    assert bear_count >= 1


def test_detect_regimes_sideways_series() -> None:
    prices = _make_series(n=150, trend=0.0, vol=0.008, seed=3)
    result = detect_regimes(prices, window=30)

    assert result.n_segments >= 1
    assert abs(result.total_return_pct) < 15.0
    sideways_count = sum(
        1 for r in result.regimes if r in (Regime.SIDEWAYS_LOW_VOL, Regime.SIDEWAYS_HIGH_VOL)
    )
    assert sideways_count >= 1


def test_detect_regimes_label_set() -> None:
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=4)
    result = detect_regimes(prices, window=20)

    valid = {
        Regime.BULL_LOW_VOL,
        Regime.BULL_HIGH_VOL,
        Regime.BEAR_LOW_VOL,
        Regime.BEAR_HIGH_VOL,
        Regime.SIDEWAYS_LOW_VOL,
        Regime.SIDEWAYS_HIGH_VOL,
    }
    for regime in result.regimes:
        assert regime in valid


def test_detect_regimes_empty_input_returns_empty_result() -> None:
    result = detect_regimes(pd.Series([100.0]), window=20)
    assert isinstance(result, RegimeResult)
    assert result.n_segments == 0
    assert result.current_regime == Regime.UNKNOWN


def test_detect_regimes_non_series_input_converted() -> None:
    prices = _make_series(n=80, trend=0.001, vol=0.01, seed=5)
    result = detect_regimes(pd.Series(prices.values), window=20)
    assert result.n_segments >= 1


def test_detect_regimes_two_bar_series_returns_empty_result() -> None:
    """A two-bar series yields a single NaN return, so no signal survives."""
    result = detect_regimes(pd.Series([100.0, 101.0]), window=20)
    assert isinstance(result, RegimeResult)
    assert result.n_segments == 0
    assert result.current_regime == Regime.UNKNOWN


def test_detect_regimes_deterministic_same_seed() -> None:
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=6)
    a = detect_regimes(prices, window=20)
    b = detect_regimes(prices, window=20)

    assert a.n_segments == b.n_segments
    assert a.current_regime == b.current_regime
    assert a.total_volatility == b.total_volatility


def test_detect_regimes_default_thresholds_labels_invariant_to_periods_per_year() -> None:
    """Auto-derived thresholds keep segment labels fixed across annualization.

    The README "Regime Annualization" section documents that a threshold left
    at its default is derived from the series in annualized units, so the
    segment labels do not change with ``periods_per_year`` -- only the reported
    volatility does. Both the rolling volatility (``* sqrt(ppy)``) and the
    rolling mean return (``* ppy``) scale with the period count, and the
    default thresholds are the means of those same scaled series, so every
    comparison is scale-invariant. This locks that non-obvious property.
    """
    prices = _make_series(n=120, trend=0.001, vol=0.01, seed=11)

    results = {
        ppy: detect_regimes(prices, window=20, periods_per_year=ppy) for ppy in (252, 52, 12)
    }

    reference = results[252]
    reference_labels = [s.regime for s in reference.segments]
    for ppy, result in results.items():
        assert [s.regime for s in result.segments] == reference_labels, ppy
        assert result.n_segments == reference.n_segments, ppy
        assert result.current_regime == reference.current_regime, ppy

    # Only the reported volatility changes, scaling with the annualization
    # factor: a smaller periods_per_year yields a proportionally smaller
    # annualized volatility.
    assert (
        results[252].total_volatility > results[52].total_volatility > results[12].total_volatility
    )


def test_detect_regimes_explicit_thresholds() -> None:
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=7)
    result = detect_regimes(prices, window=20, vol_threshold=0.1, return_threshold=0.05)
    assert result.n_segments >= 1


def test_regime_segment_to_dict() -> None:
    seg = RegimeSegment(
        regime=Regime.BULL_LOW_VOL,
        start=pd.Timestamp("2024-01-01"),
        end=pd.Timestamp("2024-01-31"),
        start_index=0,
        end_index=20,
        volatility=0.1,
        return_pct=5.0,
    )
    d = seg.to_dict()
    assert d["regime"] == "bull_low_vol"
    assert d["volatility"] == 0.1
    assert d["return_pct"] == 5.0


def test_regime_segment_from_dict_round_trip() -> None:
    seg = RegimeSegment(
        regime=Regime.BEAR_HIGH_VOL,
        start=pd.Timestamp("2024-02-01"),
        end=pd.Timestamp("2024-02-28"),
        start_index=5,
        end_index=12,
        volatility=0.25,
        return_pct=-4.5,
    )
    restored = RegimeSegment.from_dict(seg.to_dict())
    assert restored == seg
    assert restored.regime == Regime.BEAR_HIGH_VOL
    assert restored.start == pd.Timestamp("2024-02-01")
    assert restored.end == pd.Timestamp("2024-02-28")
    assert restored.start_index == 5
    assert restored.end_index == 12
    assert restored.volatility == 0.25
    assert restored.return_pct == -4.5


def test_regime_segment_from_dict_defaults_for_missing_keys() -> None:
    seg = RegimeSegment.from_dict({})
    assert seg.regime == Regime.UNKNOWN
    assert seg.start_index == 0
    assert seg.end_index == 0
    assert seg.volatility == 0.0
    assert seg.return_pct == 0.0


def test_regime_segment_from_dict_ignores_extra_keys() -> None:
    seg = RegimeSegment.from_dict(
        {
            "regime": "bull_low_vol",
            "start": "2024-01-01",
            "end": "2024-01-31",
            "start_index": 0,
            "end_index": 20,
            "volatility": 0.1,
            "return_pct": 5.0,
            "extra_key": "ignored",
        }
    )
    assert seg.regime == Regime.BULL_LOW_VOL
    assert seg.return_pct == 5.0


def test_regime_result_to_dataframe_has_rows() -> None:
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=8)
    result = detect_regimes(prices, window=20)
    df = result.to_dataframe()
    assert len(df) == result.n_segments
    assert "regime" in df.columns


def test_regime_result_summary_contains_keys() -> None:
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=9)
    result = detect_regimes(prices, window=20)
    summary = result.summary()
    assert summary["n_segments"] == result.n_segments
    assert "current_regime" in summary
    assert "regime_counts" in summary


def test_regime_result_to_dict() -> None:
    """RegimeResult.to_dict() is callable and returns expected keys (line 59)."""
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=10)
    result = detect_regimes(prices, window=20)
    d = result.to_dict()
    assert "segments" in d
    assert d["n_segments"] == result.n_segments
    assert d["current_regime"] == result.current_regime.value
    assert len(d["regimes"]) == len(result.regimes)


def test_regime_result_empty_to_dict_and_to_dataframe() -> None:
    """Empty RegimeResult.to_dict() (line 59) and to_dataframe() empty branch (line 70)."""
    prices = pd.Series([100.0])
    result = detect_regimes(prices, window=20)
    assert result.n_segments == 0

    d = result.to_dict()
    assert d["n_segments"] == 0
    assert d["segments"] == []
    assert d["regimes"] == []
    assert d["current_regime"] == Regime.UNKNOWN.value

    df = result.to_dataframe()
    assert df.empty


def test_regime_result_from_dict_round_trip() -> None:
    prices = _make_series(n=100, trend=0.001, vol=0.01, seed=10)
    result = detect_regimes(prices, window=20)
    restored = RegimeResult.from_dict(result.to_dict())
    assert restored == result
    assert restored.n_segments == result.n_segments
    assert restored.current_regime == result.current_regime
    assert restored.total_volatility == result.total_volatility
    assert restored.total_return_pct == result.total_return_pct
    assert restored.regimes == result.regimes
    assert len(restored.segments) == len(result.segments)
    for orig, recon in zip(result.segments, restored.segments):
        assert recon == orig


def test_regime_result_from_dict_defaults_for_missing_keys() -> None:
    result = RegimeResult.from_dict({})
    assert result.n_segments == 0
    assert result.segments == []
    assert result.regimes == []
    assert result.current_regime == Regime.UNKNOWN
    assert result.total_volatility == 0.0
    assert result.total_return_pct == 0.0


def test_regime_segment_from_dict_missing_timestamps_use_fixed_epoch() -> None:
    """A segment without start/end falls back to a fixed epoch, not the clock."""
    seg = RegimeSegment.from_dict({"regime": "bull_low_vol"})
    epoch = pd.Timestamp(1970, 1, 1)
    assert seg.start == epoch
    assert seg.end == epoch


def test_regime_segment_from_dict_is_deterministic_without_timestamps() -> None:
    """Two deserializations of equal input reconstruct equal objects.

    A wall-clock default for a missing ``start``/``end`` made two calls on the
    same input produce different timestamps, so the reconstructed segments
    compared unequal. The fixed epoch sentinel keeps deserialization
    deterministic, matching ``BacktestRegimeAnalysis.from_dict``.
    """
    data = {"regime": "bull_low_vol", "start_index": 0, "end_index": 5}
    first = RegimeSegment.from_dict(data)
    second = RegimeSegment.from_dict(data)
    assert first == second
    assert first.start == second.start
    assert first.end == second.end


def test_regime_result_from_dict_is_deterministic_without_timestamps() -> None:
    """RegimeResult deserialization is deterministic when segments lack times."""
    data = {"segments": [{"regime": "bull_low_vol"}, {"regime": "bear_low_vol"}]}
    first = RegimeResult.from_dict(data)
    second = RegimeResult.from_dict(data)
    assert first == second
    for left, right in zip(first.segments, second.segments):
        assert left.start == right.start
        assert left.end == right.end


def test_regime_result_from_dict_ignores_extra_keys() -> None:
    seg = RegimeSegment(
        regime=Regime.BULL_LOW_VOL,
        start=pd.Timestamp("2024-01-01"),
        end=pd.Timestamp("2024-01-31"),
        start_index=0,
        end_index=20,
        volatility=0.1,
        return_pct=5.0,
    )
    result = RegimeResult.from_dict(
        {
            "segments": [seg.to_dict()],
            "regimes": ["bull_low_vol"],
            "n_segments": 1,
            "current_regime": "bull_low_vol",
            "total_volatility": 0.1,
            "total_return_pct": 5.0,
            "extra_key": "ignored",
        }
    )
    assert result.n_segments == 1
    assert result.current_regime == Regime.BULL_LOW_VOL
    assert result.total_return_pct == 5.0
    assert result.segments[0] == seg


def test_regime_result_from_dict_empty_segments() -> None:
    result = RegimeResult.from_dict({"segments": []})
    assert result.n_segments == 0
    assert result.segments == []
    assert result.regimes == []
    assert result.current_regime == Regime.UNKNOWN


def test_regime_result_from_dict_recomputes_current_regime_when_stale() -> None:
    """A stale serialized current_regime is ignored in favor of the segments."""
    segments = [
        RegimeSegment(
            regime=Regime.BEAR_LOW_VOL,
            start=pd.Timestamp("2024-01-01"),
            end=pd.Timestamp("2024-01-10"),
            start_index=0,
            end_index=9,
        ),
        RegimeSegment(
            regime=Regime.BULL_LOW_VOL,
            start=pd.Timestamp("2024-01-11"),
            end=pd.Timestamp("2024-01-20"),
            start_index=10,
            end_index=19,
        ),
    ]
    result = RegimeResult.from_dict(
        {
            "segments": [s.to_dict() for s in segments],
            "current_regime": Regime.UNKNOWN.value,
        }
    )
    assert result.current_regime == Regime.BULL_LOW_VOL
    assert result.current_regime == result.segments[-1].regime


def test_regime_result_from_dict_ignores_current_regime_when_no_segments() -> None:
    """current_regime is UNKNOWN when there are no segments, regardless of input."""
    result = RegimeResult.from_dict({"segments": [], "current_regime": Regime.BULL_LOW_VOL.value})
    assert result.current_regime == Regime.UNKNOWN


@pytest.mark.parametrize(
    "last_regime",
    [Regime.BULL_LOW_VOL, Regime.BEAR_HIGH_VOL, Regime.SIDEWAYS_LOW_VOL],
)
def test_regime_result_current_regime_invariant(last_regime: Regime) -> None:
    """current_regime always equals the last segment's regime after from_dict."""
    segments = [
        RegimeSegment(
            regime=Regime.BEAR_LOW_VOL,
            start=pd.Timestamp("2024-01-01"),
            end=pd.Timestamp("2024-01-10"),
            start_index=0,
            end_index=9,
        ),
        RegimeSegment(
            regime=last_regime,
            start=pd.Timestamp("2024-01-11"),
            end=pd.Timestamp("2024-01-20"),
            start_index=10,
            end_index=19,
        ),
    ]
    result = RegimeResult.from_dict({"segments": [s.to_dict() for s in segments]})
    assert result.current_regime == last_regime
    assert result.current_regime == result.segments[-1].regime
    assert result.n_segments == 2
    assert result.regimes == [s.regime for s in segments]


def test_detect_regimes_non_series_input_list() -> None:
    """detect() converts a non-Series (list) input to pd.Series (line 107)."""
    prices = [100.0, 101.0, 102.0, 103.0, 100.5, 101.0, 102.5, 103.0, 104.0, 105.0]
    result = detect_regimes(prices, window=3)  # type: ignore[arg-type]
    assert result.n_segments >= 1


def test_detect_regimes_periods_per_year_affects_annualization() -> None:
    """Non-daily periods_per_year changes annualized volatility/thresholds."""
    prices = _make_series(n=150, trend=0.001, vol=0.01, seed=42)
    result_daily = detect_regimes(prices, window=20, periods_per_year=252)
    result_weekly = detect_regimes(prices, window=20, periods_per_year=52)

    assert result_daily.n_segments >= 1
    assert result_weekly.n_segments >= 1
    # Annualized values should differ when periods_per_year differs
    assert result_daily.total_volatility != result_weekly.total_volatility


def test_detect_regimes_periods_per_year_scales_volatility_by_sqrt() -> None:
    """The annualized volatility is scaled by the square root of the period count."""
    prices = _make_series(n=150, trend=0.001, vol=0.01, seed=42)
    result_daily = detect_regimes(prices, window=20, periods_per_year=252)
    result_weekly = detect_regimes(prices, window=20, periods_per_year=52)

    assert result_daily.total_volatility > 0.0
    assert result_daily.total_volatility == pytest.approx(
        result_weekly.total_volatility * (252 / 52) ** 0.5, rel=1e-9
    )


def test_detect_regimes_auto_thresholds_keep_labels_across_periods_per_year() -> None:
    """Auto-derived thresholds scale with the statistics, so labels do not move.

    The auto-derived thresholds are the means of the very statistics they are
    compared against and both are scaled by the same annualization factor, so
    the labelling is independent of the period count.
    """
    prices = _make_series(n=150, trend=0.001, vol=0.01, seed=42)
    result_daily = detect_regimes(prices, window=20, periods_per_year=252)
    result_weekly = detect_regimes(prices, window=20, periods_per_year=52)

    assert result_daily.regimes == result_weekly.regimes
    assert result_daily.n_segments == result_weekly.n_segments


def test_detect_regimes_explicit_thresholds_follow_periods_per_year() -> None:
    """An explicit annualized threshold is a fixed number, so labels follow it.

    The threshold stays put while the statistics it is compared against are
    rescaled, so a different period count produces a different labelling.
    """
    prices = _make_series(n=150, trend=0.001, vol=0.01, seed=42)
    result_daily = detect_regimes(
        prices, window=20, vol_threshold=0.20, return_threshold=0.05, periods_per_year=252
    )
    result_weekly = detect_regimes(
        prices, window=20, vol_threshold=0.20, return_threshold=0.05, periods_per_year=52
    )

    assert result_daily.n_segments != result_weekly.n_segments


def test_regime_detector_periods_per_year_passed_through() -> None:
    """RegimeDetector passes periods_per_year to calculations."""
    prices = _make_series(n=150, trend=0.001, vol=0.01, seed=43)
    det_daily = RegimeDetector(window=20, periods_per_year=252)
    det_weekly = RegimeDetector(window=20, periods_per_year=52)
    res_daily = det_daily.detect(prices)
    res_weekly = det_weekly.detect(prices)

    assert res_daily.total_volatility != res_weekly.total_volatility


def test_merge_segments_all_none_labels() -> None:
    """When every label is None, the loop body is skipped and `current` stays None,
    so the trailing `if current is not None` (202->206) is False and no segment
    is appended."""
    from quant_trading.regime.detector import RegimeDetector

    detector = RegimeDetector()
    prices = _make_series(n=20)
    returns = prices.pct_change().dropna()
    rolling_vol = returns.rolling(window=5).std()

    labels: list = [None] * 10
    segments = detector._merge_segments(labels, prices, returns, rolling_vol)
    assert segments == []


def test_merge_segments_normal() -> None:
    """Sanity check that a normal label list produces segments."""
    from quant_trading.regime import Regime
    from quant_trading.regime.detector import RegimeDetector

    detector = RegimeDetector()
    prices = _make_series(n=20)
    returns = prices.pct_change().dropna()
    rolling_vol = returns.rolling(window=5).std()

    labels: list[Regime | None] = [Regime.BULL_LOW_VOL, Regime.BULL_LOW_VOL, Regime.BEAR_LOW_VOL]
    segments = detector._merge_segments(labels, prices, returns, rolling_vol)
    assert len(segments) == 2


def test_window_larger_than_prices() -> None:
    """When window > len(prices), rolling stats are all NaN -> all labels None -> empty result.
    However, total_return_pct should still be computed from the full price series.
    """
    prices = _make_series(n=10, seed=42)  # fixed seed for deterministic return
    result = detect_regimes(prices, window=20)  # window larger than series
    assert isinstance(result, RegimeResult)
    assert result.n_segments == 0
    assert result.current_regime == Regime.UNKNOWN
    assert result.total_volatility == 0.0
    # total_return_pct should be the actual return of the series
    expected_return = float((prices.iloc[-1] / prices.iloc[0] - 1) * 100)
    assert result.total_return_pct == expected_return


def test_all_same_prices() -> None:
    """Constant prices should produce sideways low vol regime (zero return, zero vol)."""
    prices = pd.Series([100.0] * 20, index=pd.date_range("2024-01-01", periods=20, freq="D"))
    result = detect_regimes(prices, window=5)
    assert result.n_segments == 1  # one segment for the whole series
    assert result.current_regime == Regime.SIDEWAYS_LOW_VOL
    assert abs(result.total_return_pct) < 1e-9  # essentially zero
    # volatility should be zero (or very close)
    assert result.total_volatility < 1e-9


def test_prices_with_nan() -> None:
    """Prices containing NaN values should not crash; NaNs propagate through returns."""
    # Create a series with a NaN in the middle
    prices = _make_series(n=10)
    prices.iloc[5] = np.nan
    # Should not raise
    result = detect_regimes(prices, window=5)
    assert isinstance(result, RegimeResult)
    # We don't make strong assertions about the result because NaN handling is complex,
    # but we ensure it doesn't crash and returns a valid RegimeResult.
    assert result.n_segments >= 0
    assert isinstance(result.current_regime, Regime)


def test_prices_with_inf() -> None:
    """Prices containing Inf values should not crash."""
    prices = _make_series(n=10)
    prices.iloc[5] = np.inf
    # Should not raise
    result = detect_regimes(prices, window=5)
    assert isinstance(result, RegimeResult)
    assert result.n_segments >= 0
    assert isinstance(result.current_regime, Regime)


def test_prices_all_nan_after_first_bar_returns_empty_result() -> None:
    """When every return is NaN, dropna() yields zero returns and the detector
    short-circuits at the `if len(returns) < 1` guard (detector.py:364).

    A two-bar series whose second bar is NaN has len(prices) >= 2 (so the first
    guard at line 359 does not fire) but pct_change() produces only NaNs, so
    the returns series is empty after dropna().
    """
    prices = pd.Series([100.0, np.nan], index=pd.date_range("2024-01-01", periods=2, freq="D"))
    result = detect_regimes(prices, window=20)

    assert isinstance(result, RegimeResult)
    assert result.n_segments == 0
    assert result.current_regime == Regime.UNKNOWN
    assert result.regimes == []
    assert result.segments == []


def test_merge_segments_single_element() -> None:
    """Single element label list should produce one segment."""
    from quant_trading.regime import Regime
    from quant_trading.regime.detector import RegimeDetector

    detector = RegimeDetector()
    prices = _make_series(n=5)
    returns = prices.pct_change().dropna()
    rolling_vol = returns.rolling(window=2).std()

    labels: list[Regime | None] = [Regime.BULL_LOW_VOL]
    segments = detector._merge_segments(labels, prices, returns, rolling_vol)
    assert len(segments) == 1
    assert segments[0].regime == Regime.BULL_LOW_VOL
    assert segments[0].start_index == 0
    assert segments[0].end_index == 1


def test_merge_segments_two_same() -> None:
    """Two identical labels should produce one segment."""
    from quant_trading.regime import Regime
    from quant_trading.regime.detector import RegimeDetector

    detector = RegimeDetector()
    prices = _make_series(n=5)
    returns = prices.pct_change().dropna()
    rolling_vol = returns.rolling(window=2).std()

    labels: list[Regime | None] = [Regime.BULL_LOW_VOL, Regime.BULL_LOW_VOL]
    segments = detector._merge_segments(labels, prices, returns, rolling_vol)
    assert len(segments) == 1
    assert segments[0].regime == Regime.BULL_LOW_VOL
    assert segments[0].start_index == 0
    assert segments[0].end_index == 2


def test_merge_segments_two_different() -> None:
    """Two different labels should produce two segments."""
    from quant_trading.regime import Regime
    from quant_trading.regime.detector import RegimeDetector

    detector = RegimeDetector()
    prices = _make_series(n=5)
    returns = prices.pct_change().dropna()
    rolling_vol = returns.rolling(window=2).std()

    labels: list[Regime | None] = [Regime.BULL_LOW_VOL, Regime.BEAR_LOW_VOL]
    segments = detector._merge_segments(labels, prices, returns, rolling_vol)
    assert len(segments) == 2
    assert segments[0].regime == Regime.BULL_LOW_VOL
    assert segments[1].regime == Regime.BEAR_LOW_VOL
    assert segments[0].end_index == segments[1].start_index == 1


def test_merge_segments_alternating() -> None:
    """Alternating labels should produce many segments."""
    from quant_trading.regime import Regime
    from quant_trading.regime.detector import RegimeDetector

    detector = RegimeDetector()
    prices = _make_series(n=11)  # 11 prices -> 10 returns, matching the 10 labels
    returns = prices.pct_change().dropna()
    rolling_vol = returns.rolling(window=2).std()

    labels: list[Regime | None] = [Regime.BULL_LOW_VOL, Regime.BEAR_LOW_VOL] * 5  # 10 elements
    segments = detector._merge_segments(labels, prices, returns, rolling_vol)
    assert len(segments) == 10  # each element is its own segment
    for i, seg in enumerate(segments):
        expected_regime = Regime.BULL_LOW_VOL if i % 2 == 0 else Regime.BEAR_LOW_VOL
        assert seg.regime == expected_regime
        assert seg.start_index == i
        assert seg.end_index == i + 1


def test_segment_boundary_aligns_with_labeled_price_bars() -> None:
    """A segment spanning labels [start_idx, end_idx) covers price bars
    [start_idx + 1, end_idx], because label i derives from returns whose index is
    prices.index[1:] (pct_change drops the first bar).

    With explicit thresholds and a strictly increasing series, every label is
    BULL_LOW_VOL, so a single segment must span the whole labeled range and its
    return_pct must equal the price change across exactly those bars.
    """
    from quant_trading.regime.detector import RegimeDetector

    prices = pd.Series(
        [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
        index=pd.date_range("2024-01-01", periods=6, freq="D"),
    )
    detector = RegimeDetector(window=2, vol_threshold=10.0, return_threshold=10.0)
    result = detector.detect(prices)

    assert result.n_segments == 1
    seg = result.segments[0]
    # labels[0] is NaN (window warm-up), labels[1..4] are BULL_LOW_VOL.
    assert seg.start_index == 1
    assert seg.end_index == 5
    assert seg.start == prices.index[2]  # label 1 -> price bar 2
    assert seg.end == prices.index[5]  # label 4 -> price bar 5
    assert seg.return_pct == pytest.approx((prices.iloc[5] / prices.iloc[2] - 1) * 100)


def test_segment_boundary_at_series_end() -> None:
    """The trailing segment must not index past the last price bar.

    When labels run to the end of the series (end_idx == len(labels) ==
    len(prices) - 1), the segment's end must be the last price bar and its
    return_pct must be computed against the labeled range, not past it.
    """
    from quant_trading.regime.detector import RegimeDetector

    prices = pd.Series(
        [100.0 * (1.01**i) for i in range(10)],
        index=pd.date_range("2024-01-01", periods=10, freq="D"),
    )
    detector = RegimeDetector(window=2, vol_threshold=10.0, return_threshold=10.0)
    result = detector.detect(prices)

    assert result.n_segments == 1
    seg = result.segments[0]
    # labels[0] is NaN (window warm-up); labels[1..8] are SIDEWAYS_LOW_VOL.
    assert seg.start_index == 1
    assert seg.end_index == 9
    assert seg.start == prices.index[2]  # label 1 -> price bar 2
    assert seg.end == prices.index[-1]  # label 8 -> price bar 9 (last)
    assert seg.return_pct == pytest.approx((prices.iloc[-1] / prices.iloc[2] - 1) * 100)


def test_segment_return_pct_matches_labeled_price_range() -> None:
    """return_pct must reflect the price change across the segment's labeled
    bars, not an off-by-one window of it."""
    from quant_trading.regime.detector import RegimeDetector

    prices = pd.Series(
        [100.0 + i for i in range(30)],
        index=pd.date_range("2024-01-01", periods=30, freq="D"),
    )
    detector = RegimeDetector(window=2, vol_threshold=10.0, return_threshold=10.0)
    result = detector.detect(prices)

    assert result.n_segments == 1
    seg = result.segments[0]
    assert seg.start_index == 1
    assert seg.end_index == 29
    assert seg.start == prices.index[2]  # label 1 -> price bar 2
    assert seg.end == prices.index[-1]  # label 28 -> price bar 29 (last)
    assert seg.return_pct == pytest.approx((prices.iloc[-1] / prices.iloc[2] - 1) * 100)


def test_one_bar_segment_reports_own_return() -> None:
    """A single-bar segment must report that bar's own close-to-close return,
    not 0.0%, since its start and end price bars coincide."""
    from quant_trading.regime.detector import RegimeDetector

    prices = pd.Series(
        [100.0, 101.0, 102.0, 95.0, 102.0],
        index=pd.date_range("2024-01-01", periods=5, freq="D"),
    )
    # vol_threshold high -> all LOW_VOL; return_threshold=1.0 isolates a single
    # BEAR bar between two BULL bars, yielding three one-bar segments.
    result = RegimeDetector(window=2, vol_threshold=50.0, return_threshold=1.0).detect(prices)

    assert result.n_segments == 3
    bull, bear, sideways = result.segments
    assert bull.regime == Regime.BULL_LOW_VOL
    assert bear.regime == Regime.BEAR_LOW_VOL
    assert sideways.regime == Regime.SIDEWAYS_LOW_VOL
    # Each one-bar segment reports that bar's own return vs its predecessor.
    assert bull.return_pct == pytest.approx((prices.iloc[2] / prices.iloc[1] - 1) * 100)
    assert bear.return_pct == pytest.approx((prices.iloc[3] / prices.iloc[2] - 1) * 100)
    assert sideways.return_pct == pytest.approx((prices.iloc[4] / prices.iloc[3] - 1) * 100)
    # Sanity: none of the one-bar segments report 0.0.
    assert all(s.return_pct != 0.0 for s in result.segments)


def test_short_series_window_larger_than_prices_returns_empty() -> None:
    prices = pd.Series(
        [100.0, 101.0, 102.0],
        index=pd.date_range("2024-01-01", periods=3, freq="D"),
    )
    result = detect_regimes(prices, window=5)
    assert result.segments == []
    assert result.regimes == []
    assert result.n_segments == 0
    assert result.current_regime == Regime.UNKNOWN


def test_flat_prices_single_sideways_low_vol() -> None:
    prices = pd.Series(
        [100.0] * 30,
        index=pd.date_range("2024-01-01", periods=30, freq="D"),
    )
    result = detect_regimes(prices, window=5)
    assert result.n_segments >= 1
    assert all(r == Regime.SIDEWAYS_LOW_VOL for r in result.regimes)


def test_monotonic_up_single_bull_segment() -> None:
    prices = pd.Series(
        [100.0 + i for i in range(30)],
        index=pd.date_range("2024-01-01", periods=30, freq="D"),
    )
    result = detect_regimes(prices, window=5, vol_threshold=10.0, return_threshold=0.0001)
    assert result.n_segments == 1
    assert result.regimes[0] in (Regime.BULL_LOW_VOL, Regime.BULL_HIGH_VOL)


def test_monotonic_down_single_bear_segment() -> None:
    prices = pd.Series(
        [100.0 - i for i in range(30)],
        index=pd.date_range("2024-01-01", periods=30, freq="D"),
    )
    result = detect_regimes(prices, window=5, vol_threshold=10.0, return_threshold=0.0001)
    assert result.n_segments == 1
    assert result.regimes[0] in (Regime.BEAR_LOW_VOL, Regime.BEAR_HIGH_VOL)


def test_explicit_thresholds_override_auto() -> None:
    prices = _make_series(n=80, trend=0.001, vol=0.01, seed=7)
    auto = detect_regimes(prices, window=10)
    explicit = detect_regimes(prices, window=10, vol_threshold=100.0, return_threshold=100.0)
    assert auto.n_segments >= 1
    assert explicit.n_segments >= 1
    # explicit high thresholds force sideways labeling
    assert all(r in (Regime.SIDEWAYS_LOW_VOL, Regime.SIDEWAYS_HIGH_VOL) for r in explicit.regimes)


def test_single_bar_segment_at_the_first_price_bar_reports_zero_return() -> None:
    """A one-bar segment on the very first price bar has no predecessor bar.

    Its own close-to-close return is measured against the bar before it, so
    the first bar has nothing to be measured against and reports 0.0%.
    """
    detector = RegimeDetector()
    prices = _make_series(n=20)
    # A returns series that is indexed like the prices, so label 0 is the
    # first price bar rather than the second one.
    returns = pd.Series(prices.pct_change().values, index=prices.index)
    rolling_vol = returns.rolling(window=5).std()

    segment = detector._make_segment(Regime.BULL_LOW_VOL, 0, 1, prices, returns, rolling_vol)

    assert segment.regime == Regime.BULL_LOW_VOL
    assert segment.start == prices.index[0]
    assert segment.return_pct == 0.0


def test_segment_without_labeled_bars_reports_zero_return() -> None:
    """A segment that spans no labeled bar has no price range to report.

    The start and end price bars would not even exist, so the return is 0.0%
    rather than an error.
    """
    detector = RegimeDetector()
    prices = _make_series(n=20)
    returns = prices.pct_change().dropna()
    rolling_vol = returns.rolling(window=5).std()

    segment = detector._make_segment(Regime.BEAR_LOW_VOL, 3, 3, prices, returns, rolling_vol)

    assert segment.regime == Regime.BEAR_LOW_VOL
    assert segment.return_pct == 0.0
    assert segment.volatility == 0.0


class TestRegimeDetectorInitValidation:
    """Construction-time validation for RegimeDetector."""

    @pytest.mark.parametrize(
        "window",
        [0, -1, -5, 1.5, "20", True, None, float("nan"), float("inf")],
    )
    def test_rejects_invalid_window(self, window):
        with pytest.raises(ValueError, match="invalid window"):
            RegimeDetector(window=window)

    @pytest.mark.parametrize("window", [2.5, 1.5, 0.5, 3.0001])
    def test_rejects_fractional_window(self, window):
        with pytest.raises(ValueError, match="invalid window"):
            RegimeDetector(window=window)

    @pytest.mark.parametrize("window", [2.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_window(self, window):
        detector = RegimeDetector(window=window)
        assert detector.window == int(window)
        assert isinstance(detector.window, int)

    @pytest.mark.parametrize("window", [1, 2, 20])
    def test_accepts_valid_window(self, window):
        detector = RegimeDetector(window=window)
        assert detector.window == window

    @pytest.mark.parametrize("periods_per_year", [0, -1, float("nan"), float("inf"), "252", True])
    def test_rejects_invalid_periods_per_year(self, periods_per_year):
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            RegimeDetector(periods_per_year=cast(int, periods_per_year))

    @pytest.mark.parametrize("periods_per_year", [1, 12, 252])
    def test_accepts_valid_periods_per_year(self, periods_per_year):
        detector = RegimeDetector(periods_per_year=periods_per_year)
        assert detector.periods_per_year == periods_per_year

    @pytest.mark.parametrize("periods_per_year", [252.5, 2.5, 1.5, 252.0001])
    def test_rejects_fractional_periods_per_year(self, periods_per_year: float) -> None:
        # periods_per_year is typed int and is used in np.sqrt(...)/multiplication;
        # a fractional value silently produces non-integer annualization. Reject
        # it at construction (fail fast), consistent with ``window``.
        with pytest.raises(
            ValueError, match="invalid periods_per_year: the value must be an integer"
        ):
            RegimeDetector(periods_per_year=cast(int, periods_per_year))

    @pytest.mark.parametrize("periods_per_year", [252.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_periods_per_year(self, periods_per_year: float) -> None:
        # An integer-valued float (e.g. 252.0) is accepted and stored as an int.
        detector = RegimeDetector(periods_per_year=cast(int, periods_per_year))
        assert detector.periods_per_year == int(periods_per_year)
        assert isinstance(detector.periods_per_year, int)

    @pytest.mark.parametrize("vol_threshold", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_vol_threshold(self, vol_threshold):
        with pytest.raises(ValueError, match="invalid vol_threshold"):
            RegimeDetector(vol_threshold=vol_threshold)

    @pytest.mark.parametrize("vol_threshold", [0.0, -0.01, 10.0])
    def test_accepts_vol_threshold(self, vol_threshold):
        detector = RegimeDetector(vol_threshold=vol_threshold)
        assert detector.vol_threshold == vol_threshold

    @pytest.mark.parametrize("return_threshold", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_return_threshold(self, return_threshold):
        with pytest.raises(ValueError, match="invalid return_threshold"):
            RegimeDetector(return_threshold=return_threshold)

    @pytest.mark.parametrize("return_threshold", [0.0, -0.01, 10.0])
    def test_accepts_return_threshold(self, return_threshold):
        detector = RegimeDetector(return_threshold=return_threshold)
        assert detector.return_threshold == return_threshold

    def test_defaults_still_construct(self):
        detector = RegimeDetector()
        assert detector.window == 20
        assert detector.periods_per_year == 252
        assert detector.vol_threshold == 0.0
        assert detector.return_threshold == 0.0
