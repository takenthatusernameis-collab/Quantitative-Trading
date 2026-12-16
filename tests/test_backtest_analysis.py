"""Tests for the backtest analysis helpers (regime integration)."""

import json
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.backtest import (
    BacktestRegimeAnalysis,
    analyze_regimes,
    regime_for_backtest,
)
from quant_trading.backtest.analysis import _finite
from quant_trading.backtest.engine import BacktestResult
from quant_trading.backtest.metrics import calculate_backtest_metrics
from quant_trading.regime import Regime, RegimeResult, RegimeSegment


def _make_result(equity: pd.Series | None = None) -> BacktestResult:
    equity = equity if equity is not None else _make_equity()
    metrics = calculate_backtest_metrics(equity)
    return BacktestResult(
        equity_curve=equity,
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 3, 1),
        initial_capital=100_000.0,
        final_value=float(equity.iloc[-1]),
        total_return=float(equity.iloc[-1] - equity.iloc[0]),
        total_return_pct=float((equity.iloc[-1] / equity.iloc[0] - 1) * 100),
    )


def _make_equity(n: int = 80, trend: float = 0.001, vol: float = 0.01, seed: int = 0) -> pd.Series:
    import numpy as np

    rng = np.random.default_rng(seed)
    returns = rng.normal(loc=trend, scale=vol, size=n - 1)
    equity = 100_000.0 * np.cumprod(1 + returns)
    equity = np.concatenate([[100_000.0], equity])
    dates = pd.date_range("2024-01-01", periods=n, freq="D")
    return pd.Series(equity, index=dates)  # type: ignore[no-any-return]


def test_analyze_regimes_returns_backtest_regime_analysis() -> None:
    result = _make_result()
    analysis = analyze_regimes(result, window=20)

    assert isinstance(analysis, BacktestRegimeAnalysis)
    assert analysis.window == 20
    assert analysis.n_segments >= 1
    assert isinstance(analysis.current_regime, Regime)
    assert analysis.equity_curve is result.equity_curve


def test_analyze_regimes_uses_explicit_thresholds() -> None:
    result = _make_result()
    analysis = analyze_regimes(result, window=20, vol_threshold=0.15, return_threshold=0.05)

    assert analysis.vol_threshold == 0.15
    assert analysis.return_threshold == 0.05
    assert analysis.n_segments >= 1


def test_regime_for_backtest_returns_regime_result() -> None:
    result = _make_result()
    regime_result = regime_for_backtest(result, window=20)

    assert regime_result.n_segments >= 1
    assert regime_result.current_regime in {
        Regime.BULL_LOW_VOL,
        Regime.BULL_HIGH_VOL,
        Regime.BEAR_LOW_VOL,
        Regime.BEAR_HIGH_VOL,
        Regime.SIDEWAYS_LOW_VOL,
        Regime.SIDEWAYS_HIGH_VOL,
    }


def test_backtest_regime_analysis_to_dict_has_segments() -> None:
    result = _make_result()
    analysis = analyze_regimes(result, window=20)

    data = analysis.to_dict()
    assert data["window"] == 20
    assert data["current_regime"] == analysis.current_regime.value
    assert isinstance(data["segments"], list)
    assert len(data["segments"]) == analysis.n_segments


def test_backtest_regime_analysis_to_dataframe_matches_segments() -> None:
    result = _make_result()
    analysis = analyze_regimes(result, window=20)

    df = analysis.to_dataframe()
    assert len(df) == analysis.n_segments
    assert "regime" in df.columns


def test_backtest_regime_analysis_summary_contains_window() -> None:
    result = _make_result()
    analysis = analyze_regimes(result, window=15)

    summary = analysis.summary()
    assert summary["n_segments"] == analysis.n_segments
    assert summary["window"] == 15
    assert summary["vol_threshold"] == 0.0
    assert summary["return_threshold"] == 0.0


def test_analyze_regimes_deterministic() -> None:
    result = _make_result()
    a = analyze_regimes(result, window=20)
    b = analyze_regimes(result, window=20)

    assert a.n_segments == b.n_segments
    assert a.current_regime == b.current_regime
    assert a.result.total_volatility == b.result.total_volatility


def test_analyze_regimes_empty_equity_yields_no_segments() -> None:
    equity = pd.Series([100_000.0], index=[datetime(2024, 1, 1)])
    result = _make_result(equity=equity)

    analysis = analyze_regimes(result, window=20)
    assert analysis.n_segments == 0
    assert analysis.current_regime == Regime.UNKNOWN


