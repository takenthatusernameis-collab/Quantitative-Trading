"""Tests for CCIStrategy."""

from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import CCIStrategy


def create_cci_data(
    symbol: str, closes: list[float], high_mult: float = 1.01, low_mult: float = 0.99
) -> pd.DataFrame:
    """Create deterministic OHLC data for CCI tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    frame = pd.DataFrame(
        {
            "high": [c * high_mult for c in closes],
            "low": [c * low_mult for c in closes],
            "close": closes,
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestCCIStrategy:
    """Tests for CCIStrategy."""

    def test_initialization(self) -> None:
        strategy = CCIStrategy(period=5, threshold=50.0, name="Test_CCI")
        assert strategy.name == "Test_CCI"
        assert strategy.period == 5
        assert strategy.threshold == 50.0
        assert strategy.parameters == {"period": 5, "threshold": 50.0}

    def test_defaults(self) -> None:
        strategy = CCIStrategy()
        assert strategy.period == 20
        assert strategy.threshold == 100.0
        assert strategy.name == "CCI"
        assert strategy.parameters == {"period": 20, "threshold": 100.0}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            CCIStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            CCIStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid threshold: the value must be positive"):
            CCIStrategy(threshold=0)
        with pytest.raises(ValueError, match="invalid threshold: the value must be positive"):
            CCIStrategy(threshold=-1.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                CCIStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "100", None, float("nan"), float("inf"), float("-inf"), 0, -1.0):
            with pytest.raises((TypeError, ValueError)):
                CCIStrategy(threshold=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        strategy = CCIStrategy(period=5, threshold=50.0)
        assert strategy.period == 5
        assert strategy.threshold == 50.0
        strategy = CCIStrategy(period=20, threshold=200.0)
        assert strategy.period == 20
        assert strategy.threshold == 200.0

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        data = {"AAPL": create_cci_data("AAPL", [100.0] * 4)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [200.0]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(200.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.6666666666666669)
        assert signal.metadata["signal_type"] == "bullish"
        assert signal.metadata["cci"] == pytest.approx(166.66666666666669)
        assert signal.metadata["period"] == 5
        assert signal.metadata["threshold"] == 100.0

    def test_generate_signals_sell(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [10.0]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(10.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.6666666666666665)
        assert signal.metadata["signal_type"] == "bearish"
        assert signal.metadata["cci"] == pytest.approx(-166.66666666666666)
        assert signal.metadata["period"] == 5
        assert signal.metadata["threshold"] == 100.0

    def test_generate_signals_no_signal(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 12
        data = {"AAPL": create_cci_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        data = {
            "AAPL": create_cci_data("AAPL", [100.0] * 6 + [200.0]),
            "MSFT": create_cci_data("MSFT", [100.0] * 6 + [10.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [float("nan")]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_bounded(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [200.0]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = CCIStrategy()
        closes = [100.0] * 25
        data = {"AAPL": create_cci_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_column_raises(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        df = pd.DataFrame(
            {"close": [100.0] * 10}, index=pd.date_range("2023-01-01", periods=10, freq="D")
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


class TestCCIVectorizedEquivalence:
    """The vectorized rolling MAD must match the per-window reference exactly."""

    @staticmethod
    def _reference_cci(
        high: pd.Series,
        low: pd.Series,
        close: pd.Series,
        period: int,
    ) -> pd.Series:
        typical = (high + low + close) / 3.0
        sma = typical.rolling(window=period).mean()
        mean_dev = typical.rolling(window=period).apply(
            lambda x: (np.abs(x - x.mean())).mean(), raw=True
        )
        return (typical - sma) / (0.015 * mean_dev)

    @pytest.mark.parametrize("period", [2, 3, 5, 10, 14, 20, 50, 200])
    def test_matches_reference_bit_exactly(self, period: int) -> None:
        rng = np.random.default_rng(period)
        closes = 100.0 + np.cumsum(rng.standard_normal(400))
        high = pd.Series(closes * 1.01)
        low = pd.Series(closes * 0.99)
        close = pd.Series(closes)

        actual = CCIStrategy(period=period)._calculate_cci(high, low, close)
        expected = self._reference_cci(high, low, close, period)

        pd.testing.assert_series_equal(actual, expected, check_exact=True)

    def test_matches_reference_with_nan_and_constant_windows(self) -> None:
        closes = pd.Series(
            [100.0, 100.0, 100.0, 100.0, 101.0, 102.0, float("nan"), 104.0, 105.0, 106.0]
        )
        high = closes * 1.01
        low = closes * 0.99

        for period in (1, 2, 5, 10):
            strategy = CCIStrategy(period=period)
            actual = strategy._calculate_cci(high, low, closes)
            expected = self._reference_cci(high, low, closes, period)
            pd.testing.assert_series_equal(actual, expected, check_exact=True)

    def test_preserves_input_series_name(self) -> None:
        rng = np.random.default_rng(11)
        closes = 100.0 + np.cumsum(rng.standard_normal(120))
        high = pd.Series(closes * 1.01, name="price")
        low = pd.Series(closes * 0.99, name="price")
        close = pd.Series(closes, name="price")

        actual = CCIStrategy(period=14)._calculate_cci(high, low, close)
        expected = self._reference_cci(high, low, close, 14)
        pd.testing.assert_series_equal(actual, expected, check_exact=True)

        short = pd.Series([1.0, 2.0, 3.0], name="price")
        assert CCIStrategy(period=10)._rolling_mean_absolute_deviation(short, 10).name == "price"

    @pytest.mark.parametrize(
        "values",
        [
            pd.Series([1, 2, pd.NA, 4, 5], dtype="Int64"),
            pd.Series([1.0, 2.0, pd.NA, 4.0, 5.0], dtype="Float64"),
            pd.Series([1, 2, None, 4, 5], dtype=object),
            pd.Series([], dtype=float),
            pd.Series([3.0]),
            pd.Series(
                [1.0, 2.0, 3.0],
                index=pd.date_range("2020-01-01", periods=3),
                name="price",
            ),
        ],
    )
    @pytest.mark.parametrize("window", [1, 2, 3, 10])
    def test_matches_reference_on_extension_and_empty_inputs(
        self, values: pd.Series, window: int
    ) -> None:
        actual = CCIStrategy(period=window)._rolling_mean_absolute_deviation(values, window)
        expected = values.rolling(window=window).apply(
            lambda x: (np.abs(x - x.mean())).mean(), raw=True
        )
        pd.testing.assert_series_equal(actual, expected, check_exact=True)

    @pytest.mark.parametrize(
        "index",
        [
            pytest.param(pd.Index([0, 0, 1, 1, 2, 2, 3, 3]), id="duplicate-labels"),
            pytest.param(pd.Index([5, 3, 1, 4, 2, 0, 7, 6]), id="non-monotonic"),
            pytest.param(
                pd.MultiIndex.from_tuples([(i, i % 3) for i in range(12)]),
                id="multi-index",
            ),
            pytest.param(
                pd.date_range("2020-01-01", periods=12, tz="UTC"),
                id="tz-aware-datetime",
            ),
            pytest.param(pd.Index(range(12), name="timestamp"), id="named-index"),
        ],
    )
    def test_matches_reference_on_exotic_indexes(self, index: pd.Index) -> None:
        rng = np.random.default_rng(7)
        values = pd.Series(rng.standard_normal(len(index)) * 10 + 100, index=index)
        for window in (1, 2, 5, 100):
            actual = CCIStrategy(period=window)._rolling_mean_absolute_deviation(values, window)
            expected = values.rolling(window=window).apply(
                lambda x: (np.abs(x - x.mean())).mean(), raw=True
            )
            pd.testing.assert_series_equal(actual, expected, check_exact=True)

    def test_signals_match_on_deterministic_multi_symbol_data(self) -> None:
        data = {}
        for symbol, seed in (("AAPL", 1), ("MSFT", 2), ("GOOG", 3)):
            local_rng = np.random.default_rng(seed)
            closes = 100.0 + np.cumsum(local_rng.standard_normal(300))
            data[symbol] = create_cci_data(symbol, closes.tolist(), high_mult=1.005, low_mult=0.995)

        strategy = CCIStrategy(period=20, threshold=50.0)
        actual = strategy.generate_signals(data)

        expected = []
        for symbol, frame in data.items():
            cci = self._reference_cci(frame["high"], frame["low"], frame["close"], 20)
            last_cci = cci.iloc[-1]
            price = frame["close"].iloc[-1]
            if pd.isna(last_cci) or pd.isna(price):
                continue
            if last_cci > 50.0:
                strength = min(1.0, (last_cci - 50.0) / 100.0)
                expected.append((symbol, "buy", max(0.0, strength)))
            elif last_cci < -50.0:
                strength = min(1.0, (-last_cci - 50.0) / 100.0)
                expected.append((symbol, "sell", max(0.0, strength)))

        assert len(actual) == len(expected)
        for signal, (symbol, action, strength) in zip(actual, expected):
            assert (signal.symbol, signal.action) == (symbol, action)
            assert signal.strength == pytest.approx(strength)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
