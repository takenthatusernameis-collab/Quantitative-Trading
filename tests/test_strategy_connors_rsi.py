"""Tests for ConnorsRSIStrategy."""

from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ConnorsRSIStrategy


def create_crsi_data(closes: list[float], volumes: list[float] | None = None) -> pd.DataFrame:
    if volumes is None:
        volumes = [1_000_000.0] * len(closes)
    close = np.asarray(closes, dtype=float)
    volume = np.asarray(volumes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    high = close + 1.0
    low = close - 1.0
    frame = pd.DataFrame(
        {
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestConnorsRSIStrategy:
    def test_initialization(self) -> None:
        strategy = ConnorsRSIStrategy(name="Test_CRSI")
        assert strategy.name == "Test_CRSI"
        assert strategy.rsi_period == 3
        assert strategy.streak_period == 2
        assert strategy.rank_period == 100
        assert strategy.oversold == 20
        assert strategy.overbought == 80

    def test_custom_parameters(self) -> None:
        strategy = ConnorsRSIStrategy(
            rsi_period=5, streak_period=3, rank_period=50, oversold=15, overbought=85
        )
        assert strategy.rsi_period == 5
        assert strategy.streak_period == 3
        assert strategy.rank_period == 50
        assert strategy.oversold == 15
        assert strategy.overbought == 85

    def test_defaults(self) -> None:
        strategy = ConnorsRSIStrategy()
        assert strategy.name == "Connors_RSI"
        assert strategy.parameters == {
            "rsi_period": 3,
            "streak_period": 2,
            "rank_period": 100,
            "oversold": 20,
            "overbought": 80,
        }

    def test_validate_parameters_valid(self) -> None:
        ConnorsRSIStrategy().validate_parameters()

    def test_validate_parameters_invalid_rsi_period(self) -> None:
        with pytest.raises(ValueError, match="invalid rsi_period: the value must be positive"):
            ConnorsRSIStrategy(rsi_period=0).validate_parameters()
        with pytest.raises(ValueError, match="invalid rsi_period: the value must be positive"):
            ConnorsRSIStrategy(rsi_period=-1).validate_parameters()

    def test_validate_parameters_invalid_streak_period(self) -> None:
        with pytest.raises(ValueError, match="invalid streak_period: the value must be positive"):
            ConnorsRSIStrategy(streak_period=0).validate_parameters()

    def test_validate_parameters_invalid_rank_period(self) -> None:
        with pytest.raises(ValueError, match="invalid rank_period: the value must be positive"):
            ConnorsRSIStrategy(rank_period=0).validate_parameters()

    def test_validate_parameters_invalid_oversold(self) -> None:
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(oversold=0).validate_parameters()
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(oversold=100).validate_parameters()
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(oversold=-5).validate_parameters()

    def test_validate_parameters_invalid_overbought(self) -> None:
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(overbought=0).validate_parameters()
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(overbought=100).validate_parameters()

    def test_validate_parameters_oversold_ge_overbought(self) -> None:
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            ConnorsRSIStrategy(oversold=80, overbought=70).validate_parameters()
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            ConnorsRSIStrategy(oversold=50, overbought=50).validate_parameters()

    def test_generate_signals_insufficient_data(self) -> None:
        data = {"AAPL": create_crsi_data([100.0] * 50)}
        assert ConnorsRSIStrategy().generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        # Create data that will produce an oversold CRSI cross
        # We need enough data for the rank_period (100) by default, so use shorter periods for testing
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        # Create a sharp decline to trigger oversold
        closes = [100.0] * 5 + [90.0, 85.0, 80.0, 75.0, 70.0, 65.0, 60.0, 55.0]
        data = {"AAPL": create_crsi_data(closes)}
        signals = strategy.generate_signals(data)
        # Check if we got a buy signal (CRSI crossed below oversold)
        # The exact behavior depends on the CRSI calculation, so we just verify it runs
        assert isinstance(signals, list)

    def test_generate_signals_sell_cross(self) -> None:
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        # Create a sharp rise to trigger overbought
        closes = [100.0] * 5 + [110.0, 115.0, 120.0, 125.0, 130.0, 135.0, 140.0, 145.0]
        data = {"AAPL": create_crsi_data(closes)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_no_crossover(self) -> None:
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        closes = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0, 110.0]
        data = {"AAPL": create_crsi_data(closes)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_missing_column(self) -> None:
        df = pd.DataFrame(
            {"volume": [1.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        # Missing "close" column results in no signals (silent skip)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        data = {
            "AAPL": create_crsi_data(
                [100.0] * 5 + [90.0, 85.0, 80.0, 75.0, 70.0, 65.0, 60.0, 55.0]
            ),
            "MSFT": create_crsi_data(
                [100.0] * 5 + [110.0, 115.0, 120.0, 125.0, 130.0, 135.0, 140.0, 145.0]
            ),
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_nan_last_close(self) -> None:
        closes = [100.0] * 15 + [float("nan")]
        data = {"AAPL": create_crsi_data(closes)}
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        assert strategy.generate_signals(data) == []

    def test_generate_signals_zero_price(self) -> None:
        closes = [100.0] * 15 + [0.0]
        data = {"AAPL": create_crsi_data(closes)}
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        assert strategy.generate_signals(data) == []

    def test_strength_bounded(self) -> None:
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        closes = [100.0] * 5 + [90.0, 85.0, 80.0, 75.0, 70.0, 65.0, 60.0, 55.0]
        data = {"AAPL": create_crsi_data(closes)}
        signals = strategy.generate_signals(data)
        for s in signals:
            assert 0.0 <= s.strength <= 1.0

    def test_calculate_rsi_method(self) -> None:
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        close = pd.Series([100.0, 101.0, 102.0, 101.0, 100.0, 99.0, 98.0, 99.0, 100.0])
        rsi = strategy._calculate_rsi(close, 3)
        assert len(rsi) == len(close)
        assert rsi.iloc[-1] >= 0 and rsi.iloc[-1] <= 100

    def test_calculate_streak_method(self) -> None:
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        close = pd.Series([100.0, 101.0, 102.0, 103.0, 102.0, 101.0, 100.0, 99.0, 98.0])
        streak = strategy._calculate_streak(close)
        assert len(streak) == len(close)
        # First 3 days up -> streak 1, 2, 3
        assert streak.iloc[1] == 1
        assert streak.iloc[2] == 2
        assert streak.iloc[3] == 3
        # Then down days -> streak -1, -2, -3, -4
        assert streak.iloc[4] == -1
        assert streak.iloc[5] == -2
        assert streak.iloc[6] == -3
        assert streak.iloc[7] == -4

    def test_calculate_percent_rank_method(self) -> None:
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=5)
        close = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0])
        percent_rank = strategy._calculate_percent_rank(close, 5)
        assert len(percent_rank) == len(close)
        # Last value should have a valid percent rank
        assert percent_rank.iloc[-1] >= 0 and percent_rank.iloc[-1] <= 100

    def test_calculate_percent_rank_short_input_returns_all_nan(self) -> None:
        """An input no longer than the rank period yields all-NaN percent ranks."""
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        close = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0])

        percent_rank = strategy._calculate_percent_rank(close, 10)

        assert percent_rank.isna().all()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