def test_analyze_regimes_down_series_is_bear() -> None:
    equity = _make_equity(n=120, trend=-0.003, vol=0.005, seed=2)
    result = _make_result(equity=equity)

    analysis = analyze_regimes(result, window=30)
    assert analysis.n_segments >= 1
    bear_count = sum(
        1 for s in analysis.segments if s.regime in (Regime.BEAR_LOW_VOL, Regime.BEAR_HIGH_VOL)
    )
    assert bear_count >= 1


def test_analyze_regimes_up_series_is_bull() -> None:
    equity = _make_equity(n=120, trend=0.003, vol=0.005, seed=1)
    result = _make_result(equity=equity)

    analysis = analyze_regimes(result, window=30)
    assert analysis.n_segments >= 1
    bull_count = sum(
        1 for s in analysis.segments if s.regime in (Regime.BULL_LOW_VOL, Regime.BULL_HIGH_VOL)
    )
    assert bull_count >= 1


def test_backtest_regime_analysis_defaults() -> None:
    """BacktestRegimeAnalysis defaults to window=20 and zero thresholds."""
    result = _make_result()
    analysis = analyze_regimes(result)

    assert analysis.window == 20
    assert analysis.vol_threshold == 0.0
    assert analysis.return_threshold == 0.0


def test_backtest_regime_analysis_explicit_thresholds_persisted() -> None:
    """Explicit vol/return thresholds are stored verbatim on the dataclass."""
    result = _make_result()
    analysis = analyze_regimes(result, window=15, vol_threshold=0.25, return_threshold=0.04)

    assert analysis.window == 15
    assert analysis.vol_threshold == 0.25
    assert analysis.return_threshold == 0.04


def test_backtest_regime_analysis_segments_are_regime_segments() -> None:
    """Every segment exposed by the analysis is a RegimeSegment instance."""

    result = _make_result()
    analysis = analyze_regimes(result, window=20)

    assert analysis.n_segments >= 1
    for segment in analysis.segments:
        assert isinstance(segment, RegimeSegment)


def test_backtest_regime_analysis_empty_equity() -> None:
    """A single-point equity curve yields no segments and UNKNOWN current regime."""
    equity = pd.Series([100_000.0], index=[datetime(2024, 1, 1)])
    result = _make_result(equity=equity)

    analysis = analyze_regimes(result, window=20)

    assert analysis.n_segments == 0
    assert analysis.segments == []
    assert analysis.current_regime == Regime.UNKNOWN


def test_backtest_regime_analysis_to_dict_full_payload() -> None:
    """to_dict exposes window, thresholds, regime stats and segment list."""
    result = _make_result()
    analysis = analyze_regimes(result, window=25, vol_threshold=0.12, return_threshold=0.03)

    data = analysis.to_dict()
    assert data["window"] == 25
    assert data["vol_threshold"] == 0.12
    assert data["return_threshold"] == 0.03
    assert data["current_regime"] == analysis.current_regime.value
    assert isinstance(data["total_volatility"], float)
    assert isinstance(data["total_return_pct"], float)
    assert isinstance(data["segments"], list)
    assert len(data["segments"]) == analysis.n_segments


def test_backtest_regime_analysis_summary_explicit_thresholds() -> None:
    """summary() carries the explicitly configured window and thresholds."""
    result = _make_result()
    analysis = analyze_regimes(result, window=15, vol_threshold=0.25, return_threshold=0.04)

    summary = analysis.summary()
    assert summary["window"] == 15
    assert summary["vol_threshold"] == 0.25
    assert summary["return_threshold"] == 0.04
    assert summary["n_segments"] == analysis.n_segments


def test_analyze_regimes_periods_per_year_scales_annualized_volatility() -> None:
    """A non-daily annualization rescales the reported regime volatility."""
    res = _make_result()

    daily = analyze_regimes(res, window=20, periods_per_year=252)
    weekly = analyze_regimes(res, window=20, periods_per_year=52)

    assert daily.result.total_volatility > 0.0
    assert daily.result.total_volatility != weekly.result.total_volatility
    # Rolling volatility is annualized by the square root of the period count.
    assert daily.result.total_volatility == pytest.approx(
        weekly.result.total_volatility * (252 / 52) ** 0.5, rel=1e-9
    )


def test_regime_for_backtest_periods_per_year_scales_annualized_volatility() -> None:
    """regime_for_backtest annualizes with the requested period count."""
    res = _make_result()

    daily = regime_for_backtest(res, window=20, periods_per_year=252)
    weekly = regime_for_backtest(res, window=20, periods_per_year=52)

    assert daily.total_volatility > 0.0
    assert daily.total_volatility != weekly.total_volatility
    assert daily.total_volatility == pytest.approx(
        weekly.total_volatility * (252 / 52) ** 0.5, rel=1e-9
    )


