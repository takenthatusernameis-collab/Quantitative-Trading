"""Tests for LinearRegressionChannelStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import LinearRegressionChannelStrategy
from tests.test_helpers import close_only


class TestLinearRegressionChannelStrategy:
    """Tests for LinearRegressionChannelStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = LinearRegressionChannelStrategy(period=5, num_std=1.5, name="Test_LRC")
        assert strategy.name == "Test_LRC"
        assert strategy.period == 5
        assert strategy.num_std == 1.5
        assert strategy.parameters == {"period": 5, "num_std": 1.5}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = LinearRegressionChannelStrategy()
        assert strategy.period == 20
        assert strategy.num_std == 2.0
        assert strategy.name == "Linear_Regression_Channel"
        assert strategy.parameters == {"period": 20, "num_std": 2.0}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            LinearRegressionChannelStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            LinearRegressionChannelStrategy(period=-3)
        with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
            LinearRegressionChannelStrategy(num_std=0.0)
        with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
            LinearRegressionChannelStrategy(num_std=-1.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                LinearRegressionChannelStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                LinearRegressionChannelStrategy(num_std=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid values are accepted."""
        strategy = LinearRegressionChannelStrategy(period=10, num_std=1.0)
        assert strategy.period == 10
        assert strategy.num_std == 1.0

        strategy = LinearRegressionChannelStrategy(period=1, num_std=0.1)
        assert strategy.period == 1
        assert strategy.num_std == 0.1

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        # period=5 -> min_required = 5 + 1 = 6; 5 bars is insufficient.
        strategy = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        data = {"AAPL": close_only("AAPL", [100.0] * 5)}
        assert strategy.generate_signals(data) == []

        # Exactly period + 1 bars should work but may not produce signals
        data = {"AAPL": close_only("AAPL", [100.0] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a pullback in uptrend (buy)."""
        strategy = LinearRegressionChannelStrategy(period=8, num_std=1.5)
        # Uptrend with pullback below lower channel on last bar.
        closes = [
            101.15372494416204,
            101.60220175892682,
            101.63686603410349,
            100.38914080568438,
            101.04504703480339,
            100.85333427023964,
            101.2214800018586,
            102.39245809181562,
            103.71245809181562,
            104.93145906086153,
            107.6865233930668,
            109.35164192224696,
            109.10556374647425,
            108.78726182292688,
            111.61541254751586,
            111.45208638922294,
            111.90795104668977,
            114.15281003175914,
            116.36812600894173,
            113.36812600894173,
        ]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(113.36812600894173)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5140536763001023)
        assert signal.metadata["middle"] == pytest.approx(115.25343027854)
        assert signal.metadata["upper"] == pytest.approx(117.08719235098322)
        assert signal.metadata["lower"] == pytest.approx(113.41966820609677)
        assert signal.metadata["slope"] == pytest.approx(0.17955852463931876)
        assert signal.metadata["period"] == 8
        assert signal.metadata["num_std"] == 1.5
        assert signal.metadata["signal_type"] == "uptrend_pullback"

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a rally in downtrend (sell)."""
        strategy = LinearRegressionChannelStrategy(period=8, num_std=1.5)
        # Downtrend with rally above upper channel on last bar.
        closes = [
            98.76844408290893,
            99.1622896833606,
            99.70778200739898,
            100.14032554140289,
            99.10937732368409,
            98.6877816656309,
            98.02200084665154,
            99.31057563461887,
            98.99027183654144,
            96.60820094261103,
            96.50670659344212,
            97.8889728425131,
            98.07414855873567,
            98.45362826878188,
            97.98968953563079,
            95.5183000494456,
            93.20804229539266,
            91.46209452065678,
            90.83526248361706,
            93.83526248361706,
        ]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(93.83526248361706)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5646350197591642)
        assert signal.metadata["middle"] == pytest.approx(91.18634209737513)
        assert signal.metadata["upper"] == pytest.approx(93.53203470724175)
        assert signal.metadata["lower"] == pytest.approx(88.84064948750851)
        assert signal.metadata["slope"] == pytest.approx(-0.048908967429071026)
        assert signal.metadata["period"] == 8
        assert signal.metadata["num_std"] == 1.5
        assert signal.metadata["signal_type"] == "downtrend_rally"

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no channel crossover occurs."""
        strategy = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        # Steady uptrend keeps price within channel.
        closes = [100.0 + i for i in range(20)]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (channels collapse)."""
        strategy = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        # Zero std -> upper == lower == middle -> no crossover possible.
        data = {"AAPL": close_only("AAPL", [100.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = LinearRegressionChannelStrategy(period=8, num_std=1.5)
        closes_buy = [
            101.15372494416204,
            101.60220175892682,
            101.63686603410349,
            100.38914080568438,
            101.04504703480339,
            100.85333427023964,
            101.2214800018586,
            102.39245809181562,
            103.71245809181562,
            104.93145906086153,
            107.6865233930668,
            109.35164192224696,
            109.10556374647425,
            108.78726182292688,
            111.61541254751586,
            111.45208638922294,
            111.90795104668977,
            114.15281003175914,
            116.36812600894173,
            113.36812600894173,
        ]
        closes_sell = [
            98.76844408290893,
            99.1622896833606,
            99.70778200739898,
            100.14032554140289,
            99.10937732368409,
            98.6877816656309,
            98.02200084665154,
            99.31057563461887,
            98.99027183654144,
            96.60820094261103,
            96.50670659344212,
            97.8889728425131,
            98.07414855873567,
            98.45362826878188,
            97.98968953563079,
            95.5183000494456,
            93.20804229539266,
            91.46209452065678,
            90.83526248361706,
            93.83526248361706,
        ]
        data = {
            "AAPL": close_only("AAPL", closes_buy),
            "MSFT": close_only("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        closes = [100.0] * 19 + [float("nan")]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN channel)."""
        strategy = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        # A NaN in the penultimate close makes the previous channel values NaN.
        closes = [100.0] * 18 + [float("nan"), 100.0]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_channel(self) -> None:
        """Test the _calculate_channel method directly."""
        strategy = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        closes = list(range(20))
        df = close_only("AAPL", [float(c) + 100.0 for c in closes])
        middle, upper, lower = strategy._calculate_channel(df)
        # First period - 1 values are NaN (insufficient lookback).
        assert middle.iloc[:4].isna().all()
        assert upper.iloc[:4].isna().all()
        assert lower.iloc[:4].isna().all()
        # Last values should be valid.
        assert not pd.isna(middle.iloc[-1])
        assert not pd.isna(upper.iloc[-1])
        assert not pd.isna(lower.iloc[-1])
        # For linear data, middle should match close, upper/lower at num_std * residual_std.
        assert middle.iloc[-1] == pytest.approx(119.0)
        assert upper.iloc[-1] == pytest.approx(119.0)
        assert lower.iloc[-1] == pytest.approx(119.0)

    def test_calculate_channel_period_one_is_nan(self) -> None:
        """Test that a one-bar regression window yields NaN channels."""
        strategy = LinearRegressionChannelStrategy(period=1, num_std=2.0)
        df = close_only("AAPL", [100.0, 101.0, 102.0])
        middle, upper, lower = strategy._calculate_channel(df)
        assert middle.isna().all()
        assert upper.isna().all()
        assert lower.isna().all()

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1 for both directions."""
        strategy = LinearRegressionChannelStrategy(period=8, num_std=1.5)
        # Buy scenario
        closes_buy = [
            101.15372494416204,
            101.60220175892682,
            101.63686603410349,
            100.38914080568438,
            101.04504703480339,
            100.85333427023964,
            101.2214800018586,
            102.39245809181562,
            103.71245809181562,
            104.93145906086153,
            107.6865233930668,
            109.35164192224696,
            109.10556374647425,
            108.78726182292688,
            111.61541254751586,
            111.45208638922294,
            111.90795104668977,
            114.15281003175914,
            116.36812600894173,
            113.36812600894173,
        ]
        # Sell scenario
        closes_sell = [
            98.76844408290893,
            99.1622896833606,
            99.70778200739898,
            100.14032554140289,
            99.10937732368409,
            98.6877816656309,
            98.02200084665154,
            99.31057563461887,
            98.99027183654144,
            96.60820094261103,
            96.50670659344212,
            97.8889728425131,
            98.07414855873567,
            98.45362826878188,
            97.98968953563079,
            95.5183000494456,
            93.20804229539266,
            91.46209452065678,
            90.83526248361706,
            93.83526248361706,
        ]
        buy_signals = strategy.generate_signals({"AAPL": close_only("AAPL", closes_buy)})
        sell_signals = strategy.generate_signals({"AAPL": close_only("AAPL", closes_sell)})
        assert len(buy_signals) == 1
        assert len(sell_signals) == 1
        assert 0.0 <= buy_signals[0].strength <= 1.0
        assert 0.0 <= sell_signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (period=20) lookback."""
        strategy = LinearRegressionChannelStrategy()
        # 40 bars is above min_required = 20 + 1 = 21; steady trend -> no signal.
        closes = [100.0 + i * 0.5 for i in range(40)]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_returns_empty(self) -> None:
        """Test generate_signals skips a frame missing the close column."""
        strategy = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_zero_width_channel_buy_fallback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test a buy signal uses neutral strength when the channel width is zero."""
        strategy = LinearRegressionChannelStrategy(period=4, num_std=2.0)
        df = close_only("AAPL", [105.0, 105.0, 105.0, 105.0, 105.0, 103.9])
        middle = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], index=df.index)

        def fake_channel(frame: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
            return middle, middle.copy(), middle.copy()

        monkeypatch.setattr(strategy, "_calculate_channel", fake_channel)
        signals = strategy.generate_signals({"AAPL": df})
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].strength == 0.5
        assert signals[0].metadata["signal_type"] == "uptrend_pullback"

    def test_generate_signals_zero_width_channel_sell_fallback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test a sell signal uses neutral strength when the channel width is zero."""
        strategy = LinearRegressionChannelStrategy(period=4, num_std=2.0)
        df = close_only("AAPL", [99.0, 99.0, 99.0, 99.0, 99.0, 106.0])
        middle = pd.Series([110.0, 109.0, 108.0, 107.0, 106.0, 105.0], index=df.index)

        def fake_channel(frame: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
            return middle, middle.copy(), middle.copy()

        monkeypatch.setattr(strategy, "_calculate_channel", fake_channel)
        signals = strategy.generate_signals({"AAPL": df})
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].strength == 0.5
        assert signals[0].metadata["signal_type"] == "downtrend_rally"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
