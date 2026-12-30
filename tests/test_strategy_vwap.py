"""Tests for VWAPStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import VWAPStrategy


def create_vwap_data(closes: list[float], volumes: list[float] | None = None) -> pd.DataFrame:
    if volumes is None:
        volumes = [1_000_000.0] * len(closes)
    close = np.asarray(closes, dtype=float)
    volume = np.asarray(volumes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    high = close + 1.0
    low = close - 1.0
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        },
        index=dates,
    )


class TestVWAPStrategy:
    def test_initialization(self) -> None:
        strategy = VWAPStrategy(name="Test_VWAP")
        assert strategy.name == "Test_VWAP"
        assert strategy.parameters == {}

    def test_defaults(self) -> None:
        strategy = VWAPStrategy()
        assert strategy.name == "VWAP"
        assert strategy.parameters == {}

    def test_validate_parameters(self) -> None:
        # no params; just ensure callable
        VWAPStrategy().validate_parameters()

    def test_generate_signals_insufficient_data(self) -> None:
        data = {"AAPL": create_vwap_data([100.0])}
        assert VWAPStrategy().generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        closes = [100.0, 100.0, 100.0, 120.0]
        data = {"AAPL": create_vwap_data(closes)}
        signals = VWAPStrategy().generate_signals(data)
        assert len(signals) == 1
        s = signals[0]
        assert s.symbol == "AAPL"
        assert s.action == "buy"
        assert s.price == pytest.approx(120.0)
        assert s.strength == pytest.approx(1.0)
        assert s.metadata["signal_type"] == "price_above_vwap"
        assert s.metadata["vwap"] == pytest.approx(105.0)

    def test_generate_signals_sell_cross(self) -> None:
        closes = [100.0, 100.0, 100.0, 80.0]
        data = {"AAPL": create_vwap_data(closes)}
        signals = VWAPStrategy().generate_signals(data)
        assert len(signals) == 1
        s = signals[0]
        assert s.symbol == "AAPL"
        assert s.action == "sell"
        assert s.price == pytest.approx(80.0)
        assert s.strength == pytest.approx(1.0)
        assert s.metadata["signal_type"] == "price_below_vwap"
        assert s.metadata["vwap"] == pytest.approx(95.0)

    def test_generate_signals_no_crossover(self) -> None:
        closes = [100.0, 101.0, 102.0, 103.0]
        data = {"AAPL": create_vwap_data(closes)}
        # could be no signal or signal; ensure list
        assert isinstance(VWAPStrategy().generate_signals(data), list)

    def test_generate_signals_flat_no_signal(self) -> None:
        closes = [100.0] * 5
        data = {"AAPL": create_vwap_data(closes)}
        assert VWAPStrategy().generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        data = {
            "AAPL": create_vwap_data([100.0, 100.0, 100.0, 120.0]),
            "MSFT": create_vwap_data([100.0, 100.0, 100.0, 80.0]),
        }
        signals = VWAPStrategy().generate_signals(data)
        by = {s.symbol: s for s in signals}
        assert set(by) == {"AAPL", "MSFT"}
        assert by["AAPL"].action == "buy"
        assert by["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        closes = [100.0, 100.0, 100.0, float("nan")]
        data = {"AAPL": create_vwap_data(closes)}
        assert VWAPStrategy().generate_signals(data) == []

    def test_zero_volume_no_crash(self) -> None:
        closes = [90.0, 95.0, 100.0, 110.0]
        data = {"AAPL": create_vwap_data(closes, [0.0] * 4)}
        assert VWAPStrategy().generate_signals(data) == []

    def test_generate_signals_missing_column_raises(self) -> None:
        df = pd.DataFrame(
            {"volume": [1.0] * 5},
            index=pd.date_range("2023-01-01", periods=5, freq="D"),
        )
        with pytest.raises(KeyError):
            VWAPStrategy().generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_interior(self) -> None:
        closes = [100.0, float("nan"), 100.0, 120.0]
        data = {"AAPL": create_vwap_data(closes)}
        result = VWAPStrategy().generate_signals(data)
        assert isinstance(result, list)

    def test_strength_bounded(self) -> None:
        closes = [100.0, 100.0, 100.0, 120.0]
        data = {"AAPL": create_vwap_data(closes)}
        signals = VWAPStrategy().generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