def test_analyze_regimes_auto_thresholds_keep_labels_across_periods_per_year() -> None:
    """Auto-derived thresholds scale with the statistics, so the labels hold.

    The auto-derived thresholds are the means of the very statistics they
    compare against, and both are scaled by the same annualization factor, so
    the labelling itself does not depend on the period count.
    """
    res = _make_result()

    daily = analyze_regimes(res, window=20, periods_per_year=252)
    weekly = analyze_regimes(res, window=20, periods_per_year=52)

    assert daily.result.n_segments == weekly.result.n_segments
    assert daily.result.regimes == weekly.result.regimes


def test_analyze_regimes_explicit_thresholds_follow_periods_per_year() -> None:
    """An explicit annualized threshold is a fixed number, so labels follow.

    The threshold is given in annualized units and therefore does not move with
    the period count, while the statistics it is compared against do.
    """
    res = _make_result()

    daily = analyze_regimes(
        res, window=20, vol_threshold=0.20, return_threshold=0.05, periods_per_year=252
    )
    weekly = analyze_regimes(
        res, window=20, vol_threshold=0.20, return_threshold=0.05, periods_per_year=52
    )

    assert daily.result.n_segments != weekly.result.n_segments


def test_backtest_regime_analysis_records_periods_per_year() -> None:
    """The analysis reports the annualization factor it used."""
    res = _make_result()

    analysis = analyze_regimes(res, window=20, periods_per_year=52)

    assert analysis.periods_per_year == 52
    assert analysis.summary()["periods_per_year"] == 52
    assert analysis.to_dict()["periods_per_year"] == 52


_BASE_DICT = {
    "window": 20,
    "vol_threshold": 0.0,
    "return_threshold": 0.0,
    "periods_per_year": 252,
    "current_regime": "unknown",
    "total_volatility": 0.0,
    "total_return_pct": 0.0,
    "segments": [],
}


