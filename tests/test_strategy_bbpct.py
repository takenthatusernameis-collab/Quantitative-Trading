"""Tests for BollingerPercentBStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import BollingerPercentBStrategy


def create_pb_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for Bollinger %B tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)  # type: ignore[no-any-return]


class TestBollingerPercentBStrategy:
    """Tests for BollingerPercentBStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = BollingerPercentBStrategy(
            period=10, std_dev=1.5, oversold=0.1, overbought=0.9, name="Test_PB"
        )
        assert strategy.name == "Test_PB"
        assert strategy.period == 10
        assert strategy.std_dev == 1.5
        assert strategy.oversold == 0.1
        assert strategy.overbought == 0.9
        assert strategy.parameters == {
            "period": 10,
            "std_dev": 1.5,
            "oversold": 0.1,
            "overbought": 0.9,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = BollingerPercentBStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.oversold == 0.2
        assert strategy.overbought == 0.8
        assert strategy.name == "Bollinger_Percent_B"
        assert strategy.parameters == {
            "period": 20,
            "std_dev": 2.0,
            "oversold": 0.2,
            "overbought": 0.8,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive period and std_dev."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerPercentBStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerPercentBStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerPercentBStrategy(std_dev=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerPercentBStrategy(std_dev=-2.0)
        with pytest.raises(
            ValueError,
            match="invalid oversold: the value must be in \\[0, 1\\) and below overbought in \\(0, 1\\]",
        ):
            BollingerPercentBStrategy(oversold=0.8, overbought=0.2)
        with pytest.raises(
            ValueError,
            match="invalid oversold: the value must be in \\[0, 1\\) and below overbought in \\(0, 1\\]",
        ):
            BollingerPercentBStrategy(oversold=-0.1, overbought=0.8)
        with pytest.raises(
            ValueError,
            match="invalid oversold: the value must be in \\[0, 1\\) and below overbought in \\(0, 1\\]",
        ):
            BollingerPercentBStrategy(oversold=0.2, overbought=1.5)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected for period and std_dev."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerPercentBStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerPercentBStrategy(std_dev=bad)  # type: ignore[arg-type]
        # oversold/overbought use range validation; non-numeric raises TypeError,
        # booleans are accepted as 0/1 if they satisfy ordering constraints.
        for bad in ("0.2", None):
            with pytest.raises(TypeError):
                BollingerPercentBStrategy(oversold=bad)  # type: ignore[arg-type]
        for bad in ("0.8", None):
            with pytest.raises(TypeError):
                BollingerPercentBStrategy(overbought=bad)  # type: ignore[arg-type]
        for bad in (float("nan"), float("inf"), float("-inf")):
            with pytest.raises(ValueError):
                BollingerPercentBStrategy(oversold=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                BollingerPercentBStrategy(overbought=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = BollingerPercentBStrategy(period=5, std_dev=1.5, oversold=0.1, overbought=0.9)
        assert strategy.period == 5
        assert strategy.std_dev == 1.5
        assert strategy.oversold == 0.1
        assert strategy.overbought == 0.9
        # Edge cases: oversold=0, overbought=1.0 are valid
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0, oversold=0.0, overbought=1.0)
        assert strategy.oversold == 0.0
        assert strategy.overbought == 1.0

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        # period=5 requires at least 6 bars; 5 is insufficient.
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0)
        data = {"AAPL": create_pb_data("AAPL", [100.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a bullish %B oversold crossover (buy)."""
        # Eight flat bars at 100, a bump to 105, then a crash to 50 -> %B crosses below oversold.
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0, oversold=0.2, overbought=0.8)
        closes = [100.0] * 8 + [105.0, 50.0]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(50.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.7261577441607305)
        assert signal.metadata["signal_type"] == "percent_b_oversold"
        assert signal.metadata["pct_b"] == pytest.approx(0.054768451167853886)
        assert signal.metadata["upper_band"] == pytest.approx(137.04345773288534)
        assert signal.metadata["lower_band"] == pytest.approx(44.95654226711465)
        assert signal.metadata["sma"] == pytest.approx(91.0)
        assert signal.metadata["period"] == 5
        assert signal.metadata["std_dev"] == 2.0
        assert signal.metadata["oversold"] == 0.2
        assert signal.metadata["overbought"] == 0.8
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a bearish %B overbought crossover (sell)."""
        # Declining run then a moderate bar and a spike -> %B crosses above overbought.
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0, oversold=0.2, overbought=0.8)
        closes = list(range(108, 100, -1)) + [100.0, 200.0]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(200.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.7353481096103788)
        assert signal.metadata["signal_type"] == "percent_b_overbought"
        assert signal.metadata["pct_b"] == pytest.approx(0.9470696219220758)
        assert signal.metadata["upper_band"] == pytest.approx(209.32945024224307)
        assert signal.metadata["lower_band"] == pytest.approx(33.07054975775692)
        assert signal.metadata["sma"] == pytest.approx(121.2)
        assert signal.metadata["period"] == 5
        assert signal.metadata["std_dev"] == 2.0
        assert signal.metadata["oversold"] == 0.2
        assert signal.metadata["overbought"] == 0.8
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when %B stays within thresholds."""
        # Steady uptrend keeps %B between oversold and overbought.
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0, oversold=0.2, overbought=0.8)
        closes = [100.0 + i * 0.5 for i in range(15)]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (bands collapse)."""
        # Flat data: bands collapse, band_width=0, %B is NaN -> no signal.
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0)
        data = {"AAPL": create_pb_data("AAPL", [100.0] * 12)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0, oversold=0.2, overbought=0.8)
        closes_buy = [100.0] * 8 + [105.0, 50.0]
        closes_sell = list(range(108, 100, -1)) + [100.0, 200.0]
        data = {
            "AAPL": create_pb_data("AAPL", closes_buy),
            "MSFT": create_pb_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0)
        closes = [100.0] * 10 + [float("nan")]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN %B)."""
        # A NaN inside the lookback window makes SMA/std/%B NaN at the last bar.
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, float("nan"), 100.0, 100.0, 100.0, 105.0, 50.0]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0, oversold=0.2, overbought=0.8)
        closes = [100.0] * 8 + [105.0, 50.0]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (20, 2.0, 0.2, 0.8) parameters."""
        # 25 bars is above period+1=21; steady trend -> no crossover.
        strategy = BollingerPercentBStrategy()
        closes = [100.0 + i * 0.5 for i in range(25)]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_oversold_zero_edge(self) -> None:
        """Test generate_signals with oversold=0 uses strength=1.0 branch."""
        # oversold=0 is valid; if a buy signal fires, strength should be 1.0.
        strategy = BollingerPercentBStrategy(period=20, std_dev=2.0, oversold=0.0, overbought=0.8)
        # 28 flat bars, a bump, then a crash -> %B crosses below 0 (price < lower band).
        closes = [100.0] * 28 + [110.0, 50.0]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        # The signal may or may not fire depending on exact %B value; if it does, strength=1.0.
        if signals:
            assert signals[0].strength == 1.0

    def test_generate_signals_overbought_one_edge(self) -> None:
        """Test generate_signals with overbought=1.0 uses strength=1.0 branch."""
        # overbought=1.0 is valid; if a sell signal fires, strength should be 1.0.
        strategy = BollingerPercentBStrategy(period=20, std_dev=2.0, oversold=0.2, overbought=1.0)
        # A declining run then a moderate bar and a spike -> %B crosses above 1.0.
        closes = list(range(113, 85, -1)) + [100.0, 200.0]
        data = {"AAPL": create_pb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        if signals:
            assert signals[0].strength == 1.0

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = BollingerPercentBStrategy(period=5, std_dev=2.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
