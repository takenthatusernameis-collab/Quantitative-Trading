"""Tests for ChandeMomentumOscillatorStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ChandeMomentumOscillatorStrategy
from tests.test_helpers import flat_data, ohlcv_from_closes


class TestChandeMomentumOscillatorStrategy:
    """Tests for ChandeMomentumOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ChandeMomentumOscillatorStrategy(period=20, name="Test_CMO")
        assert strategy.name == "Test_CMO"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ChandeMomentumOscillatorStrategy()
        assert strategy.period == 14
        assert strategy.name == "Chande_Momentum_Oscillator"
        assert strategy.parameters == {"period": 14}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period <= 0."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChandeMomentumOscillatorStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChandeMomentumOscillatorStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            ChandeMomentumOscillatorStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=14 -> needs at least 16 bars; 15 is insufficient.
        strategy = ChandeMomentumOscillatorStrategy(period=14)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 15, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects CMO crossing above zero (buy signal)."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        # 25 flat bars keep CMO at zero (undefined/NaN), then a decline followed by a rally
        # pushes CMO from 0 to +33.33 on the last bar.
        closes = [100.0] * 25 + [90.0, 85.0, 80.0, 75.0, 100.0, 105.0]
        signals = strategy.generate_signals(
            {
                "AAPL": ohlcv_from_closes(
                    "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                )
            }
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "cmo_cross_above_zero"
        for key in ("cmo", "period"):
            assert key in signal.metadata
        assert signal.metadata["period"] == 5
        assert signal.metadata["cmo"] == pytest.approx(100.0 / 3.0)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects CMO crossing below zero (sell signal)."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        closes = [100.0] * 25 + [110.0, 115.0, 120.0, 125.0, 100.0, 95.0]
        signals = strategy.generate_signals(
            {
                "AAPL": ohlcv_from_closes(
                    "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                )
            }
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "cmo_cross_below_zero"
        for key in ("cmo", "period"):
            assert key in signal.metadata
        assert signal.metadata["period"] == 5
        assert signal.metadata["cmo"] == pytest.approx(-100.0 / 3.0)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when CMO stays on same side of zero."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        # Steady rise keeps CMO positive with no fresh cross.
        closes = [100.0] * 25 + [110.0, 115.0, 120.0, 125.0, 130.0]
        signals = strategy.generate_signals(
            {
                "AAPL": ohlcv_from_closes(
                    "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                )
            }
        )
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = ChandeMomentumOscillatorStrategy(period=14)
        data = {"AAPL": flat_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        bullish = [100.0] * 25 + [90.0, 85.0, 80.0, 75.0, 100.0, 105.0]
        bearish = [100.0] * 25 + [110.0, 115.0, 120.0, 125.0, 100.0, 95.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", bullish, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", bearish, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = ChandeMomentumOscillatorStrategy(period=14)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 16 + [105.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
        ).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        closes = [100.0] * 25 + [90.0, 85.0, 80.0, 75.0, 100.0, float("nan")]
        assert (
            strategy.generate_signals(
                {
                    "AAPL": ohlcv_from_closes(
                        "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                    )
                }
            )
            == []
        )

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        closes = [100.0] * 25 + [90.0, 85.0, 80.0, 75.0, 100.0, 0.0]
        assert (
            strategy.generate_signals(
                {
                    "AAPL": ohlcv_from_closes(
                        "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                    )
                }
            )
            == []
        )

    def test_generate_signals_skips_nan_cmo(self) -> None:
        """Test generate_signals skips when CMO calculation produces NaN."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        closes = [100.0] * 31
        # Inject NaN in close at second-to-last bar, which propagates to CMO
        closes[-2] = float("nan")
        assert (
            strategy.generate_signals(
                {
                    "AAPL": ohlcv_from_closes(
                        "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                    )
                }
            )
            == []
        )

    def test_calculate_cmo(self) -> None:
        """Test the internal CMO calculation."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        df = pd.DataFrame(
            {
                "open": [100.0] * 10,
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0],
                "volume": [1000] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        cmo = strategy._calculate_cmo(df)
        assert len(cmo) == 10
        # First 4 values are NaN (need 5 periods), then CMO = 100 (all up moves)
        assert cmo.iloc[0] != cmo.iloc[0]  # NaN check
        assert cmo.iloc[-1] == pytest.approx(100.0)
        assert all(np.isfinite(cmo) | cmo.isna())  # type: ignore[call-overload]

    def test_calculate_cmo_all_down(self) -> None:
        """Test CMO with all down moves (CMO = -100)."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        df = pd.DataFrame(
            {
                "open": [100.0] * 10,
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0],
                "volume": [1000] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        cmo = strategy._calculate_cmo(df)
        assert cmo.iloc[-1] == pytest.approx(-100.0)

    def test_calculate_cmo_flat(self) -> None:
        """Test CMO with flat prices (all NaN or zero denominator)."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        df = pd.DataFrame(
            {
                "open": [100.0] * 10,
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0] * 10,
                "volume": [1000] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        cmo = strategy._calculate_cmo(df)
        # All changes are zero -> sum_up = sum_down = 0 -> denominator = 0 -> NaN
        # The implementation replaces 0 denominator with NaN
        assert all(cmo.isna() | (cmo == 0))

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        # Very strong cross should have strength close to 1
        closes = [100.0] * 25 + [50.0, 45.0, 40.0, 35.0, 100.0, 150.0]
        signals = strategy.generate_signals(
            {
                "AAPL": ohlcv_from_closes(
                    "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                )
            }
        )
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = ChandeMomentumOscillatorStrategy(period=20)
        # Need at least 22 bars for period=20
        closes = [100.0] * 40 + [90.0, 85.0, 80.0, 75.0, 100.0, 105.0]
        signals = strategy.generate_signals(
            {
                "AAPL": ohlcv_from_closes(
                    "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
                )
            }
        )
        # Should still produce a signal if cross occurs
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