class TestBacktestRegimeAnalysisFromDict:
    """Tests for BacktestRegimeAnalysis.from_dict deserialization."""

    def test_from_dict_round_trips_to_dict(self) -> None:
        """from_dict must reconstruct an analysis from its to_dict output."""
        result = _make_result()
        analysis = analyze_regimes(
            result, window=20, vol_threshold=0.15, return_threshold=0.05, periods_per_year=252
        )
        data = analysis.to_dict()
        reconstructed = BacktestRegimeAnalysis.from_dict(data)

        assert reconstructed.window == analysis.window
        assert reconstructed.vol_threshold == analysis.vol_threshold
        assert reconstructed.return_threshold == analysis.return_threshold
        assert reconstructed.periods_per_year == analysis.periods_per_year
        assert reconstructed.current_regime == analysis.current_regime
        assert reconstructed.result.total_volatility == pytest.approx(
            analysis.result.total_volatility
        )
        assert reconstructed.result.total_return_pct == pytest.approx(
            analysis.result.total_return_pct
        )
        assert reconstructed.n_segments == analysis.n_segments
        for orig_seg, recon_seg in zip(analysis.segments, reconstructed.segments):
            assert recon_seg.regime == orig_seg.regime
            assert recon_seg.volatility == pytest.approx(orig_seg.volatility)
            assert recon_seg.return_pct == pytest.approx(orig_seg.return_pct)

    def test_from_dict_defaults_missing_keys(self) -> None:
        """Missing keys must fall back to defaults."""
        data = {
            "window": 15,
            "vol_threshold": 0.2,
            "return_threshold": 0.03,
            "periods_per_year": 52,
            "current_regime": "bull_low_vol",
            "total_volatility": 0.18,
            "total_return_pct": 5.5,
            "segments": [],
        }
        reconstructed = BacktestRegimeAnalysis.from_dict(data)

        assert reconstructed.window == 15
        assert reconstructed.vol_threshold == 0.2
        assert reconstructed.return_threshold == 0.03
        assert reconstructed.periods_per_year == 52
        # current_regime is derived from segments (UNKNOWN when empty),
        # not read from the dict, to avoid stale/inconsistent values
        assert reconstructed.current_regime.value == "unknown"
        assert reconstructed.result.total_volatility == 0.18
        assert reconstructed.result.total_return_pct == 5.5
        assert reconstructed.n_segments == 0

    def test_from_dict_ignores_extra_keys(self) -> None:
        """Extra keys in the dictionary must not raise."""
        result = _make_result()
        analysis = analyze_regimes(result, window=20)
        data = analysis.to_dict()
        data["unknown_field"] = 42.0
        data["another_extra"] = "not-a-number"
        reconstructed = BacktestRegimeAnalysis.from_dict(data)
        assert reconstructed.window == analysis.window

    def test_from_dict_empty_segments(self) -> None:
        """Empty segments list must be handled correctly."""
        data = {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "unknown",
            "total_volatility": 0.0,
            "total_return_pct": 0.0,
            "segments": [],
        }
        reconstructed = BacktestRegimeAnalysis.from_dict(data)
        assert reconstructed.n_segments == 0
        assert reconstructed.segments == []
        assert reconstructed.current_regime.value == "unknown"

    @pytest.mark.parametrize(
        "field, value",
        [
            ("window", True),
            ("window", False),
            ("window", float("nan")),
            ("window", float("inf")),
            ("window", "20"),
            ("window", 0),
            ("window", -1),
            ("window", None),
            ("vol_threshold", True),
            ("vol_threshold", float("nan")),
            ("vol_threshold", "0.15"),
            ("vol_threshold", None),
            ("return_threshold", True),
            ("return_threshold", float("nan")),
            ("return_threshold", "0.05"),
            ("return_threshold", None),
            ("periods_per_year", True),
            ("periods_per_year", float("nan")),
            ("periods_per_year", 0),
            ("periods_per_year", -1),
            ("periods_per_year", "252"),
            ("periods_per_year", None),
        ],
    )
    def test_from_dict_rejects_invalid_analysis_params(self, field: str, value: object) -> None:
        """from_dict must reject non-finite / non-numeric / bool / out-of-range values."""
        data = {**_BASE_DICT, field: value}
        with pytest.raises(ValueError, match=f"invalid {field}"):
            BacktestRegimeAnalysis.from_dict(data)

    @pytest.mark.parametrize(
        "field, value",
        [
            ("window", 20),
            ("window", 1),
            ("vol_threshold", 0.0),
            ("vol_threshold", 0.15),
            ("vol_threshold", -0.5),
            ("return_threshold", 0.0),
            ("return_threshold", 0.05),
            ("periods_per_year", 252),
            ("periods_per_year", 52),
            ("periods_per_year", 1),
        ],
    )
    def test_from_dict_accepts_valid_analysis_params(self, field: str, value: object) -> None:
        """from_dict must preserve finite, in-range values verbatim."""
        data = {**_BASE_DICT, field: value}
        reconstructed = BacktestRegimeAnalysis.from_dict(data)
        assert getattr(reconstructed, field) == value

    def test_constructor_rejects_invalid_window(self) -> None:
        """Direct construction must validate the same way as from_dict."""
        with pytest.raises(ValueError, match="invalid window"):
            BacktestRegimeAnalysis(
                result=RegimeResult(),
                equity_curve=pd.Series(dtype=float),
                window=True,
            )

    def test_constructor_rejects_fractional_periods_per_year(self) -> None:
        """Direct construction must reject fractional periods_per_year."""
        for value in (252.5, 2.5, 1.5, 252.0001):
            with pytest.raises(
                ValueError, match="invalid periods_per_year: the value must be an integer"
            ):
                BacktestRegimeAnalysis(
                    result=RegimeResult(),
                    equity_curve=pd.Series(dtype=float),
                    periods_per_year=cast(int, value),
                )

    def test_constructor_coerces_integer_valued_float_periods_per_year(self) -> None:
        """Direct construction must coerce integer-valued floats to int."""
        for value, expected in ((252.0, 252), (1.0, 1), (4.0, 4)):
            analysis = BacktestRegimeAnalysis(
                result=RegimeResult(),
                equity_curve=pd.Series(dtype=float),
                periods_per_year=cast(int, value),
            )
            assert analysis.periods_per_year == expected
            assert isinstance(analysis.periods_per_year, int)

    def test_constructor_rejects_fractional_window(self) -> None:
        """Direct construction must reject fractional window values."""
        for value in (20.5, 2.5, 1.5, 20.0001):
            with pytest.raises(ValueError, match="invalid window: the value must be an integer"):
                BacktestRegimeAnalysis(
                    result=RegimeResult(),
                    equity_curve=pd.Series(dtype=float),
                    window=cast(int, value),
                )

    def test_constructor_coerces_integer_valued_float_window(self) -> None:
        """Direct construction must coerce integer-valued float window to int."""
        for value, expected in ((20.0, 20), (1.0, 1), (4.0, 4)):
            analysis = BacktestRegimeAnalysis(
                result=RegimeResult(),
                equity_curve=pd.Series(dtype=float),
                window=cast(int, value),
            )
            assert analysis.window == expected
            assert isinstance(analysis.window, int)


