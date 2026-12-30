"""Tests for SuperTrendStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import SuperTrendStrategy


def create_st_data(
    symbol: str,
    closes: list[float],
) -> pd.DataFrame:
    """Create deterministic OHLC data for SuperTrend tests.

    ``high`` and ``low`` are derived from ``close`` (``close + 1.0`` /
    ``close - 1.0``) so the true range is a clean constant 2.0 and ATR is
    deterministic.
    """
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "close": closes,
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
        },
        index=dates,
    )


class TestSuperTrendStrategy:
    """Tests for SuperTrendStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0, name="Test_ST")
        assert strategy.name == "Test_ST"
        assert strategy.period == 10
        assert strategy.multiplier == 3.0
        assert strategy.parameters == {"period": 10, "multiplier": 3.0}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = SuperTrendStrategy()
        assert strategy.period == 10
        assert strategy.multiplier == 3.0
        assert strategy.name == "SuperTrend"
        assert strategy.parameters == {"period": 10, "multiplier": 3.0}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive period and multiplier."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            SuperTrendStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            SuperTrendStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=0)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=-2.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                SuperTrendStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                SuperTrendStrategy(multiplier=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid period and multiplier values are accepted."""
        strategy = SuperTrendStrategy(period=14, multiplier=2.5)
        assert strategy.period == 14
        assert strategy.multiplier == 2.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=5 requires at least 7 bars; 6 is insufficient.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        data = {"AAPL": create_st_data("AAPL", [100.0] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a bullish trend reversal (buy)."""
        # Downtrend then a spike up -> trend flips bearish to bullish on the last bar.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bullish"
        assert signal.metadata["trend"] == "bullish"
        assert signal.metadata["supertrend"] == pytest.approx(95.4)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a bearish trend reversal (sell)."""
        # Uptrend then a crash down -> trend flips bullish to bearish on the last bar.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(80.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bearish"
        assert signal.metadata["trend"] == "bearish"
        assert signal.metadata["supertrend"] == pytest.approx(91.6)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no trend reversal occurs."""
        # Steady uptrend flips to bullish mid-series but ends bullish, so no reversal.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0 + i * 0.5 for i in range(20)]
        data = {"AAPL": create_st_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        data = {"AAPL": create_st_data("AAPL", [100.0] * 15)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes_buy = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        closes_sell = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        data = {
            "AAPL": create_st_data("AAPL", closes_buy),
            "MSFT": create_st_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0] * 11 + [float("nan")]
        data = {"AAPL": create_st_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN ATR/supertrend)."""
        # A NaN inside the lookback window makes ATR/supertrend NaN at the last bar.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 100.0, float("nan"), 100.0, 100.0, 100.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_supertrend_up(self) -> None:
        """Test supertrend line is below price (bullish support) after a reversal."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        df = create_st_data("AAPL", closes)
        supertrend, trend = strategy._calculate_supertrend(df)
        assert int(trend.iloc[-1]) == 1
        assert float(supertrend.iloc[-1]) == pytest.approx(95.4)
        assert float(supertrend.iloc[-1]) < float(df["close"].iloc[-1])

    def test_calculate_supertrend_down(self) -> None:
        """Test supertrend line is above price (bearish resistance) after a reversal."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        df = create_st_data("AAPL", closes)
        supertrend, trend = strategy._calculate_supertrend(df)
        assert int(trend.iloc[-1]) == -1
        assert float(supertrend.iloc[-1]) == pytest.approx(91.6)
        assert float(supertrend.iloc[-1]) > float(df["close"].iloc[-1])

    def test_calculate_supertrend_flat(self) -> None:
        """Test supertrend line stays above price on flat data (bearish resistance)."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        df = create_st_data("AAPL", [100.0] * 15)
        supertrend, trend = strategy._calculate_supertrend(df)
        assert int(trend.iloc[-1]) == -1
        assert float(supertrend.iloc[-1]) == pytest.approx(104.0)
        assert float(supertrend.iloc[-1]) > float(df["close"].iloc[-1])

    def test_calculate_supertrend_duplicate_timestamps(self) -> None:
        """Duplicate timestamps are normalized (last observation kept)."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0 + i * 0.5 for i in range(30)]
        frame = create_st_data("AAPL", closes)
        atr = strategy._calculate_atr(frame, strategy.period)
        pos: int = int(frame.index.get_indexer(pd.Index([atr.first_valid_index()]))[0])
        duplicated: pd.DataFrame = pd.concat(
            [frame.iloc[: pos + 1], frame.iloc[pos : pos + 1], frame.iloc[pos + 1 :]]
        )
        supertrend, trend = strategy._calculate_supertrend(duplicated)
        expected_supertrend, expected_trend = strategy._calculate_supertrend(frame)
        pd.testing.assert_series_equal(supertrend, expected_supertrend, check_freq=False)
        pd.testing.assert_series_equal(trend, expected_trend, check_freq=False)

    def test_generate_signals_duplicate_timestamps(self) -> None:
        """Duplicate timestamps no longer raise and match deduplicated output."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0 + i * 0.5 for i in range(30)]
        frame = create_st_data("AAPL", closes)
        atr = strategy._calculate_atr(frame, strategy.period)
        pos: int = int(frame.index.get_indexer(pd.Index([atr.first_valid_index()]))[0])
        duplicated: pd.DataFrame = pd.concat(
            [frame.iloc[: pos + 1], frame.iloc[pos : pos + 1], frame.iloc[pos + 1 :]]
        )
        expected = strategy.generate_signals({"AAPL": frame})
        actual = strategy.generate_signals({"AAPL": duplicated})
        assert len(actual) == len(expected)
        for got, want in zip(actual, expected):
            assert got == want

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 3.0) parameters."""
        # 21 bars is above min_required = period + 2 = 12; steady trend -> no signal.
        strategy = SuperTrendStrategy()
        closes = [100.0 + i * 0.5 for i in range(21)]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when a required column is missing."""
        # SuperTrend reads ``close``/``high``/``low``; a missing column raises KeyError.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


class _ReferenceSuperTrendStrategy(SuperTrendStrategy):
    """Strategy that uses the pre-optimization loop implementation as an oracle."""

    def _calculate_supertrend(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        return _reference_supertrend(self, df)


def _reference_supertrend(
    strategy: SuperTrendStrategy, df: pd.DataFrame
) -> tuple[pd.Series, pd.Series]:
    """Compute SuperTrend with the original per-element pandas loop.

    This is the pre-optimization implementation, kept as an equivalence oracle
    for the vectorized-array rewrite of :meth:`SuperTrendStrategy._calculate_supertrend`.
    """
    df = df[~df.index.duplicated(keep="last")]
    atr = strategy._calculate_atr(df, strategy.period)
    hl2 = (df["high"] + df["low"]) / 2

    basic_upper = hl2 + strategy.multiplier * atr
    basic_lower = hl2 - strategy.multiplier * atr

    final_upper = basic_upper.copy()
    final_lower = basic_lower.copy()
    supertrend = pd.Series(index=df.index, dtype=float)
    trend = pd.Series(index=df.index, dtype=int)

    valid_idx = atr.first_valid_index()
    if valid_idx is None:
        trend.iloc[:] = -1
        return supertrend, trend

    start_i = df.index.get_loc(valid_idx)
    assert isinstance(start_i, int)

    for i in range(start_i):
        trend.iloc[i] = -1

    i = start_i
    final_upper.iloc[i] = basic_upper.iloc[i]
    final_lower.iloc[i] = basic_lower.iloc[i]
    supertrend.iloc[i] = final_upper.iloc[i]
    trend.iloc[i] = -1

    for i in range(start_i + 1, len(df)):
        close = df["close"].iloc[i]
        prev_close = df["close"].iloc[i - 1]
        prev_final_upper = final_upper.iloc[i - 1]
        prev_final_lower = final_lower.iloc[i - 1]
        prev_trend = trend.iloc[i - 1]

        if basic_upper.iloc[i] < prev_final_upper or prev_close > prev_final_upper:
            final_upper.iloc[i] = basic_upper.iloc[i]
        else:
            final_upper.iloc[i] = prev_final_upper

        if basic_lower.iloc[i] > prev_final_lower or prev_close < prev_final_lower:
            final_lower.iloc[i] = basic_lower.iloc[i]
        else:
            final_lower.iloc[i] = prev_final_lower

        if prev_trend == -1 and close > prev_final_upper:
            trend.iloc[i] = 1
            supertrend.iloc[i] = final_lower.iloc[i]
        elif prev_trend == 1 and close < prev_final_lower:
            trend.iloc[i] = -1
            supertrend.iloc[i] = final_upper.iloc[i]
        elif prev_trend == 1:
            trend.iloc[i] = 1
            supertrend.iloc[i] = final_lower.iloc[i]
        else:
            trend.iloc[i] = -1
            supertrend.iloc[i] = final_upper.iloc[i]

    return supertrend, trend


def _frame(
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    index: pd.DatetimeIndex | None = None,
    duplicate_at: int | None = None,
) -> pd.DataFrame:
    n = len(closes)
    if index is None:
        index = pd.date_range("2020-01-01", periods=n, freq="D")
    df = pd.DataFrame(
        {
            "close": closes,
            "high": highs if highs is not None else [c + 1.0 for c in closes],
            "low": lows if lows is not None else [c - 1.0 for c in closes],
        },
        index=index,
    )
    if duplicate_at is not None:
        df = pd.concat([df, df.iloc[[duplicate_at]]])
    return df  # type: ignore[no-any-return]


def _deterministic_frames() -> dict[str, pd.DataFrame]:
    frames: dict[str, pd.DataFrame] = {
        "flat": _frame([100.0] * 40),
        "uptrend": _frame([100.0 + i * 0.7 for i in range(60)]),
        "downtrend": _frame([100.0 - i * 0.7 for i in range(60)]),
        "zigzag": _frame([100.0 + (20.0 if i % 2 == 0 else -20.0) for i in range(80)]),
        "spiky": _frame(
            [100.0 + (100.0 if i % 17 == 0 else -80.0 if i % 23 == 0 else 0.0) for i in range(80)]
        ),
        "nan_low": _frame([100.0] * 40, lows=[100.0 if i != 20 else 0.0 for i in range(40)]),
        "nan_high_mid": _frame([100.0] * 40, highs=[100.0 if i != 30 else 0.0 for i in range(40)]),
        "nan_close_last": _frame([100.0] * 39 + [float("nan")]),
        "duplicate": _frame([100.0 + i * 0.3 for i in range(50)], duplicate_at=25),
        "int": _frame([100 + i for i in range(40)]).astype("int64"),
        "float32": _frame([100.0 + i * 0.3 for i in range(40)]).astype("float32"),
        "all_nan": _frame([float("nan")] * 30),
        "short": _frame([100.0] * 5),
        "one": _frame([100.0] * 1),
        "empty": _frame([], index=pd.DatetimeIndex([])),
        "single_duplicate": _frame([100.0] * 1, duplicate_at=0),
    }
    base = _frame([100.0 + i * 0.5 for i in range(50)])
    rng = np.random.default_rng(123)
    frames["shuffled"] = base.iloc[rng.permutation(len(base))]
    conflicting = _frame([100.0 + i * 0.5 for i in range(40)])
    conflicting = pd.concat(
        [conflicting, conflicting.iloc[[10]].assign(close=999.0, high=1000.0, low=998.0)]
    )
    frames["conflicting_duplicates"] = conflicting
    return frames


def _random_frames() -> dict[str, pd.DataFrame]:
    frames: dict[str, pd.DataFrame] = {}
    rng = np.random.default_rng(2024)
    for i in range(8):
        n = int(rng.integers(15, 120))
        close = 100.0 + np.cumsum(rng.normal(0.0, 5.0, n))
        df = pd.DataFrame(
            {
                "open": close,
                "high": close + rng.uniform(0.0, 5.0, n),
                "low": close - rng.uniform(0.0, 5.0, n),
                "close": close,
                "volume": rng.uniform(1_000.0, 1_000_000.0, n),
            },
            index=pd.date_range("2020-01-01", periods=n, freq="D"),
        )
        for _ in range(int(rng.integers(0, 4))):
            df.iloc[int(rng.integers(0, n)), int(rng.integers(0, 5))] = np.nan
        if i % 3 == 0:
            df = pd.concat([df, df.iloc[[int(rng.integers(0, n))]]])
        if i % 4 == 0:
            df = df.iloc[rng.permutation(n)]
        frames[f"random_{i}"] = df
    return frames


class TestSuperTrendVectorizedEquivalence:
    """The optimized array-based implementation must match the loop exactly."""

    @pytest.mark.parametrize(
        "period,multiplier",
        [(1, 1.0), (2, 2.0), (3, 1.5), (5, 3.0), (10, 2.5), (14, 1.5)],
    )
    def test_matches_reference_on_all_frames(self, period: int, multiplier: float) -> None:
        strategy = SuperTrendStrategy(period=period, multiplier=multiplier)
        reference = _ReferenceSuperTrendStrategy(period=period, multiplier=multiplier)
        frames = {**_deterministic_frames(), **_random_frames()}
        for name, df in frames.items():
            got_st, got_tr = strategy._calculate_supertrend(df)
            want_st, want_tr = reference._calculate_supertrend(df)
            pd.testing.assert_series_equal(got_st, want_st, check_names=False)
            pd.testing.assert_series_equal(got_tr, want_tr, check_names=False)
            assert strategy.generate_signals({"AAPL": df}) == reference.generate_signals(
                {"AAPL": df}
            ), name


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