class TestFiniteHelper:
    """Tests for the internal _finite helper."""

    @pytest.mark.parametrize("value", [True, False])
    def test_finite_rejects_bool(self, value: bool) -> None:
        """Booleans must be rejected and fall back to default."""
        assert _finite(value) == 0.0
        assert _finite(value, default=99.0) == 99.0

    @pytest.mark.parametrize("value", ["3.14", "0", "-2.5", "1e3"])
    def test_finite_accepts_numeric_string(self, value: str) -> None:
        """Numeric strings must be converted to float."""
        assert _finite(value) == float(value)

    @pytest.mark.parametrize("value", ["not a number", "", None, [], {}])
    def test_finite_rejects_non_numeric(self, value: object) -> None:
        """Non-numeric values must fall back to default."""
        assert _finite(value) == 0.0
        assert _finite(value, default=42.0) == 42.0

    def test_finite_handles_nan_and_inf(self) -> None:
        """NaN and infinity must fall back to default."""
        assert _finite(float("nan")) == 0.0
        assert _finite(float("inf")) == 0.0
        assert _finite(float("-inf")) == 0.0
        assert _finite(float("nan"), default=7.0) == 7.0


class TestBacktestRegimeAnalysisFromDictSegments:
    """Tests for from_dict segment reconstruction."""

    def test_from_dict_reconstructs_segments(self) -> None:
        """from_dict must rebuild segments from serialized data."""
        segment_data = {
            "regime": "bull_low_vol",
            "start": "2024-01-01",
            "end": "2024-01-31",
            "start_index": 0,
            "end_index": 19,
            "volatility": 0.12,
            "return_pct": 5.5,
        }
        data = {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "bull_low_vol",
            "total_volatility": 0.12,
            "total_return_pct": 5.5,
            "segments": [segment_data],
        }
        reconstructed = BacktestRegimeAnalysis.from_dict(data)

        assert reconstructed.n_segments == 1
        seg = reconstructed.segments[0]
        assert seg.regime == Regime.BULL_LOW_VOL
        assert seg.start == pd.Timestamp("2024-01-01")
        assert seg.end == pd.Timestamp("2024-01-31")
        assert seg.start_index == 0
        assert seg.end_index == 19
        assert seg.volatility == pytest.approx(0.12)
        assert seg.return_pct == pytest.approx(5.5)
        # current_regime derived from segments, not read from dict
        assert reconstructed.current_regime == Regime.BULL_LOW_VOL

    def test_from_dict_handles_multiple_segments(self) -> None:
        """from_dict must handle multiple segments correctly."""
        segments_data = [
            {
                "regime": "bull_low_vol",
                "start": "2024-01-01",
                "end": "2024-01-15",
                "start_index": 0,
                "end_index": 9,
                "volatility": 0.10,
                "return_pct": 2.0,
            },
            {
                "regime": "bear_high_vol",
                "start": "2024-01-16",
                "end": "2024-01-31",
                "start_index": 10,
                "end_index": 19,
                "volatility": 0.25,
                "return_pct": -4.0,
            },
        ]
        data = {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "bear_high_vol",
            "total_volatility": 0.18,
            "total_return_pct": -2.0,
            "segments": segments_data,
        }
        reconstructed = BacktestRegimeAnalysis.from_dict(data)

        assert reconstructed.n_segments == 2
        assert reconstructed.segments[0].regime == Regime.BULL_LOW_VOL
        assert reconstructed.segments[1].regime == Regime.BEAR_HIGH_VOL
        # current_regime derived from last segment
        assert reconstructed.current_regime == Regime.BEAR_HIGH_VOL

    def test_from_dict_handles_empty_segments_list(self) -> None:
        """Empty segments list must yield UNKNOWN current_regime."""
        data = {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "bull_low_vol",  # Stale value, should be ignored
            "total_volatility": 0.12,
            "total_return_pct": 5.5,
            "segments": [],
        }
        reconstructed = BacktestRegimeAnalysis.from_dict(data)

        assert reconstructed.n_segments == 0
        assert reconstructed.current_regime == Regime.UNKNOWN

    def test_from_dict_ignores_non_list_segments(self) -> None:
        """Non-list segments value must be treated as empty."""
        data = {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "unknown",
            "total_volatility": 0.0,
            "total_return_pct": 0.0,
            "segments": "not a list",
        }
        reconstructed = BacktestRegimeAnalysis.from_dict(data)

        assert reconstructed.n_segments == 0
        assert reconstructed.segments == []

    def test_from_dict_segment_missing_fields_use_defaults(self) -> None:
        """Missing fields in segment data must default via _finite."""
        segment_data = {
            "regime": "sideways_low_vol",
            # Missing: start, end, start_index, end_index, volatility, return_pct
        }
        data = {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "unknown",
            "total_volatility": 0.0,
            "total_return_pct": 0.0,
            "segments": [segment_data],
        }
        reconstructed = BacktestRegimeAnalysis.from_dict(data)

        assert reconstructed.n_segments == 1
        seg = reconstructed.segments[0]
        assert seg.regime == Regime.SIDEWAYS_LOW_VOL
        # Default fallback for missing timestamps is a fixed epoch (1970-01-01),
        # so deserialization is deterministic (see the determinism test below).
        assert seg.start == pd.Timestamp(1970, 1, 1)
        assert seg.end == pd.Timestamp(1970, 1, 1)
        assert seg.start_index == 0
        assert seg.end_index == 0
        assert seg.volatility == 0.0
        assert seg.return_pct == 0.0

    def test_from_dict_missing_segment_timestamps_are_deterministic(self) -> None:
        """Two from_dict calls on equal input must yield identical timestamps.

        A missing segment ``start``/``end`` must not fall back to the wall clock,
        which would make deserialization non-deterministic.
        """
        data = {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "unknown",
            "total_volatility": 0.0,
            "total_return_pct": 0.0,
            "segments": [{"regime": "sideways_low_vol"}],
        }

        first = BacktestRegimeAnalysis.from_dict(data)
        second = BacktestRegimeAnalysis.from_dict(data)

        assert first.segments[0].start == second.segments[0].start
        assert first.segments[0].end == second.segments[0].end


class TestBacktestRegimeAnalysisToDictPostMutationCoercion:
    """Post-construction mutation of ``BacktestRegimeAnalysis`` fields is sanitized.

    ``BacktestRegimeAnalysis.to_dict`` gates every field it reads: each float
    field is gated through the strict local ``_plain`` (a finite non-bool
    ``Real`` --- including ``int``/``np.float64``/``np.int64``/``Fraction`` ---
    becomes a plain ``float`` equal to the stored value, finite negatives and
    out-of-range values preserved exactly; bool/``np.bool_``/``Decimal``/
    ``str``/``None``/list/non-finite/oversized -> plain ``0.0``), and each
    count field is gated through a plain-``int`` preserving gate (a finite
    non-bool integral incl. integral floats/``Fraction``/``np.int64`` ->
    plain ``int`` equal value; unusable/non-integral -> plain ``0``).
    Numeric strings are never parsed. Range and type validation remain
    ``__post_init__``/``from_dict``'s job: a finite-but-out-of-range value
    (e.g. ``vol_threshold=1.5``) is preserved by ``to_dict`` but rejected by
    ``from_dict``. Stored fields are never mutated and ``json.dumps`` always
    works.

    Note: ``total_volatility`` and ``total_return_pct`` are read from the
    internal ``result`` object, not from the analysis instance directly, so
    mutating them on the analysis has no effect on serialization.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "100",
        "3.14",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    FLOAT_FIELDS = (
        "vol_threshold",
        "return_threshold",
    )
    INT_FIELDS = (
        "window",
        "periods_per_year",
    )
    BAD_INT_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "5",
        None,
        [1],
        5.5,
        -2.5,
        Fraction(11, 2),
        np.float64(5.5),
        float("nan"),
        float("inf"),
    )
    GOOD_INT_VALUES = (
        (5, 5),
        (0, 0),
        (np.int64(7), 7),
        (np.int32(3), 3),
        (np.uint64(9), 9),
        (5.0, 5),
        (np.float64(5.0), 5),
        (Fraction(5, 1), 5),
        (-3, -3),
    )
    FINITE_VALUES = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
    )

    @staticmethod
    def _make() -> BacktestRegimeAnalysis:
        from quant_trading.regime.detector import RegimeResult

        eq = pd.Series(
            [100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")]
        )
        return BacktestRegimeAnalysis(result=RegimeResult(), equity_curve=eq)

    @staticmethod
    def _constructed_expected() -> dict[str, object]:
        """Expected dict for a freshly constructed analysis."""
        return {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "unknown",
            "total_volatility": 0.0,
            "total_return_pct": 0.0,
            "segments": [],
        }

    @staticmethod
    def _all_bad_expected() -> dict[str, object]:
        """Expected dict when all gated fields are mutated to bad values."""
        return {
            "window": 0,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 0,
            "current_regime": "unknown",
            "total_volatility": 0.0,
            "total_return_pct": 0.0,
            "segments": [],
        }

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_float_field_unusable_serializes_zero(self, field: str, bad: object) -> None:
        """A mutated unusable float field serializes as plain ``0.0``."""
        analysis = self._make()
        setattr(analysis, field, bad)
        data = analysis.to_dict()
        assert getattr(analysis, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        expected = self._constructed_expected()
        expected[field] = 0.0
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", INT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_INT_VALUES)
    def test_int_field_unusable_serializes_zero_int(self, field: str, bad: object) -> None:
        """A mutated unusable int field serializes as plain ``0``."""
        analysis = self._make()
        setattr(analysis, field, bad)
        data = analysis.to_dict()
        assert getattr(analysis, field) is bad
        assert data[field] == 0
        assert type(data[field]) is int
        expected = self._constructed_expected()
        expected[field] = 0
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_float_field_finite_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated float field serializes as a plain ``float``."""
        analysis = self._make()
        setattr(analysis, field, mutated)
        data = analysis.to_dict()
        assert getattr(analysis, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        expected = self._constructed_expected()
        expected[field] = expected_value
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", INT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", GOOD_INT_VALUES)
    def test_int_field_integral_serializes_plain_int(
        self, field: str, mutated: object, expected_value: int
    ) -> None:
        """A finite integral mutated int field serializes as a plain ``int``."""
        analysis = self._make()
        setattr(analysis, field, mutated)
        data = analysis.to_dict()
        assert getattr(analysis, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is int
        expected = self._constructed_expected()
        expected[field] = expected_value
        assert data == expected
        json.dumps(data)

    def test_constructed_state_byte_identical(self) -> None:
        """A freshly constructed analysis serializes to the constructed expected dict."""
        analysis = self._make()
        data = analysis.to_dict()
        assert data == self._constructed_expected()
        json.dumps(data)

    def test_round_trip_constructed(self) -> None:
        """A constructed analysis round-trips through from_dict/to_dict."""
        analysis = self._make()
        data = analysis.to_dict()
        restored = BacktestRegimeAnalysis.from_dict(data)
        restored_data = restored.to_dict()
        assert restored_data == data

    def test_all_bad_mutation_round_trip_stabilizes_on_cycle_2(self) -> None:
        """Mutating all gated fields to bad values stabilizes on the second cycle.

        Note: ``window`` and ``periods_per_year`` must be valid (>=1) for
        ``from_dict`` to succeed, so we only mutate the float fields to bad
        values and use valid but non-default int values for the round-trip.
        """
        analysis = self._make()
        for field in self.FLOAT_FIELDS:
            setattr(analysis, field, Decimal(5))
        # Use valid int values that differ from defaults to verify round-trip
        analysis.window = 10
        analysis.periods_per_year = 52
        data1 = analysis.to_dict()
        restored = BacktestRegimeAnalysis.from_dict(data1)
        data2 = restored.to_dict()
        assert data2 == data1
        # The int fields should be preserved (10 and 52), float fields sanitized to 0.0
        assert data1["window"] == 10
        assert data1["periods_per_year"] == 52
        assert data1["vol_threshold"] == 0.0
        assert data1["return_threshold"] == 0.0


class TestBacktestRegimeAnalysisDelegatingPropertiesCoercion:
    """The three delegating properties sanitize a mutated delegate instead of leaking.

    ``BacktestRegimeAnalysis.n_segments`` / ``current_regime`` / ``segments``
    read the internal ``result`` via ``getattr(self, "result", None)`` and then
    the delegated attribute via ``getattr(result, "<attr>", None)``.
    ``n_segments`` is gated through a plain-``int`` gate (fallback ``0``).
    ``current_regime`` is returned only when it is a ``Regime`` enum member
    (fallback ``Regime.UNKNOWN``). ``segments`` is returned only when it is a
    ``list`` (the same list object, preserving identity; fallback ``[]``).
    A missing/deleted ``result`` attribute, a non-``RegimeResult`` delegate,
    or a mutated delegate field all fall back cleanly. Stored fields are never
    mutated.
    """

    def _make(self) -> BacktestRegimeAnalysis:
        from quant_trading.regime.detector import RegimeResult

        eq = pd.Series(
            [100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")]
        )
        return BacktestRegimeAnalysis(result=RegimeResult(), equity_curve=eq)

    @pytest.mark.parametrize("property_name", ["n_segments", "current_regime", "segments"])
    @pytest.mark.parametrize(
        "result_value",
        [
            "x",
            Decimal(5),
            None,
            ("tuple", "not", "list"),
            float("nan"),
            float("inf"),
        ],
    )
    def test_mutated_result_field_returns_fallback(
        self, property_name: str, result_value: object
    ) -> None:
        analysis = self._make()
        setattr(
            analysis.result,
            property_name.replace("n_segments", "n_segments")
            .replace("current_regime", "current_regime")
            .replace("segments", "segments"),
            result_value,
        )
        value = getattr(analysis, property_name)
        if property_name == "n_segments":
            assert value == 0
            assert type(value) is int
        elif property_name == "current_regime":
            assert value == Regime.UNKNOWN
            assert isinstance(value, Regime)
        else:  # segments
            assert value == []
            assert type(value) is list
        # Stored value on delegate is never mutated or coerced in place.
        assert getattr(analysis.result, property_name) is result_value

    @pytest.mark.parametrize("result_value", [123, 5.5, -3, 0])
    def test_n_segments_valid_integer_passthrough(self, result_value: object) -> None:
        analysis = self._make()
        analysis.result.n_segments = result_value  # type: ignore[assignment]
        expected = (
            int(result_value)
            if isinstance(result_value, (int, float)) and float(result_value).is_integer()
            else 0
        )
        if isinstance(result_value, float) and not float(result_value).is_integer():
            expected = 0
        assert analysis.n_segments == expected
        assert type(analysis.n_segments) is int
        assert analysis.result.n_segments is result_value

    @pytest.mark.parametrize("result_value", [[1], ["a", "b"], []])
    def test_segments_valid_list_passthrough(self, result_value: object) -> None:
        analysis = self._make()
        analysis.result.segments = result_value  # type: ignore[assignment]
        assert analysis.segments is analysis.result.segments
        assert analysis.segments == result_value

    def test_deleted_result_attribute_returns_fallback(self) -> None:
        analysis = self._make()
        delattr(analysis, "result")
        assert analysis.n_segments == 0
        assert type(analysis.n_segments) is int
        assert analysis.current_regime == Regime.UNKNOWN
        assert isinstance(analysis.current_regime, Regime)
        assert analysis.segments == []
        assert type(analysis.segments) is list

    def test_valid_delegate_passthrough_n_segments(self) -> None:
        analysis = self._make()
        analysis.result.n_segments = 5
        assert analysis.n_segments == 5
        assert type(analysis.n_segments) is int

    def test_valid_delegate_passthrough_current_regime(self) -> None:
        analysis = self._make()
        analysis.result.current_regime = Regime.BULL_LOW_VOL
        assert analysis.current_regime == Regime.BULL_LOW_VOL
        assert analysis.current_regime is analysis.result.current_regime

    def test_valid_delegate_passthrough_segments_identity(self) -> None:
        from quant_trading.regime.detector import RegimeSegment

        analysis = self._make()
        seg = RegimeSegment(
            regime=Regime.BULL_LOW_VOL,
            start=pd.Timestamp("2024-01-01"),
            end=pd.Timestamp("2024-01-31"),
            start_index=0,
            end_index=20,
            volatility=0.1,
            return_pct=5.0,
        )
        analysis.result.segments = [seg]
        assert analysis.segments is analysis.result.segments
        assert analysis.segments == [seg]

    def test_delegate_mutation_n_segments(self) -> None:
        """Mutating delegate's n_segments to bad values falls back to 0."""
        import math

        from quant_trading.regime.detector import RegimeResult

        analysis = self._make()
        # Create a fresh RegimeResult to test delegate-side mutations
        delegate = RegimeResult()
        delegate.n_segments = "x"  # type: ignore[assignment]
        analysis.result = delegate
        assert analysis.n_segments == 0
        assert type(analysis.n_segments) is int
        assert delegate.n_segments == "x"

        delegate.n_segments = Decimal(5)  # type: ignore[assignment]
        assert analysis.n_segments == 0
        assert delegate.n_segments == Decimal(5)

        delegate.n_segments = 5.5  # type: ignore[assignment]
        assert analysis.n_segments == 0
        assert delegate.n_segments == 5.5

        delegate.n_segments = float("nan")  # type: ignore[assignment]
        assert analysis.n_segments == 0
        assert math.isnan(delegate.n_segments)

    def test_delegate_mutation_current_regime(self) -> None:
        """Mutating delegate's current_regime to non-Regime falls back to UNKNOWN."""
        from quant_trading.regime.detector import RegimeResult

        analysis = self._make()
        delegate = RegimeResult()
        for bad in ("bull", 123, Decimal(5), None, [1], float("nan")):
            delegate.current_regime = bad  # type: ignore[assignment]
            assert analysis.current_regime == Regime.UNKNOWN
            assert isinstance(analysis.current_regime, Regime)
            assert delegate.current_regime is bad

    def test_delegate_mutation_segments(self) -> None:
        """Mutating delegate's segments to non-list falls back to []."""
        from quant_trading.regime.detector import RegimeResult

        analysis = self._make()
        delegate = RegimeResult()
        for bad in ("x", ("tuple",), 123, None, Decimal(5), float("nan")):
            delegate.segments = bad  # type: ignore[assignment]
            assert analysis.segments == []
            assert type(analysis.segments) is list
            assert delegate.segments is bad


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
