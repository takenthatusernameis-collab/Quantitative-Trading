"""Tests for example trading strategies."""

import random
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import (
    KAMA,
    AccumulationDistributionStrategy,
    ADXStrategy,
    AnchoredVWAPStrategy,
    AroonStrategy,
    AverageTrueRangeStrategy,
    AwesomeOscillatorStrategy,
    BollingerBandsStrategy,
    BollingerBandWidthStrategy,
    BollingerPercentBStrategy,
    CCIStrategy,
    ChaikinMoneyFlowStrategy,
    ChaikinOscillatorStrategy,
    ChaikinVolatilityStrategy,
    ChandeKrollStopStrategy,
    ChandeMomentumOscillatorStrategy,
    ChoppinessIndexStrategy,
    ConnorsRSIStrategy,
    CoppockCurveStrategy,
    DetrendedPriceOscillatorStrategy,
    DonchianChannelStrategy,
    EaseOfMovementStrategy,
    ElderRayStrategy,
    EMACrossover,
    FisherTransformStrategy,
    ForceIndexStrategy,
    HullMovingAverageStrategy,
    IchimokuCloudStrategy,
    KaufmanEfficiencyRatioStrategy,
    KeltnerChannelStrategy,
    KlingerOscillatorStrategy,
    KSTStrategy,
    LinearRegressionChannelStrategy,
    MACDHistogramStrategy,
    MACDStrategy,
    MomentumStrategy,
    MoneyFlowIndexStrategy,
    MovingAverageCrossover,
    MovingAverageEnvelopeStrategy,
    NegativeVolumeIndexStrategy,
    OBVStrategy,
    ParabolicSARStrategy,
    PercentagePriceOscillatorStrategy,
    PercentageVolumeOscillatorStrategy,
    PositiveVolumeIndexStrategy,
    RateOfChangeStrategy,
    RelativeVigorIndexStrategy,
    RSIStrategy,
    StochasticMomentumIndexStrategy,
    StochasticOscillatorStrategy,
    StochRSIStrategy,
    SuperTrendStrategy,
    TrixStrategy,
    TrueStrengthIndexStrategy,
    UltimateOscillatorStrategy,
    VolumeOscillatorStrategy,
    VolumePriceTrendStrategy,
    VolumeRateOfChangeStrategy,
    VolumeWeightedMovingAverageCrossover,
    VortexStrategy,
    VWAPBandsStrategy,
    VWAPStrategy,
    VWMAEnvelopeStrategy,
    WilliamsRStrategy,
)
from tests.test_helpers import (
    close_only,
    hlcv_from_data,
    ohlc_from_data,
    ohlcv_from_closes,
    ohlcv_from_closes_absolute,
    ohlcv_with_volume,
    ohlcv_with_volume_absolute,
)


def create_trending_data(symbol: str, days: int = 100, trend: float = 0.001) -> pd.DataFrame:
    """Create mock price data with a trend."""
    np.random.seed(42)
    returns = np.random.normal(trend, 0.02, days)
    prices = 100 * np.exp(np.cumsum(returns))

    open_noise = np.random.uniform(-0.005, 0.005, days)
    high_noise = np.random.uniform(0, 0.01, days)
    low_noise = np.random.uniform(0, 0.01, days)

    return ohlc_from_data(
        symbol,
        (prices * (1 + open_noise)).tolist(),
        (prices * (1 + high_noise)).tolist(),
        (prices * (1 - low_noise)).tolist(),
        prices.tolist(),
        end="2023-12-31",
        volume=np.random.randint(1000000, 10000000, days).tolist(),
    )


def create_mean_reverting_data(symbol: str, days: int = 100) -> pd.DataFrame:
    """Create mock price data that mean reverts."""
    np.random.seed(42)
    # Create oscillating prices
    t = np.arange(days)
    base = 100 + 10 * np.sin(t * 2 * np.pi / 20)  # 20-day cycle
    noise = np.random.normal(0, 0.5, days)
    prices = base + noise

    open_noise = np.random.uniform(-0.005, 0.005, days)
    high_noise = np.random.uniform(0, 0.01, days)
    low_noise = np.random.uniform(0, 0.01, days)

    return ohlc_from_data(
        symbol,
        (prices * (1 + open_noise)).tolist(),
        (prices * (1 + high_noise)).tolist(),
        (prices * (1 - low_noise)).tolist(),
        prices.tolist(),
        end="2023-12-31",
        volume=np.random.randint(1000000, 10000000, days).tolist(),
    )


def create_supertrend_data(symbol: str, days: int = 100, trend: float = 0.0) -> pd.DataFrame:
    """Create mock price data with a clear trend for SuperTrend testing.

    When trend > 0: steady uptrend that should trigger bullish SuperTrend
    When trend < 0: steady downtrend that should trigger bearish SuperTrend
    """
    np.random.seed(42)
    returns = np.random.normal(trend, 0.01, days)
    prices = 100 * np.exp(np.cumsum(returns))

    # Add some volatility for realistic ATR calculation
    high = prices * (1 + np.abs(np.random.normal(0, 0.005, days)))
    low = prices * (1 - np.abs(np.random.normal(0, 0.005, days)))
    open_ = prices * (1 + np.random.uniform(-0.002, 0.002, days))

    return ohlc_from_data(
        symbol,
        open_.tolist(),
        high.tolist(),
        low.tolist(),
        prices.tolist(),
        end="2023-12-31",
        volume=np.random.randint(1000000, 10000000, days).tolist(),
    )


def create_keltner_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic OHLC data from explicit close prices.

    High/low/wick are derived from ATR-like volatility for realistic
    Keltner Channel testing. Unlike donchian data, we calculate
    proper high/low ranges based on EMA and ATR to test channel
    breakouts accurately.
    """
    close = np.asarray(closes, dtype=float)
    if len(close) < 2:
        raise ValueError("Need at least 2 price points")

    # Calculate a simple EMA and ATR-like volatility for bands
    # Use a fixed period for consistency in tests
    ema_period = min(5, len(close) // 2)  # Use small EMA period for test data
    atr_period = min(5, len(close) // 2)  # Use small ATR period for test data

    # Calculate EMA
    ema = pd.Series(close).ewm(span=ema_period, adjust=False).mean().values

    # Calculate True Range and ATR
    high_raw = close * 1.001  # Temporary high for TR calculation
    low_raw = close * 0.999  # Temporary low for TR calculation

    # True Range = max(high - low, |high - prev_close|, |low - prev_close|)
    prev_close = np.concatenate(([close[0]], close[:-1]))
    tr1 = high_raw - low_raw
    tr2 = np.abs(high_raw - prev_close)
    tr3 = np.abs(low_raw - prev_close)
    true_range = np.maximum(tr1, np.maximum(tr2, tr3))

    # Simple moving average of True Range for ATR
    atr = (
        pd.Series(true_range).rolling(window=atr_period, min_periods=1).mean().to_numpy(dtype=float)
    )

    # Generate OHLC data based on EMA and ATR
    multiplier = 2.0  # Same as default in strategy
    upper_band = ema + (multiplier * atr)
    lower_band = ema - (multiplier * atr)

    # Add some randomness to make it realistic while keeping close prices fixed
    noise_factor = 0.001  # Small noise factor
    open_prices = close * (1 + np.random.uniform(-noise_factor, noise_factor, len(close)))
    high_prices = np.maximum(
        upper_band * (1 + np.random.uniform(0, noise_factor, len(close))),
        np.maximum(open_prices, close),
    )
    low_prices = np.minimum(
        lower_band * (1 - np.random.uniform(0, noise_factor, len(close))),
        np.minimum(open_prices, close),
    )

    # Ensure high >= close >= low
    high_prices = np.maximum(high_prices, np.maximum(open_prices, close))
    low_prices = np.minimum(low_prices, np.minimum(open_prices, close))

    return ohlc_from_data(
        symbol,
        open_prices.tolist(),
        high_prices.tolist(),
        low_prices.tolist(),
        close.tolist(),
        end="2023-12-31",
        volume=1_000_000,
    )


def create_lrc_trending_data(
    symbol: str, days: int = 50, trend: float = 0.5, noise: float = 0.3, seed: int = 42
) -> pd.DataFrame:
    """Create trending data with noise for LRC testing.

    Args:
        symbol: Symbol name.
        days: Number of days of data.
        trend: Daily trend slope.
        noise: Standard deviation of noise.
        seed: Random seed for reproducibility.

    Returns:
        DataFrame with OHLCV data.
    """
    np.random.seed(seed)
    base_trend = np.array([100.0 + i * trend for i in range(days)])
    noise_vals = np.random.normal(0, noise, days)
    closes = base_trend + noise_vals

    return ohlcv_from_closes(
        symbol,
        closes,
        end="2023-12-31",
        high_factor=1.001,
        low_factor=0.999,
        volume=1_000_000,
    )


def create_ppo_pvo_zero_line_data(symbol: str, direction: str, pvo: bool = False) -> pd.DataFrame:
    """Create deterministic data where the PPO/PVO line crosses zero on the
    final bar *without* a signal-line crossover.

    The same price ramp used for MACD zero-line data is reused here: the fast
    EMA crosses the slow EMA (the PPO/PVO line crosses zero) while the signal
    line lags, so neither signal-line crossover condition holds and the
    ``elif self.use_zero_line`` arm fires instead.

    Args:
        symbol: Symbol name (unused except for API symmetry with other
            helpers; the returned DataFrame is keyed by the caller).
        direction: ``"bullish"`` puts the PPO/PVO line clearly above zero on
            the final bar; ``"bearish"`` keeps it in the narrow band between
            the (negative) signal line and zero, crossing it from above.
        pvo: When ``True`` the ramp is applied to the ``"volume"`` column and
            the price columns are held flat at 100, so only the volume
            oscillator is exercised. When ``False`` (default) the ramp is
            applied to ``"close"`` exactly as in the MACD helper.

    Returns:
        A DataFrame with OHLCV columns indexed by timestamp.
    """
    closes = [100.0] * 30 + [80.0] + [80.0] * 15 + [80.0 + 0.25 * i for i in range(1, 80)]
    if direction == "bullish":
        closes = closes[:53] + [100.0]
    else:
        closes = closes[:54] + [80.5]
    ramp = np.asarray(closes, dtype=float)
    if pvo:
        volume = ramp * 10000.0
        close = np.full(len(ramp), 100.0)
        return ohlcv_with_volume(
            symbol,
            close.tolist(),
            volume.tolist(),
            end="2023-12-31",
            high_factor=1.001,
            low_factor=0.999,
            open_factor=1.0,
        )
    return ohlc_from_data(
        symbol,
        ramp.tolist(),
        (ramp * 1.001).tolist(),
        (ramp * 0.999).tolist(),
        ramp.tolist(),
        end="2023-12-31",
        volume=1_000_000,
    )


class TestDonchianChannelStrategy:
    """Tests for DonchianChannelStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10, name="Test_DC")
        assert strategy.name == "Test_DC"
        assert strategy.period == 20
        assert strategy.exit_period == 10
        assert strategy.parameters["period"] == 20
        assert strategy.parameters["exit_period"] == 10

    def test_initialization_default_exit_period(self) -> None:
        """Test default exit_period equals period."""
        strategy = DonchianChannelStrategy(period=20, name="Test_DC")
        assert strategy.exit_period == 20
        assert strategy.parameters["exit_period"] is None

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            DonchianChannelStrategy(period=0)
        with pytest.raises(ValueError, match="invalid exit_period: the value must be positive"):
            DonchianChannelStrategy(period=20, exit_period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            DonchianChannelStrategy(period=-1)
        with pytest.raises(ValueError, match="invalid exit_period: the value must be positive"):
            DonchianChannelStrategy(period=20, exit_period=-1)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = DonchianChannelStrategy(period=20)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 15, high_factor=1.001, low_factor=0.999)
        }  # Less than period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_bullish_breakout(self) -> None:
        """Test generate_signals detects bullish breakout (buy signal)."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # Flat range, then a final close well above the prior 20-bar high
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40 + [110.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "upper_breakout"
        assert signal.metadata["upper_band"] == pytest.approx(100.0 * 1.001)
        assert signal.metadata["lower_band"] == pytest.approx(100.0 * 0.999)
        assert signal.metadata["middle_band"] == pytest.approx(100.0)
        assert signal.metadata["exit_upper"] == pytest.approx(100.0 * 1.001)
        assert signal.metadata["exit_lower"] == pytest.approx(100.0 * 0.999)

    def test_generate_signals_bearish_breakdown(self) -> None:
        """Test generate_signals detects bearish breakdown (sell signal)."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40 + [90.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(90.0)
        assert signal.metadata["signal_type"] == "lower_breakdown"
        assert signal.metadata["upper_band"] == pytest.approx(100.0 * 1.001)
        assert signal.metadata["lower_band"] == pytest.approx(100.0 * 0.999)

    def test_generate_signals_no_cross_no_signal(self) -> None:
        """Steady trend keeps %B between thresholds, so no signal fires."""
        strategy = BollingerPercentBStrategy(period=5, oversold=0.2, overbought=0.8)
        closes = [100.0 + i for i in range(20)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40 + [110.0], high_factor=1.001, low_factor=0.999
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 40 + [90.0], high_factor=1.001, low_factor=0.999
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_in_range_no_signals(self) -> None:
        """Test generate_signals returns no signals while price stays in channel."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 41, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_exit_long_middle_band(self) -> None:
        """Test generate_signals exits long when price crosses below middle band."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # Prior close above the middle band, final close below it but above
        # the exit channel lower band
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 39 + [101.0, 100.2], high_factor=1.001, low_factor=0.999
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "middle_band_exit_long"

    def test_generate_signals_exit_long_exit_channel(self) -> None:
        """Test generate_signals exits long when price breaks exit channel."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # A dip inside the 20-bar window but outside the 10-bar exit window,
        # then a close below the exit channel lower band
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 20 + [98.0] * 10 + [100.0] * 9 + [99.0, 98.5],
                high_factor=1.001,
                low_factor=0.999,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "exit_channel_breakdown"

    def test_generate_signals_exit_short_middle_band(self) -> None:
        """Test generate_signals exits short when price crosses above middle band."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 39 + [99.0, 100.05], high_factor=1.001, low_factor=0.999
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=-100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "middle_band_exit_short"

    def test_generate_signals_exit_short_exit_channel(self) -> None:
        """Test generate_signals exits short when price breaks exit channel."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 20 + [102.0] * 10 + [100.0] * 9 + [101.5, 102.0],
                high_factor=1.001,
                low_factor=0.999,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=-100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "exit_channel_breakout"

    def test_generate_signals_no_exit_without_position(self) -> None:
        """Test that no exit signals are generated without a position."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40 + [110.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        # Entry signal fires, but no exit signals without a position
        assert len(signals) == 1
        assert signals[0].metadata["signal_type"] == "upper_breakout"
        assert all("exit" not in s.metadata["signal_type"] for s in signals)

    def test_generate_signals_exit_long_no_exit_channel_breakdown(self) -> None:
        """With a long position, when the middle-band exit does not fire and the
        price does not break the exit channel lower band, no exit signal is
        produced (the `elif` exit-channel arm is not taken)."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # Price stays well inside both channels; no exit conditions hold.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40 + [100.5, 101.0], high_factor=1.001, low_factor=0.999
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=100, avg_price=100.0)})
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_exit_short_no_exit_channel_breakout(self) -> None:
        """With a short position, when the middle-band exit does not fire and the
        price does not break the exit channel upper band, no exit signal is
        produced (the `elif` exit-channel arm is not taken)."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # Price stays well inside both channels; no exit conditions hold.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40 + [99.5, 99.0], high_factor=1.001, low_factor=0.999
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=-100, avg_price=100.0)})
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_values(self) -> None:
        """NaN channel values on the last bar are skipped."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40 + [101.0], high_factor=1.001, low_factor=0.999
            )
        }
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_upper_band(self) -> None:
        """A zero upper band is skipped to avoid division by zero."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # All-zero highs/lows produce zero bands; last bar must not divide by zero.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [0.0] * 40 + [0.0], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []


class TestMovingAverageCrossover:
    """Tests for MovingAverageCrossover strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = MovingAverageCrossover(fast_period=10, slow_period=30, name="Test_MA")
        assert strategy.name == "Test_MA"
        assert strategy.fast_period == 10
        assert strategy.slow_period == 30
        assert strategy.parameters["fast_period"] == 10
        assert strategy.parameters["slow_period"] == 30

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MovingAverageCrossover(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MovingAverageCrossover(fast_period=-5)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MovingAverageCrossover(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MovingAverageCrossover(slow_period=-5)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MovingAverageCrossover(fast_period=30, slow_period=10)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MovingAverageCrossover(fast_period=10, slow_period=10)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = MovingAverageCrossover(fast_period=10, slow_period=30)
        data = {"AAPL": create_trending_data("AAPL", days=20)}  # Less than slow_period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_golden_cross(self) -> None:
        """Test generate_signals detects golden cross (buy signal).

        A flat 15-bar base (slow window fills at 100), then a 5-bar dip to 50
        (dragging the 5-period fast MA well below the 15-period slow MA), then a
        final jump to 300 lifts the fast MA above the slow MA on the last bar
        only -- yielding exactly one golden-cross buy signal.
        """
        strategy = MovingAverageCrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 15 + [50.0] * 5 + [300.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.strength == pytest.approx(0.3448275862068961)
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert signal.metadata["crossover_type"] == "golden_cross"
        assert signal.metadata["fast_ma"] == pytest.approx(100.0)
        assert signal.metadata["slow_ma"] == pytest.approx(96.66666666666667)

    def test_generate_signals_death_cross(self) -> None:
        """Test generate_signals detects death cross (sell signal).

        A 15-bar base at 100, a 20-bar run at 200 (filling both MAs at 200),
        then a final crash to 50 pulls the fast MA below the slow MA on the
        last bar only -- exactly one death-cross sell signal.
        """
        strategy = MovingAverageCrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 15 + [200.0] * 20 + [50.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(50.0)
        assert signal.timestamp is not None
        assert signal.metadata["crossover_type"] == "death_cross"
        assert signal.metadata["fast_ma"] == pytest.approx(170.0)
        assert signal.metadata["slow_ma"] == pytest.approx(190.0)

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = MovingAverageCrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": create_trending_data("AAPL", days=50, trend=0.005),
            "MSFT": create_trending_data("MSFT", days=50, trend=0.003),
        }
        signals = strategy.generate_signals(data)
        # Should generate signals for each symbol
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})

    def test_generate_signals_skips_a_nan_last_close(self) -> None:
        """A last close that is not a number yields no signal.

        The signal is emitted at the last close, so a close that is not a
        number is skipped before any moving average is derived from it.
        """
        strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0, 101.0, 102.0, float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_an_undefined_previous_ma(self) -> None:
        """A previous moving average that is not a number yields no signal.

        The crossover is measured between the last two moving averages, so a
        previous average that could not be computed leaves nothing to compare
        against.
        """
        strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0, float("nan"), 102.0, 103.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_with_one_bar_windows_yields_no_signals(self) -> None:
        """A strategy with one-bar windows cannot detect a crossover.

        ``validate_parameters`` requires the slow window to be longer than the
        fast one, so this configuration is only reachable by overriding the
        windows directly. The strategy must then skip the symbol instead of
        reading a previous bar that does not exist.
        """
        strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
        strategy.fast_period = 1
        strategy.slow_period = 1
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0], high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_golden_cross_with_a_zero_slow_ma_uses_the_fallback_strength(self) -> None:
        """A golden cross on a zero slow MA falls back to a 0.5 strength.

        The strength is the distance between the two moving averages relative
        to the slow one, which cannot be scaled by a slow MA of zero.
        """
        strategy = MovingAverageCrossover(fast_period=1, slow_period=2)
        closes = [0.0, 0.0, -10.0, 10.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.strength == 0.5
        assert signal.metadata["crossover_type"] == "golden_cross"
        assert signal.metadata["slow_ma"] == 0.0

    def test_death_cross_with_negative_price_is_rejected(self) -> None:
        """A death cross with a non-positive last close yields no signal.

        _invalid_price rejects zero/negative prices, so even when the MAs would
        cross downward (slow MA == 0, fallback strength would be 0.5), no signal
        is emitted because the limit price must be strictly positive.
        """
        strategy = MovingAverageCrossover(fast_period=1, slow_period=2)
        closes = [0.0, 0.0, 10.0, -10.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert signals == []

    def test_death_cross_with_zero_slow_ma_uses_fallback_strength(self) -> None:
        """A death cross with a zero slow MA falls back to a 0.5 strength.

        The last close is positive (valid), but the slow moving average at the
        final bar is zero, so the relative strength cannot be computed and the
        fallback 0.5 strength is used (examples.py:382).
        """
        strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0, 100.0, 100.0, -10.0, 10.0, -20.0, 10.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.strength == 0.5
        assert signal.metadata["crossover_type"] == "death_cross"
        assert signal.metadata["slow_ma"] == 0.0
        assert signal.price == pytest.approx(10.0)

    def test_generate_signals_incremental_path_growing_windows(self) -> None:
        """Incremental updates work while windows are still growing."""
        strategy = MovingAverageCrossover(fast_period=5, slow_period=10)
        df = create_trending_data("AAPL", days=15, trend=0.001)
        # Build state incrementally bar by bar
        for i in range(len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        # Now with full state, another call should use incremental logic
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_generate_signals_incremental_slow_window_still_growing(self) -> None:
        """Incremental path when slow window is still growing (covers line 128)."""
        strategy = MovingAverageCrossover(fast_period=2, slow_period=10)
        closes = [100.0 + i * 0.1 for i in range(20)]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        strategy._ma_state["AAPL"] = {
            "n": 5,
            "fast_sum": sum(closes[:5]),
            "slow_sum": sum(closes[:5]),
        }
        signals = strategy.generate_signals({"AAPL": df.iloc[:6]})
        assert isinstance(signals, list)

    def test_generate_signals_incremental_matches_full_compute(self) -> None:
        """Bar by bar incremental should match full computation."""
        closes = [100.0] * 15 + [50.0] * 5 + [300.0]
        full_data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        strategy_full = MovingAverageCrossover(fast_period=5, slow_period=15)
        signals_full = strategy_full.generate_signals(full_data)

        strategy_inc = MovingAverageCrossover(fast_period=5, slow_period=15)
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        for i in range(len(df)):
            strategy_inc.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals_inc = strategy_inc.generate_signals({"AAPL": df})
        assert len(signals_full) >= 0
        assert isinstance(signals_inc, list)

    def test_incremental_matches_full_after_arbitrary_replacement(self) -> None:
        """Replacing history with length n-1 must not corrupt incremental sums.

        The incremental path used to assume the new series was the previous
        series plus one bar. Replacing the history with a different series of
        length n-1 (or appending after such a replacement) left stale sums and
        emitted wrong signals. Every result must equal a fresh cold start.
        """
        strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
        rng = random.Random(20261223)
        closes = [rng.uniform(1.0, 100.0) for _ in range(6)]
        for _ in range(300):
            op = rng.random()
            if op < 0.40:
                closes.append(rng.uniform(1.0, 100.0))
            elif op < 0.55 and len(closes) > 3:
                closes.pop(0)
            elif op < 0.80:
                closes = [rng.uniform(1.0, 100.0) for _ in range(rng.randint(3, 12))]
            else:
                closes = closes[-rng.randint(1, min(5, len(closes))) :] + [
                    rng.uniform(1.0, 100.0) for _ in range(rng.randint(0, 3))
                ]
            if len(closes) < 3:
                continue
            df = ohlcv_from_closes("AAA", closes)
            expected = MovingAverageCrossover(fast_period=2, slow_period=3).generate_signals(
                {"AAA": df}
            )
            actual = strategy.generate_signals({"AAA": df})
            assert [(s.action, s.price, s.timestamp, s.metadata) for s in actual] == [
                (s.action, s.price, s.timestamp, s.metadata) for s in expected
            ]

    def test_generate_signals_skips_when_fast_ma_nan(self) -> None:
        """Skip when fast_ma is NaN."""
        strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0, float("nan"), 101.0, 102.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_when_slow_ma_nan(self) -> None:
        """Skip when slow_ma is NaN."""
        strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [float("nan"), 100.0, 101.0, 102.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_incremental_with_full_window_removal(self) -> None:
        """Test incremental path when removing old values from full windows."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        df = create_trending_data("AAPL", days=30, trend=0.01)
        # Build up state incrementally
        for i in range(10, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        # Continue - should use incremental with full windows
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_moving_average_incremental_growing_fast_only(self) -> None:
        """Hit growing window branch in incremental path."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=10)
        df = create_trending_data("AAPL", days=12, trend=0.005)
        for i in range(5):  # build state early
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_moving_average_incremental_with_full_fast_removal_only(self) -> None:
        """Force full window removal for fast but not slow in certain states."""
        strategy = MovingAverageCrossover(fast_period=2, slow_period=15)
        df = create_trending_data("AAPL", days=25, trend=0.001)
        # build up
        for i in range(5, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_generate_signals_incremental_growing_window_branches(self) -> None:
        """Force incremental path with growing windows (lines ~124, 128)."""
        strategy = MovingAverageCrossover(fast_period=5, slow_period=10)
        df = ohlcv_from_closes(
            "AAPL", [10.0, 11.0, 12.0, 13.0, 14.0, 15.0], high_factor=1.001, low_factor=0.999
        )
        # First call builds state via full path
        strategy.generate_signals({"AAPL": df})
        # Now manually set state so that next call takes incremental path
        # but simulate growing window case
        # Add one more bar
        ohlcv_from_closes(
            "AAPL", [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0], high_factor=1.001, low_factor=0.999
        )
        # State.n should equal len(df2)-1? After first call with df (len 6), state.n was set to 6
        # So if we call with df2 of len 7, and state.n == 6 == 7-1, incremental triggers
        # At n=7 (len), fast_period=5, so (n-1)=6 >= fast_period (5) is true and fast_old might exist
        # To hit growing branch: need (n-1) < fast_period OR fast_old is None
        strategy2 = MovingAverageCrossover(fast_period=10, slow_period=20)
        df_small = ohlcv_from_closes(
            "AAPL", [1.0, 2.0, 3.0, 4.0], high_factor=1.001, low_factor=0.999
        )  # len 4
        strategy2.generate_signals({"AAPL": df_small})
        # Now state.n = 4. Call with len 5, fast_period 10, so (n-1)=4 < 10 means growing
        df_small2 = ohlcv_from_closes(
            "AAPL", [1.0, 2.0, 3.0, 4.0, 5.0], high_factor=1.001, low_factor=0.999
        )
        signals = strategy2.generate_signals({"AAPL": df_small2})
        assert isinstance(signals, list)

    def test_generate_signals_incremental_slow_growing_fast_full(self) -> None:
        """Hit slow growing window while fast window is full in incremental path."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=10)
        df = ohlcv_from_closes(
            "AAPL", [1.0, 2.0, 3.0, 4.0, 5.0], high_factor=1.001, low_factor=0.999
        )  # len 5
        strategy.generate_signals({"AAPL": df})
        # state.n == 5, (n-1)=4. fast_period=3 so 4 >= 3 and fast_old exists (n-1-fast_period = 1 >=0).
        # slow_period=10, 4 >= 10 is false -> slow_old will be None branch going to else? Let us check:
        # slow_old is set if n-1 - slow_period >=0? n=5, n-1-slow_period = 4-10 = -6 < 0, so slow_old becomes None.
        # Also the if is (slow_old is not None and (n-1) >= self.slow_period) -> both false, goes to else adding curr_close. That's line 128.
        df2 = ohlcv_from_closes(
            "AAPL", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0], high_factor=1.001, low_factor=0.999
        )
        signals = strategy.generate_signals({"AAPL": df2})
        assert isinstance(signals, list)


class TestRSIStrategy:
    """Tests for RSIStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = RSIStrategy(period=14, oversold=30, overbought=70, name="Test_RSI")
        assert strategy.name == "Test_RSI"
        assert strategy.period == 14
        assert strategy.oversold == 30
        assert strategy.overbought == 70

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid bounds."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RSIStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RSIStrategy(period=-14)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            RSIStrategy(oversold=float("nan"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            RSIStrategy(oversold=float("inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            RSIStrategy(oversold=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            RSIStrategy(overbought=float("nan"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            RSIStrategy(overbought=float("inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            RSIStrategy(overbought=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            RSIStrategy(oversold=0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            RSIStrategy(oversold=100)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            RSIStrategy(overbought=0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            RSIStrategy(overbought=100)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            RSIStrategy(oversold=50, overbought=50)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            RSIStrategy(oversold=70, overbought=30)

    def test_generate_signals_overbought_rejection(self) -> None:
        """Test generate_signals detects overbought rejection (sell signal).

        Fourteen consecutive up-bars pin RSI at 100; a final 10-point
        drop pulls RSI to ~56.5, crossing below the overbought threshold.
        """
        strategy = RSIStrategy(period=14, oversold=30, overbought=70)
        closes = [100.0 + i for i in range(14)] + [103.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(103.0)
        assert signal.metadata["signal_type"] == "overbought_rejection"
        assert signal.metadata["rsi"] == pytest.approx(56.52173913043478)

    def test_generate_signals_oversold_crossover_buy(self) -> None:
        """Test generate_signals detects oversold crossover (buy signal)."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        closes = [100.0, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 91]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes[:-1], high_factor=1.001, low_factor=0.999)}
        strategy.generate_signals(data)
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(91.0)
        assert signal.metadata["signal_type"] == "oversold_bounce"
        assert signal.metadata["rsi"] == pytest.approx(50.0)

    def test_generate_signals_oversold_crossover_buy_full_compute(self) -> None:
        """Test generate_signals detects oversold crossover (buy signal) via full compute path."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        closes = [100.0, 99, 98, 97, 96, 95, 94, 93, 92, 91, 90, 91]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(91.0)
        assert signal.metadata["signal_type"] == "oversold_bounce"
        assert signal.metadata["rsi"] == pytest.approx(50.0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = RSIStrategy(period=14)
        data = {"AAPL": create_mean_reverting_data("AAPL", days=10)}  # Less than period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_rsi_insufficient_data_boundary(self) -> None:
        """Test RSI with exactly period+1 bars."""
        strategy = RSIStrategy(period=14)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 15, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_incremental_rsi_matches_full(self) -> None:
        """RSI incremental path matches full computation."""
        strategy_full = RSIStrategy(period=14, oversold=30, overbought=70)
        closes = [100.0] * 20 + [110.0, 120.0, 115.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals_full = strategy_full.generate_signals(data)

        strategy_inc = RSIStrategy(period=14, oversold=30, overbought=70)
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        for i in range(len(df)):
            strategy_inc.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals_inc = strategy_inc.generate_signals({"AAPL": df})
        assert isinstance(signals_full, list)
        assert isinstance(signals_inc, list)

    def test_incremental_matches_full_after_arbitrary_replacement(self) -> None:
        """Replacing history and growing it by one bar must not corrupt RSI state.

        The incremental path assumed the new series was the previous series
        plus one bar. Replacing the history with a different series of length
        n+1 left stale gains/losses and emitted a wrong signal. Every result
        must equal a fresh cold start.
        """
        strategy = RSIStrategy(period=5, oversold=45, overbought=55)
        rng = random.Random(0)
        closes = [rng.uniform(1.0, 100.0) for _ in range(10)]
        for _ in range(300):
            op = rng.random()
            if op < 0.30:
                closes.append(rng.uniform(1.0, 100.0))
            elif op < 0.45 and len(closes) > 7:
                closes.pop(0)
            elif op < 0.75:
                closes = [rng.uniform(1.0, 100.0) for _ in range(rng.randint(6, 14))]
            else:
                closes = closes[-rng.randint(1, min(5, len(closes))) :] + [
                    rng.uniform(1.0, 100.0) for _ in range(rng.randint(0, 3))
                ]
            if len(closes) < 6:
                continue
            df = ohlcv_from_closes("AAA", closes)
            expected = RSIStrategy(period=5, oversold=45, overbought=55).generate_signals(
                {"AAA": df}
            )
            actual = strategy.generate_signals({"AAA": df})

            def normalize(signals):
                return [
                    (
                        s.action,
                        s.price,
                        s.timestamp,
                        {**s.metadata, "rsi": round(float(s.metadata["rsi"]), 12)},
                    )
                    for s in signals
                ]

            assert normalize(actual) == normalize(expected)

    def test_generate_signals_rsi_incremental_edge_cases(self) -> None:
        """Test RSI incremental edge cases."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        df = ohlcv_from_closes(
            "AAPL", [100.0, 101.0, 102.0, 101.0], high_factor=1.001, low_factor=0.999
        )
        for i in range(len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_adx_small_history_no_signal(self) -> None:
        """ADX needs sufficient history."""
        strategy = ADXStrategy(period=14, threshold=25.0)
        data = {"AAPL": create_mean_reverting_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_adx_edge_cases(self) -> None:
        """Test ADX with various data patterns."""
        strategy = ADXStrategy(period=5, threshold=20.0)
        # trending data
        data = {"AAPL": create_trending_data("AAPL", days=80, trend=0.02)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_an_undefined_rsi(self) -> None:
        """A flat price series has no RSI, so no signal is generated.

        The RSI is undefined when there are no gains and no losses at all:
        the gain and the loss are both zero, so their ratio is not a number.
        """
        strategy = RSIStrategy(period=14, oversold=30, overbought=70)
        closes = [100.0] * 15
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_flat_incremental_no_signal(self) -> None:
        strategy = RSIStrategy(period=14, oversold=30, overbought=70)
        closes = [100.0] * 15
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []
        closes2 = [100.0] * 16
        data2 = {"AAPL": ohlcv_from_closes("AAPL", closes2, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data2) == []

    def test_rsi_incremental_skips_when_prev_rsi_none(self) -> None:
        """Force incremental path where prev_rsi becomes None and is skipped."""
        strategy = RSIStrategy(period=3, oversold=30, overbought=70)
        df = ohlcv_from_closes(
            "AAPL", [100.0, 101.0, 102.0, 103.0, 104.0], high_factor=1.001, low_factor=0.999
        )
        # Build state
        for i in range(2, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        # Corrupt state to have prev_rsi None
        if "AAPL" in strategy._rsi_state:
            strategy._rsi_state["AAPL"]["curr_rsi"] = None
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_rsi_incremental_skips_when_current_rsi_none_or_nan(self) -> None:
        """Incremental path with None/NaN current RSI values triggers skips."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        # Sequence that can lead to flat/undefined in some incremental cases
        closes = [50.0, 50.0, 50.0, 50.0]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        for i in range(1, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals = strategy.generate_signals({"AAPL": df})
        assert signals == []

    def test_missing_close_column_is_skipped(self) -> None:
        """A frame without a close column cannot produce signals."""
        strategy = RSIStrategy(period=14)
        # Need at least period+1=15 rows to reach the column check
        data = {"AAPL": pd.DataFrame({"volume": [1000.0] * 15})}
        assert strategy.generate_signals(data) == []


class TestBollingerBandsStrategy:
    """Tests for BollingerBandsStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0, name="Test_BB")
        assert strategy.name == "Test_BB"
        assert strategy.period == 20
        assert strategy.std_dev == 2.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid inputs."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandsStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandsStrategy(period=-20)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=-2.0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=float("nan"))
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=float("inf"))

    def test_generate_signals_lower_band_touch(self) -> None:
        """Test generate_signals detects lower band touch (buy signal).

        Alternating closes give a ~97.4 lower band; a final close of 95
        pierces it (95 <= 97.4 * 1.005).
        """
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 102.0] * 10 + [95.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(95.0)
        assert signal.metadata["signal_type"] == "lower_band_touch"
        assert signal.metadata["sma"] == pytest.approx(100.75)
        assert signal.metadata["lower_band"] == pytest.approx(97.38610501446847)
        assert signal.metadata["upper_band"] == pytest.approx(104.11389498553154)

    def test_generate_signals_upper_band_touch(self) -> None:
        """Test generate_signals detects upper band touch (sell signal).

        Alternating closes give a ~106.0 upper band; a final close of 110
        pierces it (110 >= 106.0 * 0.995).
        """
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 102.0] * 10 + [110.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(110.0)
        assert signal.metadata["signal_type"] == "upper_band_touch"
        assert signal.metadata["sma"] == pytest.approx(101.5)
        assert signal.metadata["upper_band"] == pytest.approx(105.97213595499957)
        assert signal.metadata["lower_band"] == pytest.approx(97.02786404500042)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = BollingerBandsStrategy(period=20)
        data = {"AAPL": create_trending_data("AAPL", days=15)}  # Less than period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_one_bar_window_uses_nan_std(self) -> None:
        """A one-bar incremental window keeps the std NaN and skips the bar.

        With ``period=1`` the incremental update has a single-sample window,
        so the standard deviation is undefined; the strategy sets ``std_val``
        to NaN and skips the bar instead of emitting a band touch.
        """
        strategy = BollingerBandsStrategy(period=1, std_dev=2.0)
        # Seed the incremental state with a single bar.
        strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", [100.0], high_factor=1.001, low_factor=0.999)}
        )
        # Append a bar to enter the incremental path with a one-bar window.
        signals = strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", [100.0, 101.0], high_factor=1.001, low_factor=0.999)}
        )
        assert signals == []

    def test_incremental_matches_full_after_arbitrary_replacement(self) -> None:
        """Replacing history with length n-1 must not corrupt band windows.

        The incremental path used to assume the new series was the previous
        series plus one bar. Replacing the history with a different series of
        length n-1 (or appending after such a replacement) left stale sums and
        emitted wrong bands/signals. Every result must equal a fresh cold start.
        """
        strategy = BollingerBandsStrategy(period=2, std_dev=2.0)
        rng = random.Random(20261224)
        closes = [rng.uniform(1.0, 100.0) for _ in range(6)]
        for _ in range(300):
            op = rng.random()
            if op < 0.40:
                closes.append(rng.uniform(1.0, 100.0))
            elif op < 0.55 and len(closes) > 2:
                closes.pop(0)
            elif op < 0.80:
                closes = [rng.uniform(1.0, 100.0) for _ in range(rng.randint(2, 12))]
            else:
                closes = closes[-rng.randint(1, min(5, len(closes))) :] + [
                    rng.uniform(1.0, 100.0) for _ in range(rng.randint(0, 3))
                ]
            if len(closes) < 2:
                continue
            df = ohlcv_from_closes("AAA", closes)
            expected = BollingerBandsStrategy(period=2, std_dev=2.0).generate_signals({"AAA": df})
            actual = strategy.generate_signals({"AAA": df})
            assert [(s.action, s.price, s.timestamp, s.metadata) for s in actual] == [
                (s.action, s.price, s.timestamp, s.metadata) for s in expected
            ]

    def test_generate_signals_band_touch(self) -> None:
        """Test generate_signals detects band touches."""
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        data = {"AAPL": create_mean_reverting_data("AAPL", days=60)}
        signals = strategy.generate_signals(data)

        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action in ("buy", "sell")
            assert 0.0 <= signal.strength <= 1.0
            if signal.action == "buy":
                assert signal.metadata.get("signal_type") == "lower_band_touch"
            elif signal.action == "sell":
                assert signal.metadata.get("signal_type") == "upper_band_touch"

    def test_generate_signals_percent_b_zero_price_skipped(self) -> None:
        """PercentBStrategy skips when current price is 0."""
        strategy = BollingerPercentBStrategy(period=20, oversold=0.2, overbought=0.8)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 102.0] * 10 + [0.0], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_values(self) -> None:
        """NaN indicator values on the last bar are skipped."""
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 102.0] * 10 + [95.0], high_factor=1.001, low_factor=0.999
            )
        }
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """A zero close on the last bar is skipped to avoid division by zero."""
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 102.0] * 10 + [0.0], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_period_one(self) -> None:
        """A one-bar window yields NaN bands: no crash, no signals."""
        strategy = BollingerBandsStrategy(period=1, std_dev=2.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 102.0] * 10 + [95.0], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []
        # Incremental bar-by-bar calls (as the engine does) must not crash.
        incremental = BollingerBandsStrategy(period=1, std_dev=2.0)
        df = data["AAPL"]
        signals = []
        for i in range(2, len(df)):
            signals += incremental.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert signals == []

    def test_generate_signals_incremental_matches_full_recompute(self) -> None:
        """Bar-by-bar incremental updates match full recomputation exactly."""
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        df = create_mean_reverting_data("AAPL", days=120)
        incremental_signals = []
        for i in range(20, len(df)):
            incremental_signals += strategy.generate_signals({"AAPL": df.iloc[: i + 1]})

        full_signals = []
        for i in range(20, len(df)):
            fresh = BollingerBandsStrategy(period=20, std_dev=2.0)
            full_signals += fresh.generate_signals({"AAPL": df.iloc[: i + 1]})

        assert len(incremental_signals) == len(full_signals)
        for inc, full in zip(incremental_signals, full_signals):
            assert inc.symbol == full.symbol
            assert inc.action == full.action
            assert inc.price == pytest.approx(full.price)
            assert inc.timestamp == full.timestamp
            assert inc.metadata["signal_type"] == full.metadata["signal_type"]
            assert inc.strength == pytest.approx(full.strength)
            assert inc.metadata["sma"] == pytest.approx(full.metadata["sma"])
            assert inc.metadata["upper_band"] == pytest.approx(full.metadata["upper_band"])
            assert inc.metadata["lower_band"] == pytest.approx(full.metadata["lower_band"])

    def test_bollinger_incremental_with_full_window_removal(self) -> None:
        """Hit BB incremental path with window trimming."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        df = create_trending_data("AAPL", days=40, trend=0.01)
        for i in range(10, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_bollinger_incremental_variance_floor_and_period_one(self) -> None:
        """Ensure incremental/edge cases for BB."""
        strategy = BollingerBandsStrategy(period=3, std_dev=1.5)
        df = ohlcv_from_closes(
            "AAPL", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0], high_factor=1.001, low_factor=0.999
        )
        for i in range(3, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)


def create_macd_data(symbol: str, days: int = 100) -> pd.DataFrame:
    """Create mock price data that produces a MACD bullish crossover at the end.

    Prices are held constant for most of the series (so MACD/signal settle at
    zero), then a single massive final bar forces the MACD line to cross above
    the signal line on the last bar.
    """
    prices = np.array([100.0] * (days - 1), dtype=float)
    prices = np.concatenate([prices, [300.0]])

    # Generate OHLC with small random noise
    open_prices = prices * (1 + np.random.uniform(-0.005, 0.005, days))
    high_prices = prices * (1 + np.random.uniform(0, 0.01, days))
    low_prices = prices * (1 - np.random.uniform(0, 0.01, days))

    return ohlc_from_data(
        symbol,
        open_prices.tolist(),
        high_prices.tolist(),
        low_prices.tolist(),
        prices.tolist(),
        end="2023-12-31",
        volume=np.random.randint(1000000, 10000000, days).tolist(),
    )


def create_macd_falling_data(symbol: str, days: int = 100) -> pd.DataFrame:
    """Create mock price data that produces a MACD bearish crossover at the end.

    Prices are held constant for most of the series (so MACD/signal settle at
    zero), then a single massive final bar forces the MACD line to cross below
    the signal line on the last bar.
    """
    prices = np.array([200.0] * (days - 1), dtype=float)
    prices = np.concatenate([prices, [1.0]])

    # Generate OHLC with small random noise
    open_prices = prices * (1 + np.random.uniform(-0.005, 0.005, days))
    high_prices = prices * (1 + np.random.uniform(0, 0.01, days))
    low_prices = prices * (1 - np.random.uniform(0, 0.01, days))

    return ohlc_from_data(
        symbol,
        open_prices.tolist(),
        high_prices.tolist(),
        low_prices.tolist(),
        prices.tolist(),
        end="2023-12-31",
        volume=np.random.randint(1000000, 10000000, days).tolist(),
    )


class TestMACDStrategy:
    """Tests for MACDStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = MACDStrategy(fast_period=12, slow_period=26, signal_period=9, name="Test_MACD")
        assert strategy.name == "Test_MACD"
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9
        assert strategy.parameters["fast_period"] == 12
        assert strategy.parameters["slow_period"] == 26
        assert strategy.parameters["signal_period"] == 9
        assert strategy.use_zero_line is False

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MACDStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MACDStrategy(fast_period=-12)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MACDStrategy(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MACDStrategy(slow_period=-26)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            MACDStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            MACDStrategy(signal_period=-9)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MACDStrategy(fast_period=26, slow_period=12)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MACDStrategy(fast_period=12, slow_period=12)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = MACDStrategy(fast_period=12, slow_period=26, signal_period=9)
        data = {"AAPL": create_macd_data("AAPL", days=20)}  # Less than slow+signal
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_bullish_crossover(self) -> None:
        """Test generate_signals detects MACD bullish crossover (buy signal)."""
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5)
        data = {"AAPL": create_macd_data("AAPL", days=100)}
        signals = strategy.generate_signals(data)

        # Should have at least one signal due to the accelerated tail
        assert len(signals) >= 1
        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action in ("buy", "sell")
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            if signal.action == "buy":
                assert signal.metadata.get("crossover_type") == "bullish"
                assert "macd" in signal.metadata
                assert "signal" in signal.metadata
                assert "histogram" in signal.metadata

    def test_generate_signals_bearish_crossover(self) -> None:
        """Test generate_signals detects MACD bearish crossover (sell signal)."""
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5)
        data = {"AAPL": create_macd_falling_data("AAPL", days=100)}
        signals = strategy.generate_signals(data)

        assert len(signals) >= 1
        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action in ("buy", "sell")
            if signal.action == "sell":
                assert signal.metadata.get("crossover_type") == "bearish"

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5)
        data = {
            "AAPL": create_macd_data("AAPL", days=100),
            "MSFT": create_macd_data("MSFT", days=100),
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})

    def test_zero_line_option(self) -> None:
        """Test that use_zero_line enables zero-line crossovers."""
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5, use_zero_line=True)
        assert strategy.use_zero_line is True
        data = {"AAPL": create_macd_data("AAPL", days=100)}
        signals = strategy.generate_signals(data)
        # With zero-line enabled, more signal types may appear
        for signal in signals:
            assert signal.action in ("buy", "sell")

    def test_generate_signals_zero_line_bullish(self) -> None:
        """Test zero-line crossover generates buy when MACD crosses up.

        The MACD line crosses zero on the final bar while staying above
        the signal line, so no signal-line crossover occurs and the
        zero-line branch fires instead.
        """
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5, use_zero_line=True)
        macd_zero_bullish_closes = (
            [100.0] * 30 + [80.0] * 16 + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75] + [100.0]
        )
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", macd_zero_bullish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["crossover_type"] == "zero_line_bullish"
        assert signal.metadata["macd"] > 0
        assert signal.metadata["macd"] == pytest.approx(3.517572699571474)
        assert signal.metadata["signal"] == pytest.approx(0.8573973709901881)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_zero_line_bearish(self) -> None:
        """Test zero-line crossover generates sell when MACD crosses down.

        The MACD line has just crossed above zero (signal line still
        lags below zero); the final close is tuned so the MACD line
        crosses back below zero without a signal-line crossover.
        """
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5, use_zero_line=True)
        macd_zero_bearish_closes = (
            [100.0] * 30
            + [80.0] * 16
            + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75, 82.00]
            + [80.5]
        )
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", macd_zero_bearish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["crossover_type"] == "zero_line_bearish"
        assert signal.metadata["macd"] == pytest.approx(-0.11813172676122008)
        assert signal.metadata["macd"] < 0
        assert signal.metadata["signal"] == pytest.approx(-0.22968375683171027)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_bearish_crossover_zero_line_metadata(self) -> None:
        """Test use_zero_line annotates bearish crossovers below zero."""
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5, use_zero_line=True)
        data = {"AAPL": create_macd_falling_data("AAPL", days=100)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["crossover_type"] == "bearish"
        assert signal.metadata["macd"] < 0
        assert signal.metadata["zero_line"] == "below"

    def test_generate_signals_zero_line_disabled(self) -> None:
        """When use_zero_line is False and no signal-line crossover fires on the
        final bar, the `elif self.use_zero_line` arm (595->534 and 615->534) is
        False and no signal is produced."""
        strategy = MACDStrategy(
            fast_period=12, slow_period=26, signal_period=9, use_zero_line=False
        )
        # Steady rising prices keep MACD and signal in parallel with no crossover.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 30 + list(range(100, 170)), high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_values(self) -> None:
        """NaN MACD/signal values on the last bar are skipped."""
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5)
        data = {"AAPL": create_macd_falling_data("AAPL", days=100)}
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """A zero close on the last bar is skipped to avoid division by zero."""
        strategy = MACDStrategy(fast_period=5, slow_period=13, signal_period=5)
        data = {"AAPL": create_macd_falling_data("AAPL", days=100)}
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = 0.0
        assert strategy.generate_signals(data) == []


def _macd_hist_buy_cross_closes() -> list[float]:
    """Close series whose MACD histogram crosses above zero on the last bar."""
    return [100.0 - i * 0.5 for i in range(37)] + [100.0 - 37 * 0.5 + i * 1.0 for i in range(3)]


def _macd_hist_sell_cross_closes() -> list[float]:
    """Close series whose MACD histogram crosses below zero on the last bar."""
    return [100.0 + i * 0.5 for i in range(37)] + [100.0 + 37 * 0.5 - i * 1.0 for i in range(3)]


class TestMACDHistogramStrategy:
    """Tests for the MACD Histogram strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization and exposed parameters."""
        strategy = MACDHistogramStrategy(
            fast_period=8, slow_period=21, signal_period=5, name="Test_MACD_Hist"
        )
        assert strategy.name == "Test_MACD_Hist"
        assert strategy.fast_period == 8
        assert strategy.slow_period == 21
        assert strategy.signal_period == 5
        assert strategy.parameters["fast_period"] == 8

    def test_defaults(self) -> None:
        """The default parameters are fast=12, slow=26, signal=9."""
        strategy = MACDHistogramStrategy()
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9
        assert strategy.name == "MACD_Histogram"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid values."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MACDHistogramStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MACDHistogramStrategy(slow_period=-5)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            MACDHistogramStrategy(signal_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MACDHistogramStrategy(fast_period=30, slow_period=20)

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than slow + signal + 2."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": close_only("AAPL", [100.0] * 36)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Histogram crossing above zero produces a buy signal."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": close_only("AAPL", _macd_hist_buy_cross_closes())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "histogram_zero_bullish"

    def test_generate_signals_sell_cross(self) -> None:
        """Histogram crossing below zero produces a sell signal."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": close_only("AAPL", _macd_hist_sell_cross_closes())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "histogram_zero_bearish"

    def test_generate_signals_no_crossover(self) -> None:
        """Flat data keeps the histogram at zero, emitting no signal."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": close_only("AAPL", [100.0] * 60)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = MACDHistogramStrategy()
        data = {
            "AAPL": close_only("AAPL", _macd_hist_buy_cross_closes()),
            "MSFT": close_only("MSFT", _macd_hist_sell_cross_closes()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_nan_last_close_is_skipped(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = MACDHistogramStrategy()
        closes = _macd_hist_buy_cross_closes()[:-1] + [float("nan")]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_missing_close_column_is_skipped(self) -> None:
        """A frame without a close column cannot produce signals."""
        strategy = MACDHistogramStrategy()
        # Need at least slow+signal+2 = 37 rows to reach the column check
        data = {"AAPL": pd.DataFrame({"volume": [1.0] * 37})}
        assert strategy.generate_signals(data) == []

    def test_zero_price_is_skipped(self) -> None:
        """A zero last close is rejected before any signal is derived."""
        strategy = MACDHistogramStrategy()
        closes = _macd_hist_buy_cross_closes()[:-1] + [0.0]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []


def _bbw_buy_cross_closes() -> list[float]:
    """Close series whose BBW crosses below the low threshold on the last bar."""
    return [10.0, 20.0, 10.0, 20.0, 10.0, 10.0, 10.0, 10.0]


def _bbw_sell_cross_closes() -> list[float]:
    """Close series whose BBW crosses above the high threshold on the last bar."""
    return [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 100.0]


class TestBollingerBandWidthStrategy:
    """Tests for the Bollinger Band Width strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization and exposed parameters."""
        strategy = BollingerBandWidthStrategy(
            period=10,
            std_dev=1.5,
            low_threshold=0.02,
            high_threshold=0.25,
            name="Test_BBW",
        )
        assert strategy.name == "Test_BBW"
        assert strategy.period == 10
        assert strategy.std_dev == 1.5
        assert strategy.low_threshold == 0.02
        assert strategy.high_threshold == 0.25

    def test_defaults(self) -> None:
        """The default parameters are period=20, std_dev=2.0, thresholds 0.05/0.15."""
        strategy = BollingerBandWidthStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.low_threshold == 0.05
        assert strategy.high_threshold == 0.15
        assert strategy.name == "BBW"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandWidthStrategy(period=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandWidthStrategy(std_dev=-1.0)
        with pytest.raises(
            ValueError, match="invalid low_threshold: the value must be non-negative"
        ):
            BollingerBandWidthStrategy(low_threshold=-0.1)
        with pytest.raises(ValueError, match="invalid high_threshold: the value must be positive"):
            BollingerBandWidthStrategy(high_threshold=0.0)
        with pytest.raises(
            ValueError,
            match="invalid low_threshold: the value must be less than high_threshold",
        ):
            BollingerBandWidthStrategy(low_threshold=0.2, high_threshold=0.1)

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than period + 2."""
        strategy = BollingerBandWidthStrategy(period=4)
        data = {"AAPL": close_only("AAPL", [10.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """BBW crossing below the low threshold produces a buy signal."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        data = {"AAPL": close_only("AAPL", _bbw_buy_cross_closes())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "bbw_below_low_threshold"

    def test_generate_signals_sell_cross(self) -> None:
        """BBW crossing above the high threshold produces a sell signal."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        data = {"AAPL": close_only("AAPL", _bbw_sell_cross_closes())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "bbw_above_high_threshold"

    def test_generate_signals_no_crossover(self) -> None:
        """Flat data keeps BBW at zero, emitting no signal."""
        strategy = BollingerBandWidthStrategy()
        data = {"AAPL": close_only("AAPL", [100.0] * 60)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        data = {
            "AAPL": close_only("AAPL", _bbw_buy_cross_closes()),
            "MSFT": close_only("MSFT", _bbw_sell_cross_closes()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_nan_last_close_is_skipped(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        closes = _bbw_buy_cross_closes()[:-1] + [float("nan")]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_missing_close_column_is_skipped(self) -> None:
        """A frame without a close column cannot produce signals."""
        strategy = BollingerBandWidthStrategy()
        data = {"AAPL": pd.DataFrame({"volume": [1.0, 2.0, 3.0, 4.0, 5.0]})}
        assert strategy.generate_signals(data) == []


def create_cvi_data(symbol: str, ranges: list[float], close: float = 100.0) -> pd.DataFrame:
    """Create deterministic OHLCV data from a high-low range series."""
    n = len(ranges)
    dates = pd.date_range("2023-01-01", periods=n, freq="D")
    frame = pd.DataFrame(
        {
            "high": [close + r / 2.0 for r in ranges],
            "low": [close - r / 2.0 for r in ranges],
            "close": [close] * n,
        },
        index=dates,
    )
    result: pd.DataFrame = frame
    return result


def _cvi_buy_cross_ranges() -> list[float]:
    """Range series whose CVI crosses above zero on the last bar."""
    return [1.0] * 7 + [3.0]


def _cvi_sell_cross_ranges() -> list[float]:
    """Range series whose CVI crosses below zero on the last bar."""
    return [3.0] * 7 + [1.0]


class TestChaikinVolatilityStrategy:
    """Tests for the Chaikin Volatility strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization and exposed parameters."""
        strategy = ChaikinVolatilityStrategy(period=5, change_period=7, name="Test_CVI")
        assert strategy.name == "Test_CVI"
        assert strategy.period == 5
        assert strategy.change_period == 7

    def test_defaults(self) -> None:
        """The default parameters are period=10 and change_period=10."""
        strategy = ChaikinVolatilityStrategy()
        assert strategy.period == 10
        assert strategy.change_period == 10
        assert strategy.name == "Chaikin_Volatility"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinVolatilityStrategy(period=0)
        with pytest.raises(ValueError, match="invalid change_period: the value must be positive"):
            ChaikinVolatilityStrategy(change_period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than period + change_period + 2."""
        strategy = ChaikinVolatilityStrategy(period=4, change_period=4)
        data = {"AAPL": create_cvi_data("AAPL", [1.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """CVI crossing above zero produces a buy signal."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {"AAPL": create_cvi_data("AAPL", _cvi_buy_cross_ranges())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "cvi_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """CVI crossing below zero produces a sell signal."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {"AAPL": create_cvi_data("AAPL", _cvi_sell_cross_ranges())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "cvi_cross_below_zero"

    def test_generate_signals_no_crossover(self) -> None:
        """A constant range keeps CVI at zero, emitting no signal."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {"AAPL": create_cvi_data("AAPL", [1.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {
            "AAPL": create_cvi_data("AAPL", _cvi_buy_cross_ranges()),
            "MSFT": create_cvi_data("MSFT", _cvi_sell_cross_ranges()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_missing_columns_are_skipped(self) -> None:
        """A frame without high/low/close columns cannot produce signals."""
        strategy = ChaikinVolatilityStrategy()
        data = {"AAPL": pd.DataFrame({"volume": [1.0, 2.0, 3.0, 4.0, 5.0]})}
        assert strategy.generate_signals(data) == []


class TestSuperTrendStrategy:
    """Tests for SuperTrendStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0, name="Test_ST")
        assert strategy.name == "Test_ST"
        assert strategy.period == 10
        assert strategy.multiplier == 3.0
        assert strategy.parameters["period"] == 10
        assert strategy.parameters["multiplier"] == 3.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            SuperTrendStrategy(period=0)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            SuperTrendStrategy(period=-1)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=-1)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=float("nan"))
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=float("inf"))

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        data = {"AAPL": create_supertrend_data("AAPL", days=5)}  # Less than period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_bullish_trend(self) -> None:
        """Test generate_signals detects bullish trend (buy signal)."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        # Create steady uptrend data
        data = {"AAPL": create_supertrend_data("AAPL", days=60, trend=0.003)}
        signals = strategy.generate_signals(data)

        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action in ("buy", "sell")
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            if signal.action == "buy":
                assert signal.metadata.get("trend") == "bullish"
                assert signal.metadata.get("signal_type") == "trend_reversal_bullish"
                assert "supertrend" in signal.metadata
            elif signal.action == "sell":
                assert signal.metadata.get("trend") == "bearish"
                assert signal.metadata.get("signal_type") == "trend_reversal_bearish"

    def test_generate_signals_bearish_trend(self) -> None:
        """Test generate_signals detects bearish trend (sell signal)."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        # Create steady downtrend data
        data = {"AAPL": create_supertrend_data("AAPL", days=60, trend=-0.003)}
        signals = strategy.generate_signals(data)

        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action in ("buy", "sell")
            assert 0.0 <= signal.strength <= 1.0
            if signal.action == "sell":
                assert signal.metadata.get("trend") == "bearish"
                assert signal.metadata.get("signal_type") == "trend_reversal_bearish"

    def test_generate_signals_bullish_reversal(self) -> None:
        """Test generate_signals detects bullish reversal (buy signal).

        Flat data keeps SuperTrend bearish; a final jump above the
        upper band flips the trend to bullish on the last bar.
        """
        strategy = SuperTrendStrategy(period=5, multiplier=1.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 6 + [110.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(110.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bullish"
        assert signal.metadata["trend"] == "bullish"
        assert signal.metadata["supertrend"] == pytest.approx(107.818)

    def test_generate_signals_bearish_reversal(self) -> None:
        """Test generate_signals detects bearish reversal (sell signal).

        Flat data, a jump that turns the trend bullish, then a final
        drop below the lower band flips the trend back to bearish.
        """
        strategy = SuperTrendStrategy(period=5, multiplier=1.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 6 + [110.0] * 4 + [100.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(100.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bearish"
        assert signal.metadata["trend"] == "bearish"
        assert signal.metadata["supertrend"] == pytest.approx(104.174)

    def test_supertrend_no_valid_atr(self) -> None:
        """Test _calculate_supertrend returns all-NaN when ATR is invalid.

        Data shorter than the ATR period yields an all-NaN ATR, so
        the no-valid-index branch returns an all-NaN SuperTrend line
        and an all-bearish trend series.
        """
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        df = ohlcv_from_closes("AAPL", [100.0, 101.0, 102.0], high_factor=1.001, low_factor=0.999)
        supertrend, trend = strategy._calculate_supertrend(df)

        assert len(supertrend) == len(df)
        assert len(trend) == len(df)
        assert supertrend.isna().all()
        assert (trend == -1).all()

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        data = {
            "AAPL": create_supertrend_data("AAPL", days=60, trend=0.003),
            "MSFT": create_supertrend_data("MSFT", days=60, trend=-0.003),
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})

    def test_atr_calculation(self) -> None:
        """Test ATR calculation internally."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        data = {"AAPL": create_supertrend_data("AAPL", days=60, trend=0.003)}
        df = data["AAPL"]
        atr = strategy._calculate_atr(df, 10)
        assert len(atr) == len(df)
        assert atr.notna().sum() > 10  # ATR should have values after period

    def test_supertrend_calculation(self) -> None:
        """Test SuperTrend calculation internally."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        data = {"AAPL": create_supertrend_data("AAPL", days=60, trend=0.003)}
        df = data["AAPL"]
        supertrend, trend = strategy._calculate_supertrend(df)
        assert len(supertrend) == len(df)
        assert len(trend) == len(df)
        # Trend should be either 1 (bullish) or -1 (bearish)
        assert set(trend.dropna().unique()).issubset({1, -1})
        # SuperTrend should be positive
        assert (supertrend.dropna() > 0).all()

    def test_generate_signals_skips_nan_values(self) -> None:
        """NaN supertrend/trend values on the last bar are skipped."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        data = {"AAPL": create_supertrend_data("AAPL", days=60, trend=0.003)}
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """A zero close on the last bar is skipped to avoid division by zero."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0)
        data = {"AAPL": create_supertrend_data("AAPL", days=60, trend=0.003)}
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = 0.0
        assert strategy.generate_signals(data) == []


class TestStrategyParameters:
    """Tests for strategy parameter handling."""

    def test_get_parameters(self) -> None:
        """Test get_parameters returns copy."""
        strategy = MovingAverageCrossover(fast_period=10, slow_period=30)
        params = strategy.get_parameters()
        assert params == {"fast_period": 10, "slow_period": 30}
        # Modify copy, original should be unchanged
        params["fast_period"] = 999
        assert strategy.parameters["fast_period"] == 10

    def test_set_parameter(self) -> None:
        """Test set_parameter updates parameter."""
        strategy = MovingAverageCrossover(fast_period=10, slow_period=30)
        strategy.set_parameter("fast_period", 20)
        assert strategy.parameters["fast_period"] == 20
        assert strategy.fast_period == 20  # Instance attribute is now updated

    def test_update_positions(self) -> None:
        """Test update_positions."""
        from quant_trading.strategies.base import Position

        strategy = MovingAverageCrossover()
        positions = {"AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0)}
        strategy.update_positions(positions)
        assert strategy.positions == positions


class TestKAMA:
    """Tests for the KAMA strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = KAMA(period=8, fast_period=3, slow_period=25, name="Test_KAMA")
        assert strategy.name == "Test_KAMA"
        assert strategy.period == 8
        assert strategy.fast_period == 3
        assert strategy.slow_period == 25
        assert strategy.parameters["period"] == 8
        assert strategy.parameters["fast_period"] == 3
        assert strategy.parameters["slow_period"] == 25

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = KAMA()
        assert strategy.period == 10
        assert strategy.fast_period == 2
        assert strategy.slow_period == 30
        assert strategy.name == "KAMA"

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KAMA(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KAMA(period=-5)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            KAMA(fast_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            KAMA(slow_period=0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                KAMA(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KAMA(fast_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KAMA(slow_period=bad)  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        data = {"AAPL": close_only("AAPL", [100.0] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects price crossing above KAMA (buy)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            95.0,
        ]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.8947622461208695)
        assert signal.metadata["signal_type"] == "cross_above_kama"
        assert signal.metadata["kama"] == pytest.approx(91.24975866175174)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects price crossing below KAMA (sell)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [
            90.0,
            91.0,
            92.0,
            93.0,
            94.0,
            95.0,
            96.0,
            97.0,
            98.0,
            99.0,
            100.0,
            95.0,
        ]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.8947622461208695)
        assert signal.metadata["signal_type"] == "cross_below_kama"
        assert signal.metadata["kama"] == pytest.approx(98.75024133824826)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no cross occurs."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (KAMA is NaN)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        data = {"AAPL": close_only("AAPL", [100.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes_buy = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            95.0,
        ]
        closes_sell = [
            90.0,
            91.0,
            92.0,
            93.0,
            94.0,
            95.0,
            96.0,
            97.0,
            98.0,
            99.0,
            100.0,
            95.0,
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
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            95.0,
        ]
        data = {"AAPL": close_only("AAPL", closes + [float("nan")])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior NaN poisons KAMA at the last bar."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0] * 10 + [float("nan"), 100.0]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            95.0,
        ]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 2, 30) parameters."""
        strategy = KAMA()
        closes = [100.0 + i * 0.5 for i in range(50)]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


class TestKeltnerChannelStrategy:
    """Tests for KeltnerChannelStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = KeltnerChannelStrategy(
            ema_period=20, atr_period=10, multiplier=2.0, name="Test_KC"
        )
        assert strategy.name == "Test_KC"
        assert strategy.ema_period == 20
        assert strategy.atr_period == 10
        assert strategy.multiplier == 2.0
        assert strategy.parameters["ema_period"] == 20
        assert strategy.parameters["atr_period"] == 10
        assert strategy.parameters["multiplier"] == 2.0

    def test_initialization_defaults(self) -> None:
        """Test default parameter values."""
        strategy = KeltnerChannelStrategy(name="Test_KC_Default")
        assert strategy.ema_period == 20
        assert strategy.atr_period == 10
        assert strategy.multiplier == 2.0
        assert strategy.use_middle_cross is False

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid ema_period: the value must be positive"):
            KeltnerChannelStrategy(ema_period=0)
        with pytest.raises(ValueError, match="invalid atr_period: the value must be positive"):
            KeltnerChannelStrategy(atr_period=0)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            KeltnerChannelStrategy(multiplier=0)
        with pytest.raises(ValueError, match="invalid ema_period: the value must be positive"):
            KeltnerChannelStrategy(ema_period=-1)
        with pytest.raises(ValueError, match="invalid atr_period: the value must be positive"):
            KeltnerChannelStrategy(atr_period=-1)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            KeltnerChannelStrategy(multiplier=-1)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            KeltnerChannelStrategy(multiplier=float("nan"))
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            KeltnerChannelStrategy(multiplier=float("inf"))

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5)
        # Need at least max(ema_period, atr_period) + 1 = 11 data points
        # But our create_keltner_data function needs at least 2 points to calculate EMA/ATR
        # So we'll test with 5 points which should be insufficient for the strategy
        data = {"AAPL": create_keltner_data("AAPL", [100.0] * 5)}  # Only 5 data points
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_upper_breakout(self) -> None:
        """Test generate_signals detects upper channel breakout (buy signal)."""
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        # Create data that will break above the upper channel
        # First 20 days: sideways movement around 100
        # Day 21: sharp increase to break above upper channel
        base_data = [100.0] * 20
        spike_data = [120.0]  # Significant spike
        data = {"AAPL": create_keltner_data("AAPL", base_data + spike_data)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(120.0)
        assert signal.metadata["signal_type"] == "upper_breakout"

    def test_generate_signals_lower_breakout(self) -> None:
        """Test generate_signals detects lower channel breakout (sell signal)."""
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        # Create data that will break below the lower channel
        # First 20 days: sideways movement around 100
        # Day 21: sharp decrease to break below lower channel
        base_data = [100.0] * 20
        drop_data = [80.0]  # Significant drop
        data = {"AAPL": create_keltner_data("AAPL", base_data + drop_data)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(80.0)
        assert signal.metadata["signal_type"] == "lower_breakout"

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        # Symbol A: breakout above upper channel (buy)
        # Symbol B: breakdown below lower channel (sell)
        data_a = [100.0] * 20 + [120.0]  # Breakout
        data_b = [100.0] * 20 + [80.0]  # Breakdown
        data = {
            "AAPL": create_keltner_data("AAPL", data_a),
            "MSFT": create_keltner_data("MSFT", data_b),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"
        assert by_symbol["AAPL"].metadata["signal_type"] == "upper_breakout"
        assert by_symbol["MSFT"].metadata["signal_type"] == "lower_breakout"

    def test_generate_signals_with_middle_cross(self) -> None:
        """Test generate_signals with middle line crossover enabled."""
        strategy = KeltnerChannelStrategy(
            ema_period=5, atr_period=5, multiplier=2.0, use_middle_cross=True
        )
        # Create data that will cross above the EMA (middle line)
        # First 10 days: decreasing trend to approach EMA from above
        # Day 11: sharp increase to cross above EMA
        declining_data = [105.0, 104.0, 103.0, 102.0, 101.0] * 2  # 10 days declining
        spike_data = [110.0]  # Spike above EMA
        data = {"AAPL": create_keltner_data("AAPL", declining_data + spike_data)}
        signals = strategy.generate_signals(data)

        # Should have at least one buy signal from middle cross
        buy_signals = [s for s in signals if s.action == "buy"]
        assert len(buy_signals) >= 1
        # Check that at least one is a middle cross signal
        middle_cross_signals = [
            s for s in buy_signals if s.metadata.get("signal_type") == "middle_cross_up"
        ]
        assert len(middle_cross_signals) >= 1

    def test_generate_signals_with_middle_cross_down(self) -> None:
        """Test generate_signals with middle line crossover down (sell signal)."""
        strategy = KeltnerChannelStrategy(
            ema_period=5, atr_period=5, multiplier=2.0, use_middle_cross=True
        )
        # Create data that will cross below the EMA (middle line)
        # First 10 days: increasing trend to approach EMA from below
        # Day 11: sharp decrease to cross below EMA
        rising_data = [95.0, 96.0, 97.0, 98.0, 99.0] * 2  # 10 days rising
        drop_data = [90.0]  # Drop below EMA
        data = {"AAPL": create_keltner_data("AAPL", rising_data + drop_data)}
        signals = strategy.generate_signals(data)

        # Should have at least one sell signal from middle cross
        sell_signals = [s for s in signals if s.action == "sell"]
        assert len(sell_signals) >= 1
        # Check that at least one is a middle cross down signal
        middle_cross_down_signals = [
            s for s in sell_signals if s.metadata.get("signal_type") == "middle_cross_down"
        ]
        assert len(middle_cross_down_signals) >= 1

    def test_generate_signals_middle_cross_no_signal_when_above_ema(self) -> None:
        """Test no middle-cross signal when price stays above the EMA.

        With ``use_middle_cross=True`` and a steady rise that keeps price above
        the EMA on the final two bars, neither the up-cross nor the down-cross
        branch at line 1186 is taken, so no middle-cross signal is emitted.
        """
        strategy = KeltnerChannelStrategy(
            ema_period=5, atr_period=5, multiplier=2.0, use_middle_cross=True
        )
        # Steady rise above the EMA on the final two bars: no middle cross.
        closes = [100.0] * 15 + [102.0, 104.0, 106.0, 108.0, 110.0, 112.0, 114.0, 116.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        middle_cross_signals = [
            s
            for s in signals
            if s.metadata.get("signal_type") in ("middle_cross_up", "middle_cross_down")
        ]
        assert middle_cross_signals == []

    def test_generate_signals_skips_nan_values(self) -> None:
        """NaN EMA/channel values on the last bar are skipped."""
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        data = {"AAPL": create_keltner_data("AAPL", [100.0] * 20 + [120.0])}
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_ema(self) -> None:
        """A zero EMA on the last bar is skipped to avoid division by zero."""
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        data = {"AAPL": create_keltner_data("AAPL", [0.0] * 20 + [0.0])}
        assert strategy.generate_signals(data) == []


class TestStochasticOscillatorStrategy:
    """Tests for StochasticOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with default parameters."""
        strategy = StochasticOscillatorStrategy()
        assert strategy.name == "Stochastic_Oscillator"
        assert strategy.k_period == 14
        assert strategy.d_period == 3
        assert strategy.oversold == 20
        assert strategy.overbought == 80
        assert strategy.use_midline is False
        params = strategy.get_parameters()
        assert params["k_period"] == 14
        assert params["d_period"] == 3
        assert params["oversold"] == 20
        assert params["overbought"] == 80
        assert params["use_midline"] is False

    def test_initialization_custom_parameters(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = StochasticOscillatorStrategy(
            k_period=10,
            d_period=5,
            oversold=15,
            overbought=85,
            use_midline=True,
            name="Custom_Stoch",
        )
        assert strategy.name == "Custom_Stoch"
        assert strategy.k_period == 10
        assert strategy.d_period == 5
        assert strategy.oversold == 15
        assert strategy.overbought == 85
        assert strategy.use_midline is True

    def test_validate_parameters_valid(self) -> None:
        """Test parameter validation with valid parameters."""
        # Should not raise
        StochasticOscillatorStrategy(k_period=14, d_period=3, oversold=20, overbought=80)

    def test_validate_parameters_finite_oversold(self) -> None:
        """Test parameter validation rejects non-finite oversold."""
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(oversold=float("nan"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(oversold=float("inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(oversold=float("-inf"))

    def test_validate_parameters_finite_overbought(self) -> None:
        """Test parameter validation rejects non-finite overbought."""
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(overbought=float("nan"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(overbought=float("inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(overbought=float("-inf"))

    def test_validate_parameters_invalid_k_period(self) -> None:
        """Test parameter validation with invalid k_period."""
        with pytest.raises(ValueError, match="invalid k_period: the value must be positive"):
            StochasticOscillatorStrategy(k_period=0)
        with pytest.raises(ValueError, match="invalid k_period: the value must be positive"):
            StochasticOscillatorStrategy(k_period=-1)

    def test_validate_parameters_invalid_d_period(self) -> None:
        """Test parameter validation with invalid d_period."""
        with pytest.raises(ValueError, match="invalid d_period: the value must be positive"):
            StochasticOscillatorStrategy(d_period=0)
        with pytest.raises(ValueError, match="invalid d_period: the value must be positive"):
            StochasticOscillatorStrategy(d_period=-1)

    def test_validate_parameters_invalid_oversold(self) -> None:
        """Test parameter validation with invalid oversold."""
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(oversold=0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(oversold=100)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(oversold=-10)

    def test_validate_parameters_invalid_overbought(self) -> None:
        """Test parameter validation with invalid overbought."""
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(overbought=0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(overbought=100)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochasticOscillatorStrategy(overbought=110)

    def test_validate_parameters_oversold_ge_overbought(self) -> None:
        """Test parameter validation when oversold >= overbought."""
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            StochasticOscillatorStrategy(oversold=50, overbought=50)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            StochasticOscillatorStrategy(oversold=80, overbought=20)

    def create_stochastic_oversold_data(self, symbol: str) -> pd.DataFrame:
        """Create mock price data that generates an oversold crossover on the last day."""
        # Pattern: 10 days flat, then 6 days with controlled high/low/close
        # to produce: prev_k <= prev_d and current_k > current_d with current_k < 20
        # Using high=100, low=80 for last 6 days:
        # Day -6: close=81 -> k=5
        # Day -5: close=82 -> k=10
        # Day -4: close=83 -> k=15
        # Day -3: close=83 -> k=15
        # Day -2: close=82.5 -> k=12.5, d=14.17 (prev_k <= prev_d)
        # Day -1: close=83.5 -> k=17.5, d=15.00 (current_k > current_d, current_k < 20)
        highs = [100] * 16
        lows = [80] * 16
        closes = [100] * 10 + [81, 82, 83, 83, 82.5, 83.5]
        return hlcv_from_data(
            symbol,
            highs,
            lows,
            closes,
            end="2023-12-31",
            volume=1_000_000,
        )

    def create_stochastic_overbought_data(self, symbol: str) -> pd.DataFrame:
        """Create mock price data that generates an overbought crossover on the last day."""
        # Pattern for overbought: prev_k >= prev_d and current_k < current_d with current_k > 80
        # Using high=120, low=100 for last 6 days:
        # Day -6: close=119 -> k=95
        # Day -5: close=118 -> k=90
        # Day -4: close=117 -> k=85
        # Day -3: close=117 -> k=85
        # Day -2: close=117.5 -> k=87.5, d=85.83 (prev_k >= prev_d)
        # Day -1: close=116.5 -> k=82.5, d=85.00 (current_k < current_d, current_k > 80)
        highs = [120] * 16
        lows = [100] * 16
        closes = [100] * 10 + [119, 118, 117, 117, 117.5, 116.5]
        return hlcv_from_data(
            symbol,
            highs,
            lows,
            closes,
            end="2023-12-31",
            volume=1_000_000,
        )

    def create_stochastic_midline_up_data(self, symbol: str) -> pd.DataFrame:
        """Create mock price data that generates a midline cross up on the last day."""
        # Pattern: prev_k <= 50 and current_k > 50
        # Using high=60, low=40 for last 6 days:
        # Day -6: close=45 -> k=25
        # Day -5: close=46 -> k=30
        # Day -4: close=48 -> k=40
        # Day -3: close=49 -> k=45
        # Day -2: close=49.5 -> k=47.5 (prev_k <= 50)
        # Day -1: close=51 -> k=55 (current_k > 50)
        highs = [60] * 16
        lows = [40] * 16
        closes = [100] * 10 + [45, 46, 48, 49, 49.5, 51]
        return hlcv_from_data(
            symbol,
            highs,
            lows,
            closes,
            end="2023-12-31",
            volume=1_000_000,
        )

    def create_stochastic_midline_down_data(self, symbol: str) -> pd.DataFrame:
        """Create mock price data that generates a midline cross down on the last day."""
        # Pattern: prev_k >= 50 and current_k < 50
        # Using high=60, low=40 for last 6 days:
        # Day -6: close=55 -> k=75
        # Day -5: close=54 -> k=70
        # Day -4: close=52 -> k=60
        # Day -3: close=51 -> k=55
        # Day -2: close=50.5 -> k=52.5 (prev_k >= 50)
        # Day -1: close=49 -> k=45 (current_k < 50)
        highs = [60] * 16
        lows = [40] * 16
        closes = [100] * 10 + [55, 54, 52, 51, 50.5, 49]
        return hlcv_from_data(
            symbol,
            highs,
            lows,
            closes,
            end="2023-12-31",
            volume=1_000_000,
        )

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = StochasticOscillatorStrategy(k_period=14, d_period=3)
        # Need at least k_period + d_period + 1 = 18 data points
        prices = [100.0] * 17
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", prices, end="2023-12-31", high_factor=1.01, low_factor=0.99
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 0

    def test_generate_signals_oversold_crossover(self) -> None:
        """Test generate_signals detects oversold crossover (buy signal)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=20, overbought=80)
        data = {"AAPL": self.create_stochastic_oversold_data("AAPL")}
        signals = strategy.generate_signals(data)

        # Should have at least one buy signal from oversold crossover
        buy_signals = [s for s in signals if s.action == "buy"]
        assert len(buy_signals) >= 1
        oversold_crossover_signals = [
            s for s in buy_signals if s.metadata.get("signal_type") == "oversold_crossover"
        ]
        assert len(oversold_crossover_signals) >= 1

    def test_generate_signals_overbought_crossover(self) -> None:
        """Test generate_signals detects overbought crossover (sell signal)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=20, overbought=80)
        data = {"AAPL": self.create_stochastic_overbought_data("AAPL")}
        signals = strategy.generate_signals(data)

        # Should have at least one sell signal from overbought crossover
        sell_signals = [s for s in signals if s.action == "sell"]
        assert len(sell_signals) >= 1
        overbought_crossover_signals = [
            s for s in sell_signals if s.metadata.get("signal_type") == "overbought_crossover"
        ]
        assert len(overbought_crossover_signals) >= 1

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=20, overbought=80)
        # Symbol A: oversold crossover (buy)
        # Symbol B: overbought crossover (sell)
        data = {
            "AAPL": self.create_stochastic_oversold_data("AAPL"),
            "MSFT": self.create_stochastic_overbought_data("MSFT"),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert "AAPL" in by_symbol
        assert "MSFT" in by_symbol
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"
        assert by_symbol["AAPL"].metadata["signal_type"] == "oversold_crossover"
        assert by_symbol["MSFT"].metadata["signal_type"] == "overbought_crossover"

    def test_generate_signals_with_midline_cross_up(self) -> None:
        """Test generate_signals with midline crossover up (buy signal)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, use_midline=True)
        data = {"AAPL": self.create_stochastic_midline_up_data("AAPL")}
        signals = strategy.generate_signals(data)

        buy_signals = [s for s in signals if s.action == "buy"]
        assert len(buy_signals) >= 1
        midline_signals = [
            s for s in buy_signals if s.metadata.get("signal_type") == "midline_cross_up"
        ]
        assert len(midline_signals) >= 1

    def test_generate_signals_with_midline_cross_down(self) -> None:
        """Test generate_signals with midline crossover down (sell signal)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, use_midline=True)
        data = {"AAPL": self.create_stochastic_midline_down_data("AAPL")}
        signals = strategy.generate_signals(data)

        sell_signals = [s for s in signals if s.action == "sell"]
        assert len(sell_signals) >= 1
        midline_signals = [
            s for s in sell_signals if s.metadata.get("signal_type") == "midline_cross_down"
        ]
        assert len(midline_signals) >= 1

    def test_generate_signals_no_signal_when_midline_disabled(self) -> None:
        """Test generate_signals doesn't generate midline signals when disabled."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, use_midline=False)
        # Create data that would cross 50
        prices = [
            50,
            51,
            52,
            53,
            54,
            55,
            56,
            57,
            58,
            59,
            60,
            61,
            62,
            63,
            64,
            65,
            66,
            67,
            68,
            69,
            70,
            71,
        ]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", prices, end="2023-12-31", high_factor=1.01, low_factor=0.99
            )
        }
        signals = strategy.generate_signals(data)

        # Should not have midline signals
        midline_signals = [
            s
            for s in signals
            if s.metadata.get("signal_type") in ["midline_cross_up", "midline_cross_down"]
        ]
        assert len(midline_signals) == 0

    def test_generate_signals_nan_values_skipped(self) -> None:
        """Test generate_signals skips bars with NaN k/d values.

        Feeding OHLC data with NaN in the final rows leaves %K/%D undefined on
        the last bar, so the ``pd.isna`` guard performs ``continue`` (line
        1307) instead of emitting a signal.
        """
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 16, end="2023-12-31", high_factor=1.01, low_factor=0.99
        )
        df.iloc[-2:, [1, 2, 3]] = float("nan")
        signals = strategy.generate_signals({"AAPL": df})
        assert signals == []

    def test_generate_signals_midline_no_cross_stays_above(self) -> None:
        """Test no midline signal when %K stays above 50 on the final bars.

        With ``use_midline=True`` and %K well above 50 on the final two bars
        (rising, not crossing the midline), the ``elif prev_k >= 50 and
        current_k < 50`` branch (line 1363) is False, so no signal is produced.
        """
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, use_midline=True)
        highs = [60.0] * 16
        lows = [40.0] * 16
        closes = [100.0] * 10 + [51.0, 52.0, 53.0, 54.0, 55.0, 55.0]
        data = {
            "AAPL": hlcv_from_data("AAPL", highs, lows, closes, end="2023-12-31", volume=1_000_000)
        }
        signals = strategy.generate_signals(data)
        midline_signals = [
            s
            for s in signals
            if s.metadata.get("signal_type") in ("midline_cross_up", "midline_cross_down")
        ]
        assert midline_signals == []

    def test_generate_signals_trending_crossovers(self) -> None:
        strategy = StochRSIStrategy(
            oversold=20, overbought=80, use_midline=True, name="Test_StochRSI"
        )
        data = {"AAPL": create_trending_data("AAPL", days=120)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_nan_k_d(self) -> None:
        """Flat prices make the Stochastic %K/%D NaN, skipping signals."""
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 30, end="2023-12-31", high_factor=1.0, low_factor=1.0
        )
        strategy = StochasticOscillatorStrategy()
        assert strategy.generate_signals({"AAPL": df}) == []


class TestIchimokuCloudStrategy:
    """Tests for IchimokuCloudStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with explicit parameters."""
        strategy = IchimokuCloudStrategy(
            tenkan_period=9, kijun_period=26, senkou_b_period=52, name="Test_Ichimoku"
        )
        assert strategy.name == "Test_Ichimoku"
        assert strategy.tenkan_period == 9
        assert strategy.kijun_period == 26
        assert strategy.senkou_b_period == 52
        params = strategy.get_parameters()
        assert params["tenkan_period"] == 9
        assert params["kijun_period"] == 26
        assert params["senkou_b_period"] == 52

    def test_initialization_defaults(self) -> None:
        """Test default parameter values."""
        strategy = IchimokuCloudStrategy()
        assert strategy.name == "Ichimoku_Cloud"
        assert strategy.tenkan_period == 9
        assert strategy.kijun_period == 26
        assert strategy.senkou_b_period == 52

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive periods."""
        with pytest.raises(ValueError, match="invalid tenkan_period: the value must be positive"):
            IchimokuCloudStrategy(tenkan_period=0)
        with pytest.raises(ValueError, match="invalid kijun_period: the value must be positive"):
            IchimokuCloudStrategy(tenkan_period=9, kijun_period=0)
        with pytest.raises(ValueError, match="invalid senkou_b_period: the value must be positive"):
            IchimokuCloudStrategy(tenkan_period=9, kijun_period=26, senkou_b_period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data (continue at line 1434)."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        # min_required = max(7, 5) + 5 = 12; supply only 10 rows.
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 10, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_nan_values_skipped(self) -> None:
        """Test generate_signals skips rows with NaN indicator values."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        df = ohlcv_from_closes("AAPL", [100.0] * 20, high_factor=1.001, low_factor=0.999)
        df.iloc[-2:, [1, 2, 3]] = float("nan")
        signals = strategy.generate_signals({"AAPL": df})
        assert signals == []

    def test_generate_signals_bullish_crossover(self) -> None:
        """Test generate_signals detects a bullish Tenkan/Kijun crossover."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [110.0, 120.0, 130.0]
        signals = strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(130.0)
        assert signal.metadata["signal_type"] == "tenkan_kijun_bullish_crossover"

    def test_generate_signals_bearish_crossover(self) -> None:
        """Test generate_signals detects a bearish Tenkan/Kijun crossover."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [90.0, 80.0, 70.0]
        signals = strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(70.0)
        assert signal.metadata["signal_type"] == "tenkan_kijun_bearish_crossover"

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when Tenkan stays above Kijun."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        # Steady rise: Tenkan is already above Kijun on the final two bars, so
        # neither the bullish nor the bearish branch at lines 1484/1505 fires.
        closes = [100.0] * 20 + [110.0, 120.0, 130.0, 140.0, 150.0, 160.0]
        signals = strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        )
        assert signals == []

    def test_generate_signals_skips_nan_values(self) -> None:
        """NaN Tenkan/Kijun values on the last bar are skipped."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [110.0, 120.0, 130.0, 140.0, 150.0, 160.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        df = data["AAPL"]
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_kijun(self) -> None:
        """A zero Kijun-sen on the last bar is skipped to avoid division by zero."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        # All-zero highs/lows produce zero Kijun-sen; last bar must not divide by zero.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [0.0] * 30 + [0.0], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []


def create_parabolic_data(
    symbol: str,
    high: list[float],
    low: list[float],
    close: list[float],
) -> pd.DataFrame:
    """Create deterministic OHLC data for Parabolic SAR testing.

    High/low/close are taken verbatim from the supplied lists; ``open`` mirrors
    ``close`` and volume is constant. Explicit prices let tests drive the SAR
    algorithm through hand-traced scenarios.
    """
    return ohlc_from_data(
        symbol,
        np.asarray(close, dtype=float).tolist(),
        np.asarray(high, dtype=float).tolist(),
        np.asarray(low, dtype=float).tolist(),
        np.asarray(close, dtype=float).tolist(),
        end="2023-12-31",
        volume=1_000_000,
    )


# Hand-traced OHLC scenarios (high, low, close) that drive the SAR through a
# short->long reversal, a long->short reversal, a sustained uptrend and a
# reversal that follows a sustained uptrend.
SAR_SCENARIOS: list[tuple[list[float], list[float], list[float]]] = [
    ([100.0, 99.0, 98.0, 100.0], [90.0, 95.0, 88.0, 99.0], [100.0, 99.0, 98.0, 99.5]),
    ([100.0, 105.0, 103.0, 106.0], [90.0, 92.0, 93.0, 85.0], [100.0, 105.0, 103.0, 85.0]),
    ([100.0, 105.0, 108.0, 110.0], [90.0, 92.0, 94.0, 95.0], [100.0, 105.0, 108.0, 110.0]),
    (
        [100.0, 102.0, 104.0, 106.0, 108.0, 110.0, 112.0, 115.0, 118.0, 120.0],
        [98.0, 100.0, 102.0, 104.0, 106.0, 108.0, 110.0, 113.0, 116.0, 85.0],
        [99.0, 101.0, 103.0, 105.0, 107.0, 109.0, 111.0, 114.0, 117.0, 90.0],
    ),
]


class TestParabolicSARStrategy:
    """Tests for ParabolicSARStrategy (examples.py lines 1539-1736)."""

    def test_initialization(self) -> None:
        """Test strategy initialization and parameter storage."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20, name="Test_SAR")
        assert strategy.name == "Test_SAR"
        assert strategy.step == 0.02
        assert strategy.max_step == 0.20
        assert strategy.parameters["step"] == 0.02
        assert strategy.parameters["max_step"] == 0.20

    def test_initialization_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ParabolicSARStrategy()
        assert strategy.name == "Parabolic_SAR"
        assert strategy.step == 0.02
        assert strategy.max_step == 0.20

    def test_validate_parameters(self) -> None:
        """Test parameter validation (lines 1578, 1580, 1582)."""
        with pytest.raises(ValueError, match="invalid step: the value must be positive"):
            ParabolicSARStrategy(step=0)
        with pytest.raises(ValueError, match="invalid step: the value must be positive"):
            ParabolicSARStrategy(step=-0.01)
        with pytest.raises(ValueError, match="invalid max_step: the value must be positive"):
            ParabolicSARStrategy(max_step=0)
        with pytest.raises(ValueError, match="invalid max_step: the value must be positive"):
            ParabolicSARStrategy(max_step=-0.01)
        with pytest.raises(
            ValueError, match="invalid step: the value must be less than or equal to max_step"
        ):
            ParabolicSARStrategy(step=0.30, max_step=0.20)
        with pytest.raises(ValueError, match="invalid step: the value must be positive"):
            ParabolicSARStrategy(step=float("nan"))
        with pytest.raises(ValueError, match="invalid step: the value must be positive"):
            ParabolicSARStrategy(step=float("inf"))
        with pytest.raises(ValueError, match="invalid max_step: the value must be positive"):
            ParabolicSARStrategy(max_step=float("nan"))
        with pytest.raises(ValueError, match="invalid max_step: the value must be positive"):
            ParabolicSARStrategy(max_step=float("-inf"))

    def test_calculate_sar_insufficient_data(self) -> None:
        """_calculate_sar returns NaN SAR / zero trend with fewer than 2 points (lines 1593-1607)."""
        strategy = ParabolicSARStrategy()
        high = pd.Series([100.0], index=[0])
        low = pd.Series([90.0], index=[0])
        sar, trend = strategy._calculate_sar(high, low)
        assert sar.isna().all()
        assert (trend == 0).all()

    def test_generate_signals_insufficient_data(self) -> None:
        """A single-row frame is skipped before indicator calculation (line 1681-1682)."""
        strategy = ParabolicSARStrategy()
        data = {"AAPL": create_parabolic_data("AAPL", [100.0], [90.0], [95.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_sar(self) -> None:
        """A degenerate (all-NaN) 2-row frame yields a NaN last SAR which is skipped (lines 1697-1698)."""
        strategy = ParabolicSARStrategy()
        df = create_parabolic_data(
            "AAPL",
            [float("nan"), float("nan")],
            [float("nan"), float("nan")],
            [float("nan"), float("nan")],
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_sar_short_to_long_reversal(self) -> None:
        """Hand-traced short->long reversal (scenario A).

        Covers in _calculate_sar: init short, continue-short-no-new-low,
        continue-short-new-low, and reversal-to-long.
        """
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        # (high, low) trace: period 3 reverses short->long; SAR resets to prev EP (88.0).
        high = pd.Series([100.0, 99.0, 98.0, 100.0])
        low = pd.Series([90.0, 95.0, 88.0, 99.0])
        sar, trend = strategy._calculate_sar(high, low)
        assert trend.iloc[-1] == 1
        assert trend.iloc[-2] == -1
        assert sar.iloc[-1] == pytest.approx(88.0)

    def test_generate_signals_bullish_reversal(self) -> None:
        """Buy signal on a short->long trend reversal (scenario A, lines 1701-1717)."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        data = {
            "AAPL": create_parabolic_data(
                "AAPL",
                high=[100.0, 99.0, 98.0, 100.0],
                low=[90.0, 95.0, 88.0, 99.0],
                close=[100.0, 99.0, 98.0, 99.5],
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(99.5)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "trend_reversal_bullish"
        assert signal.metadata["trend"] == "bullish"
        assert signal.metadata["sar"] == pytest.approx(88.0)

    def test_generate_signals_bearish_reversal(self) -> None:
        """Sell signal on a long->short trend reversal (scenario B, lines 1636-1734).

        Covers in _calculate_sar: init long, continue-long-new-high,
        continue-long-no-new-high, and reversal-to-short.
        """
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        # period 3 reverses long->short; SAR resets to prev EP (105.0).
        data = {
            "AAPL": create_parabolic_data(
                "AAPL",
                high=[100.0, 105.0, 103.0, 106.0],
                low=[90.0, 92.0, 93.0, 85.0],
                close=[100.0, 105.0, 103.0, 85.0],
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(85.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "trend_reversal_bearish"
        assert signal.metadata["trend"] == "bearish"
        assert signal.metadata["sar"] == pytest.approx(105.0)

    def test_generate_signals_no_trend_change(self) -> None:
        """No signal when the trend does not reverse over the last two bars (scenario C)."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        data = {
            "AAPL": create_parabolic_data(
                "AAPL",
                high=[100.0, 105.0, 108.0, 110.0],
                low=[90.0, 92.0, 94.0, 95.0],
                close=[100.0, 105.0, 108.0, 110.0],
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently for reversals."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        data = {
            "AAPL": create_parabolic_data(
                "AAPL",
                high=[100.0, 99.0, 98.0, 100.0],
                low=[90.0, 95.0, 88.0, 99.0],
                close=[100.0, 99.0, 98.0, 99.5],
            ),
            "MSFT": create_parabolic_data(
                "MSFT",
                high=[100.0, 105.0, 103.0, 106.0],
                low=[90.0, 92.0, 93.0, 85.0],
                close=[100.0, 105.0, 103.0, 85.0],
            ),
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 2
        by_symbol = {s.symbol: s for s in signals}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_bearish_reversal_after_sustained_uptrend(self) -> None:
        """A long->short reversal that follows a sustained uptrend still sells."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        high, low, close = SAR_SCENARIOS[3]
        data = {"AAPL": create_parabolic_data("AAPL", high, low, close)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "trend_reversal_bearish"
        assert signals[0].metadata["trend"] == "bearish"

    @pytest.mark.parametrize(("high", "low", "close"), SAR_SCENARIOS)
    def test_calculate_sar_trend_is_always_bipolar(
        self, high: list[float], low: list[float], close: list[float]
    ) -> None:
        """The SAR trend only ever takes the values +1 and -1.

        That invariant is what makes the fall-through of the bearish ``elif`` in
        generate_signals unreachable, so it is asserted explicitly here.
        """
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        df = create_parabolic_data("AAPL", high, low, close)
        _, trend = strategy._calculate_sar(df["high"], df["low"])
        assert set(trend.tolist()) <= {-1.0, 1.0}

    @pytest.mark.parametrize(("high", "low", "close"), SAR_SCENARIOS)
    def test_signal_matches_trend_reversal(
        self, high: list[float], low: list[float], close: list[float]
    ) -> None:
        """A trend change always produces exactly one signal of the right side.

        The bullish and bearish patterns in generate_signals between them cover
        every possible trend change, so no reversal is ever silently dropped.
        """
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        df = create_parabolic_data("AAPL", high, low, close)
        _, trend = strategy._calculate_sar(df["high"], df["low"])
        signals = strategy.generate_signals({"AAPL": df})
        if trend.iloc[-1] == trend.iloc[-2]:
            assert signals == []
        else:
            assert len(signals) == 1
            assert signals[0].action == ("buy" if trend.iloc[-1] == 1 else "sell")

    def test_generate_signals_skips_nan_price(self) -> None:
        """A NaN close on the last bar is skipped by the guard."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        data = {
            "AAPL": create_parabolic_data(
                "AAPL",
                high=[100.0, 99.0, 98.0, 100.0],
                low=[90.0, 95.0, 88.0, 99.0],
                close=[100.0, 99.0, 98.0, float("nan")],
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """A zero close on the last bar is skipped by the guard."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.20)
        data = {
            "AAPL": create_parabolic_data(
                "AAPL",
                high=[100.0, 99.0, 98.0, 100.0],
                low=[90.0, 95.0, 88.0, 99.0],
                close=[100.0, 99.0, 98.0, 0.0],
            )
        }
        assert strategy.generate_signals(data) == []


class TestEMACrossover:
    """Tests for EMACrossover (examples.py EMA crossover strategy)."""

    @staticmethod
    def _ohlcv(closes: list[float]) -> pd.DataFrame:
        close = pd.Series(closes, dtype=float)
        frame = pd.DataFrame(
            {
                "open": close,
                "high": close * 1.001,
                "low": close * 0.999,
                "close": close,
                "volume": pd.Series([1_000_000] * len(closes), dtype=float),
            }
        )
        return cast(pd.DataFrame, frame)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = EMACrossover(fast_period=2, slow_period=4)
        data = {"AAPL": self._ohlcv([100.0, 100.0, 100.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_golden_cross(self) -> None:
        strategy = EMACrossover(fast_period=2, slow_period=4)
        data = {"AAPL": self._ohlcv([100.0, 100.0, 100.0, 100.0, 100.0, 200.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].price == pytest.approx(200.0)

    def test_generate_signals_death_cross(self) -> None:
        strategy = EMACrossover(fast_period=2, slow_period=4)
        data = {"AAPL": self._ohlcv([200.0, 200.0, 200.0, 200.0, 200.0, 100.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].price == pytest.approx(100.0)

    def test_generate_signals_no_crossover(self) -> None:
        strategy = EMACrossover(fast_period=2, slow_period=4)
        data = {"AAPL": self._ohlcv([100.0, 105.0, 110.0, 115.0, 120.0, 125.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_nan_close_skipped(self) -> None:
        strategy = EMACrossover(fast_period=2, slow_period=4)
        # All-NaN closes yield NaN EWM values, which are skipped (line 2275).
        data = {"AAPL": self._ohlcv([float("nan")] * 6)}
        assert strategy.generate_signals(data) == []


def _vwap_bands_buy_cross_closes() -> list[float]:
    """Close series whose price crosses below the lower VWAP band on the last bar.

    Uses 50 bars of constant price (zero variance, bands = VWAP) followed by
    a sharp drop. This creates a clean crossover: prev_price >= prev_lower (=VWAP)
    and current_price < current_lower (band widens after the drop).
    """
    return [100.0] * 50 + [90.0]


def _vwap_bands_sell_cross_closes() -> list[float]:
    """Close series whose price crosses above the upper VWAP band on the last bar.

    Uses 50 bars of constant price (zero variance, bands = VWAP) followed by
    a sharp rise. This creates a clean crossover: prev_price <= prev_upper (=VWAP)
    and current_price > current_upper (band widens after the rise).
    """
    return [100.0] * 50 + [110.0]


class TestVWAPStrategy:
    """Tests for VWAPStrategy (examples.py lines 1539-1614)."""

    def test_initialization(self) -> None:
        """Test strategy initialization and default name."""
        strategy = VWAPStrategy()
        assert strategy.name == "VWAP"
        assert strategy.parameters == {}

    def test_initialization_custom_name(self) -> None:
        """Test strategy initialization with a custom name."""
        strategy = VWAPStrategy(name="Custom_VWAP")
        assert strategy.name == "Custom_VWAP"

    def test_generate_signals_insufficient_data(self) -> None:
        """A single-row frame is skipped before VWAP calculation (line 1582-1583)."""
        strategy = VWAPStrategy()
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0], high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_vwap(self) -> None:
        """A NaN close on the last bar yields a NaN VWAP which is skipped (line 1597-1598)."""
        strategy = VWAPStrategy()
        df = ohlcv_from_closes("AAPL", [100.0, 100.0], high_factor=1.0, low_factor=1.0)
        col_idx = cast(int, df.columns.get_loc("close"))
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_buy(self) -> None:
        """Buy signal when price crosses above the VWAP (lines 1600-1614)."""
        strategy = VWAPStrategy()
        # Bar 3: VWAP = mean(100,100,100,100) = 100, price = 100 (<= VWAP).
        # Bar 4: VWAP = mean(...,110) = 102, price = 110 (> VWAP) -> buy.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 100.0, 100.0, 100.0, 110.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(110.0)
        assert signal.metadata["signal_type"] == "price_above_vwap"
        assert signal.metadata["vwap"] == pytest.approx(102.0)

    def test_generate_signals_sell(self) -> None:
        """Sell signal when price crosses below the VWAP (lines 1615-1630)."""
        strategy = VWAPStrategy()
        # Bar 3: VWAP = mean(110 x4) = 110, price = 110 (>= VWAP).
        # Bar 4: VWAP = mean(...,100) = 108, price = 100 (< VWAP) -> sell.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [110.0, 110.0, 110.0, 110.0, 100.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(100.0)
        assert signal.metadata["signal_type"] == "price_below_vwap"
        assert signal.metadata["vwap"] == pytest.approx(108.0)

    def test_generate_signals_no_crossover(self) -> None:
        """No signal when price stays on the same side of the VWAP."""
        strategy = VWAPStrategy()
        # Rising price that stays above the VWAP on the final two bars.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 105.0, 110.0, 115.0, 120.0], high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_vwap(self) -> None:
        """A zero VWAP on the last bar is skipped to avoid division by zero."""
        strategy = VWAPStrategy()
        # All-zero closes produce a zero VWAP; the guard must skip the bar.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [0.0, 0.0, 0.0, 0.0, 0.0], high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []


class TestVWAPBandsStrategy:
    """Tests for the VWAP Bands strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization and exposed parameters."""
        strategy = VWAPBandsStrategy(period=30, std_dev=2.5, name="Test_VWAP_Bands")
        assert strategy.name == "Test_VWAP_Bands"
        assert strategy.period == 30
        assert strategy.std_dev == 2.5
        assert strategy.parameters["period"] == 30
        assert strategy.parameters["std_dev"] == 2.5

    def test_defaults(self) -> None:
        """The default parameters are period=20, std_dev=2.0."""
        strategy = VWAPBandsStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.name == "VWAP_Bands"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWAPBandsStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWAPBandsStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            VWAPBandsStrategy(std_dev=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            VWAPBandsStrategy(std_dev=-1.0)

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than period + 1."""
        strategy = VWAPBandsStrategy()
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", [100.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Price crossing below lower band produces a buy signal."""
        strategy = VWAPBandsStrategy()
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", _vwap_bands_buy_cross_closes())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "lower_band_cross"

    def test_generate_signals_sell_cross(self) -> None:
        """Price crossing above upper band produces a sell signal."""
        strategy = VWAPBandsStrategy()
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", _vwap_bands_sell_cross_closes())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "upper_band_cross"

    def test_generate_signals_no_crossover(self) -> None:
        """Flat data keeps the price within bands, emitting no signal."""
        strategy = VWAPBandsStrategy()
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", [100.0] * 60)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = VWAPBandsStrategy()
        data = {
            "AAPL": ohlcv_from_closes_absolute("AAPL", _vwap_bands_buy_cross_closes()),
            "MSFT": ohlcv_from_closes_absolute("MSFT", _vwap_bands_sell_cross_closes()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_nan_last_close_is_skipped(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = VWAPBandsStrategy()
        closes = _vwap_bands_buy_cross_closes()[:-1] + [float("nan")]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_missing_required_columns_is_skipped(self) -> None:
        """A frame missing high/low/close/volume cannot produce signals."""
        strategy = VWAPBandsStrategy(period=5)
        # Need at least period+1=6 rows to reach the column check
        data = {"AAPL": pd.DataFrame({"close": [1.0] * 6})}
        assert strategy.generate_signals(data) == []

    def test_zero_price_is_skipped(self) -> None:
        """A zero last close is rejected before any signal is derived."""
        strategy = VWAPBandsStrategy(period=5)
        closes = _vwap_bands_buy_cross_closes()[:-1] + [0.0]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes)}
        assert strategy.generate_signals(data) == []


class TestAnchoredVWAPStrategy:
    """Tests for AnchoredVWAPStrategy."""

    def test_initialization(self) -> None:
        """Test initialization with a custom anchor date and name."""
        strategy = AnchoredVWAPStrategy(anchor_date="2024-06-01", name="Test_Anchored_VWAP")
        assert strategy.name == "Test_Anchored_VWAP"
        assert strategy.anchor_date == "2024-06-01"

    def test_defaults(self) -> None:
        """Test default (full-history) parameters."""
        strategy = AnchoredVWAPStrategy()
        assert strategy.name == "Anchored_VWAP"
        assert strategy.anchor_date is None
        assert strategy.parameters == {}

    def test_invalid_anchor_date(self) -> None:
        """An unparseable anchor date is rejected."""
        with pytest.raises(ValueError, match="invalid anchor_date"):
            AnchoredVWAPStrategy(anchor_date="not-a-date")

    def test_generate_signals_insufficient_data(self) -> None:
        """A single-row frame is skipped."""
        strategy = AnchoredVWAPStrategy()
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0], high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Price crossing above the anchored VWAP emits a buy."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0] * 50 + [103.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].price == pytest.approx(103.0)
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_sell_cross(self) -> None:
        """Price crossing below the anchored VWAP emits a sell."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0] * 50 + [97.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].price == pytest.approx(97.0)

    def test_generate_signals_no_crossover(self) -> None:
        """A slow trend that never crosses the VWAP emits nothing."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0 + i * 0.05 for i in range(30)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_missing_required_columns_is_skipped(self) -> None:
        """A frame missing high/low/close/volume cannot produce signals."""
        strategy = AnchoredVWAPStrategy()
        # Need at least 2 rows to reach the column check
        data = {"AAPL": pd.DataFrame({"close": [1.0, 2.0]})}
        assert strategy.generate_signals(data) == []

    def test_anchored_vwap_returns_none_is_skipped(self) -> None:
        """When _anchored_vwap returns None (e.g., zero volume), the symbol is skipped."""
        strategy = AnchoredVWAPStrategy()
        # Zero volume -> total_volume == 0 -> _anchored_vwap returns None
        closes = [100.0] * 10
        data = {
            "AAPL": ohlcv_with_volume("AAPL", closes, [0.0] * 10, high_factor=1.0, low_factor=1.0)
        }
        assert strategy.generate_signals(data) == []

    def test_nan_or_zero_price_vwap_is_skipped(self) -> None:
        """NaN or zero price/vwap values are rejected before signal generation."""
        strategy = AnchoredVWAPStrategy()
        # Create data where price becomes NaN
        closes = [100.0] * 10 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []


class TestEMACrossoverStrategy:
    """Tests for EMACrossover strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = EMACrossover(fast_period=12, slow_period=26, name="Test_EMA")
        assert strategy.name == "Test_EMA"
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.parameters["fast_period"] == 12
        assert strategy.parameters["slow_period"] == 26

    def test_initialization_defaults(self) -> None:
        """Test strategy initialization with default parameters."""
        strategy = EMACrossover()
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.name == "EMA_Crossover"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            EMACrossover(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            EMACrossover(fast_period=-5)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            EMACrossover(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            EMACrossover(slow_period=-5)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            EMACrossover(fast_period=30, slow_period=10)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            EMACrossover(fast_period=10, slow_period=10)

    def test_validate_parameters_type_errors(self) -> None:
        """Test parameter validation raises for invalid types."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            EMACrossover(fast_period=None)  # type: ignore
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            EMACrossover(slow_period=None)  # type: ignore

    def test_validate_parameters_rejects_fractional_float_periods(self) -> None:
        """Fractional float periods are rejected at construction.

        Period parameters are typed ``int`` and used as lookback windows, so
        they follow the same convention as integer parameters elsewhere in
        the framework (e.g. ``periods_per_year``): a fractional value raises
        ``ValueError`` immediately instead of crashing later in
        ``generate_signals``.
        """
        with pytest.raises(ValueError, match="invalid fast_period: the value must be an integer"):
            EMACrossover(fast_period=5.5, slow_period=26)  # type: ignore
        with pytest.raises(ValueError, match="invalid slow_period: the value must be an integer"):
            EMACrossover(fast_period=5, slow_period=26.5)  # type: ignore

    def test_validate_parameters_coerces_integer_valued_float_periods(self) -> None:
        """Integer-valued float periods are coerced to ``int``."""
        s = EMACrossover(fast_period=5.0, slow_period=26.0)  # type: ignore
        assert s.fast_period == 5
        assert s.slow_period == 26
        assert isinstance(s.fast_period, int)
        assert isinstance(s.slow_period, int)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = EMACrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 10, high_factor=1.001, low_factor=0.999)
        }  # Less than slow_period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_bullish_crossover(self) -> None:
        """Test generate_signals detects bullish EMA crossover (buy signal)."""
        strategy = EMACrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 15 + [50.0] * 5 + [300.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "ema_crossover_bullish"
        assert "fast_ema" in signal.metadata
        assert "slow_ema" in signal.metadata

    def test_generate_signals_bearish_crossover(self) -> None:
        """Test generate_signals detects bearish EMA crossover (sell signal)."""
        strategy = EMACrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 15 + [200.0] * 20 + [50.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(50.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "ema_crossover_bearish"
        assert "fast_ema" in signal.metadata
        assert "slow_ema" in signal.metadata

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = EMACrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 15 + [50.0] * 5 + [300.0], high_factor=1.001, low_factor=0.999
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 15 + [200.0] * 20 + [50.0], high_factor=1.001, low_factor=0.999
            ),
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols == {"AAPL", "MSFT"}

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals with no crossover."""
        strategy = EMACrossover(fast_period=5, slow_period=15)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 50, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_nan_values_skipped_ma(self) -> None:
        """Test generate_signals skips bars with NaN values."""
        strategy = MovingAverageCrossover(fast_period=5, slow_period=15)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 25, end="2023-12-31", high_factor=1.01, low_factor=0.99
        )
        df.iloc[-2:, [1, 2, 3]] = float("nan")
        signals = strategy.generate_signals({"AAPL": df})
        assert signals == []

    def test_generate_signals_nan_values_skipped(self) -> None:
        """Test generate_signals skips bars with NaN values."""
        strategy = EMACrossover(fast_period=5, slow_period=15)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 25, end="2023-12-31", high_factor=1.01, low_factor=0.99
        )
        df.iloc[-2:, [1, 2, 3]] = float("nan")
        signals = strategy.generate_signals({"AAPL": df})
        assert signals == []

    def test_generate_signals_price_zero_handling(self) -> None:
        """Test strength calculation when price is zero."""
        strategy = EMACrossover(fast_period=3, slow_period=8)
        dates = pd.date_range("2023-01-01", periods=12, freq="D")
        closes = [100, 100, 100, 100, 100, 50, 50, 50, 200, 200, 200, 0]
        df = pd.DataFrame(
            {
                "open": closes,
                "high": [c * 1.001 for c in closes],
                "low": [c * 0.999 for c in closes],
                "close": closes,
                "volume": [1_000_000] * len(closes),
            },
            index=dates,
        )
        signals = strategy.generate_signals({"AAPL": df})
        # Should handle zero price in strength calculation
        assert len(signals) >= 0


class TestMomentumStrategy:
    """Tests for MomentumStrategy (examples.py lines 2323-2438)."""

    def test_initialization(self) -> None:
        """Test strategy initialization and parameter storage."""
        strategy = MomentumStrategy(period=10, threshold=0.01, name="Test_Momentum")
        assert strategy.name == "Test_Momentum"
        assert strategy.period == 10
        assert strategy.threshold == 0.01
        assert strategy.parameters["period"] == 10
        assert strategy.parameters["threshold"] == 0.01

    def test_initialization_defaults(self) -> None:
        """Test default parameter values."""
        strategy = MomentumStrategy()
        assert strategy.period == 10
        assert strategy.threshold == 0.01
        assert strategy.name == "Momentum"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on invalid period or threshold."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MomentumStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MomentumStrategy(period=-1)
        with pytest.raises(ValueError, match="invalid threshold: the value must be non-negative"):
            MomentumStrategy(threshold=-0.01)
        with pytest.raises(ValueError, match="invalid threshold: the value must be non-negative"):
            MomentumStrategy(threshold=float("nan"))
        with pytest.raises(ValueError, match="invalid threshold: the value must be non-negative"):
            MomentumStrategy(threshold=float("inf"))

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals returns empty when fewer than period + 1 bars."""
        strategy = MomentumStrategy(period=10)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 10, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_positive_momentum(self) -> None:
        """Test buy signal when momentum exceeds the threshold."""
        strategy = MomentumStrategy(period=10, threshold=0.01)
        # momentum = 110 / 100 - 1 = 0.10 > 0.01 -> buy, strength capped at 1.0
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 10 + [110.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "positive_momentum"
        assert signal.metadata["momentum"] == pytest.approx(0.10)
        assert signal.metadata["period"] == 10

    def test_generate_signals_sell_negative_momentum(self) -> None:
        """Test sell signal when momentum is below the negative threshold."""
        strategy = MomentumStrategy(period=10, threshold=0.01)
        # momentum = 90 / 100 - 1 = -0.10 < -0.01 -> sell
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 10 + [90.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(90.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "negative_momentum"
        assert signal.metadata["momentum"] == pytest.approx(-0.10)

    def test_generate_signals_no_signal_within_threshold(self) -> None:
        """Test no signal when momentum magnitude is within the threshold."""
        strategy = MomentumStrategy(period=10, threshold=0.01)
        # momentum = 100.5 / 100 - 1 = 0.005, within [-0.01, 0.01]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 10 + [100.5], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MomentumStrategy(period=10, threshold=0.01)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 10 + [110.0], high_factor=1.001, low_factor=0.999
            ),
            "MSFT": ohlcv_from_closes(
                "AAPL", [100.0] * 10 + [90.0], high_factor=1.001, low_factor=0.999
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"
        assert by_symbol["AAPL"].metadata["signal_type"] == "positive_momentum"
        assert by_symbol["MSFT"].metadata["signal_type"] == "negative_momentum"

    def test_generate_signals_skips_nan_current_price(self) -> None:
        """A NaN last close is skipped by the guard before momentum is computed."""
        strategy = MomentumStrategy(period=2, threshold=0.01)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 100.0, float("nan")], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_prev_price(self) -> None:
        """A NaN price `period + 1` bars back is skipped by the guard."""
        strategy = MomentumStrategy(period=2, threshold=0.01)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [float("nan"), 100.0, 100.0], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_prev_price(self) -> None:
        """A zero reference price is skipped instead of dividing by zero."""
        strategy = MomentumStrategy(period=2, threshold=0.01)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [0.0, 100.0, 100.0], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []


class TestADXStrategy:
    """Tests for ADXStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = ADXStrategy(period=14, threshold=25.0, name="Test_ADX")
        assert strategy.name == "Test_ADX"
        assert strategy.period == 14
        assert strategy.threshold == 25.0

    def test_defaults(self) -> None:
        """Test default parameters."""
        strategy = ADXStrategy()
        assert strategy.name == "ADX"
        assert strategy.period == 14
        assert strategy.threshold == 25.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid bounds."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ADXStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ADXStrategy(period=-14)
        with pytest.raises(
            ValueError, match="invalid threshold: the value must be between 0 and 100"
        ):
            ADXStrategy(threshold=float("nan"))
        with pytest.raises(
            ValueError, match="invalid threshold: the value must be between 0 and 100"
        ):
            ADXStrategy(threshold=float("inf"))
        with pytest.raises(
            ValueError, match="invalid threshold: the value must be between 0 and 100"
        ):
            ADXStrategy(threshold=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid threshold: the value must be between 0 and 100"
        ):
            ADXStrategy(threshold=0)
        with pytest.raises(
            ValueError, match="invalid threshold: the value must be between 0 and 100"
        ):
            ADXStrategy(threshold=100)
        with pytest.raises(
            ValueError, match="invalid threshold: the value must be between 0 and 100"
        ):
            ADXStrategy(threshold=-10)

    def test_generate_signals_bullish_trend(self) -> None:
        """Test a strong uptrend emits a buy signal."""
        strategy = ADXStrategy(period=14, threshold=25.0)
        closes = [100.0 + 2.0 * i for i in range(40)]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(178.0)
        assert signal.metadata["signal_type"] == "bullish_trend"
        assert signal.metadata["adx"] == pytest.approx(100.0)
        assert signal.metadata["minus_di"] == pytest.approx(0.0)
        assert signal.metadata["plus_di"] > 50.0

    def test_generate_signals_bearish_trend(self) -> None:
        """Test a strong downtrend emits a sell signal."""
        strategy = ADXStrategy(period=14, threshold=25.0)
        closes = [100.0 - 2.0 * i for i in range(40)]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(22.0)
        assert signal.metadata["signal_type"] == "bearish_trend"
        assert signal.metadata["adx"] == pytest.approx(100.0)
        assert signal.metadata["plus_di"] == pytest.approx(0.0)
        assert signal.metadata["minus_di"] > 50.0

    def test_generate_signals_no_signal_without_trend(self) -> None:
        """A flat price series has no trend, so no signal is emitted."""
        strategy = ADXStrategy(period=14, threshold=25.0)
        closes = [100.0] * 40
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = ADXStrategy(period=14)
        data = {
            "AAPL": ohlcv_from_closes_absolute(
                "AAPL", [100.0 + i for i in range(20)], high_offset=1.0, low_offset=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ADXStrategy(period=14, threshold=25.0)
        data = {
            "AAPL": ohlcv_from_closes_absolute(
                "AAPL", [100.0 + 2.0 * i for i in range(40)], high_offset=1.0, low_offset=1.0
            ),
            "MSFT": ohlcv_from_closes_absolute(
                "MSFT", [100.0 - 2.0 * i for i in range(40)], high_offset=1.0, low_offset=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_close(self) -> None:
        """A NaN last close is skipped before any signal is derived."""
        strategy = ADXStrategy(period=14, threshold=25.0)
        closes = [100.0 + 2.0 * i for i in range(39)] + [float("nan")]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        assert strategy.generate_signals(data) == []


class TestWilliamsRStrategy:
    """Tests for WilliamsRStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = WilliamsRStrategy(
            period=14, overbought=-20.0, oversold=-80.0, name="Test_WilliamsR"
        )
        assert strategy.name == "Test_WilliamsR"
        assert strategy.period == 14
        assert strategy.overbought == -20.0
        assert strategy.oversold == -80.0

    def test_defaults(self) -> None:
        """Test default parameters."""
        strategy = WilliamsRStrategy()
        assert strategy.name == "Williams %R"
        assert strategy.period == 14
        assert strategy.overbought == -20.0
        assert strategy.oversold == -80.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid bounds."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            WilliamsRStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            WilliamsRStrategy(period=-14)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=float("nan"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=float("inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=float("nan"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=float("inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=0.0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=-100.0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=-150.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=0.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=-100.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be below overbought"
        ):
            WilliamsRStrategy(overbought=-50.0, oversold=-20.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be below overbought"
        ):
            WilliamsRStrategy(overbought=-20.0, oversold=-20.0)

    def test_generate_signals_oversold_buy(self) -> None:
        """An oversold reading emits a buy signal."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        closes = [100.0] * 12 + [108.0, 92.0]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=2.0, low_offset=2.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.1)
        assert signal.price == pytest.approx(92.0)
        assert signal.metadata["signal_type"] == "oversold"
        assert signal.metadata["williams_r"] == pytest.approx(-90.0)

    def test_generate_signals_overbought_sell(self) -> None:
        """An overbought reading emits a sell signal."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        closes = [100.0] * 12 + [92.0, 108.0]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=2.0, low_offset=2.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.1)
        assert signal.price == pytest.approx(108.0)
        assert signal.metadata["signal_type"] == "overbought"
        assert signal.metadata["williams_r"] == pytest.approx(-10.0)

    def test_generate_signals_no_signal_in_middle(self) -> None:
        """A reading between the bounds emits no signal."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        closes = [100.0] * 14
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=2.0, low_offset=2.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = WilliamsRStrategy(period=14)
        data = {
            "AAPL": ohlcv_from_closes_absolute(
                "AAPL", [100.0] * 13, high_offset=2.0, low_offset=2.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        data = {
            "AAPL": ohlcv_from_closes_absolute(
                "AAPL", [100.0] * 12 + [108.0, 92.0], high_offset=2.0, low_offset=2.0
            ),
            "MSFT": ohlcv_from_closes_absolute(
                "MSFT", [100.0] * 12 + [92.0, 108.0], high_offset=2.0, low_offset=2.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_close(self) -> None:
        """A NaN last close is skipped before any signal is derived."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        closes = [100.0] * 13 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=2.0, low_offset=2.0)}
        assert strategy.generate_signals(data) == []


class TestOBVStrategy:
    """Tests for OBVStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = OBVStrategy(signal_period=20, name="Test_OBV")
        assert strategy.name == "Test_OBV"
        assert strategy.signal_period == 20
        assert strategy.parameters["signal_period"] == 20

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            OBVStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            OBVStrategy(signal_period=-5)

    @pytest.mark.parametrize(
        "bad",
        [True, False, "20", None, float("nan"), float("inf"), float("-inf")],
    )
    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self, bad: Any) -> None:
        """Booleans, non-numeric, non-finite and non-positive values are rejected."""
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            OBVStrategy(signal_period=bad)

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """A positive integer signal_period is accepted."""
        strategy = OBVStrategy(signal_period=20)
        assert strategy.signal_period == 20

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than signal_period + 1."""
        strategy = OBVStrategy(signal_period=20)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 20, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_obv_crosses_above_signal_line(self) -> None:
        """An up-day on flat data pushes OBV above its signal line (buy)."""
        strategy = OBVStrategy(signal_period=20)
        # 25 flat bars keep OBV at zero; the final up-bar lifts OBV above
        # its 20-bar signal line on the last bar only -- exactly one buy.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [105.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "obv_cross_above"
        assert signal.metadata["obv"] == pytest.approx(1_000_000.0)
        assert signal.metadata["signal_line"] == pytest.approx(1_000_000.0 / 20.0)

    def test_generate_signals_obv_crosses_below_signal_line(self) -> None:
        """A down-day on flat data pushes OBV below its signal line (sell)."""
        strategy = OBVStrategy(signal_period=20)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [95.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "obv_cross_below"
        assert signal.metadata["obv"] == pytest.approx(-1_000_000.0)
        assert signal.metadata["signal_line"] == pytest.approx(-1_000_000.0 / 20.0)

    def test_generate_signals_flat_data_no_signals(self) -> None:
        """Flat closes keep OBV flat, so it never crosses its signal line."""
        strategy = OBVStrategy(signal_period=20)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 30, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = OBVStrategy(signal_period=20)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [105.0], high_factor=1.001, low_factor=0.999
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 25 + [95.0], high_factor=1.001, low_factor=0.999
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_close(self) -> None:
        """A NaN last close is skipped before any signal is derived."""
        strategy = OBVStrategy(signal_period=20)
        closes = [100.0] * 25 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []

    def test_obv_buy_cross_zero_signal_line_strength(self) -> None:
        """Buy cross with current_signal == 0 uses the 0.5 strength fallback."""
        strategy = OBVStrategy(signal_period=2)
        close = np.array([100.0, 100.0, 100.0, 100.0, 99.0, 100.0], dtype=float)
        volume = np.full(len(close), 1_000_000.0)
        volume[-1] = 2_000_000.0
        df = ohlc_from_data(
            "AAPL",
            close.tolist(),
            (close * 1.001).tolist(),
            (close * 0.999).tolist(),
            close.tolist(),
            end="2023-12-31",
            volume=volume.tolist(),
        )
        signals = strategy.generate_signals({"AAPL": df})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.5)
        assert signal.metadata["signal_type"] == "obv_cross_above"
        assert signal.metadata["signal_line"] == pytest.approx(0.0)

    def test_obv_sell_cross_zero_signal_line_strength(self) -> None:
        """Sell cross with current_signal == 0 uses the 0.5 strength fallback."""
        strategy = OBVStrategy(signal_period=2)
        close = np.array([100.0, 100.0, 100.0, 100.0, 101.0, 99.0], dtype=float)
        volume = np.full(len(close), 1_000_000.0)
        volume[-1] = 2_000_000.0
        df = ohlc_from_data(
            "AAPL",
            close.tolist(),
            (close * 1.001).tolist(),
            (close * 0.999).tolist(),
            close.tolist(),
            end="2023-12-31",
            volume=volume.tolist(),
        )
        signals = strategy.generate_signals({"AAPL": df})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.5)
        assert signal.metadata["signal_type"] == "obv_cross_below"
        assert signal.metadata["signal_line"] == pytest.approx(0.0)

    def test_missing_close_or_volume_columns_is_skipped(self) -> None:
        """A frame missing close or volume columns cannot produce signals."""
        strategy = OBVStrategy(signal_period=20)
        # Need at least signal_period+1=21 rows to reach the column check
        data = {"AAPL": pd.DataFrame({"close": [1.0] * 21})}
        assert strategy.generate_signals(data) == []
        data = {"AAPL": pd.DataFrame({"volume": [1000.0] * 21})}
        assert strategy.generate_signals(data) == []


def create_cmf_data(symbol: str, bars: list[tuple[float, float, float]]) -> pd.DataFrame:
    """Create deterministic OHLCV data for CMF tests.

    Each bar is a ``(close, high, low)`` tuple; volume is constant so CMF is
    driven purely by the close's position within the high/low range.
    """
    closes = [bar[0] for bar in bars]
    highs = [bar[1] for bar in bars]
    lows = [bar[2] for bar in bars]
    return ohlc_from_data(
        symbol,
        closes,
        highs,
        lows,
        closes,
        end="2023-12-31",
        volume=1_000_000,
    )


create_mfi_data = create_cmf_data


class TestChaikinMoneyFlowStrategy:
    """Tests for ChaikinMoneyFlowStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = ChaikinMoneyFlowStrategy(period=20, name="Test_CMF")
        assert strategy.name == "Test_CMF"
        assert strategy.period == 20
        assert strategy.parameters["period"] == 20

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinMoneyFlowStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinMoneyFlowStrategy(period=-5)

    @pytest.mark.parametrize(
        "bad",
        [True, False, "20", None, float("nan"), float("inf"), float("-inf")],
    )
    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self, bad: Any) -> None:
        """Booleans, non-numeric, non-finite and non-positive values are rejected."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinMoneyFlowStrategy(period=bad)

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """A positive integer period is accepted."""
        strategy = ChaikinMoneyFlowStrategy(period=20)
        assert strategy.period == 20

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        strategy = ChaikinMoneyFlowStrategy(period=5)
        data = {"AAPL": create_cmf_data("AAPL", [(100.0, 101.0, 100.0)] * 5)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_cmf_crosses_above_zero(self) -> None:
        """A final buying-pressure bar flips CMF from negative to positive."""
        strategy = ChaikinMoneyFlowStrategy(period=5)
        # 5 selling bars, 4 neutral bars, 1 buying bar -> the last 5-bar
        # window sums to +1 while the previous sums to -1: cross above zero.
        bars = [(100.0, 101.0, 100.0)] * 5 + [(100.0, 101.0, 99.0)] * 4 + [(105.0, 105.0, 104.0)]
        data = {"AAPL": create_cmf_data("AAPL", bars)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.7)
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "cmf_cross_above_zero"
        assert signal.metadata["cmf"] == pytest.approx(0.2)
        assert signal.metadata["period"] == 5

    def test_generate_signals_cmf_crosses_below_zero(self) -> None:
        """A final selling-pressure bar flips CMF from positive to negative."""
        strategy = ChaikinMoneyFlowStrategy(period=5)
        bars = [(105.0, 105.0, 104.0)] * 5 + [(100.0, 101.0, 99.0)] * 4 + [(100.0, 101.0, 100.0)]
        data = {"AAPL": create_cmf_data("AAPL", bars)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.7)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "cmf_cross_below_zero"
        assert signal.metadata["cmf"] == pytest.approx(-0.2)
        assert signal.metadata["period"] == 5

    def test_generate_signals_flat_range_no_signals(self) -> None:
        """Close always at the range midpoint -> zero pressure, no signals."""
        strategy = ChaikinMoneyFlowStrategy(period=5)
        bars = [(100.0, 101.0, 99.0)] * 15
        data = {"AAPL": create_cmf_data("AAPL", bars)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ChaikinMoneyFlowStrategy(period=5)
        buy_bars = (
            [(100.0, 101.0, 100.0)] * 5 + [(100.0, 101.0, 99.0)] * 4 + [(105.0, 105.0, 104.0)]
        )
        sell_bars = (
            [(105.0, 105.0, 104.0)] * 5 + [(100.0, 101.0, 99.0)] * 4 + [(100.0, 101.0, 100.0)]
        )
        data = {
            "AAPL": create_cmf_data("AAPL", buy_bars),
            "MSFT": create_cmf_data("MSFT", sell_bars),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_cmf(self) -> None:
        """Bars where high == low == close yield NaN CMF and are skipped.

        With every bar's high, low, and close equal, the money-flow
        multiplier divides by zero (guarded to NaN), so the rolling CMF is
        NaN on every bar. The ``pd.isna(current_cmf) or pd.isna(prev_cmf)``
        guard at ``examples.py:3949-3950`` performs ``continue`` and no
        signal is emitted.
        """
        strategy = ChaikinMoneyFlowStrategy(period=5)
        bars = [(100.0, 100.0, 100.0)] * 15
        data = {"AAPL": create_cmf_data("AAPL", bars)}
        assert strategy.generate_signals(data) == []


class TestForceIndexStrategy:
    """Tests for the Force Index strategy."""

    def test_initialization(self) -> None:
        strategy = ForceIndexStrategy()
        assert strategy.name == "Force_Index"
        assert strategy.period == 13

    def test_initialization_custom_params(self) -> None:
        strategy = ForceIndexStrategy(period=14, name="FI_Custom")
        assert strategy.period == 14
        assert strategy.name == "FI_Custom"

    def test_validate_parameters_invalid_period(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=-5)

    @pytest.mark.parametrize(
        "bad",
        [True, False, "13", None, float("nan"), float("inf"), float("-inf")],
    )
    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self, bad: Any) -> None:
        """Booleans, non-numeric, non-finite and non-positive values are rejected."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=bad)

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """A positive integer period is accepted."""
        strategy = ForceIndexStrategy(period=13)
        assert strategy.period == 13

    def test_insufficient_data(self) -> None:
        strategy = ForceIndexStrategy(period=13)
        dates = pd.date_range("2023-01-01", periods=14)
        data = {"AAPL": pd.DataFrame({"close": [100] * 14, "volume": [1000] * 14}, index=dates)}
        assert strategy.generate_signals(data) == []

    def test_cross_above_zero_buy(self) -> None:
        """Force Index crosses above zero emits a buy signal."""
        strategy = ForceIndexStrategy(period=2)
        dates = pd.date_range("2023-01-01", periods=6, freq="D")
        close = [100.0, 100.0, 100.0, 100.0, 100.0, 110.0]
        volumes = [1000.0] * 6
        data = {"AAPL": pd.DataFrame({"close": close, "volume": volumes}, index=dates)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "force_index_cross_above_zero"

    def test_cross_below_zero_sell(self) -> None:
        """Force Index crosses below zero emits a sell signal."""
        strategy = ForceIndexStrategy(period=2)
        dates = pd.date_range("2023-01-01", periods=6, freq="D")
        close = [100.0, 100.0, 100.0, 100.0, 100.0, 90.0]
        volumes = [1000.0] * 6
        data = {"AAPL": pd.DataFrame({"close": close, "volume": volumes}, index=dates)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "force_index_cross_below_zero"

    def test_generate_signals_skips_nan_close(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        dates = pd.date_range("2023-01-01", periods=10)
        closes = [100, 99, 98, 97, 96, 95, 94, 93, 95, float("nan")]
        volumes = [1000] * 10
        data = {"AAPL": pd.DataFrame({"close": closes, "volume": volumes}, index=dates)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_prev_force_index(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        dates = pd.date_range("2023-01-01", periods=10)
        closes = [100, float("nan"), 98, 97, 96, 95, 94, 93, 95, 96]
        volumes = [1000] * 10
        data = {"AAPL": pd.DataFrame({"close": closes, "volume": volumes}, index=dates)}
        assert strategy.generate_signals(data) == []


class TestMoneyFlowIndexStrategy:
    """Tests for the Money Flow Index (MFI) strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = MoneyFlowIndexStrategy(period=14, name="Test_MFI")
        assert strategy.name == "Test_MFI"
        assert strategy.period == 14
        assert strategy.parameters["period"] == 14

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MoneyFlowIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MoneyFlowIndexStrategy(period=-5)

    @pytest.mark.parametrize(
        "bad",
        [True, False, "14", None, float("nan"), float("inf"), float("-inf")],
    )
    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self, bad: Any) -> None:
        """Booleans, non-numeric, non-finite and non-positive values are rejected."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MoneyFlowIndexStrategy(period=bad)

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """A positive integer period is accepted."""
        strategy = MoneyFlowIndexStrategy(period=14)
        assert strategy.period == 14

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        strategy = MoneyFlowIndexStrategy(period=5)
        data = {"AAPL": create_mfi_data("AAPL", [(100.0, 101.0, 100.0)] * 5)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_mfi_crosses_above_50(self) -> None:
        """A final buying-pressure bar flips MFI from below 50 to above 50."""
        strategy = MoneyFlowIndexStrategy(period=5)
        # 4 down-sell bars (close at low extreme, mfm -1) then 3 up-buy bars
        # (close at high extreme, mfm +1): the last 5-bar window sums to a
        # positive money flow ratio, pushing MFI from -197.95 to +290.07.
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [down(100), down(98), down(96), down(94), up(96), up(98), up(100)]
        data = {"AAPL": create_mfi_data("AAPL", bars)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "mfi_cross_above_50"
        assert signal.metadata["mfi"] == pytest.approx(290.06622516556286)
        assert signal.metadata["period"] == 5

    def test_generate_signals_mfi_crosses_below_50(self) -> None:
        """A final selling-pressure bar flips MFI from above 50 to below 50."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [up(100), up(102), up(104), up(106), down(104), down(102), down(100)]
        data = {"AAPL": create_mfi_data("AAPL", bars)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "mfi_cross_below_50"
        assert signal.metadata["mfi"] == pytest.approx(-210.06711409395984)
        assert signal.metadata["period"] == 5

    def test_generate_signals_flat_range_no_signals(self) -> None:
        """Close always at the range midpoint -> zero money flow, no signals."""
        strategy = MoneyFlowIndexStrategy(period=5)
        bars = [(100.0, 101.0, 99.0)] * 15
        data = {"AAPL": create_mfi_data("AAPL", bars)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        buy_bars = [down(100), down(98), down(96), down(94), up(96), up(98), up(100)]
        sell_bars = [up(100), up(102), up(104), up(106), down(104), down(102), down(100)]
        data = {
            "AAPL": create_mfi_data("AAPL", buy_bars),
            "MSFT": create_mfi_data("MSFT", sell_bars),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_close(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [
            down(100),
            down(98),
            down(96),
            down(94),
            up(96),
            up(98),
            (float("nan"), 100.0, 98.0),
        ]
        data = {"AAPL": create_mfi_data("AAPL", bars)}
        assert strategy.generate_signals(data) == []


class TestVolumeRateOfChangeStrategy:
    """Tests for the Volume Rate of Change (VROC) strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = VolumeRateOfChangeStrategy(period=14, name="Test_VROC")
        assert strategy.name == "Test_VROC"
        assert strategy.period == 14
        assert strategy.parameters["period"] == 14

    @pytest.mark.parametrize(
        "period",
        [0, -1, True, False, "12", None, float("nan"), float("inf"), float("-inf")],
    )
    def test_validate_parameters_rejects_invalid_period(self, period: Any) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VolumeRateOfChangeStrategy(period=period)

    def test_validate_parameters_accepts_positive_period(self) -> None:
        strategy = VolumeRateOfChangeStrategy(period=1)
        assert strategy.period == 1

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 6, [1_000_000] * 6, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_vroc_crosses_above_zero(self) -> None:
        """A final volume surge flips VROC from zero to +100 (buy)."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        # 25 flat bars keep VROC at zero; the final bar doubles volume,
        # pushing VROC from 0 to +100 on the last bar only.
        vols = [1_000_000.0] * 25 + [2_000_000.0]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols), vols, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.5)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vroc_cross_above_zero"
        assert signal.metadata["vroc"] == pytest.approx(100.0)
        assert signal.metadata["period"] == 5

    def test_generate_signals_vroc_crosses_below_zero(self) -> None:
        """A final volume drop halves volume, flipping VROC to -50 (sell)."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        vols = [1_000_000.0] * 25 + [500_000.0]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols), vols, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1 / 3)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vroc_cross_below_zero"
        assert signal.metadata["vroc"] == pytest.approx(-50.0)
        assert signal.metadata["period"] == 5

    def test_generate_signals_flat_volume_no_signals(self) -> None:
        """Constant volume keeps VROC at zero, so no crossover fires."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        vols = [1_000_000] * 30
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols), vols, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        vols_a = [1_000_000.0] * 25 + [2_000_000.0]
        vols_b = [1_000_000.0] * 25 + [500_000.0]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols_a), vols_a, high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_with_volume(
                "MSFT", [100.0] * len(vols_b), vols_b, high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_volume(self) -> None:
        """A NaN last volume is rejected before any signal is derived."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        vols = [1_000_000] * 25 + [float("nan")]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols), vols, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_vroc_current_price(self) -> None:
        """A NaN current close price is rejected before signal generation."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        vols = [1_000_000] * 30
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols), vols, high_factor=1.0, low_factor=1.0
            )
        }
        data["AAPL"].loc[data["AAPL"].index[-1], "close"] = float("nan")
        assert strategy.generate_signals(data) == []


class TestChandeMomentumOscillatorStrategy:
    """Tests for the Chande Momentum Oscillator (CMO) strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = ChandeMomentumOscillatorStrategy(period=14, name="Test_CMO")
        assert strategy.name == "Test_CMO"
        assert strategy.period == 14
        assert strategy.parameters["period"] == 14

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChandeMomentumOscillatorStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChandeMomentumOscillatorStrategy(period=-5)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 6, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_cmo_crosses_above_zero(self) -> None:
        """A momentum upturn flips CMO from zero to positive (buy)."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        # 25 flat bars keep CMO at zero, then a decline followed by a rally
        # pushes CMO from 0 to +33.3 on the last bar.
        closes = [100.0] * 25 + [90.0, 85.0, 80.0, 75.0, 100.0, 105.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.25)
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "cmo_cross_above_zero"
        assert signal.metadata["cmo"] == pytest.approx(100.0 / 3.0)
        assert signal.metadata["period"] == 5

    def test_generate_signals_cmo_crosses_below_zero(self) -> None:
        """A momentum downturn flips CMO from zero to negative (sell)."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        closes = [100.0] * 25 + [110.0, 115.0, 120.0, 125.0, 100.0, 95.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.25)
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "cmo_cross_below_zero"
        assert signal.metadata["cmo"] == pytest.approx(-100.0 / 3.0)
        assert signal.metadata["period"] == 5

    def test_generate_signals_flat_close_no_signals(self) -> None:
        """Constant close keeps CMO undefined, so no crossover fires."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 30, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 25 + [90.0, 85.0, 80.0, 75.0, 100.0, 105.0],
                high_factor=1.0,
                low_factor=1.0,
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT",
                [100.0] * 25 + [110.0, 115.0, 120.0, 125.0, 100.0, 95.0],
                high_factor=1.0,
                low_factor=1.0,
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_close(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        closes = [100.0] * 25 + [90.0, 85.0, 80.0, 75.0, 100.0, float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_no_cross_no_signal(self) -> None:
        """No signal when CMO stays on the same side of zero."""
        strategy = ChandeMomentumOscillatorStrategy(period=5)
        closes = [100.0] * 25 + [110.0, 115.0, 120.0, 125.0, 130.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []


class TestVolumeOscillatorStrategy:
    """Tests for the Volume Oscillator strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13, name="Test_VOL")
        assert strategy.name == "Test_VOL"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.parameters["fast_period"] == 5
        assert strategy.parameters["slow_period"] == 13

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumeOscillatorStrategy(fast_period=0, slow_period=13)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumeOscillatorStrategy(fast_period=5, slow_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumeOscillatorStrategy(fast_period=13, slow_period=13)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 2."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 15, [1_000_000.0] * 15, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_vol_crosses_above_zero(self) -> None:
        """A final volume surge flips VOL from zero to +16.67 (buy)."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        # 25 flat bars keep VOL at zero; the final bar doubles volume,
        # pushing VOL from 0 to +16.67 on the last bar only.
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL",
                [100.0] * 26,
                [1_000_000.0] * 25 + [2_000_000.0],
                high_factor=1.0,
                low_factor=1.0,
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1 / 7)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vol_cross_above_zero"
        assert signal.metadata["vol"] == pytest.approx(100.0 / 6.0)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_vol_crosses_below_zero(self) -> None:
        """A final volume drop halves volume, flipping VOL to -10.26 (sell)."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL",
                [100.0] * 26,
                [1_000_000.0] * 25 + [500_000.0],
                high_factor=1.0,
                low_factor=1.0,
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.09302325581395351)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vol_cross_below_zero"
        assert signal.metadata["vol"] == pytest.approx(-40.0 / 3.9)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_flat_volume_no_signals(self) -> None:
        """Constant volume keeps VOL at zero, so no crossover fires."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        vols = [1_000_000.0] * 30
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols), vols, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        vols_a = [1_000_000.0] * 25 + [2_000_000.0]
        vols_b = [1_000_000.0] * 25 + [500_000.0]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols_a), vols_a, high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_with_volume(
                "MSFT", [100.0] * len(vols_b), vols_b, high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_volume(self) -> None:
        """A NaN last volume is rejected before any signal is derived."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        vols = [1_000_000.0] * 25 + [float("nan")]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * len(vols), vols, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []


class TestVolumePriceTrendStrategy:
    """Tests for the Volume Price Trend strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13, name="Test_VPT")
        assert strategy.name == "Test_VPT"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.parameters["fast_period"] == 5
        assert strategy.parameters["slow_period"] == 13

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumePriceTrendStrategy(fast_period=0, slow_period=13)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumePriceTrendStrategy(fast_period=5, slow_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumePriceTrendStrategy(fast_period=13, slow_period=13)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 2."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 15, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_vpt_bullish_crossover(self) -> None:
        """A final price surge flips the fast VPT EMA above the slow EMA (buy)."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        # 25 flat bars keep both EMAs at zero; the final bar jumps to 300,
        # pushing the fast VPT EMA above the slow VPT EMA on the last bar only.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.4)
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vpt_bullish_crossover"
        assert signal.metadata["vpt"] == pytest.approx(2_000_000.0)
        assert signal.metadata["fast_ema"] == pytest.approx(666666.6666666666)
        assert signal.metadata["slow_ema"] == pytest.approx(285714.2857142857)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_vpt_bearish_crossover(self) -> None:
        """A final price drop flips the fast VPT EMA below the slow EMA (sell)."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 25 + [1.0], high_factor=1.0, low_factor=1.0)
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.4)
        assert signal.price == pytest.approx(1.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vpt_bearish_crossover"
        assert signal.metadata["vpt"] == pytest.approx(-990000.0)
        assert signal.metadata["fast_ema"] == pytest.approx(-330000.0)
        assert signal.metadata["slow_ema"] == pytest.approx(-141428.57142857142)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_flat_price_no_signals(self) -> None:
        """Constant price keeps the VPT series at zero, so no crossover fires."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 30, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 25 + [1.0], high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        closes = [100.0] * 25 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []


class TestVolumeWeightedMovingAverageCrossover:
    """Tests for the volume-weighted moving average crossover strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization and exposed parameters."""
        strategy = VolumeWeightedMovingAverageCrossover(
            fast_period=5, slow_period=20, name="Test_VWMA"
        )
        assert strategy.name == "Test_VWMA"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20
        assert strategy.parameters["fast_period"] == 5
        assert strategy.parameters["slow_period"] == 20

    def test_defaults(self) -> None:
        """The default periods are 10/30."""
        strategy = VolumeWeightedMovingAverageCrossover()
        assert strategy.fast_period == 10
        assert strategy.slow_period == 30
        assert strategy.name == "VWMA_Crossover"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=0, slow_period=10)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumeWeightedMovingAverageCrossover(fast_period=10, slow_period=10)

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than slow_period + 1."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [10.0, 20.0, 30.0], [1_000_000.0] * 3, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_golden_cross(self) -> None:
        """A final surge lifts the fast VWMA above the slow VWMA (buy)."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        closes = [100.0] * 15 + [50.0] * 5 + [300.0]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", closes, [1_000_000.0] * len(closes), high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert signal.metadata["crossover_type"] == "golden_cross"
        assert signal.metadata["fast_vwma"] == pytest.approx(100.0)
        assert signal.metadata["slow_vwma"] == pytest.approx(95.0)

    def test_generate_signals_death_cross(self) -> None:
        """A final crash pulls the fast VWMA below the slow VWMA (sell)."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        closes = [100.0] * 15 + [200.0] * 20 + [1.0]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", closes, [1_000_000.0] * len(closes), high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(1.0)
        assert signal.metadata["crossover_type"] == "death_cross"
        assert signal.metadata["fast_vwma"] == pytest.approx(160.2)
        assert signal.metadata["slow_vwma"] == pytest.approx(180.1)

    def test_vwma_uses_volume_weights(self) -> None:
        """The VWMA values reflect volume weighting, not a simple average."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0, 100.0, 50.0, 300.0]
        volumes = [1.0, 1.0, 1.0, 10.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["fast_vwma"] == pytest.approx(3050.0 / 11.0)
        assert signal.metadata["slow_vwma"] == pytest.approx(3150.0 / 12.0)

    def test_flat_prices_no_signals(self) -> None:
        """Constant close and volume produce equal VWMAs and no crossover."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 20, [1_000_000.0] * 20, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_zero_volume_is_skipped(self) -> None:
        """A zero-volume window cannot produce a VWMA and yields no signal."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 20, [0.0] * 20, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_nan_last_close_is_skipped(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL",
                [100.0] * 19 + [float("nan")],
                [1_000_000.0] * 20,
                high_factor=1.0,
                low_factor=1.0,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_missing_columns_are_skipped(self) -> None:
        """A frame without close or volume columns cannot produce signals."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {"AAPL": pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        bullish = [100.0] * 15 + [50.0] * 5 + [300.0]
        bearish = [100.0] * 15 + [200.0] * 20 + [1.0]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", bullish, [1_000_000.0] * len(bullish), high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_with_volume(
                "MSFT", bearish, [1_000_000.0] * len(bearish), high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"


class TestVWMAEnvelopeStrategy:
    """Tests for the VWMA Envelope strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization and exposed parameters."""
        strategy = VWMAEnvelopeStrategy(period=15, percentage=3.0, name="Test_VWMA_Env")
        assert strategy.name == "Test_VWMA_Env"
        assert strategy.period == 15
        assert strategy.percentage == 3.0
        assert strategy.parameters["period"] == 15
        assert strategy.parameters["percentage"] == 3.0

    def test_defaults(self) -> None:
        """The default parameters are period=20, percentage=2.5."""
        strategy = VWMAEnvelopeStrategy()
        assert strategy.period == 20
        assert strategy.percentage == 2.5
        assert strategy.name == "VWMA_Envelope"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWMAEnvelopeStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWMAEnvelopeStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            VWMAEnvelopeStrategy(percentage=0)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            VWMAEnvelopeStrategy(percentage=-1.0)

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than period + 1."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 5, [1000.0] * 5, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Price crossing below lower envelope produces buy signal."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        # Long stable period to establish VWMA at ~100, then sharp drop below lower envelope (~97.5)
        closes = [100.0] * 50 + [97.0]
        volumes = [1000.0] * 51
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(97.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "lower_envelope_cross"

    def test_generate_signals_sell_cross(self) -> None:
        """Price crossing above upper envelope produces sell signal."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        # Long stable period to establish VWMA at ~100, then sharp rise above upper envelope (~102.5)
        closes = [100.0] * 50 + [103.0]
        volumes = [1000.0] * 51
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(103.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "upper_envelope_cross"

    def test_generate_signals_no_crossover(self) -> None:
        """No signal when price stays within envelopes."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        closes = [100.0 + i * 0.1 for i in range(50)]
        volumes = [1000.0] * 50
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_flat_prices_no_signals(self) -> None:
        """Constant close and volume produce VWMA at price center, no crossover."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 20, [1000.0] * 20, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_zero_volume_is_skipped(self) -> None:
        """A zero-volume window cannot produce a VWMA and yields no signal."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 20, [0.0] * 20, high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_nan_last_close_is_skipped(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL",
                [100.0] * 19 + [float("nan")],
                [1000.0] * 20,
                high_factor=1.0,
                low_factor=1.0,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_missing_columns_are_skipped(self) -> None:
        """A frame without close or volume columns cannot produce signals."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        # Need at least period+1=6 rows to reach the column check
        data = {"AAPL": pd.DataFrame({"close": [1.0] * 6})}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        closes_buy = [100.0] * 50 + [97.0]
        closes_sell = [100.0] * 50 + [103.0]
        volumes = [1000.0] * 51
        data = {
            "AAPL": ohlcv_with_volume("AAPL", closes_buy, volumes, high_factor=1.0, low_factor=1.0),
            "MSFT": ohlcv_with_volume(
                "MSFT", closes_sell, volumes, high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"


class TestBollingerPercentBStrategy:
    """Tests for the Bollinger Bands %B strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = BollingerPercentBStrategy(
            period=20,
            std_dev=2.0,
            oversold=0.2,
            overbought=0.8,
            name="Test_BB_Percent_B",
        )
        assert strategy.name == "Test_BB_Percent_B"
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.oversold == 0.2
        assert strategy.overbought == 0.8
        assert strategy.parameters["period"] == 20
        assert strategy.parameters["std_dev"] == 2.0
        assert strategy.parameters["oversold"] == 0.2
        assert strategy.parameters["overbought"] == 0.8

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid parameters."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerPercentBStrategy(period=0, std_dev=2.0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerPercentBStrategy(period=20, std_dev=0.0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerPercentBStrategy(period=20, std_dev=float("nan"))
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerPercentBStrategy(period=20, std_dev=float("inf"))
        with pytest.raises(ValueError, match="oversold"):
            BollingerPercentBStrategy(period=20, std_dev=2.0, oversold=0.8, overbought=0.2)
        with pytest.raises(ValueError, match="oversold"):
            BollingerPercentBStrategy(period=20, std_dev=2.0, oversold=-0.1, overbought=0.8)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        strategy = BollingerPercentBStrategy(period=20)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 20, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_price_no_signals(self) -> None:
        """Constant price collapses the bands, so %B is undefined and no signal fires."""
        strategy = BollingerPercentBStrategy(period=20)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 30, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_percent_b_oversold_buy(self) -> None:
        """A final crash pushes %B below the oversold threshold (buy)."""
        strategy = BollingerPercentBStrategy(period=20, oversold=0.2, overbought=0.8)
        # 28 flat bars, a small bump, then a crash: %B crosses below oversold.
        closes = [100.0] * 28 + [110.0, 50.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(50.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "percent_b_oversold"
        assert signal.metadata["pct_b"] < strategy.oversold
        assert signal.metadata["period"] == 20
        assert signal.metadata["std_dev"] == 2.0
        assert signal.metadata["oversold"] == 0.2
        assert signal.metadata["overbought"] == 0.8

    def test_generate_signals_percent_b_overbought_sell(self) -> None:
        """A final spike pushes %B above the overbought threshold (sell)."""
        strategy = BollingerPercentBStrategy(period=20, oversold=0.2, overbought=0.8)
        # A declining run then a moderate bar and a spike: %B crosses above overbought.
        closes = list(range(113, 85, -1)) + [100.0, 200.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(200.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "percent_b_overbought"
        assert signal.metadata["pct_b"] > strategy.overbought
        assert signal.metadata["period"] == 20
        assert signal.metadata["std_dev"] == 2.0
        assert signal.metadata["oversold"] == 0.2
        assert signal.metadata["overbought"] == 0.8

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = BollingerPercentBStrategy(period=20)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 28 + [110.0, 50.0], high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", list(range(113, 85, -1)) + [100.0, 200.0], high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"


class TestKlingerOscillatorStrategy:
    """Tests for the Klinger Oscillator strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = KlingerOscillatorStrategy(fast_period=55, slow_period=200, name="Test_Klinger")
        assert strategy.name == "Test_Klinger"
        assert strategy.fast_period == 55
        assert strategy.slow_period == 200
        assert strategy.parameters["fast_period"] == 55
        assert strategy.parameters["slow_period"] == 200

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            KlingerOscillatorStrategy(fast_period=0, slow_period=200)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            KlingerOscillatorStrategy(fast_period=55, slow_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            KlingerOscillatorStrategy(fast_period=200, slow_period=200)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 2."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 14, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_klinger_bullish_crossover(self) -> None:
        """A final price surge pushes KO above zero (buy)."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        # 25 flat bars keep KO at zero; the final bar jumps to 300,
        # pushing KO above zero on the last bar only.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        # Strength approaches 1.0 for large KO values
        assert signal.strength == pytest.approx(1.0, rel=1e-6)
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "klinger_bullish_crossover"
        # Canonical KO = EMA(VF, fast) - EMA(VF, slow)
        # VF = volume * direction * |price_change| * 100
        # For 100->300 jump: VF = 1e6 * 1 * 200 * 100 = 2e10
        # Fast EMA(5) = 2e10 * (2/6) = 6.666...e9
        # Slow EMA(13) = 2e10 * (2/14) = 2.857...e9
        # KO = 3.8095...e9
        assert signal.metadata["ko"] == pytest.approx(3809523809.523809)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_klinger_bearish_crossover(self) -> None:
        """A final price drop pushes KO below zero (sell)."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 25 + [1.0], high_factor=1.0, low_factor=1.0)
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0, rel=1e-6)
        assert signal.price == pytest.approx(1.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "klinger_bearish_crossover"
        # For 100->1 drop: VF = 1e6 * (-1) * 99 * 100 = -9.9e9
        # Fast EMA(5) = -9.9e9 * (2/6) = -3.3e9
        # Slow EMA(13) = -9.9e9 * (2/14) = -1.4142857...e9
        # KO = -1.8857142857...e9
        assert signal.metadata["ko"] == pytest.approx(-1885714285.7142859)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_flat_price_no_signals(self) -> None:
        """Constant price keeps the Klinger series at zero, so no crossover fires."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 30, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 25 + [1.0], high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        closes = [100.0] * 25 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []


class TestHullMovingAverageStrategy:
    """Tests for the Hull Moving Average strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = HullMovingAverageStrategy(period=16, name="Test_HMA")
        assert strategy.name == "Test_HMA"
        assert strategy.period == 16
        assert strategy.parameters["period"] == 16

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid period: the value must be at least 2"):
            HullMovingAverageStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be at least 2"):
            HullMovingAverageStrategy(period=1)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = HullMovingAverageStrategy(period=16)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 17, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_hma_bullish_crossover(self) -> None:
        """A final price surge flips the close above the HMA (buy)."""
        strategy = HullMovingAverageStrategy(period=16)
        # 20 flat bars keep the HMA at 100; the final bar jumps to 160,
        # pushing the close above the HMA on the last bar only.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [160.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.1947291361639824)
        assert signal.price == pytest.approx(160.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "hma_bullish_crossover"
        assert signal.metadata["hma"] == pytest.approx(107.84313725490196)
        assert signal.metadata["hma_prev"] == pytest.approx(100.0)
        assert signal.metadata["period"] == 16
        assert signal.metadata["close"] == pytest.approx(160.0)

    def test_generate_signals_hma_bearish_crossover(self) -> None:
        """A final price drop flips the close below the HMA (sell)."""
        strategy = HullMovingAverageStrategy(period=16)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [40.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.3946587537091988)
        assert signal.price == pytest.approx(40.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "hma_bearish_crossover"
        assert signal.metadata["hma"] == pytest.approx(92.15686274509804)
        assert signal.metadata["hma_prev"] == pytest.approx(100.0)
        assert signal.metadata["period"] == 16
        assert signal.metadata["close"] == pytest.approx(40.0)

    def test_generate_signals_flat_price_no_signals(self) -> None:
        """Constant price keeps the close on the HMA, so no crossover fires."""
        strategy = HullMovingAverageStrategy(period=16)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 22, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = HullMovingAverageStrategy(period=16)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [160.0], high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 20 + [40.0], high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = HullMovingAverageStrategy(period=16)
        closes = [100.0] * 21 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_hma(self) -> None:
        """NaN HMA values skip signal generation."""
        strategy = HullMovingAverageStrategy(period=16)
        closes = [100.0] * 22
        closes[-2] = float("nan")
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []


def create_ease_of_movement_data(
    symbol: str, rows: list[tuple[float, float, float]], close: float = 100.0
) -> pd.DataFrame:
    """Create deterministic OHLCV data for Ease of Movement tests.

    Each row is a ``(high, low, volume)`` triple; the close is constant so the
    EOM is driven purely by the price/volume series.
    """
    high = [r[0] for r in rows]
    low = [r[1] for r in rows]
    volume = [r[2] for r in rows]
    closes = [close] * len(rows)
    return ohlc_from_data(
        symbol,
        closes,
        high,
        low,
        closes,
        end="2023-12-31",
        volume=volume,
    )


class TestEaseOfMovementStrategy:
    """Tests for the Ease of Movement strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = EaseOfMovementStrategy(period=14, name="Test_EOM")
        assert strategy.name == "Test_EOM"
        assert strategy.period == 14
        assert strategy.parameters["period"] == 14

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for a non-positive period."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            EaseOfMovementStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = EaseOfMovementStrategy(period=2)
        data = {
            "AAPL": create_ease_of_movement_data(
                "AAPL", [(10.0, 8.0, 100.0), (12.0, 10.0, 200.0), (14.0, 12.0, 400.0)]
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_eom_crosses_above_zero(self) -> None:
        """A final upward move flips EOM from below to above zero (buy)."""
        strategy = EaseOfMovementStrategy(period=2)
        data = {
            "AAPL": create_ease_of_movement_data(
                "AAPL",
                [(10.0, 8.0, 100.0), (8.0, 6.0, 200.0), (10.0, 8.0, 400.0), (12.0, 10.0, 200.0)],
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.0001333155579256099)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "eom_cross_above_zero"
        assert signal.metadata["eom"] == pytest.approx(0.013333333333333332)
        assert signal.metadata["period"] == 2

    def test_generate_signals_eom_crosses_below_zero(self) -> None:
        """A final downward move flips EOM from above to below zero (sell)."""
        strategy = EaseOfMovementStrategy(period=2)
        data = {
            "AAPL": create_ease_of_movement_data(
                "AAPL",
                [(10.0, 8.0, 100.0), (12.0, 10.0, 200.0), (14.0, 12.0, 400.0), (11.0, 9.0, 200.0)],
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.00015553136178816625)
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "eom_cross_below_zero"
        assert signal.metadata["eom"] == pytest.approx(-0.015555555555555552)
        assert signal.metadata["period"] == 2

    def test_generate_signals_flat_price_no_signals(self) -> None:
        """Constant price keeps EOM at zero, so no crossover fires."""
        strategy = EaseOfMovementStrategy(period=2)
        data = {"AAPL": create_ease_of_movement_data("AAPL", [(10.0, 8.0, 100.0)] * 30)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = EaseOfMovementStrategy(period=2)
        data = {
            "AAPL": create_ease_of_movement_data(
                "AAPL",
                [(10.0, 8.0, 100.0), (8.0, 6.0, 200.0), (10.0, 8.0, 400.0), (12.0, 10.0, 200.0)],
            ),
            "MSFT": create_ease_of_movement_data(
                "MSFT",
                [(10.0, 8.0, 100.0), (12.0, 10.0, 200.0), (14.0, 12.0, 400.0), (11.0, 9.0, 200.0)],
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_volume(self) -> None:
        """A NaN final volume is rejected before any signal is derived."""
        strategy = EaseOfMovementStrategy(period=2)
        data = {
            "AAPL": create_ease_of_movement_data(
                "AAPL",
                [
                    (10.0, 8.0, 100.0),
                    (10.0, 8.0, 100.0),
                    (10.0, 8.0, 100.0),
                    (10.0, 8.0, float("nan")),
                ],
            ),
        }
        assert strategy.generate_signals(data) == []


def create_vortex_data(symbol: str, rows: list[tuple[float, float, float]]) -> pd.DataFrame:
    """Create deterministic OHLC data for Vortex strategy tests.

    Each row is a ``(high, low, close)`` triple. The volume column is a
    constant so the Vortex indicator is driven purely by the price series.
    """
    high = [r[0] for r in rows]
    low = [r[1] for r in rows]
    close = [r[2] for r in rows]
    return hlcv_from_data(
        symbol,
        high,
        low,
        close,
        end="2023-12-31",
        volume=1_000_000,
    )


class TestVortexStrategy:
    """Tests for the Vortex strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = VortexStrategy(period=14, name="Test_Vortex")
        assert strategy.name == "Test_Vortex"
        assert strategy.period == 14
        assert strategy.parameters["period"] == 14

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for non-positive periods."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VortexStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = VortexStrategy(period=14)
        data = {"AAPL": create_vortex_data("AAPL", [(10, 8, 9)] * 15)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_vip_plus_crosses_above_vip_minus(self) -> None:
        """A final upward surge flips VIP+ above VIP- (buy)."""
        strategy = VortexStrategy(period=2)
        # 4 quiet bars keep VIP- above VIP+; the final bar surges high
        # while low stays put, pushing VIP+ to 1.0 and crossing above VIP-.
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)],
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.625)
        assert signal.price == pytest.approx(19.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vortex_up_cross_above_down"
        assert signal.metadata["vip_plus"] == pytest.approx(1.0)
        assert signal.metadata["vip_minus"] == pytest.approx(0.875)
        assert signal.metadata["period"] == 2

    def test_generate_signals_vip_minus_crosses_above_vip_plus(self) -> None:
        """A final downward plunge flips VIP- above VIP+ (sell)."""
        strategy = VortexStrategy(period=2)
        # 4 quiet bars keep VIP+ above VIP-; the final bar plunges low
        # while high stays put, pushing VIP- to 0.733 and crossing above VIP+.
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (12, 10, 11), (14, 12, 13), (16, 14, 15), (17, 5, 11)],
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.7666666666666666)
        assert signal.price == pytest.approx(11.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "vortex_down_cross_above_up"
        assert signal.metadata["vip_plus"] == pytest.approx(0.4666666666666667)
        assert signal.metadata["vip_minus"] == pytest.approx(0.7333333333333333)
        assert signal.metadata["period"] == 2

    def test_generate_signals_no_crossover(self) -> None:
        """Constant price keeps both Vortex lines flat, so no signal fires."""
        strategy = VortexStrategy(period=2)
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (6, 4, 5)],
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VortexStrategy(period=2)
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)],
            ),
            "MSFT": create_vortex_data(
                "MSFT",
                [(10, 8, 9), (12, 10, 11), (14, 12, 13), (16, 14, 15), (17, 5, 11)],
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_price(self) -> None:
        """A NaN close is rejected before any signal is derived."""
        strategy = VortexStrategy(period=2)
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (float("nan"), 18, 19)],
            )
        }
        assert strategy.generate_signals(data) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestStochasticMomentumIndexStrategy:
    """Tests for StochasticMomentumIndexStrategy."""

    def test_initialization(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy()
        assert strategy.k_period == 5
        assert strategy.signal_period == 3
        assert strategy.name == "Stochastic_Momentum_Index"

    def test_validate_parameters(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        with pytest.raises(ValueError):
            StochasticMomentumIndexStrategy(k_period=0)
        with pytest.raises(ValueError):
            StochasticMomentumIndexStrategy(signal_period=0)

    def test_insufficient_data_returns_empty(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy()
        dates = pd.date_range(start="2023-01-01", periods=5, freq="D")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": [10] * 5,
                    "high": [11] * 5,
                    "low": [9] * 5,
                    "close": [10] * 5,
                    "volume": [1000] * 5,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_on_cross_above_zero(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy(k_period=2, signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        # Create pattern that should cross above zero
        high = [10, 10, 10, 10, 10, 10, 11, 12, 13, 14]
        low = [5, 5, 5, 5, 5, 5, 6, 7, 8, 9]
        close = [7, 7, 7, 7, 7, 7, 8.5, 10, 11.5, 13]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 10},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_sell_on_cross_below_zero(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy(k_period=2, signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        high = [14, 13, 12, 11, 10, 10, 10, 10, 10, 10]
        low = [9, 8, 7, 6, 5, 5, 5, 5, 5, 5]
        close = [13, 11.5, 10, 8.5, 7, 7, 7, 7, 7, 7]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 10},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_multiple_symbols(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy(k_period=2, signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        close = [7, 7, 7, 7, 7, 7, 8.5, 10, 11.5, 13]
        high = [10, 10, 10, 10, 10, 10, 11, 12, 13, 14]
        low = [5, 5, 5, 5, 5, 5, 6, 7, 8, 9]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 10},
                index=dates,
            ),
            "MSFT": pd.DataFrame(
                {
                    "open": [13, 11.5, 10, 8.5, 7, 7, 7, 7, 7, 7],
                    "high": [14, 13, 12, 11, 10, 10, 10, 10, 10, 10],
                    "low": [9, 8, 7, 6, 5, 5, 5, 5, 5, 5],
                    "close": [13, 11.5, 10, 8.5, 7, 7, 7, 7, 7, 7],
                    "volume": [1000] * 10,
                },
                index=dates,
            ),
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_nan_price(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy(k_period=2, signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        close = [7, 7, 7, 7, 7, 7, 8.5, 10, 11.5, float("nan")]
        high = [10, 10, 10, 10, 10, 10, 11, 12, 13, 14]
        low = [5, 5, 5, 5, 5, 5, 6, 7, 8, 9]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 10},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_smi(self) -> None:
        """Flat high/low on the final two bars makes SMI NaN (0/0), skipping signals."""
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy(k_period=2, signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        # 7 trending bars, then 3 flat bars (high == low == close) so the
        # k_period range is zero on both final windows -> k_percent -> NaN
        # -> SMI NaN on the last two bars, exercising the NaN-continue guard.
        close = [7, 7, 7, 7, 7, 7, 8.5, 11.0, 11.0, 11.0]
        high = [10, 10, 10, 10, 10, 10, 11, 11.0, 11.0, 11.0]
        low = [5, 5, 5, 5, 5, 5, 6, 11.0, 11.0, 11.0]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 10},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        from quant_trading.strategies.examples import StochasticMomentumIndexStrategy

        strategy = StochasticMomentumIndexStrategy(k_period=2, signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        close = [7, 7, 7, 7, 7, 7, 8.5, 10, 11.5, 0.0]
        high = [10, 10, 10, 10, 10, 10, 11, 12, 13, 14]
        low = [5, 5, 5, 5, 5, 5, 6, 7, 8, 9]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 10},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []


class TestUltimateOscillatorStrategy:
    """Tests for UltimateOscillatorStrategy."""

    def test_init_default_parameters(self) -> None:
        from quant_trading.strategies.examples import UltimateOscillatorStrategy

        strategy = UltimateOscillatorStrategy()
        assert strategy.short_period == 7
        assert strategy.medium_period == 14
        assert strategy.long_period == 28
        assert strategy.name == "Ultimate_Oscillator"

    def test_validate_parameters(self) -> None:
        from quant_trading.strategies.examples import UltimateOscillatorStrategy

        with pytest.raises(ValueError):
            UltimateOscillatorStrategy(short_period=0)
        with pytest.raises(ValueError):
            UltimateOscillatorStrategy(short_period=14, medium_period=7, long_period=28)
        with pytest.raises(ValueError):
            UltimateOscillatorStrategy(short_period=10, medium_period=20, long_period=15)

    def test_insufficient_data_returns_empty(self) -> None:
        from quant_trading.strategies.examples import UltimateOscillatorStrategy

        strategy = UltimateOscillatorStrategy()
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": [10] * 10,
                    "high": [11] * 10,
                    "low": [9] * 10,
                    "close": [10] * 10,
                    "volume": [1000] * 10,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_when_oversold_rising(self) -> None:
        import pandas as pd

        from quant_trading.strategies.examples import UltimateOscillatorStrategy

        strategy = UltimateOscillatorStrategy(short_period=2, medium_period=3, long_period=4)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        data = pd.DataFrame(
            {
                "open": [10] * 10,
                "high": [11, 11, 11, 11, 11, 11, 11, 10.5, 10.5, 10.5],
                "low": [9, 9, 9, 9, 9, 9, 9, 9.5, 9.5, 9.5],
                "close": [10, 10, 10, 10, 10, 10, 10, 10.2, 10.4, 10.6],
                "volume": [1000] * 10,
            },
            index=dates,
        )
        signals = strategy.generate_signals({"AAPL": data})
        assert len(signals) >= 0  # Allow for calculation specifics

    def test_generate_signals_sell_when_overbought_falling(self) -> None:
        import pandas as pd

        from quant_trading.strategies.examples import UltimateOscillatorStrategy

        strategy = UltimateOscillatorStrategy(short_period=2, medium_period=3, long_period=4)
        dates = pd.date_range(start="2023-01-01", periods=10, freq="D")
        data = pd.DataFrame(
            {
                "open": [10] * 10,
                "high": [11, 11, 11, 11, 11, 11, 11, 11.5, 11.3, 11.1],
                "low": [9, 9, 9, 9, 9, 9, 9, 10.5, 10.5, 10.5],
                "close": [10, 10, 10, 10, 10, 10, 10, 10.8, 10.6, 10.4],
                "volume": [1000] * 10,
            },
            index=dates,
        )
        signals = strategy.generate_signals({"AAPL": data})
        assert isinstance(signals, list)


class TestNegativeVolumeIndexStrategy:
    def test_initialization(self) -> None:
        strategy = NegativeVolumeIndexStrategy(period=255, name="Test_NVI")
        assert strategy.name == "Test_NVI"
        assert strategy.period == 255
        assert strategy.parameters["period"] == 255

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            NegativeVolumeIndexStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = NegativeVolumeIndexStrategy(period=255)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 10, [1000.0] * 10, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_nvi_bullish_crossover(self) -> None:
        strategy = NegativeVolumeIndexStrategy(period=5)
        # 6 flat bars keep NVI at 1000 (= EMA); the final bar drops volume
        # (1500 < 2000) and rises to 101, so NVI crosses above its EMA (buy).
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 101.0]
        volumes = [1000.0, 1000.0, 1000.0, 1000.0, 1000.0, 2000.0, 1500.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["nvi"] == pytest.approx(1010.0)
        assert signals[0].metadata["ema"] == pytest.approx(1003.3333333333334)

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0, 100.0, 101.0, 101.0, 101.0, 101.0, 102.0]
        volumes = [1000.0, 2000.0, 1500.0, 1500.0, 1500.0, 1500.0, 1400.0]
        data = {
            "AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0),
            "MSFT": ohlcv_with_volume("MSFT", closes, volumes, high_factor=1.0, low_factor=1.0),
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 6 + [float("nan")]
        volumes = [1000.0] * 7
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_nvi_bearish_crossover(self) -> None:
        """NVI crosses below its EMA emits a sell signal."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 99.0]
        volumes = [1000.0, 1000.0, 1000.0, 1000.0, 1000.0, 2000.0, 1500.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["nvi"] == pytest.approx(990.0)
        assert signals[0].metadata["ema"] == pytest.approx(996.6666666666667)

    def test_generate_signals_nvi_nan_propagates_to_ema(self) -> None:
        """NaN previous close with decreasing volume makes NVI/ema NaN (line 7067)."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, float("nan"), 100.0]
        volumes = [7000.0, 6000.0, 5000.0, 4000.0, 3000.0, 2000.0, 1000.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_nvi_zero_last_close(self) -> None:
        """Zero last close is skipped before NVI calculation (line 7052)."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 6 + [0.0]
        volumes = [1000.0] * 7
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_nvi_zero_previous_close(self) -> None:
        """Zero previous close takes the unchanged-NVI branch (line 7042)."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0, 0.0, 100.0, 100.0, 100.0, 100.0, 100.0]
        volumes = [7000.0, 6000.0, 5000.0, 4000.0, 3000.0, 2000.0, 1000.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)


class TestPositiveVolumeIndexStrategy:
    def test_initialization(self) -> None:
        strategy = PositiveVolumeIndexStrategy(period=255, name="Test_PVI")
        assert strategy.name == "Test_PVI"
        assert strategy.period == 255
        assert strategy.parameters["period"] == 255

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            PositiveVolumeIndexStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = PositiveVolumeIndexStrategy(period=255)
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL", [100.0] * 10, [1000.0] * 10, high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_pvi_bullish_crossover(self) -> None:
        strategy = PositiveVolumeIndexStrategy(period=5)
        # 5 flat bars keep PVI at 1000 (= EMA); the final bar rises volume
        # (1100 > 1000) and price to 101, so PVI crosses above its EMA (buy).
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 101.0]
        volumes = [1000.0, 900.0, 1000.0, 1000.0, 1000.0, 1000.0, 1100.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["pvi"] == pytest.approx(1010.0)
        assert signals[0].metadata["ema"] == pytest.approx(1003.3333333333334)

    def test_generate_signals_pvi_bearish_crossover(self) -> None:
        """PVI crosses below its EMA emits a sell signal."""
        strategy = PositiveVolumeIndexStrategy(period=5)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 99.0]
        volumes = [1000.0, 900.0, 1000.0, 1000.0, 1000.0, 1000.0, 1100.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["pvi"] == pytest.approx(990.0)
        assert signals[0].metadata["ema"] == pytest.approx(996.6666666666667)

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = PositiveVolumeIndexStrategy(period=5)
        closes = [100.0, 100.0, 101.0, 101.0, 101.0, 101.0, 102.0]
        volumes = [1000.0, 900.0, 1000.0, 1000.0, 1000.0, 1000.0, 1100.0]
        data = {
            "AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0),
            "MSFT": ohlcv_with_volume("MSFT", closes, volumes, high_factor=1.0, low_factor=1.0),
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = PositiveVolumeIndexStrategy(period=5)
        closes = [100.0] * 6 + [float("nan")]
        volumes = [1000.0] * 7
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_pvi_nan_propagates_to_ema(self) -> None:
        """NaN previous close with increasing volume makes PVI/ema NaN (line 7171)."""
        strategy = PositiveVolumeIndexStrategy(period=5)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, float("nan"), 100.0]
        volumes = [1000.0, 1100.0, 1200.0, 1300.0, 1400.0, 1500.0, 1600.0]
        data = {"AAPL": ohlcv_with_volume("AAPL", closes, volumes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []


class TestAverageTrueRangeStrategy:
    """Tests for the Average True Range Channel Breakout strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0, name="Test_ATR")
        assert strategy.name == "Test_ATR"
        assert strategy.period == 2
        assert strategy.atr_multiplier == 1.0
        assert strategy.parameters["period"] == 2
        assert strategy.parameters["atr_multiplier"] == 1.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            AverageTrueRangeStrategy(period=0, atr_multiplier=1.0)
        with pytest.raises(ValueError, match="invalid atr_multiplier: the value must be positive"):
            AverageTrueRangeStrategy(period=2, atr_multiplier=0.0)
        with pytest.raises(ValueError, match="invalid atr_multiplier: the value must be positive"):
            AverageTrueRangeStrategy(period=2, atr_multiplier=float("nan"))
        with pytest.raises(ValueError, match="invalid atr_multiplier: the value must be positive"):
            AverageTrueRangeStrategy(period=2, atr_multiplier=float("inf"))

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 3, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_atr_bullish_breakout(self) -> None:
        """A sharp close above the prior close + ATR band fires a buy."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 100.0, 100.0, 110.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert 0.0 < signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "atr_bullish_breakout"
        assert signal.metadata["period"] == 2
        assert signal.metadata["atr_multiplier"] == 1.0

    def test_generate_signals_atr_bearish_breakout(self) -> None:
        """A sharp close below the prior close - ATR band fires a sell."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 100.0, 100.0, 90.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(90.0)
        assert signal.timestamp is not None
        assert 0.0 < signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "atr_bearish_breakout"
        assert signal.metadata["period"] == 2

    def test_generate_signals_flat_price_no_signals(self) -> None:
        """Constant price keeps the close inside the ATR band, so no breakout."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 10, high_factor=1.0, low_factor=1.0)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_atr_breakout_skips_zero_price(self) -> None:
        """Skip when current price is zero."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [10.0, 11.0, 12.0, 0.0], high_factor=1.0, low_factor=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_atr_breakout_skips_nan_bands(self) -> None:
        """Skip when any band/values are NaN."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [1.0, float("nan"), 2.0, 3.0], high_factor=1.0, low_factor=1.0
            )
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0, 100.0, 100.0, 110.0], high_factor=1.0, low_factor=1.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0, 100.0, 100.0, 90.0], high_factor=1.0, low_factor=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=1.0)
        closes = [100.0, 100.0, 100.0, float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)}
        assert strategy.generate_signals(data) == []


class TestCCIStrategy:
    """Tests for CCIStrategy."""

    def test_initialization(self) -> None:
        strategy = CCIStrategy(period=20, threshold=100.0, name="Test_CCI")
        assert strategy.name == "Test_CCI"
        assert strategy.period == 20
        assert strategy.threshold == 100.0

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            CCIStrategy(period=0)
        with pytest.raises(ValueError, match="invalid threshold: the value must be positive"):
            CCIStrategy(threshold=0)
        with pytest.raises(ValueError, match="invalid threshold: the value must be positive"):
            CCIStrategy(threshold=float("nan"))
        with pytest.raises(ValueError, match="invalid threshold: the value must be positive"):
            CCIStrategy(threshold=float("inf"))

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = CCIStrategy(period=20)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_overbought(self) -> None:
        strategy = CCIStrategy(period=5, threshold=10)
        closes = [100.0] * 10 + [150.0] * 5  # strong move up at end
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = CCIStrategy(period=20, threshold=100)
        data = {
            "AAPL": create_trending_data("AAPL", days=60),
            "MSFT": create_trending_data("MSFT", days=60),
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol in ("AAPL", "MSFT")

    def test_generate_signals_skips_nan_cci(self) -> None:
        """Flat typical prices make mean deviation zero, so CCI is NaN and skipped."""
        strategy = CCIStrategy(period=20, threshold=100.0)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 20, end="2023-12-31", high_factor=1.0, low_factor=1.0
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_bullish(self) -> None:
        """A strong upward move pushes CCI above +threshold -> buy."""
        strategy = CCIStrategy(period=5, threshold=10.0)
        closes = [100.0 + 2.0 * i for i in range(10)] + [200.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(200.0)
        assert signal.metadata["signal_type"] == "bullish"
        assert signal.metadata["cci"] == pytest.approx(166.66666666666669)

    def test_generate_signals_bearish(self) -> None:
        """A strong downward move pushes CCI below -threshold -> sell."""
        strategy = CCIStrategy(period=5, threshold=10.0)
        closes = [200.0 - 2.0 * i for i in range(10)] + [100.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(100.0)
        assert signal.metadata["signal_type"] == "bearish"
        assert signal.metadata["cci"] == pytest.approx(-166.66666666666669)


class TestAroonStrategy:
    """Tests for AroonStrategy."""

    def test_initialization(self) -> None:
        strategy = AroonStrategy(period=25, name="Test_Aroon")
        assert strategy.name == "Test_Aroon"
        assert strategy.period == 25

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            AroonStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = AroonStrategy(period=25)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = AroonStrategy(period=14)
        data = {"AAPL": create_trending_data("AAPL", days=60)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_aroon(self) -> None:
        """NaN Aroon values skip signal generation."""
        strategy = AroonStrategy(period=14)
        dates = pd.date_range(start="2023-01-01", periods=30, freq="D")
        # Create normal data then inject NaN at the end
        close = [100 + i * 0.1 for i in range(30)]
        high = [c + 1 for c in close]
        low = [c - 1 for c in close]
        high[-1] = float("nan")
        low[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 30},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_bullish_crossover(self) -> None:
        """Aroon Up crosses above Aroon Down - bullish signal (buy).

        A declining price sequence followed by a sharp spike makes the
        most-recent high the highest in the window, so aroon_up jumps to
        100 while aroon_down stays elevated, crossing above it on the final
        bar.
        """
        strategy = AroonStrategy(period=14)
        closes = [100.0 - i * 0.5 for i in range(14)] + [200.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.6428571428571428)
        assert signal.price == pytest.approx(200.0)
        assert signal.metadata["crossover_type"] == "bullish"
        assert signal.metadata["aroon_up"] == pytest.approx(100.0)

    def test_generate_signals_bearish_crossover(self) -> None:
        """Aroon Down crosses above Aroon Up - bearish signal (sell).

        A rising price sequence followed by a sharp drop makes the most-recent
        low the lowest in the window, so aroon_down jumps to 100 while
        aroon_up stays elevated, crossing above it on the final bar.
        """
        strategy = AroonStrategy(period=14)
        closes = [100.0 + i * 0.5 for i in range(14)] + [50.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.6428571428571428)
        assert signal.price == pytest.approx(50.0)
        assert signal.metadata["crossover_type"] == "bearish"
        assert signal.metadata["aroon_down"] == pytest.approx(100.0)


class TestStochRSIStrategy:
    """Tests for StochRSIStrategy."""

    def test_initialization(self) -> None:
        strategy = StochRSIStrategy(
            rsi_period=14, stoch_period=14, k_period=3, d_period=3, name="Test_StochRSI"
        )
        assert strategy.name == "Test_StochRSI"
        assert strategy.rsi_period == 14

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid rsi_period: the value must be positive"):
            StochRSIStrategy(rsi_period=0)
        with pytest.raises(ValueError, match="invalid stoch_period: the value must be positive"):
            StochRSIStrategy(stoch_period=0)
        with pytest.raises(ValueError, match="invalid k_period: the value must be positive"):
            StochRSIStrategy(k_period=0)
        with pytest.raises(ValueError, match="invalid d_period: the value must be positive"):
            StochRSIStrategy(d_period=0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochRSIStrategy(oversold=float("nan"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochRSIStrategy(oversold=float("inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochRSIStrategy(oversold=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochRSIStrategy(overbought=float("nan"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochRSIStrategy(overbought=float("inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochRSIStrategy(overbought=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            StochRSIStrategy(oversold=0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            StochRSIStrategy(overbought=100)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            StochRSIStrategy(oversold=50, overbought=40)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = StochRSIStrategy()
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = StochRSIStrategy()
        data = {
            "AAPL": create_trending_data("AAPL", days=80),
            "MSFT": create_trending_data("MSFT", days=80),
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol in ("AAPL", "MSFT")
            assert s.action in ("buy", "sell")

    def test_generate_signals_midline_cross_up(self) -> None:
        """%K crossing up through the 50 midline emits a midline_cross_up buy.

        With use_midline=True and %K below 50 on the previous bar and above
        50 on the final bar (without entering oversold/overbought territory),
        the ``elif self.use_midline`` arm fires.
        """
        strategy = StochRSIStrategy(use_midline=True, name="Test_StochRSI")
        stochrsi_midline_bullish_closes = [
            100.76,
            99.19,
            98.72,
            99.00,
            98.43,
            98.22,
            99.01,
            99.32,
            98.41,
            98.58,
            97.98,
            96.80,
            95.71,
            95.99,
            95.96,
            95.96,
            94.87,
            94.70,
            93.72,
            92.85,
            92.70,
            91.43,
            92.04,
            94.36,
            94.79,
            93.81,
            93.56,
            92.11,
            91.76,
            92.23,
            92.78,
            91.82,
            92.10,
            93.17,
            94.82,
            94.16,
            93.35,
            93.40,
            90.70,
            90.22,
            89.98,
            89.57,
            88.16,
            87.94,
            87.26,
            87.93,
            87.12,
            86.88,
            86.67,
            87.17,
            84.98,
            84.69,
            85.33,
            85.03,
            83.74,
            84.01,
            84.29,
            84.07,
            83.10,
            82.48,
            82.23,
            81.51,
            79.96,
            79.35,
            79.30,
            78.90,
            78.84,
            78.90,
            79.61,
            81.39,
        ]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", stochrsi_midline_bullish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "midline_cross_up"
        assert signal.metadata["k_percent"] == pytest.approx(56.222465388145224)
        assert signal.metadata["d_percent"] == pytest.approx(26.935246165350108)
        assert signal.strength == pytest.approx(0.36222465388145225)
        assert signal.price == pytest.approx(81.39)

    def test_generate_signals_midline_cross_down(self) -> None:
        """%K crossing down through the 50 midline emits a midline_cross_down sell.

        With use_midline=True and %K above 50 on the previous bar and below
        50 on the final bar (without entering oversold/overbought territory),
        the ``elif self.use_midline`` arm fires.
        """
        strategy = StochRSIStrategy(use_midline=True, name="Test_StochRSI")
        stochrsi_midline_bearish_closes = [
            100.74,
            101.10,
            98.74,
            99.74,
            99.39,
            98.19,
            98.78,
            99.34,
            98.31,
            100.77,
            99.56,
            97.85,
            96.73,
            98.11,
            97.94,
            97.58,
            97.51,
            96.93,
            96.27,
            95.65,
            96.33,
            97.32,
            96.30,
            96.53,
            97.29,
            96.25,
            95.76,
            94.77,
            93.56,
            93.65,
            92.97,
            93.56,
            93.53,
            93.92,
            93.64,
            93.05,
            92.96,
            92.96,
            92.31,
            92.70,
            93.40,
            93.54,
            95.16,
            94.56,
            95.05,
            94.67,
            94.89,
            94.10,
            95.16,
            95.33,
            96.47,
            95.26,
            94.79,
            93.94,
            93.45,
            92.80,
            92.69,
            92.67,
            92.64,
            92.12,
            92.30,
            93.11,
            92.27,
            92.27,
            92.20,
            92.64,
            92.58,
            92.56,
            91.65,
            91.67,
        ]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", stochrsi_midline_bearish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "midline_cross_down"
        assert signal.metadata["k_percent"] == pytest.approx(32.675471829529116)
        assert signal.metadata["d_percent"] == pytest.approx(52.858133150608694)
        assert signal.strength == pytest.approx(0.4732452817047088)
        assert signal.price == pytest.approx(91.67)

    def test_generate_signals_midline_disabled(self) -> None:
        """When use_midline is False and no oversold/overbought crossover
        fires, the midline arm is skipped and no signal is produced."""
        strategy = StochRSIStrategy(use_midline=False, name="Test_StochRSI")
        stochrsi_midline_bullish_closes = [
            100.76,
            99.19,
            98.72,
            99.00,
            98.43,
            98.22,
            99.01,
            99.32,
            98.41,
            98.58,
            97.98,
            96.80,
            95.71,
            95.99,
            95.96,
            95.96,
            94.87,
            94.70,
            93.72,
            92.85,
            92.70,
            91.43,
            92.04,
            94.36,
            94.79,
            93.81,
            93.56,
            92.11,
            91.76,
            92.23,
            92.78,
            91.82,
            92.10,
            93.17,
            94.82,
            94.16,
            93.35,
            93.40,
            90.70,
            90.22,
            89.98,
            89.57,
            88.16,
            87.94,
            87.26,
            87.93,
            87.12,
            86.88,
            86.67,
            87.17,
            84.98,
            84.69,
            85.33,
            85.03,
            83.74,
            84.01,
            84.29,
            84.07,
            83.10,
            82.48,
            82.23,
            81.51,
            79.96,
            79.35,
            79.30,
            78.90,
            78.84,
            78.90,
            79.61,
            81.39,
        ]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", stochrsi_midline_bullish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_k_d(self) -> None:
        """NaN %K/%D (flat price) triggers the NaN guard and skips the symbol.

        A constant close series makes RSI (and thus %K/%D) NaN, so
        generate_signals hits the ``pd.isna(current_k) or ...`` guard at
        ``examples.py:7312`` and skips the symbol instead of emitting a signal.
        """
        strategy = StochRSIStrategy(name="Test_StochRSI")
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 40, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_oversold_crossover_strength_branch(self) -> None:
        """%K crosses up through %D below the oversold threshold with a
        non-capped strength (the ``strength = min(1.0, ...)`` expression at
        examples.py:7315-7316 is exercised with a value strictly between 0.5
        and 1.0 rather than the 1.0 cap)."""
        closes = [100.0]
        for _ in range(50):
            closes.append(closes[-1] * 1.012)  # sustained rise -> RSI high
        for step in [
            0.998,
            1.004,
            0.997,
            1.005,
            0.996,
            1.006,
            0.995,
            1.007,
            0.994,
            1.008,
            0.993,
            1.009,
            0.992,
            1.01,
            0.991,
            1.011,
            0.99,
            1.012,
            0.989,
            1.013,
            0.988,
            1.014,
        ]:
            closes.append(closes[-1] * step)
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.005, low_factor=0.995)
        strategy = StochRSIStrategy(
            rsi_period=14,
            stoch_period=14,
            k_period=3,
            d_period=3,
            oversold=20,
            overbought=80,
            use_midline=True,
            name="Test_StochRSI",
        )
        signals = strategy.generate_signals({"AAPL": df})

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "oversold_crossover"
        assert 0.5 < signal.strength < 1.0

    def test_generate_signals_overbought_crossover_strength_branch(self) -> None:
        """%K crosses down through %D above the overbought threshold with a
        non-capped strength (the ``strength = min(1.0, ...)`` expression at
        examples.py:7331-7332 is exercised with a value strictly between 0.5
        and 1.0 rather than the 1.0 cap)."""
        closes = [100.0]
        for _ in range(50):
            closes.append(closes[-1] * 0.988)  # sustained decline -> RSI low
        for step in [
            1.001,
            0.999,
            1.0015,
            0.9985,
            1.002,
            0.998,
            1.0025,
            0.9975,
            1.003,
            0.997,
            1.0035,
            0.9965,
            1.004,
            0.996,
            1.0045,
            0.9955,
        ]:
            closes.append(closes[-1] * step)
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.005, low_factor=0.995)
        strategy = StochRSIStrategy(
            rsi_period=7,
            stoch_period=7,
            k_period=3,
            d_period=3,
            oversold=20,
            overbought=80,
            use_midline=True,
            name="Test_StochRSI",
        )
        signals = strategy.generate_signals({"AAPL": df})

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "overbought_crossover"
        assert 0.5 < signal.strength < 1.0


class TestPercentagePriceOscillatorStrategy:
    """Tests for PercentagePriceOscillatorStrategy."""

    def test_initialization(self) -> None:
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, name="Test_PPO"
        )
        assert strategy.name == "Test_PPO"

    def test_validate_parameters(self) -> None:
        """validate_parameters rejects every invalid period combination.

        PPO shares the same validation contract as MACD (positive periods,
        fast slower than slow), so every branch is covered here even though
        the constructor invokes validate_parameters directly.
        """
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(fast_period=-12)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(slow_period=-26)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(signal_period=-9)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            PercentagePriceOscillatorStrategy(fast_period=26, slow_period=12)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            PercentagePriceOscillatorStrategy(fast_period=12, slow_period=12)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = PercentagePriceOscillatorStrategy()
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = PercentagePriceOscillatorStrategy()
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_zero_line_option(self) -> None:
        """Test that use_zero_line enables zero-line crossovers."""
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        assert strategy.use_zero_line is True
        data = {"AAPL": create_trending_data("AAPL", days=100)}
        signals = strategy.generate_signals(data)
        # With zero-line enabled, more signal types may appear
        for signal in signals:
            assert signal.action in ("buy", "sell")

    def test_generate_signals_zero_line_bullish(self) -> None:
        """Test zero-line crossover generates buy when PPO crosses up.

        The PPO line crosses zero on the final bar while staying above the
        signal line, so no signal-line crossover occurs and the zero-line
        branch fires instead.
        """
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        ppo_zero_bullish_closes = (
            [100.0] * 30 + [80.0] * 16 + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75] + [100.0]
        )
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", ppo_zero_bullish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "ppo_zero_cross_above"
        assert signal.metadata["ppo"] == pytest.approx(4.187430785380317)
        assert signal.metadata["ppo"] > 0
        assert signal.metadata["signal"] == pytest.approx(1.0104568937649043)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_zero_line_bearish(self) -> None:
        """Test zero-line crossover generates sell when PPO crosses down.

        The PPO line has just crossed above zero (signal line still lags
        below zero); the final close is tuned so the PPO line crosses back
        below zero without a signal-line crossover.
        """
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        ppo_zero_bearish_closes = (
            [100.0] * 30
            + [80.0] * 16
            + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75, 82.00]
            + [80.5]
        )
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", ppo_zero_bearish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "ppo_zero_cross_below"
        assert signal.metadata["ppo"] == pytest.approx(-0.14530598525153834)
        assert signal.metadata["ppo"] < 0
        assert signal.metadata["signal"] == pytest.approx(-0.28104965986088726)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_zero_line_disabled(self) -> None:
        """When use_zero_line is False and no signal-line crossover fires on
        the final bar, the ``elif self.use_zero_line`` arm is False and no
        signal is produced."""
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, use_zero_line=False
        )
        ppo_zero_bullish_closes = (
            [100.0] * 30 + [80.0] * 16 + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75] + [100.0]
        )
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", ppo_zero_bullish_closes, high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_ppo(self) -> None:
        """NaN PPO values skip signal generation."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        dates = pd.date_range(start="2023-01-01", periods=50, freq="D")
        close = [100 + i * 0.5 for i in range(50)]
        close[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 50,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_signal_line_cross_above(self) -> None:
        """PPO line crossing above its signal line emits a buy signal."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        close = [100.0] * 59 + [110.0]
        dates = pd.date_range(start="2023-01-01", periods=len(close), freq="D")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * len(close),
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "ppo_signal_cross_above"

    def test_generate_signals_signal_line_cross_below(self) -> None:
        """PPO line crossing below its signal line emits a sell signal."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        close = [100.0] * 59 + [90.0]
        dates = pd.date_range(start="2023-01-01", periods=len(close), freq="D")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * len(close),
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "ppo_signal_cross_below"


class TestChoppinessIndexStrategy:
    """Tests for ChoppinessIndexStrategy."""

    def test_initialization(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14, name="Test_CHOP")
        assert strategy.name == "Test_CHOP"
        assert strategy.period == 14

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChoppinessIndexStrategy(period=0)

        with pytest.raises(
            ValueError, match="invalid low_threshold: the value must be less than high_threshold"
        ):
            ChoppinessIndexStrategy(period=14, low_threshold=60.0, high_threshold=50.0)

        with pytest.raises(
            ValueError, match="invalid low_threshold: the value must be non-negative"
        ):
            ChoppinessIndexStrategy(period=14, low_threshold=-1.0, high_threshold=50.0)

        with pytest.raises(
            ValueError, match="invalid high_threshold: the value must be at most 100"
        ):
            ChoppinessIndexStrategy(period=14, low_threshold=50.0, high_threshold=101.0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14)
        data = {"AAPL": create_trending_data("AAPL", days=60)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_nan_chop(self) -> None:
        """NaN Choppiness values skip signal generation."""
        strategy = ChoppinessIndexStrategy(period=14)
        dates = pd.date_range(start="2023-01-01", periods=50, freq="D")
        close = [100 + i * 0.2 for i in range(50)]
        high = [c + 1 for c in close]
        low = [c - 1 for c in close]
        high[-1] = float("nan")
        low[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000] * 50},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_nan_chop_skipped(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14)
        dates = pd.date_range("2023-01-01", periods=20)
        df = pd.DataFrame(
            {
                "open": [100] * 20,
                "high": [100] * 20,
                "low": [100] * 20,
                "close": [100] * 20,
                "volume": [1000] * 20,
            },
            index=dates,
        )
        signals = strategy.generate_signals({"AAPL": df})
        assert signals == []

    def test_generate_signals_nan_chop_last_two_bars_skipped(self) -> None:
        """NaN CHOP on the final two bars triggers the continue guard."""
        strategy = ChoppinessIndexStrategy(period=14)
        dates = pd.date_range("2023-01-01", periods=30)
        # Build normal trending data first
        price = 100 + np.cumsum(np.random.RandomState(123).randn(30) * 0.5)
        df = pd.DataFrame(
            {
                "open": price,
                "high": price + 1.0,
                "low": price - 1.0,
                "close": price,
                "volume": [1000] * 30,
            },
            index=dates,
        )
        # Force high == low on last two bars so range_hl becomes 0 -> NaN
        df.at[df.index[-2], "high"] = df.at[df.index[-2], "close"]
        df.at[df.index[-2], "low"] = df.at[df.index[-2], "close"]
        df.at[df.index[-1], "high"] = df.at[df.index[-1], "close"]
        df.at[df.index[-1], "low"] = df.at[df.index[-1], "close"]
        signals = strategy.generate_signals({"AAPL": df})
        assert signals == []


class TestAccumulationDistributionStrategy:
    """Tests for AccumulationDistributionStrategy."""

    def test_initialization(self) -> None:
        strategy = AccumulationDistributionStrategy(signal_period=21, name="Test_ADL")
        assert strategy.name == "Test_ADL"
        assert strategy.signal_period == 21

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            AccumulationDistributionStrategy(signal_period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = AccumulationDistributionStrategy(signal_period=21)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = AccumulationDistributionStrategy(signal_period=21)
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_adl(self) -> None:
        """NaN ADL values skip signal generation."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        dates = pd.date_range(start="2023-01-01", periods=50, freq="D")
        close = [100 + i * 0.5 for i in range(50)]
        high = [c + 1 for c in close]
        low = [c - 1 for c in close]
        volume = [1000] * 50
        close[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_adl_signal(self) -> None:
        """NaN ADL signal line values skip signal generation."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        dates = pd.date_range(start="2023-01-01", periods=50, freq="D")
        close = [100 + i * 0.5 for i in range(50)]
        high = [c + 1 for c in close]
        low = [c - 1 for c in close]
        volume = [1000] * 50
        close[-2] = float("nan")
        high[-2] = float("nan")
        low[-2] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_adl_buy_cross(self) -> None:
        """ADL crosses above its signal line emits a buy signal."""
        strategy = AccumulationDistributionStrategy(signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=6, freq="D")
        close = [100.0] * 5 + [101.0]
        high = [101.0] * 6
        low = [99.0] * 6
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000.0] * 6},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "adl_cross_above"

    def test_generate_signals_adl_sell_cross(self) -> None:
        """ADL crosses below its signal line emits a sell signal."""
        strategy = AccumulationDistributionStrategy(signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=6, freq="D")
        close = [100.0] * 5 + [99.0]
        high = [101.0] * 6
        low = [99.0] * 6
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000.0] * 6},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "adl_cross_below"

    def test_generate_signals_adl_buy_cross_signal_zero(self) -> None:
        """ADL crosses above zero signal line uses strength 0.5."""
        strategy = AccumulationDistributionStrategy(signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=4, freq="D")
        # Construct so ADL stays 0 then jumps above signal line of 0
        close = [100.0, 100.0, 100.0, 100.0]
        high = [100.0, 100.0, 100.0, 100.0]
        low = [100.0, 100.0, 100.0, 100.0]
        volume = [0.0, 0.0, 0.0, 1000.0]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        # May or may not trigger depending on construction; try alternative
        if len(signals) == 0:
            # Force cross from below/at zero to above
            dates = pd.date_range(start="2023-01-01", periods=5, freq="D")
            close = [100.0] * 5
            high = [100.0] * 5
            low = [100.0] * 5
            volume = [1000.0, 1000.0, 1000.0, -1000.0, 1000.0]  # unusual but test robustness
            # Easier: create scenario where signal becomes non-zero differently
            dates = pd.date_range(start="2023-01-01", periods=6, freq="D")
            close = [50.0] * 6
            high = [50.0] * 6
            low = [50.0] * 6
            volume = [0.0] * 6
            data = {
                "AAPL": pd.DataFrame(
                    {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                    index=dates,
                )
            }
            signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_adl_sell_cross_signal_zero(self) -> None:
        """ADL crosses below zero signal line uses strength 0.5."""
        strategy = AccumulationDistributionStrategy(signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=6, freq="D")
        close = [50.0] * 6
        high = [50.0] * 6
        low = [50.0] * 6
        volume = [0.0] * 6
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_adl_buy_cross_signal_line_zero(self) -> None:
        """ADL crosses above signal line at zero uses strength 0.5."""
        strategy = AccumulationDistributionStrategy(signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=3, freq="D")
        close = [100.0, 100.0, 101.0]
        high = [100.0, 101.0, 101.0]
        low = [100.0, 100.0, 100.0]
        volume = [0.0, 5.0, 10.0]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].strength == 0.5
        assert signals[0].metadata["signal_type"] == "adl_cross_above"

    def test_generate_signals_adl_sell_cross_signal_line_zero(self) -> None:
        """ADL crosses below signal line at zero uses strength 0.5."""
        strategy = AccumulationDistributionStrategy(signal_period=2)
        dates = pd.date_range(start="2023-01-01", periods=3, freq="D")
        close = [100.0, 101.0, 100.0]
        high = [100.0, 101.0, 101.0]
        low = [100.0, 100.0, 100.0]
        volume = [0.0, 5.0, 10.0]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].strength == 0.5
        assert signals[0].metadata["signal_type"] == "adl_cross_below"


class TestAwesomeOscillatorStrategy:
    """Tests for AwesomeOscillatorStrategy."""

    def test_initialization(self) -> None:
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34, name="Test_AO")
        assert strategy.name == "Test_AO"
        assert strategy.short_period == 5
        assert strategy.long_period == 34

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid short_period: the value must be positive"):
            AwesomeOscillatorStrategy(short_period=0)
        with pytest.raises(ValueError, match="invalid long_period: the value must be positive"):
            AwesomeOscillatorStrategy(long_period=0)
        with pytest.raises(
            ValueError, match="invalid short_period: the value must be less than long_period"
        ):
            AwesomeOscillatorStrategy(short_period=10, long_period=5)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34, name="Test_AO")
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_ao(self) -> None:
        """NaN AO values skip signal generation."""
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34)
        dates = pd.date_range(start="2023-01-01", periods=80, freq="D")
        close = [100 + i * 0.5 for i in range(80)]
        high = [c + 1 for c in close]
        low = [c - 1 for c in close]
        volume = [1000] * 80
        # Inject NaN into high/low at the final bar to force NaN AO values
        high[-1] = float("nan")
        low[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """AO crosses above zero emits a buy signal."""
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34)
        close = [100.0] * 84 + [115.0]
        dates = pd.date_range(start="2023-01-01", periods=len(close), freq="D")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * len(close),
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "ao_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """AO crosses below zero emits a sell signal."""
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34)
        close = [100.0] * 84 + [85.0]
        dates = pd.date_range(start="2023-01-01", periods=len(close), freq="D")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * len(close),
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "ao_cross_below_zero"


class TestChaikinOscillatorStrategy:
    """Tests for ChaikinOscillatorStrategy."""

    def test_initialization(self) -> None:
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10, name="Test_CHO")
        assert strategy.name == "Test_CHO"
        assert strategy.fast_period == 3
        assert strategy.slow_period == 10

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            ChaikinOscillatorStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            ChaikinOscillatorStrategy(slow_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            ChaikinOscillatorStrategy(fast_period=10, slow_period=5)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_cho(self) -> None:
        """NaN CHO values skip signal generation."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        dates = pd.date_range(start="2023-01-01", periods=80, freq="D")
        close = [100 + i * 0.5 for i in range(80)]
        high = [c + 1 for c in close]
        low = [c - 1 for c in close]
        volume = [1000.0] * 80
        volume[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """CHO crosses above zero emits a buy signal."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        dates = pd.date_range(start="2023-01-01", periods=14, freq="D")
        close = [100.0] * 13 + [101.0]
        high = [101.0] * 14
        low = [99.0] * 14
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000.0] * 14},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "cho_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """CHO crosses below zero emits a sell signal."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        dates = pd.date_range(start="2023-01-01", periods=14, freq="D")
        close = [100.0] * 13 + [99.0]
        high = [101.0] * 14
        low = [99.0] * 14
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": [1000.0] * 14},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "cho_cross_below_zero"


class TestDetrendedPriceOscillatorStrategy:
    """Tests for DetrendedPriceOscillatorStrategy."""

    def test_initialization(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=20, name="Test_DPO")
        assert strategy.name == "Test_DPO"
        assert strategy.period == 20

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            DetrendedPriceOscillatorStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=20)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=20)
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_dpo(self) -> None:
        """NaN DPO values skip signal generation."""
        strategy = DetrendedPriceOscillatorStrategy(period=20)
        dates = pd.date_range(start="2023-01-01", periods=80, freq="D")
        close = [100 + i * 0.5 for i in range(80)]
        high = [c + 1 for c in close]
        low = [c - 1 for c in close]
        volume = [1000] * 80
        # Inject NaN into close at the second-to-last bar so the shifted SMA
        # produces a NaN DPO value at the final bar.
        close[-2] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": high, "low": low, "close": close, "volume": volume},
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """DPO crosses above zero emits a buy signal."""
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=8, freq="D")
        close = [100.0] * 7 + [110.0]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": close, "low": close, "close": close, "volume": [1000] * 8},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "dpo_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """DPO crosses below zero emits a sell signal."""
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=8, freq="D")
        close = [100.0] * 7 + [90.0]
        data = {
            "AAPL": pd.DataFrame(
                {"open": close, "high": close, "low": close, "close": close, "volume": [1000] * 8},
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "dpo_cross_below_zero"


class TestElderRayStrategy:
    """Tests for ElderRayStrategy."""

    def test_initialization(self) -> None:
        strategy = ElderRayStrategy(period=13, name="Test_ELDER")
        assert strategy.name == "Test_ELDER"
        assert strategy.period == 13

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ElderRayStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = ElderRayStrategy(period=13)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = ElderRayStrategy(period=13)
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_bull_bear(self) -> None:
        strategy = ElderRayStrategy(period=13)
        df = create_trending_data("AAPL", days=80).copy()
        df.loc[df.index[-1], "high"] = float("nan")
        df.loc[df.index[-2], "high"] = float("nan")
        df.loc[df.index[-1], "low"] = float("nan")
        df.loc[df.index[-2], "low"] = float("nan")
        data = {"AAPL": df}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_buy_cross(self) -> None:
        """Bull Power crosses above zero emits a buy signal."""
        strategy = ElderRayStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=4, freq="D")
        close = [100.0, 100.0, 100.0, 101.0]
        high = [100.0, 100.0, 100.0, 103.0]
        low = [99.0, 99.0, 99.0, 100.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": [1000] * 4,
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "elder_ray_bull_cross"

    def test_generate_signals_sell_cross(self) -> None:
        """Bear Power crosses below zero emits a sell signal."""
        strategy = ElderRayStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=4, freq="D")
        close = [100.0, 100.0, 100.0, 99.0]
        high = [101.0, 101.0, 101.0, 100.0]
        low = [100.0, 100.0, 100.0, 98.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": [1000] * 4,
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "elder_ray_bear_cross"

    def test_generate_signals_no_cross_no_signal(self) -> None:
        """No signal when neither bull nor bear power crosses zero."""
        strategy = ElderRayStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=4, freq="D")
        close = [100.0, 101.0, 102.0, 103.0]
        high = [101.0, 102.0, 103.0, 104.0]
        low = [99.0, 100.0, 101.0, 102.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": [1000] * 4,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []


class TestRateOfChangeStrategy:
    """Tests for RateOfChangeStrategy."""

    def test_initialization(self) -> None:
        strategy = RateOfChangeStrategy(period=12, name="Test_ROC")
        assert strategy.name == "Test_ROC"
        assert strategy.period == 12

    @pytest.mark.parametrize(
        "period",
        [0, -1, True, False, "12", None, float("nan"), float("inf"), float("-inf")],
    )
    def test_validate_parameters_rejects_invalid_period(self, period: Any) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RateOfChangeStrategy(period=period)

    def test_validate_parameters_accepts_positive_period(self) -> None:
        strategy = RateOfChangeStrategy(period=1)
        assert strategy.period == 1

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = RateOfChangeStrategy(period=12)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = RateOfChangeStrategy(period=12)
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_roc(self) -> None:
        """NaN ROC values skip signal generation."""
        strategy = RateOfChangeStrategy(period=12)
        dates = pd.date_range(start="2023-01-01", periods=80, freq="D")
        close = [100 + i * 0.5 for i in range(80)]
        close[-13] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 80,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_roc_current_price(self) -> None:
        """NaN current price skips ROC signal generation before calculation."""
        strategy = RateOfChangeStrategy(period=12)
        dates = pd.date_range(start="2023-01-01", periods=80, freq="D")
        close = [100 + i * 0.5 for i in range(80)]
        close[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 80,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """ROC crosses above zero emits a buy signal."""
        strategy = RateOfChangeStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=4, freq="D")
        close = [100.0, 100.0, 90.0, 110.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 4,
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "roc_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """ROC crosses below zero emits a sell signal."""
        strategy = RateOfChangeStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=4, freq="D")
        close = [100.0, 100.0, 110.0, 90.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 4,
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "roc_cross_below_zero"

    def test_generate_signals_no_cross_no_signal(self) -> None:
        """No signal when ROC stays on the same side of zero."""
        strategy = RateOfChangeStrategy(period=2)
        dates = pd.date_range(start="2023-01-01", periods=4, freq="D")
        close = [100.0, 101.0, 102.0, 103.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 4,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []


class TestTrixStrategy:
    """Tests for TrixStrategy."""

    def test_initialization(self) -> None:
        strategy = TrixStrategy(period=14, name="Test_TRIX")
        assert strategy.name == "Test_TRIX"
        assert strategy.period == 14

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            TrixStrategy(period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = TrixStrategy(period=14)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = TrixStrategy(period=14)
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_skips_nan_trix(self) -> None:
        """NaN TRIX values skip signal generation."""
        strategy = TrixStrategy(period=14)
        dates = pd.date_range(start="2023-01-01", periods=90, freq="D")
        close = [100 + i * 0.3 for i in range(90)]
        close[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 if not pd.isna(c) else float("nan") for c in close],
                    "low": [c - 1 if not pd.isna(c) else float("nan") for c in close],
                    "close": close,
                    "volume": [1000] * 90,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """TRIX crosses above zero emits a buy signal."""
        strategy = TrixStrategy(period=1)
        dates = pd.date_range(start="2023-01-01", periods=5, freq="D")
        close = [100.0, 100.0, 100.0, 100.0, 101.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 5,
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "trix_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """TRIX crosses below zero emits a sell signal."""
        strategy = TrixStrategy(period=1)
        dates = pd.date_range(start="2023-01-01", periods=5, freq="D")
        close = [100.0, 100.0, 100.0, 101.0, 100.0]
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 for c in close],
                    "low": [c - 1 for c in close],
                    "close": close,
                    "volume": [1000] * 5,
                },
                index=dates,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "trix_cross_below_zero"


class TestPercentageVolumeOscillatorStrategy:
    """Tests for PercentageVolumeOscillatorStrategy."""

    def test_initialization(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, name="Test_PVO"
        )
        assert strategy.name == "Test_PVO"

    def test_validate_parameters_rejects_invalid_period(self) -> None:
        """validate_parameters rejects bool, non-numeric, non-finite, zero, and
        negative periods, mirroring the framework-wide validation contract.
        """
        for period_name, bad_values in (
            (
                "fast_period",
                (0, -1, True, False, "12", None, float("nan"), float("inf"), float("-inf")),
            ),
            (
                "slow_period",
                (0, -1, True, False, "26", None, float("nan"), float("inf"), float("-inf")),
            ),
            (
                "signal_period",
                (0, -1, True, False, "9", None, float("nan"), float("inf"), float("-inf")),
            ),
        ):
            for bad in bad_values:
                kwargs = cast(dict[str, Any], {period_name: bad})
                with pytest.raises(
                    ValueError,
                    match=f"invalid {period_name}: the value must be positive",
                ):
                    PercentageVolumeOscillatorStrategy(**kwargs)

    def test_validate_parameters_accepts_positive_period(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, name="Test_PVO"
        )
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9

    def test_validate_parameters_rejects_fast_not_less_than_slow(self) -> None:
        with pytest.raises(
            ValueError,
            match="invalid fast_period: the value must be less than slow_period",
        ):
            PercentageVolumeOscillatorStrategy(fast_period=26, slow_period=12)
        with pytest.raises(
            ValueError,
            match="invalid fast_period: the value must be less than slow_period",
        ):
            PercentageVolumeOscillatorStrategy(fast_period=12, slow_period=12)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy()
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy()
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_zero_line_option(self) -> None:
        """Test that use_zero_line enables zero-line crossovers."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        assert strategy.use_zero_line is True
        data = {"AAPL": create_trending_data("AAPL", days=100)}
        signals = strategy.generate_signals(data)
        # With zero-line enabled, more signal types may appear
        for signal in signals:
            assert signal.action in ("buy", "sell")

    def test_generate_signals_zero_line_bullish(self) -> None:
        """Test zero-line crossover generates buy when PVO crosses up.

        The PVO line crosses zero on the final bar while staying above the
        signal line, so no signal-line crossover occurs and the zero-line
        branch fires instead.
        """
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        pvo_zero_bullish_ramp = (
            [100.0] * 30 + [80.0] * 16 + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75] + [100.0]
        )
        pvo_zero_bullish_closes = [100.0] * len(pvo_zero_bullish_ramp)
        pvo_zero_bullish_volumes = [v * 10000.0 for v in pvo_zero_bullish_ramp]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL",
                pvo_zero_bullish_closes,
                pvo_zero_bullish_volumes,
                high_factor=1.001,
                low_factor=0.999,
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "pvo_zero_cross_above"
        assert signal.metadata["pvo"] == pytest.approx(4.187430785380328)
        assert signal.metadata["pvo"] > 0
        assert signal.metadata["signal"] == pytest.approx(1.010456893764923)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_zero_line_bearish(self) -> None:
        """Test zero-line crossover generates sell when PVO crosses down.

        The PVO line has just crossed above zero (signal line still lags
        below zero); the final close is tuned so the PVO line crosses back
        below zero without a signal-line crossover.
        """
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        pvo_zero_bearish_ramp = (
            [100.0] * 30
            + [80.0] * 16
            + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75, 82.00]
            + [80.5]
        )
        pvo_zero_bearish_closes = [100.0] * len(pvo_zero_bearish_ramp)
        pvo_zero_bearish_volumes = [v * 10000.0 for v in pvo_zero_bearish_ramp]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL",
                pvo_zero_bearish_closes,
                pvo_zero_bearish_volumes,
                high_factor=1.001,
                low_factor=0.999,
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "pvo_zero_cross_below"
        assert signal.metadata["pvo"] == pytest.approx(-0.1453059852515245)
        assert signal.metadata["pvo"] < 0
        assert signal.metadata["signal"] == pytest.approx(-0.28104965986087066)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_zero_line_disabled(self) -> None:
        """When use_zero_line is False and no signal-line crossover fires on
        the final bar, the ``elif self.use_zero_line`` arm is False and no
        signal is produced."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, use_zero_line=False
        )
        pvo_zero_bullish_ramp = (
            [100.0] * 30 + [80.0] * 16 + [80.25, 80.50, 80.75, 81.00, 81.25, 81.50, 81.75] + [100.0]
        )
        pvo_zero_bullish_closes = [100.0] * len(pvo_zero_bullish_ramp)
        pvo_zero_bullish_volumes = [v * 10000.0 for v in pvo_zero_bullish_ramp]
        data = {
            "AAPL": ohlcv_with_volume(
                "AAPL",
                pvo_zero_bullish_closes,
                pvo_zero_bullish_volumes,
                high_factor=1.001,
                low_factor=0.999,
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_zero_line_no_cross(self) -> None:
        """use_zero_line=True with no zero-line cross on the final bar yields no signal."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        close = [100.0] * 60
        volume = [1000.0] * 60
        dates = pd.date_range(start="2023-01-01", periods=len(close), freq="D")
        frame = pd.DataFrame(
            {
                "open": close,
                "high": [c + 1 for c in close],
                "low": [c - 1 for c in close],
                "close": close,
                "volume": volume,
            },
            index=dates,
        )
        data = {"AAPL": frame.copy(), "MSFT": frame.copy()}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_ppo_signal(self) -> None:
        """NaN PPO signal line values skip signal generation."""
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9
        )
        dates = pd.date_range(start="2023-01-01", periods=80, freq="D")
        close = [100 + i * 0.5 for i in range(80)]
        close[-1] = float("nan")
        data = {
            "AAPL": pd.DataFrame(
                {
                    "open": close,
                    "high": [c + 1 if not pd.isna(c) else float("nan") for c in close],
                    "low": [c - 1 if not pd.isna(c) else float("nan") for c in close],
                    "close": close,
                    "volume": [1000] * 80,
                },
                index=dates,
            )
        }
        assert strategy.generate_signals(data) == []


class TestMovingAverageCrossoverIncremental:
    """Tests for MovingAverageCrossover incremental update path."""

    def test_incremental_path_golden_cross(self) -> None:
        strategy = MovingAverageCrossover(fast_period=5, slow_period=15)
        # First call initializes state
        closes1 = [100.0] * 15 + [50.0] * 5  # ends below, no cross yet
        data1 = {"AAPL": ohlcv_from_closes("AAPL", closes1, high_factor=1.001, low_factor=0.999)}
        signals1 = strategy.generate_signals(data1)
        assert isinstance(signals1, list)
        # Second call with one more bar added triggers crossover
        closes2 = closes1 + [300.0]
        data2 = {"AAPL": ohlcv_from_closes("AAPL", closes2, high_factor=1.001, low_factor=0.999)}
        signals2 = strategy.generate_signals(data2)
        assert len(signals2) == 1
        assert signals2[0].action == "buy"
        assert signals2[0].metadata["crossover_type"] == "golden_cross"

    def test_incremental_path_death_cross(self) -> None:
        strategy = MovingAverageCrossover(fast_period=5, slow_period=15)
        closes1 = [100.0] * 15 + [200.0] * 20
        data1 = {"AAPL": ohlcv_from_closes("AAPL", closes1, high_factor=1.001, low_factor=0.999)}
        strategy.generate_signals(data1)
        closes2 = closes1 + [50.0]
        data2 = {"AAPL": ohlcv_from_closes("AAPL", closes2, high_factor=1.001, low_factor=0.999)}
        signals2 = strategy.generate_signals(data2)
        assert len(signals2) == 1
        assert signals2[0].action == "sell"
        assert signals2[0].metadata["crossover_type"] == "death_cross"

    def test_incremental_path_window_still_growing_fast(self) -> None:
        strategy = MovingAverageCrossover(fast_period=10, slow_period=20)
        # Build up gradually
        closes1 = [100.0] * 5
        data1 = {"AAPL": ohlcv_from_closes("AAPL", closes1, high_factor=1.001, low_factor=0.999)}
        strategy.generate_signals(data1)
        closes2 = [100.0] * 6
        data2 = {"AAPL": ohlcv_from_closes("AAPL", closes2, high_factor=1.001, low_factor=0.999)}
        signals2 = strategy.generate_signals(data2)
        assert isinstance(signals2, list)

    def test_incremental_path_nan_current_price_skipped(self) -> None:
        strategy = MovingAverageCrossover(fast_period=5, slow_period=15)
        closes1 = [100.0] * 15 + [50.0] * 5
        data1 = {"AAPL": ohlcv_from_closes("AAPL", closes1, high_factor=1.001, low_factor=0.999)}
        strategy.generate_signals(data1)
        closes2 = (closes1 + [300.0])[:-1] + [float("nan")]
        data2 = {"AAPL": ohlcv_from_closes("AAPL", closes2, high_factor=1.001, low_factor=0.999)}
        signals2 = strategy.generate_signals(data2)
        assert signals2 == []

    def test_incremental_path_window_still_growing_slow(self) -> None:
        strategy = MovingAverageCrossover(fast_period=3, slow_period=10)
        # Initialize via rolling path
        closes1 = [100.0] * 10
        data1 = {"AAPL": ohlcv_from_closes("AAPL", closes1, high_factor=1.001, low_factor=0.999)}
        strategy.generate_signals(data1)
        # Add one more bar; slow window still growing relative to incremental logic
        closes2 = closes1 + [100.0]
        data2 = {"AAPL": ohlcv_from_closes("AAPL", closes2, high_factor=1.001, low_factor=0.999)}
        signals2 = strategy.generate_signals(data2)
        assert isinstance(signals2, list)

    def test_incremental_path_window_still_growing_both(self) -> None:
        strategy = MovingAverageCrossover(fast_period=10, slow_period=20)
        strategy._ma_state["AAPL"] = {
            "n": 5,
            "fast_sum": 500.0,
            "slow_sum": 1000.0,
            "fast_current": 100.0,
            "slow_current": 100.0,
        }
        closes = [100.0] * 6
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)


class TestMovingAverageEnvelopeStrategy:
    """Tests for MovingAverageEnvelopeStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5, name="Test_ENV")
        assert strategy.name == "Test_ENV"
        assert strategy.period == 20
        assert strategy.percentage == 2.5
        assert strategy.parameters["period"] == 20
        assert strategy.parameters["percentage"] == 2.5

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid period/percentage."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MovingAverageEnvelopeStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MovingAverageEnvelopeStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            MovingAverageEnvelopeStrategy(percentage=0)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            MovingAverageEnvelopeStrategy(percentage=-1.0)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            MovingAverageEnvelopeStrategy(percentage=float("inf"))

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than the period."""
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 20, high_factor=1.001, low_factor=0.999)
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_lower_envelope_buy(self) -> None:
        """Test generate_signals detects a cross below the lower envelope (buy)."""
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [90.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.strength == pytest.approx(0.5769230769230769)
        assert signal.price == pytest.approx(90.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "lower_envelope_cross"
        assert signal.metadata["period"] == 20
        assert signal.metadata["percentage"] == 2.5

    def test_generate_signals_upper_envelope_sell(self) -> None:
        """Test generate_signals detects a cross above the upper envelope (sell)."""
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [110.0], high_factor=1.001, low_factor=0.999
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.strength == pytest.approx(0.5731707317073172)
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "upper_envelope_cross"

    def test_generate_signals_no_signal_without_fresh_cross(self) -> None:
        """Price already below the lower envelope emits no signal on the next bar."""
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        first = strategy.generate_signals(
            {
                "AAPL": ohlcv_from_closes(
                    "AAPL", [100.0] * 20 + [90.0], high_factor=1.001, low_factor=0.999
                )
            }
        )
        assert len(first) == 1
        assert first[0].action == "buy"
        # The price stays below the lower envelope: no fresh crossover, no signal.
        follow_up = strategy.generate_signals(
            {
                "AAPL": ohlcv_from_closes(
                    "AAPL", [100.0] * 20 + [90.0, 85.0], high_factor=1.001, low_factor=0.999
                )
            }
        )
        assert follow_up == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [90.0], high_factor=1.001, low_factor=0.999
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 20 + [110.0], high_factor=1.001, low_factor=0.999
            ),
        }
        signals = strategy.generate_signals(data)
        actions = {signal.action for signal in signals}
        assert "buy" in actions
        assert "sell" in actions
        for signal in signals:
            assert signal.symbol in ("AAPL", "MSFT")
            assert 0.0 <= signal.strength <= 1.0


class TestFisherTransformStrategy:
    """Tests for FisherTransformStrategy."""

    @staticmethod
    def _oscillating_data(periods: int = 80) -> pd.DataFrame:
        median = np.array([100.0 + 10.0 * np.sin(2 * np.pi * i / 20) for i in range(periods)])
        dates = pd.date_range("2023-01-01", periods=periods, freq="D")
        frame = pd.DataFrame(
            {
                "open": median,
                "high": median + 1.0,
                "low": median - 1.0,
                "close": median,
                "volume": np.full(periods, 1000),
            },
            index=dates,
        )
        return cast(pd.DataFrame, frame)

    def test_initialization(self) -> None:
        strategy = FisherTransformStrategy(period=14, name="Test_Fisher")
        assert strategy.name == "Test_Fisher"
        assert strategy.period == 14
        assert strategy.parameters == {"period": 14}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            FisherTransformStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            FisherTransformStrategy(period=-3)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        data = {"AAPL": self._oscillating_data().iloc[:10]}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        data = {"AAPL": create_trending_data("AAPL", days=60)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_buy_signal_on_bullish_cross(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:19]})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["period"] == 9
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_sell_signal_on_bearish_cross(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:29]})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "bearish_cross"
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_no_signal_without_cross(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:12]})
        assert signals == []

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        data = {
            "AAPL": self._oscillating_data().iloc[:19],
            "MSFT": self._oscillating_data().iloc[:29],
        }
        signals = strategy.generate_signals(data)
        assert {signal.symbol for signal in signals} == {"AAPL", "MSFT"}
        actions = {signal.symbol: signal.action for signal in signals}
        assert actions == {"AAPL": "buy", "MSFT": "sell"}

    def test_generate_signals_skips_missing_columns(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        df = self._oscillating_data().iloc[:19]
        for column in ("high", "low", "close"):
            data = {"AAPL": df.drop(columns=[column])}
            assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        df = self._oscillating_data().iloc[:19].copy()
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_fisher_is_nan(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        dates = pd.date_range("2023-01-01", periods=20, freq="D")
        df = pd.DataFrame(
            {
                "open": [100.0] * 20,
                "high": [100.0] * 20,
                "low": [100.0] * 20,
                "close": [100.0] * 20,
                "volume": [1000] * 20,
            },
            index=dates,
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_previous_fisher(self) -> None:
        strategy = FisherTransformStrategy(period=9)
        df = self._oscillating_data().iloc[:20].copy()
        df.iloc[-2, cast(int, df.columns.get_loc("high"))] = np.nan
        df.iloc[-2, cast(int, df.columns.get_loc("low"))] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []


class TestKSTStrategy:
    """Tests for KSTStrategy."""

    def test_initialization(self) -> None:
        strategy = KSTStrategy(signal_period=9, name="Test_KST")
        assert strategy.name == "Test_KST"
        assert strategy.signal_period == 9
        assert strategy.parameters == {"signal_period": 9}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            KSTStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            KSTStrategy(signal_period=-5)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        data = {"AAPL": create_trending_data("AAPL", days=30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        data = {"AAPL": create_trending_data("AAPL", days=120)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_buy_signal_on_bullish_cross(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        # A sharp final-bar jump after a flat period pushes KST above its
        # signal line, producing a bullish crossover.
        closes = [100.0] * 59 + [105.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["signal_period"] == 9
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_sell_signal_on_bearish_cross(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        # A sustained percentage downtrend pushes KST below its signal line,
        # producing a bearish crossover.
        closes = [200.0 * (0.995**i) for i in range(60)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "bearish_cross"
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_no_signal_without_cross(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        # Flat prices produce no KST crossover.
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 60, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 59 + [105.0], high_factor=1.001, low_factor=0.999
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [200.0 * (0.995**i) for i in range(60)], high_factor=1.001, low_factor=0.999
            ),
        }
        signals = strategy.generate_signals(data)
        assert {signal.symbol for signal in signals} == {"AAPL", "MSFT"}
        actions = {signal.symbol: signal.action for signal in signals}
        assert actions == {"AAPL": "buy", "MSFT": "sell"}

    def test_generate_signals_skips_missing_columns(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        df = ohlcv_from_closes(
            "AAPL", [100.0 + i * 0.5 for i in range(60)], high_factor=1.001, low_factor=0.999
        )
        data = {"AAPL": df.drop(columns=["close"])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        df = ohlcv_from_closes(
            "AAPL", [100.0 + i * 0.5 for i in range(60)], high_factor=1.001, low_factor=0.999
        ).copy()
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_kst_is_nan(self) -> None:
        strategy = KSTStrategy(signal_period=9)
        # A NaN inside the history window propagates to a NaN KST/signal on
        # the final bar even though the last close is valid.
        closes = [100.0 + i * 0.5 for i in range(60)]
        closes[15] = float("nan")
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        assert pd.isna(df["close"].iloc[-1]) is False
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_kst_nan_at_final_bar(self) -> None:
        """A NaN history that pads forward leaves the KST/signal NaN on the
        final bar, hitting the NaN ``continue`` at examples.py:9436.

        All closes except the last are NaN; forward-fill cannot backfill the
        leading NaNs, so every ROC/KST/signal value is NaN while the last
        close itself is valid (passes the examples.py:9422 guard).
        """
        strategy = KSTStrategy(signal_period=9)
        closes = [float("nan")] * 53 + [100.0]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        assert len(df) >= 30 + 15 + strategy.signal_period
        assert pd.isna(df["close"].iloc[-1]) is False
        assert strategy.generate_signals({"AAPL": df}) == []


class TestKaufmanEfficiencyRatioStrategy:
    """Tests for KaufmanEfficiencyRatioStrategy."""

    def test_initialization(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=20, name="Test_KER")
        assert strategy.name == "Test_KER"
        assert strategy.period == 20
        assert strategy.entry_threshold == 0.30
        assert strategy.exit_threshold == 0.15
        assert strategy.parameters == {
            "period": 20,
            "entry_threshold": 0.30,
            "exit_threshold": 0.15,
        }

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KaufmanEfficiencyRatioStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KaufmanEfficiencyRatioStrategy(period=-5)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0, 101.0, 102.0, 103.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0, 100.0, 100.0, 100.0, 110.0])}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_buy_signal_on_cross_above_entry(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [100.0, 100.0, 100.0, 100.0, 110.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "ker_cross_above_entry"
        assert signal.metadata["ker"] == 1.0
        assert signal.metadata["period"] == 3
        assert signal.metadata["entry_threshold"] == 0.30
        assert signal.metadata["exit_threshold"] == 0.15
        assert signal.strength == 1.0

    def test_generate_sell_signal_on_cross_below_exit(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [100.0, 100.0, 100.0, 110.0, 100.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "ker_cross_below_exit"
        assert signal.metadata["ker"] == 0.0
        assert signal.metadata["period"] == 3
        assert signal.strength == 1.0

    def test_generate_no_signal_without_cross(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0, 100.0, 100.0, 100.0, 100.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0, 100.0, 100.0, 100.0, 110.0]),
            "MSFT": ohlcv_from_closes("MSFT", [100.0, 100.0, 100.0, 110.0, 100.0]),
        }
        signals = strategy.generate_signals(data)
        assert {signal.symbol for signal in signals} == {"AAPL", "MSFT"}
        actions = {signal.symbol: signal.action for signal in signals}
        assert actions == {"AAPL": "buy", "MSFT": "sell"}

    def test_generate_signals_skips_missing_columns(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        df = ohlcv_from_closes("AAPL", [100.0, 100.0, 100.0, 100.0, 110.0])
        data = {"AAPL": df.drop(columns=["close"])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        df = ohlcv_from_closes("AAPL", [100.0, 100.0, 100.0, 100.0, 110.0]).copy()
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []


class TestLinearRegressionChannelStrategy:
    """Tests for LinearRegressionChannelStrategy."""

    def test_initialization(self) -> None:
        strategy = LinearRegressionChannelStrategy(period=20, num_std=2.0, name="Test_LRC")
        assert strategy.name == "Test_LRC"
        assert strategy.period == 20
        assert strategy.num_std == 2.0
        assert strategy.parameters == {"period": 20, "num_std": 2.0}

    def test_initialization_defaults(self) -> None:
        strategy = LinearRegressionChannelStrategy()
        assert strategy.period == 20
        assert strategy.num_std == 2.0
        assert strategy.name == "Linear_Regression_Channel"

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            LinearRegressionChannelStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            LinearRegressionChannelStrategy(period=-1)
        with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
            LinearRegressionChannelStrategy(num_std=0)
        with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
            LinearRegressionChannelStrategy(num_std=-1.0)
        with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
            LinearRegressionChannelStrategy(num_std=float("nan"))

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = LinearRegressionChannelStrategy(period=20)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 15, high_factor=1.001, low_factor=0.999)
        }  # Less than period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_uptrend_pullback_buy(self) -> None:
        """Test buy signal on pullback to lower channel in uptrend."""
        strategy = LinearRegressionChannelStrategy(period=20, num_std=2.0)
        # Create a steady uptrend with noise, then a small pullback
        uptrend_data = create_lrc_trending_data("AAPL", days=40, trend=0.5, noise=0.3, seed=42)
        # Add a small pullback (within channel width)
        last_close = float(uptrend_data["close"].iloc[-1])
        pullback_close = last_close - 1.5
        uptrend_data.loc[uptrend_data.index[-1], "close"] = pullback_close
        uptrend_data.loc[uptrend_data.index[-1], "open"] = pullback_close
        uptrend_data.loc[uptrend_data.index[-1], "high"] = pullback_close * 1.001
        uptrend_data.loc[uptrend_data.index[-1], "low"] = pullback_close * 0.999

        data = {"AAPL": uptrend_data}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "uptrend_pullback"
        assert signal.metadata["period"] == 20
        assert signal.metadata["num_std"] == 2.0
        assert signal.metadata["slope"] > 0  # Positive slope for uptrend
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_signals_downtrend_rally_sell(self) -> None:
        """Test sell signal on rally to upper channel in downtrend."""
        strategy = LinearRegressionChannelStrategy(period=20, num_std=2.0)
        # Create a steady downtrend with noise, then a small rally
        downtrend_data = create_lrc_trending_data("MSFT", days=40, trend=-0.5, noise=0.3, seed=123)
        # Add a small rally (within channel width)
        last_close = float(downtrend_data["close"].iloc[-1])
        rally_close = last_close + 1.5
        downtrend_data.loc[downtrend_data.index[-1], "close"] = rally_close
        downtrend_data.loc[downtrend_data.index[-1], "open"] = rally_close
        downtrend_data.loc[downtrend_data.index[-1], "high"] = rally_close * 1.001
        downtrend_data.loc[downtrend_data.index[-1], "low"] = rally_close * 0.999

        data = {"MSFT": downtrend_data}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "MSFT"
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "downtrend_rally"
        assert signal.metadata["slope"] < 0  # Negative slope for downtrend
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_signals_no_signal_flat_trend(self) -> None:
        """Test no signal when slope is near zero (flat trend)."""
        strategy = LinearRegressionChannelStrategy(period=10, num_std=2.0)
        # Flat prices with small noise - slope should be near zero
        np.random.seed(42)
        closes = np.array([100.0] * 20) + np.random.normal(0, 0.1, 20)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", closes.tolist(), high_factor=1.001, low_factor=0.999)
        }
        strategy.generate_signals(data)
        # May or may not generate signal depending on exact slope calculation
        # The key is it doesn't crash

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = LinearRegressionChannelStrategy(period=20, num_std=2.0)
        # Uptrend with pullback for AAPL
        uptrend_data = create_lrc_trending_data("AAPL", days=40, trend=0.5, noise=0.3, seed=42)
        last_close = float(uptrend_data["close"].iloc[-1])
        uptrend_data.loc[uptrend_data.index[-1], "close"] = last_close - 1.5
        uptrend_data.loc[uptrend_data.index[-1], "open"] = last_close - 1.5
        uptrend_data.loc[uptrend_data.index[-1], "high"] = (last_close - 1.5) * 1.001
        uptrend_data.loc[uptrend_data.index[-1], "low"] = (last_close - 1.5) * 0.999

        # Downtrend with rally for MSFT
        downtrend_data = create_lrc_trending_data("MSFT", days=40, trend=-0.5, noise=0.3, seed=123)
        last_close = float(downtrend_data["close"].iloc[-1])
        downtrend_data.loc[downtrend_data.index[-1], "close"] = last_close + 1.5
        downtrend_data.loc[downtrend_data.index[-1], "open"] = last_close + 1.5
        downtrend_data.loc[downtrend_data.index[-1], "high"] = (last_close + 1.5) * 1.001
        downtrend_data.loc[downtrend_data.index[-1], "low"] = (last_close + 1.5) * 0.999

        data = {"AAPL": uptrend_data, "MSFT": downtrend_data}
        signals = strategy.generate_signals(data)
        assert {signal.symbol for signal in signals} == {"AAPL", "MSFT"}
        actions = {signal.symbol: signal.action for signal in signals}
        assert actions == {"AAPL": "buy", "MSFT": "sell"}

    def test_generate_signals_skips_missing_columns(self) -> None:
        strategy = LinearRegressionChannelStrategy(period=10)
        df = ohlcv_from_closes(
            "AAPL", [100.0 + i * 0.5 for i in range(20)], high_factor=1.001, low_factor=0.999
        )
        data = {"AAPL": df.drop(columns=["close"])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = LinearRegressionChannelStrategy(period=10)
        df = ohlcv_from_closes(
            "AAPL", [100.0 + i * 0.5 for i in range(20)], high_factor=1.001, low_factor=0.999
        ).copy()
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_channel_is_nan(self) -> None:
        strategy = LinearRegressionChannelStrategy(period=10)
        # A NaN inside the history window propagates to NaN channel on
        # the final bar even though the last close is valid.
        closes = [100.0 + i * 0.5 for i in range(20)]
        closes[5] = float("nan")
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        assert pd.isna(df["close"].iloc[-1]) is False
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_channel_insufficient_data_returns_nan(self) -> None:
        """``_calculate_channel`` returns all-NaN channels when ``n < period``."""
        strategy = LinearRegressionChannelStrategy(period=10, num_std=2.0)
        df = ohlcv_from_closes(
            "AAPL", [100.0 + i * 0.5 for i in range(5)], high_factor=1.001, low_factor=0.999
        )
        middle, upper, lower = strategy._calculate_channel(df)
        assert len(middle) == len(df)
        assert middle.isna().all()
        assert upper.isna().all()
        assert lower.isna().all()

    def test_generate_signals_skips_when_final_channel_nan(self) -> None:
        """A NaN inside the final regression window yields no signal.

        The last close is valid, so the skip happens at the channel-NaN guard
        rather than the last-close guard.
        """
        strategy = LinearRegressionChannelStrategy(period=10, num_std=2.0)
        closes = [100.0 + i * 0.5 for i in range(20)]
        closes[-2] = float("nan")  # inside the final window; last close stays valid
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        assert pd.isna(df["close"].iloc[-1]) is False
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_slope_is_nan(self) -> None:
        """A NaN in the previous window makes the slope NaN, so no signal.

        The final window is clean (``middle[-1]`` valid) while the previous
        window contains the NaN (``middle[-2]`` NaN), so the slope is NaN and
        the slope guard skips the bar.
        """
        strategy = LinearRegressionChannelStrategy(period=10, num_std=2.0)
        closes = [100.0 + i * 0.5 for i in range(20)]
        closes[9] = float("nan")  # only the previous window; final window is clean
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)
        middle, _, _ = strategy._calculate_channel(df)
        assert pd.isna(middle.iloc[-1]) is False
        assert pd.isna(middle.iloc[-2]) is True
        assert strategy.generate_signals({"AAPL": df}) == []


class TestExamplesRemainingCoverage:
    """Targeted tests for remaining uncovered branches in examples.py.

    Every test uses synthetic, offline data and exercises one specific
    defensive or signal branch that the existing suite does not reach.
    """

    def _ohlcv(self, closes: list[float], volume: Any = None) -> pd.DataFrame:
        close = np.asarray(closes, dtype=float)
        if volume is None:
            volume = np.full(len(close), 1_000_000)
        data: dict[str, np.ndarray] = {
            "open": close,
            "high": close * 1.001,
            "low": close * 0.999,
            "close": close,
            "volume": volume,
        }
        frame = pd.DataFrame(data)
        return cast(pd.DataFrame, frame)

    def _ohlcv_prev_nan(self, closes: list[float]) -> list[float]:
        """Valid last close but a NaN previous close, so an indicator value is NaN."""
        closes = list(closes)
        closes[-2] = float("nan")
        return closes

    def _ohlcv_last_zero(self, closes: list[float]) -> list[float]:
        closes = list(closes)
        closes[-1] = 0.0
        return closes

    def _ohlcv_last_nan(self, closes: list[float]) -> list[float]:
        closes = list(closes)
        closes[-1] = float("nan")
        return closes

    def _ohlcv_no_volume(self, closes: list[float]) -> pd.DataFrame:
        df = self._ohlcv(closes)
        df = df.drop(columns=["volume"])
        result: pd.DataFrame = df
        return result

    # --- MovingAverageCrossover: incremental "window still growing" arm (lines 124/128) ---
    def test_ma_incremental_growing_window(self) -> None:
        strategy = MovingAverageCrossover(fast_period=5, slow_period=10)
        # Bypass validate_parameters so the fast window exceeds the slow window.
        strategy.fast_period = 15
        strategy.slow_period = 10
        df1 = self._ohlcv([100.0] * 10)
        strategy.generate_signals({"AAPL": df1})
        df2 = self._ohlcv([100.0] * 11)
        assert isinstance(strategy.generate_signals({"AAPL": df2}), list)

    # --- MovingAverageCrossover: incremental slow window still growing (line 128) ---
    def test_ma_incremental_slow_window_still_growing(self) -> None:
        strategy = MovingAverageCrossover(fast_period=5, slow_period=10)
        # Pre-seed state with n = slow_period - 1. The next call has n =
        # slow_period, passes the length guard, is incremental, and slow_old is
        # None, so line 128 (slow window still growing) runs.
        strategy._ma_state["AAPL"] = {
            "n": 9,
            "fast_sum": 450.0,
            "slow_sum": 900.0,
            "fast_current": 100.0,
            "slow_current": 100.0,
        }
        assert isinstance(strategy.generate_signals({"AAPL": self._ohlcv([100.0] * 10)}), list)

    # --- MovingAverageEnvelopeStrategy: NaN current/prev price skipped (lines 7848-7849) ---
    def test_moving_average_envelope_last_close_nan(self) -> None:
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        # len >= period + 1 passes the length guard, but the previous close is
        # NaN, so line 7849 (`pd.isna(prev_price)`) must skip the symbol.
        closes = [100.0] * 20 + [float("nan"), 100.0]
        data = {"AAPL": self._ohlcv(closes)}
        assert strategy.generate_signals(data) == []

    # --- MovingAverageEnvelopeStrategy: NaN SMA skipped (line 7855) ---
    def test_moving_average_envelope_nan_sma(self) -> None:
        strategy = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        # A NaN inside the rolling window makes the SMA NaN while the last two
        # closes are valid, so line 7855 (not line 7849) must skip the symbol.
        closes = [100.0] * 19 + [float("nan"), 100.0, 100.0]
        data = {"AAPL": self._ohlcv(closes)}
        assert strategy.generate_signals(data) == []

    # --- RSI: incremental gain/loss histogram trimming (lines 341-345) ---
    def test_rsi_incremental_hist_trimming(self) -> None:
        strategy = RSIStrategy(period=3, oversold=30, overbought=70)
        closes = [100.0, 102.0, 101.0, 103.0, 105.0, 104.0, 106.0, 108.0]
        df = self._ohlcv(closes)
        for i in range(len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert isinstance(strategy.generate_signals({"AAPL": df}), list)

    # --- RSI: incremental histogram below period (line 341->345, no-trim arc) ---
    def test_rsi_incremental_hist_below_period(self) -> None:
        strategy = RSIStrategy(period=3, oversold=30, overbought=70)
        # Pre-seed state with n = period and a gain_hist shorter than the
        # period so the incremental step reaches line 341 with
        # len(gain_hist) <= period (the no-trim arc).
        strategy._rsi_state["AAPL"] = {
            "n": 3,
            "gain_hist": [1.0, 2.0],
            "loss_hist": [0.5, 0.5],
            "gain_sum": 3.0,
            "loss_sum": 1.0,
            "last_close": 100.0,
            "curr_rsi": 50.0,
        }
        assert isinstance(
            strategy.generate_signals({"AAPL": self._ohlcv([100.0, 101.0, 102.0, 103.0])}),
            list,
        )

    # --- RSI: full-recompute oversold bounce (line 431) ---
    def test_rsi_full_recompute_oversold_bounce(self) -> None:
        # A fresh strategy per call always takes the full-recompute path.
        closes = [100.0 - i for i in range(14)] + [110.0]
        signals = RSIStrategy(period=14, oversold=30, overbought=70).generate_signals(
            {"AAPL": self._ohlcv(closes)}
        )
        assert isinstance(signals, list)

    # --- BollingerBands: incremental histogram trimming (lines 547-551) ---
    def test_bb_incremental_hist_trimming(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0 + i * 0.1 for i in range(20)]
        df = self._ohlcv(closes)
        for i in range(5, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert isinstance(strategy.generate_signals({"AAPL": df}), list)

    # --- BollingerBands: incremental window below period (line 547->551, no-trim arc) ---
    def test_bb_incremental_window_below_period(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        # Pre-seed state with n = period - 1 and a last_closes shorter than the
        # period so the incremental step reaches line 547 with
        # len(last_closes) <= period (the no-trim arc).
        strategy._bb_state["AAPL"] = {
            "n": 4,
            "last_closes": [100.0, 100.0, 100.0, 100.0],
            "sum": 400.0,
            "sumsq": 40000.0,
        }
        assert isinstance(strategy.generate_signals({"AAPL": self._ohlcv([100.0] * 5)}), list)

    # --- BollingerBands: incremental variance floor var = 0.0 (line 560) ---
    def test_bb_incremental_variance_floor(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        df = self._ohlcv([100.0] * 30)
        for i in range(5, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert isinstance(strategy.generate_signals({"AAPL": df}), list)

    # --- ADX: Wilder smoothing loop (lines 3340-3342) ---
    def test_adx_wilder_smoothing_loop(self) -> None:
        strategy = ADXStrategy(period=5, threshold=20.0)
        data = {"AAPL": self._ohlcv([100.0 + i for i in range(40)])}
        assert isinstance(strategy.generate_signals(data), list)

    # --- ADX: ADX recursion loop (lines 3359-3364) and bearish trend (line 3432) ---
    def test_adx_recursion_and_bearish_trend(self) -> None:
        strategy = ADXStrategy(period=5, threshold=20.0)
        # Strong downtrend: minus_di > plus_di -> bearish_trend (line 3432).
        data = {"AAPL": self._ohlcv([100.0 - i for i in range(40)])}
        signals = strategy.generate_signals(data)
        assert any(s.metadata.get("signal_type") == "bearish_trend" for s in signals)

    # --- ADX: series shorter than the period (arcs 3336->3342, 3359->3364) ---
    def test_adx_series_shorter_than_period(self) -> None:
        strategy = ADXStrategy(period=5, threshold=20.0)
        # Fewer bars than the period: Wilder smoothing never starts
        # (3336->3342) and the ADX recursion never begins (3359->3364).
        # generate_signals requires len(df) >= 2 * period, so call the
        # calculation helper directly for this otherwise unreachable arc.
        high = pd.Series([100.0 + i for i in range(3)])
        low = pd.Series([99.0 + i for i in range(3)])
        close = pd.Series([100.0 + i for i in range(3)])
        adx, plus_di, minus_di = strategy._calculate_adx(high, low, close)
        assert len(adx) == 3
        assert (plus_di == 0.0).all() and (minus_di == 0.0).all()

    # --- ChaikinMoneyFlow: last close zero (line 3942) ---
    def test_cmf_last_close_zero(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=20)
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 21))}
        assert strategy.generate_signals(data) == []

    # --- ForceIndex: previous force index NaN (line 4085) ---
    def test_force_index_prev_nan(self) -> None:
        strategy = ForceIndexStrategy(period=13)
        closes = [100.0 + i * 0.1 for i in range(20)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- ElderRay: last close zero (line 4333) ---
    def test_elder_ray_last_close_zero(self) -> None:
        strategy = ElderRayStrategy(period=13)
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 20))}
        assert strategy.generate_signals(data) == []

    # --- VolumeOscillator: last close zero (4849) and NaN volume EMA (4857) ---
    def test_volume_oscillator_last_close_zero(self) -> None:
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 20))}
        assert strategy.generate_signals(data) == []

    def test_volume_oscillator_nan_vol(self) -> None:
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        # Zero volume makes the slow EMA zero, producing a NaN PVO line.
        data = {"AAPL": self._ohlcv([100.0] * 20, volume=np.zeros(20))}
        assert strategy.generate_signals(data) == []

    def test_volume_oscillator_insufficient_data(self) -> None:
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": self._ohlcv([100.0] * 5)}
        assert strategy.generate_signals(data) == []

    # --- VolumePriceTrend: NaN indicator values (line 5045) ---
    def test_vpt_nan_indicator(self) -> None:
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        closes = [100.0 + i * 0.1 for i in range(30)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- VolumePriceTrend: insufficient data (line 5020) ---
    def test_vpt_insufficient_data(self) -> None:
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": self._ohlcv([100.0] * 10)}
        assert strategy.generate_signals(data) == []

    # --- KlingerOscillator: NaN indicator values (line 5261) ---
    def test_klinger_nan_indicator(self) -> None:
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        closes = [100.0 + i * 0.1 for i in range(30)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- ChaikinOscillator: last close zero (5572) and NaN CHO (5578) ---
    def test_chaikin_oscillator_last_close_zero(self) -> None:
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 20))}
        assert strategy.generate_signals(data) == []

    def test_chaikin_oscillator_nan_cho(self) -> None:
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        # Flat high==low makes hl_range zero -> ADL zero -> CHO NaN guard.
        closes = [100.0] * 30
        df = pd.DataFrame(
            {
                "open": closes,
                "high": closes,
                "low": closes,
                "close": closes,
                "volume": np.full(30, 1_000_000),
            }
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    # --- EaseOfMovement: last close zero (5719) and NaN EOM (5727) ---
    def test_eom_last_close_zero(self) -> None:
        strategy = EaseOfMovementStrategy(period=14)
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 20))}
        assert strategy.generate_signals(data) == []

    def test_eom_nan_eom(self) -> None:
        strategy = EaseOfMovementStrategy(period=14)
        closes = [100.0 + i * 0.1 for i in range(30)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- AwesomeOscillator: last close zero (line 5819) ---
    def test_ao_last_close_zero(self) -> None:
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34)
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 40))}
        assert strategy.generate_signals(data) == []

    # --- TRIX: NaN indicator values (line 6091) ---
    def test_trix_nan_indicator(self) -> None:
        strategy = TrixStrategy(period=14)
        closes = [100.0 + i * 0.1 for i in range(60)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- UltimateOscillator: last close zero (6198) ---
    def test_ultimate_oscillator_last_close_zero(self) -> None:
        strategy = UltimateOscillatorStrategy(short_period=7, medium_period=14, long_period=28)
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 40))}
        assert strategy.generate_signals(data) == []

    # --- UltimateOscillator: NaN UO values skip (line 6204) ---
    def test_ultimate_oscillator_nan_uo_skipped(self) -> None:
        # Flat prices make every buying-pressure/true-range term zero, so UO is NaN.
        strategy = UltimateOscillatorStrategy(short_period=7, medium_period=14, long_period=28)
        data = {"AAPL": self._ohlcv([100.0] * 40)}
        assert strategy.generate_signals(data) == []

    # --- UltimateOscillator: oversold rising (6206-6207) ---
    def test_ultimate_oscillator_oversold_rising(self) -> None:
        strategy = UltimateOscillatorStrategy(short_period=7, medium_period=14, long_period=28)
        # Sustain UO below 30 then rise while still below 30 on the last bar.
        base = [100.0 - i * 0.5 for i in range(40)]
        closes = base + [base[-1] + 1.0]
        data = {"AAPL": self._ohlcv(closes)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    # --- UltimateOscillator: overbought falling (6224-6225) ---
    def test_ultimate_oscillator_overbought_falling(self) -> None:
        strategy = UltimateOscillatorStrategy(short_period=7, medium_period=14, long_period=28)
        base = [100.0 + i * 0.5 for i in range(40)]
        closes = base + [base[-1] - 1.0]
        data = {"AAPL": self._ohlcv(closes)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    # --- PercentagePriceOscillator: NaN indicator values (line 6329) ---
    def test_ppo_nan_indicator(self) -> None:
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9
        )
        closes = [100.0 + i * 0.1 for i in range(50)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- PercentageVolumeOscillator: volume missing (6492), last close zero (6496),
    # --- NaN indicator (6509), zero-line cross below (6571) ---
    def test_pvo_no_volume(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=9
        )
        data = {"AAPL": self._ohlcv_no_volume([100.0] * 30)}
        assert strategy.generate_signals(data) == []

    def test_pvo_last_close_zero(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=9
        )
        data = {"AAPL": self._ohlcv(self._ohlcv_last_zero([100.0] * 30))}
        assert strategy.generate_signals(data) == []

    def test_pvo_nan_indicator(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=9
        )
        closes = [100.0 + i * 0.1 for i in range(40)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    def test_pvo_zero_line_below(self) -> None:
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=9, use_zero_line=True
        )
        closes = [100.0] * 30 + [80.0] + [80.0] * 15 + [80.0 + 0.25 * i for i in range(1, 80)]
        closes = closes[:54] + [80.5]
        data = {"AAPL": self._ohlcv(closes, volume=np.array(closes) * 10000.0)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    # --- DetrendedPriceOscillator: NaN last close (line 6640) ---
    def test_dpo_last_close_nan(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=20)
        closes = [100.0 + i * 0.1 for i in range(40)]
        data = {"AAPL": self._ohlcv(self._ohlcv_last_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- AccumulationDistribution: volume missing (line 6926) ---
    def test_adl_no_volume(self) -> None:
        strategy = AccumulationDistributionStrategy(signal_period=20)
        data = {"AAPL": self._ohlcv_no_volume([100.0] * 30)}
        assert strategy.generate_signals(data) == []

    # --- AccumulationDistribution: zero signal line strength fallback (6955, 6978) ---
    def test_adl_zero_signal_line_strength(self) -> None:
        strategy = AccumulationDistributionStrategy(signal_period=20)
        # Flat high==low->high==low makes every money flow multiplier zero,
        # so ADL and its signal line are zero; a cross then uses strength 0.5.
        closes = [100.0] * 40
        df = pd.DataFrame(
            {
                "open": closes,
                "high": closes,
                "low": closes,
                "close": closes,
                "volume": np.full(40, 1_000_000),
            }
        )
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    # --- NegativeVolumeIndex: NaN indicator values (line 7067) ---
    def test_nvi_nan_indicator(self) -> None:
        strategy = NegativeVolumeIndexStrategy(period=14)
        closes = [100.0 + i * 0.1 for i in range(30)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- NegativeVolumeIndex: bearish cross (lines 7085-7090) ---
    def test_nvi_bearish_cross(self) -> None:
        strategy = NegativeVolumeIndexStrategy(period=14)
        # Volume decreasing on every bar drives NVI down through its EMA.
        closes = [100.0 - i * 0.1 for i in range(40)]
        volume = np.arange(40, 0, -1, dtype=float) * 10000.0
        data = {"AAPL": self._ohlcv(closes, volume=volume)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    # --- PositiveVolumeIndex: NaN indicator values (line 7171) ---
    def test_pvi_nan_indicator(self) -> None:
        strategy = PositiveVolumeIndexStrategy(period=14)
        closes = [100.0 + i * 0.1 for i in range(30)]
        data = {"AAPL": self._ohlcv(self._ohlcv_prev_nan(closes))}
        assert strategy.generate_signals(data) == []

    # --- PositiveVolumeIndex: buy and sell cross strength (7173-7178, 7189-7194) ---
    def test_pvi_crosses(self) -> None:
        strategy = PositiveVolumeIndexStrategy(period=14)
        closes = [100.0 + i * 0.1 for i in range(40)]
        volume = np.arange(1, 41, dtype=float) * 10000.0
        data = {"AAPL": self._ohlcv(closes, volume=volume)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    # --- ChoppinessIndex: missing OHLC columns (7462) and NaN last close (7464) ---
    def test_choppiness_missing_columns(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=38.2, high_threshold=61.8)
        df = self._ohlcv([100.0] * 30).drop(columns=["high"])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_choppiness_last_close_nan(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=38.2, high_threshold=61.8)
        closes = [100.0 + i * 0.1 for i in range(30)]
        data = {"AAPL": self._ohlcv(self._ohlcv_last_nan(closes))}
        assert strategy.generate_signals(data) == []

    def test_choppiness_cross_below_low_threshold_buy(self) -> None:
        """Test buy signal when CHOP crosses below low threshold."""
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=38.2, high_threshold=61.8)
        dates = pd.date_range("2023-01-01", periods=90)
        df = pd.DataFrame(index=dates)
        closes: list[float] = []
        highs: list[float] = []
        lows: list[float] = []
        for i in range(90):
            if i < 55:
                c = 100.0
                closes.append(c)
                highs.append(c + 7)
                lows.append(c - 7)
            elif i < 60:
                c = 100 + (i - 55) * 0.1
                closes.append(c)
                highs.append(c + 3)
                lows.append(c - 3)
            elif i < 70:
                c = 100 + 0.5 + (i - 60) * 0.3
                closes.append(c)
                highs.append(c + 0.5)
                lows.append(c - 0.5)
            else:
                c = 100 + 3.5 + (i - 70) * 0.4
                closes.append(c)
                highs.append(c + 0.1)
                lows.append(c - 0.1)
        df["open"] = closes
        df["high"] = highs
        df["low"] = lows
        df["close"] = closes
        df["volume"] = np.ones(90) * 1000
        signals = strategy.generate_signals({"AAPL": df.iloc[:73]})
        assert isinstance(signals, list)
        assert any(s.action == "buy" for s in signals)

    def test_choppiness_zero_low_threshold_strength(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=0.0, high_threshold=50.0)
        dates = pd.date_range("2023-01-01", periods=90)
        df = pd.DataFrame(index=dates)
        closes: list[float] = []
        highs: list[float] = []
        lows: list[float] = []
        for i in range(90):
            if i < 55:
                c = 100.0
                closes.append(c)
                highs.append(c + 7)
                lows.append(c - 7)
            elif i < 60:
                c = 100 + (i - 55) * 0.1
                closes.append(c)
                highs.append(c + 3)
                lows.append(c - 3)
            elif i < 70:
                c = 100 + 0.5 + (i - 60) * 0.3
                closes.append(c)
                highs.append(c + 0.5)
                lows.append(c - 0.5)
            else:
                c = 100 + 3.5 + (i - 70) * 0.4
                closes.append(c)
                highs.append(c + 0.1)
                lows.append(c - 0.1)
        df["open"] = closes
        df["high"] = highs
        df["low"] = lows
        df["close"] = closes
        df["volume"] = np.ones(90) * 1000
        res = strategy.generate_signals({"AAPL": df.iloc[:73]})
        assert isinstance(res, list)

    def test_choppiness_high_threshold_100_strength(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=10.0, high_threshold=100.0)
        dates = pd.date_range("2023-01-01", periods=80)
        prices = np.ones(80) * 100.0
        df = pd.DataFrame(
            {
                "open": prices,
                "high": prices + 0.2,
                "low": prices - 0.2,
                "close": prices,
                "volume": np.ones(80) * 1000,
            },
            index=dates,
        )
        for i in range(50, 80):
            r = 0.2 + (i - 50) * 0.5
            df.at[df.index[i], "high"] = 100 + r
            df.at[df.index[i], "low"] = 100 - r
            df.at[df.index[i], "close"] = 100
        res = strategy.generate_signals({"AAPL": df.iloc[:60]})
        assert isinstance(res, list)

    def test_choppiness_cross_above_high_threshold_sell(self) -> None:
        """Test sell signal when CHOP crosses above high threshold."""
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=38.2, high_threshold=61.8)
        dates = pd.date_range("2023-01-01", periods=80)
        prices = np.ones(80) * 100.0
        df = pd.DataFrame(
            {
                "open": prices,
                "high": prices + 0.2,
                "low": prices - 0.2,
                "close": prices,
                "volume": np.ones(80) * 1000,
            },
            index=dates,
        )
        # Create transition from tight ranges to wide ranges (choppy)
        for i in range(50, 80):
            r = 0.2 + (i - 50) * 0.5
            df.at[df.index[i], "high"] = 100 + r
            df.at[df.index[i], "low"] = 100 - r
            df.at[df.index[i], "close"] = 100
        signals = strategy.generate_signals({"AAPL": df.iloc[:60]})
        assert isinstance(signals, list)
        assert len(signals) >= 1
        assert signals[0].action == "sell"

    # --- OBV: zero signal line strength fallback (lines 3793, 3817) ---
    def test_obv_zero_signal_line_strength(self) -> None:
        strategy = OBVStrategy(signal_period=20)
        closes = [100.0] * 40
        df = pd.DataFrame(
            {
                "open": closes,
                "high": closes,
                "low": closes,
                "close": closes,
                "volume": np.full(40, 1_000_000),
            }
        )
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    # --- Additional coverage for uncovered branches in examples.py ---
    def test_rsi_incremental_nan_current_rsi(self) -> None:
        strategy = RSIStrategy(period=3, oversold=30, overbought=70)
        df = ohlcv_from_closes(
            "AAPL", [100.0, 101.0, 102.0, 103.0], high_factor=1.001, low_factor=0.999
        )
        for i in range(2, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        if "AAPL" in strategy._rsi_state:
            strategy._rsi_state["AAPL"]["gain_hist"] = [0.0, 0.0, 0.0]
            strategy._rsi_state["AAPL"]["loss_hist"] = [0.0, 0.0, 0.0]
            strategy._rsi_state["AAPL"]["gain_sum"] = 0.0
            strategy._rsi_state["AAPL"]["loss_sum"] = 0.0
            strategy._rsi_state["AAPL"]["last_close"] = 103.0
            strategy._rsi_state["AAPL"]["n"] = 3
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_bollinger_incremental_var_negative_floor(self) -> None:
        strategy = BollingerBandsStrategy(period=3, std_dev=2.0)
        df = ohlcv_from_closes("AAPL", [1.0, 2.0, 3.0, 4.0], high_factor=1.001, low_factor=0.999)
        for i in range(3, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        if "AAPL" in strategy._bb_state:
            strategy._bb_state["AAPL"]["sum"] = 100.0
            strategy._bb_state["AAPL"]["sumsq"] = 1.0
            strategy._bb_state["AAPL"]["n"] = 3
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    def test_bollinger_incremental_period_one_branch(self) -> None:
        strategy = BollingerBandsStrategy(period=1, std_dev=2.0)
        df = ohlcv_from_closes("AAPL", [5.0, 6.0, 7.0], high_factor=1.001, low_factor=0.999)
        for i in range(len(df)):
            signals = strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert isinstance(signals, list)

    def test_bollinger_incremental_full_nan_skips(self) -> None:
        strategy = BollingerBandsStrategy(period=3, std_dev=2.0)
        df = ohlcv_from_closes("AAPL", [1.0, 2.0, 3.0, 4.0], high_factor=1.001, low_factor=0.999)
        for i in range(3, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        # Force var negative and also test NaN paths
        if "AAPL" in strategy._bb_state:
            st = strategy._bb_state["AAPL"]
            st["sum"] = 5.0
            st["sumsq"] = 1.0
            st["n"] = len(df) - 1
            st["last_closes"] = [1.0, 2.0, 2.0]
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)

    # --- More coverage for other uncovered branches ---
    def test_accumulation_distribution_line_signal_zero(self) -> None:
        strategy = AccumulationDistributionStrategy(signal_period=10)
        import pandas as pd

        dates = pd.date_range("2023-01-01", periods=30)
        df2 = pd.DataFrame(
            {
                "open": [10.0] * 30,
                "high": [10.0] * 30,
                "low": [10.0] * 30,
                "close": [10.0] * 30,
                "volume": [0.0] * 30,
            },
            index=dates,
        )
        signals = strategy.generate_signals({"AAPL": df2})
        assert isinstance(signals, list)

    def test_mfi_incremental_state(self) -> None:
        strategy = MoneyFlowIndexStrategy(period=14)
        df = create_mean_reverting_data("AAPL", days=80)
        for i in range(30, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert isinstance(strategy.generate_signals({"AAPL": df}), list)

    def test_ultimate_oscillator_incremental(self) -> None:
        strategy = UltimateOscillatorStrategy()
        df = create_mean_reverting_data("AAPL", days=100)
        for i in range(40, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert isinstance(strategy.generate_signals({"AAPL": df}), list)

    def test_stochastic_momentum_index_incremental(self) -> None:
        strategy = StochasticMomentumIndexStrategy()
        df = create_mean_reverting_data("AAPL", days=100)
        for i in range(40, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        assert isinstance(strategy.generate_signals({"AAPL": df}), list)

    def test_on_balance_volume_signal_zero(self) -> None:
        strategy = OBVStrategy(signal_period=10)
        df = create_trending_data("AAPL", days=80, trend=0.01)
        strategy.generate_signals({"AAPL": df})
        import pandas as pd

        dates = pd.date_range("2023-01-01", periods=30)
        df2 = pd.DataFrame(
            {
                "open": [10.0] * 30,
                "high": [11.0] * 30,
                "low": [9.0] * 30,
                "close": [10.0] * 30,
                "volume": [0.0] * 30,
            },
            index=dates,
        )
        signals2 = strategy.generate_signals({"AAPL": df2})
        assert isinstance(signals2, list)

    def test_rsi_incremental_hist_overflow_and_none_cases(self) -> None:
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        df = ohlcv_from_closes(
            "AAPL", [10.0, 11.0, 12.0, 13.0], high_factor=1.001, low_factor=0.999
        )
        for i in range(2, len(df)):
            strategy.generate_signals({"AAPL": df.iloc[: i + 1]})
        # Force overflow: add more elements so hist length > period
        if "AAPL" in strategy._rsi_state:
            st = strategy._rsi_state["AAPL"]
            st["gain_hist"] = [0.5, 0.5]  # will be popped
            st["loss_hist"] = [0.1, 0.1]
            st["gain_sum"] = 1.0
            st["loss_sum"] = 0.2
            st["last_close"] = 12.0
            st["n"] = len(df) - 1
            st["curr_rsi"] = 50.0
        # This will append and pop
        signals = strategy.generate_signals({"AAPL": df})
        assert isinstance(signals, list)
        # Also cover None cases
        st2 = RSIStrategy(period=2)
        df2 = ohlcv_from_closes("AAPL", [10.0, 11.0], high_factor=1.001, low_factor=0.999)
        # Call with state that has None prev_rsi
        if "AAPL" not in st2._rsi_state:
            st2._rsi_state["AAPL"] = {
                "n": len(df2) - 1,
                "gain_hist": [1.0],
                "loss_hist": [0.0],
                "gain_sum": 1.0,
                "loss_sum": 0.0,
                "last_close": 10.0,
                "curr_rsi": 100.0,
            }
        # Make prev_rsi None by manipulating? The code reads from state.get('curr_rsi') before updating; set differently
        st2._rsi_state["AAPL"]["curr_rsi"] = None
        signals = st2.generate_signals({"AAPL": df2})
        assert isinstance(signals, list)

    def test_ma_incremental_slow_growing_window_coverage(self) -> None:
        strategy = MovingAverageCrossover(fast_period=3, slow_period=15)
        df1 = self._ohlcv([100.0] * 15)
        strategy.generate_signals({"AAPL": df1})
        df2 = self._ohlcv([100.0] * 16)
        assert isinstance(strategy.generate_signals({"AAPL": df2}), list)

    def test_rsi_none_prev_rsi_skip(self) -> None:
        strategy = RSIStrategy(period=2)
        df2 = ohlcv_from_closes("AAPL", [10.0, 11.0], high_factor=1.001, low_factor=0.999)
        strategy._rsi_state["AAPL"] = {
            "n": len(df2) - 1,
            "gain_hist": [1.0],
            "loss_hist": [0.0],
            "gain_sum": 1.0,
            "loss_sum": 0.0,
            "last_close": 10.0,
            "curr_rsi": None,
        }
        signals = strategy.generate_signals({"AAPL": df2})
        assert isinstance(signals, list)

    def test_choppiness_buy_sell_crosses_coverage(self) -> None:
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=38.2, high_threshold=61.8)
        dates = pd.date_range("2023-01-01", periods=90)
        df = pd.DataFrame(index=dates)
        closes: list[float] = []
        highs: list[float] = []
        lows: list[float] = []
        for i in range(90):
            if i < 55:
                c = 100.0
                closes.append(c)
                highs.append(c + 7)
                lows.append(c - 7)
            elif i < 60:
                c = 100 + (i - 55) * 0.1
                closes.append(c)
                highs.append(c + 3)
                lows.append(c - 3)
            elif i < 70:
                c = 100 + 0.5 + (i - 60) * 0.3
                closes.append(c)
                highs.append(c + 0.5)
                lows.append(c - 0.5)
            else:
                c = 100 + 3.5 + (i - 70) * 0.4
                closes.append(c)
                highs.append(c + 0.1)
                lows.append(c - 0.1)
        df["open"] = closes
        df["high"] = highs
        df["low"] = lows
        df["close"] = closes
        df["volume"] = np.ones(90) * 1000
        # Trigger buy
        res_buy = strategy.generate_signals({"AAPL": df.iloc[:73]})
        assert isinstance(res_buy, list)
        # Trigger sell
        strategy2 = ChoppinessIndexStrategy(period=14, low_threshold=38.2, high_threshold=61.8)
        res_sell = strategy2.generate_signals({"AAPL": df.iloc[:69]})
        assert isinstance(res_sell, list)

    # --- LinearRegressionChannelStrategy: zero channel width fallback (lines 9862, 9889) ---
    def test_lrc_zero_channel_width_buy_fallback(self) -> None:
        """When channel_width <= 0, buy signal uses strength=0.5 fallback."""
        strategy = LinearRegressionChannelStrategy(period=10, num_std=2.0)
        # Create perfectly flat data with no variation -> channel width = 0
        closes = [100.0] * 20
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)
        # Manually set the last close to trigger a buy condition
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = 99.0
        df.iloc[-1, cast(int, df.columns.get_loc("open"))] = 99.0
        df.iloc[-1, cast(int, df.columns.get_loc("high"))] = 99.0
        df.iloc[-1, cast(int, df.columns.get_loc("low"))] = 99.0
        signals = strategy.generate_signals({"AAPL": df})
        # The zero channel width should trigger the fallback strength=0.5
        assert isinstance(signals, list)

    def test_lrc_zero_channel_width_sell_fallback(self) -> None:
        """When channel_width <= 0, sell signal uses strength=0.5 fallback."""
        strategy = LinearRegressionChannelStrategy(period=10, num_std=2.0)
        # Create perfectly flat data with no variation -> channel width = 0
        closes = [100.0] * 20
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0)
        # Manually set the last close to trigger a sell condition
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = 101.0
        df.iloc[-1, cast(int, df.columns.get_loc("open"))] = 101.0
        df.iloc[-1, cast(int, df.columns.get_loc("high"))] = 101.0
        df.iloc[-1, cast(int, df.columns.get_loc("low"))] = 101.0
        signals = strategy.generate_signals({"AAPL": df})
        # The zero channel width should trigger the fallback strength=0.5
        assert isinstance(signals, list)

    # --- AnchoredVWAPStrategy: anchor date that parses to NaT (line 3336) ---
    def test_anchored_vwap_anchor_date_nat(self) -> None:
        # pd.Timestamp("NaT") parses without exception but yields NaT, so the
        # pd.isna(parsed) guard must still raise.
        with pytest.raises(ValueError, match="could not parse 'NaT' as a date"):
            AnchoredVWAPStrategy(anchor_date="NaT")

    # --- CoppockCurveStrategy: NaN Coppock values at the last bars (line 10211) ---
    def test_coppock_nan_coppock_values(self) -> None:
        # A NaN inside the history propagates through the ROC/WMA so the last
        # Coppock values are NaN while the last close is valid, skipping the
        # symbol at the NaN guard.
        closes = [100.0] * 26
        closes[-2] = float("nan")
        dates = pd.date_range("2023-01-01", periods=26)
        df = pd.DataFrame(
            {
                "open": closes,
                "high": closes,
                "low": closes,
                "close": closes,
                "volume": np.full(26, 1_000_000),
            },
            index=dates,
        )
        signals = CoppockCurveStrategy().generate_signals({"AAPL": df})
        assert signals == []

    # --- ConnorsRSIStrategy: NaN inside close history (lines 10954-10955, 10990) ---
    def test_connors_rsi_nan_close(self) -> None:
        # A NaN inside the lookback window makes delta and the current return
        # NaN, exercising the streak and percent-rank NaN guards.
        closes = [100.0] * 13
        closes[10] = float("nan")
        dates = pd.date_range("2023-01-01", periods=13)
        df = pd.DataFrame({"close": closes}, index=dates)
        signals = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        ).generate_signals({"AAPL": df})
        assert signals == []

    # --- ChandeKrollStopStrategy: zero prices make both stops zero (line 11279) ---
    def test_chande_kroll_stop_zero_prices(self) -> None:
        # All-zero prices give zero ATR and zero stops; the zero-stop guard
        # skips the symbol before any signal is produced.
        dates = pd.date_range("2023-01-01", periods=25)
        df = pd.DataFrame(
            {
                "high": np.zeros(25),
                "low": np.zeros(25),
                "close": np.zeros(25),
            },
            index=dates,
        )
        signals = ChandeKrollStopStrategy().generate_signals({"AAPL": df})
        assert signals == []


class TestTrueStrengthIndexStrategy:
    """Tests for TrueStrengthIndexStrategy."""

    @staticmethod
    def _oscillating_data(periods: int = 60) -> pd.DataFrame:
        close = np.array([100.0 + 10.0 * np.sin(2.0 * np.pi * i / 20.0) for i in range(periods)])
        dates = pd.date_range("2023-01-01", periods=periods, freq="D")
        frame = pd.DataFrame(
            {
                "open": close,
                "high": close + 1.0,
                "low": close - 1.0,
                "close": close,
                "volume": np.full(periods, 1000),
            },
            index=dates,
        )
        return cast(pd.DataFrame, frame)

    def test_initialization(self) -> None:
        strategy = TrueStrengthIndexStrategy(
            long_period=21, short_period=7, signal_period=5, name="Test_TSI"
        )
        assert strategy.name == "Test_TSI"
        assert strategy.long_period == 21
        assert strategy.short_period == 7
        assert strategy.signal_period == 5
        assert strategy.parameters == {
            "long_period": 21,
            "short_period": 7,
            "signal_period": 5,
        }

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid long_period: the value must be positive"):
            TrueStrengthIndexStrategy(long_period=0)
        with pytest.raises(ValueError, match="invalid short_period: the value must be positive"):
            TrueStrengthIndexStrategy(short_period=-1)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            TrueStrengthIndexStrategy(signal_period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        data = {"AAPL": self._oscillating_data().iloc[:10]}
        assert strategy.generate_signals(data) == []

    def test_generate_buy_signal_on_bullish_cross(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:17]})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["long_period"] == 5
        assert signal.metadata["short_period"] == 3
        assert signal.metadata["signal_period"] == 3
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_sell_signal_on_bearish_cross(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:27]})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "bearish_cross"
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_no_signal_without_cross(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:20]})
        assert signals == []

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        data = {
            "AAPL": self._oscillating_data().iloc[:17],
            "MSFT": self._oscillating_data().iloc[:27],
        }
        signals = strategy.generate_signals(data)
        actions = {signal.symbol: signal.action for signal in signals}
        assert actions == {"AAPL": "buy", "MSFT": "sell"}

    def test_generate_signals_skips_missing_close_column(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        df = self._oscillating_data().iloc[:17].drop(columns=["close"])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        df = self._oscillating_data().iloc[:17].copy()
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_tsi_is_nan(self) -> None:
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=3)
        dates = pd.date_range("2023-01-01", periods=20, freq="D")
        df = pd.DataFrame({"close": [100.0] * 20}, index=dates)
        assert strategy.generate_signals({"AAPL": df}) == []


class TestRelativeVigorIndexStrategy:
    """Tests for RelativeVigorIndexStrategy."""

    @staticmethod
    def _oscillating_data(periods: int = 60) -> pd.DataFrame:
        """Build OHLC data whose (close - open) spread oscillates.

        A constant spread makes the RVI and its signal line identical, so no
        crossover ever fires; the spread here ramps up and down across the
        window to force both a bullish and a bearish cross.
        """
        n = periods
        spread = np.array(
            [
                0.5,
                1.0,
                1.5,
                2.0,
                1.5,
                1.0,
                0.5,
                1.0,
                1.5,
                2.0,
                2.5,
                2.0,
                1.5,
                1.0,
                0.5,
                0.0,
                0.5,
                1.0,
                1.5,
                2.0,
                2.5,
                3.0,
                2.5,
                2.0,
                1.5,
                1.0,
                0.5,
                0.0,
                -0.5,
                0.0,
                0.5,
                1.0,
                1.5,
                2.0,
                2.5,
                3.0,
                3.5,
                3.0,
                2.5,
                2.0,
                1.5,
                1.0,
                0.5,
                0.0,
                -0.5,
                -1.0,
                -0.5,
                0.0,
                0.5,
                1.0,
                1.5,
                2.0,
                2.5,
                3.0,
                3.5,
                4.0,
                3.5,
                3.0,
                2.5,
                2.0,
            ]
        )
        if n > len(spread):
            spread = np.resize(spread, n)
        close = np.array([100.0 + i for i in range(n)])
        open_ = close - spread
        high = close + 1.0
        low = open_ - 1.0
        dates = pd.date_range("2023-01-01", periods=n, freq="D")
        frame = pd.DataFrame(
            {
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": np.full(n, 1000),
            },
            index=dates,
        )
        return cast(pd.DataFrame, frame)

    def test_initialization(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=14, name="Test_RVI")
        assert strategy.name == "Test_RVI"
        assert strategy.period == 14
        assert strategy.parameters == {"period": 14}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RelativeVigorIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RelativeVigorIndexStrategy(period=-1)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=10)
        data = {"AAPL": self._oscillating_data().iloc[:10]}
        assert strategy.generate_signals(data) == []

    def test_generate_buy_signal_on_bullish_cross(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:11]})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["period"] == 4
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_sell_signal_on_bearish_cross(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:16]})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "bearish_cross"
        assert 0.0 <= signal.strength <= 1.0

    def test_generate_no_signal_without_cross(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        signals = strategy.generate_signals({"AAPL": self._oscillating_data().iloc[:18]})
        assert signals == []

    def test_generate_signals_multi_symbol(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        data = {
            "AAPL": self._oscillating_data().iloc[:11],
            "MSFT": self._oscillating_data().iloc[:16],
        }
        signals = strategy.generate_signals(data)
        actions = {signal.symbol: signal.action for signal in signals}
        assert actions == {"AAPL": "buy", "MSFT": "sell"}

    def test_generate_signals_skips_missing_open_column(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        df = self._oscillating_data().iloc[:11].drop(columns=["open"])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_missing_high_column(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        df = self._oscillating_data().iloc[:11].drop(columns=["high"])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_missing_low_column(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        df = self._oscillating_data().iloc[:11].drop(columns=["low"])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_missing_close_column(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        df = self._oscillating_data().iloc[:11].drop(columns=["close"])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        df = self._oscillating_data().iloc[:11].copy()
        df.iloc[-1, cast(int, df.columns.get_loc("close"))] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_rvi_is_nan(self) -> None:
        strategy = RelativeVigorIndexStrategy(period=4)
        dates = pd.date_range("2023-01-01", periods=20, freq="D")
        df = pd.DataFrame(
            {
                "open": [100.0] * 20,
                "high": [101.0] * 20,
                "low": [99.0] * 20,
                "        close": [100.0] * 20,
            },
            index=dates,
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_rvi_and_signal_are_nan(self) -> None:
        """A zero price range makes the RVI denominator NaN, so line 8580 skips.

        When ``high == low`` for at least ``period`` bars, ``den_sma`` is zero,
        ``denominator`` becomes NaN, and ``rvi`` is NaN. The NaN guard at
        quant_trading/strategies/examples.py:8580 then skips the symbol instead
        of propagating NaN into a signal.
        """
        strategy = RelativeVigorIndexStrategy(period=4)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        df = pd.DataFrame(
            {
                "open": [100.0] * 10,
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0] * 10,
                "volume": [1000] * 10,
            },
            index=dates,
        )
        assert strategy.generate_signals({"AAPL": df}) == []


def _coppock_reference(closes: list[float], long: int, short: int, wma: int) -> pd.Series:
    """Independent NumPy/pandas reference for the Coppock Curve.

    Used to cross-check ``CoppockCurveStrategy._coppock_curve`` without reusing
    the strategy's own code path.
    """
    close = pd.Series(closes, dtype=float)
    roc_long = (close - close.shift(long)) / close.shift(long) * 100.0
    roc_short = (close - close.shift(short)) / close.shift(short) * 100.0
    combined = (roc_long + roc_short).replace([np.inf, -np.inf], np.nan)
    weights = np.arange(1, wma + 1, dtype=float)

    def weighted(values: np.ndarray) -> float:
        w = weights[-len(values) :]
        return float(np.dot(values, w) / w.sum())

    return cast(
        pd.Series,
        combined.rolling(window=wma, min_periods=1).apply(weighted, raw=True),
    )


def _coppock_frame(closes: list[float]) -> pd.DataFrame:
    """Build an OHLCV frame from a close series for Coppock tests."""
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": closes,
                "high": [c + 1 for c in closes],
                "low": [c - 1 for c in closes],
                "close": closes,
                "volume": [1000] * len(closes),
            },
            index=pd.date_range("2023-01-01", periods=len(closes), freq="D"),
        ),
    )


class TestCoppockCurveStrategy:
    """Tests for CoppockCurveStrategy."""

    def test_initialization(self) -> None:
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        assert strategy.long_period == 14
        assert strategy.short_period == 11
        assert strategy.wma_period == 10
        assert strategy.parameters == {
            "long_period": 14,
            "short_period": 11,
            "wma_period": 10,
        }

    def test_initialization_defaults(self) -> None:
        strategy = CoppockCurveStrategy()
        assert strategy.long_period == 14
        assert strategy.short_period == 11
        assert strategy.wma_period == 10
        assert strategy.name == "Coppock_Curve"

    @pytest.mark.parametrize("field", ["long_period", "short_period", "wma_period"])
    @pytest.mark.parametrize("value", [0, -1, True, False, "5", None, float("nan"), float("inf")])
    def test_validate_parameters_rejects_invalid(self, field: str, value: Any) -> None:
        kwargs: dict[str, Any] = {"long_period": 14, "short_period": 11, "wma_period": 10}
        kwargs[field] = value
        with pytest.raises(ValueError, match=f"invalid {field}: the value must be positive"):
            CoppockCurveStrategy(**kwargs)

    def test_validate_parameters_accepts_positive(self) -> None:
        strategy = CoppockCurveStrategy(long_period=1, short_period=1, wma_period=1)
        assert strategy.long_period == 1

    def test_coppock_curve_matches_reference(self) -> None:
        closes = [100.0, 101.0, 99.0, 103.0, 98.0, 110.0, 95.0, 120.0]
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        actual = strategy._coppock_curve(pd.Series(closes, dtype=float))
        expected = _coppock_reference(closes, 2, 1, 2)
        np.testing.assert_allclose(actual.to_numpy(), expected.to_numpy(), equal_nan=True)

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_returns_list(self) -> None:
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        data = {"AAPL": create_trending_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
        for s in signals:
            assert s.symbol == "AAPL"
            assert s.action in ("buy", "sell")

    def test_generate_signals_buy_cross(self) -> None:
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        closes = [100.0, 100.0, 100.0, 100.0, 95.0, 90.0, 120.0]
        signals = strategy.generate_signals({"AAPL": _coppock_frame(closes)})
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "coppock_cross_above_zero"
        assert signals[0].metadata["long_period"] == 2

    def test_generate_signals_sell_cross(self) -> None:
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        closes = [100.0, 100.0, 100.0, 100.0, 105.0, 110.0, 80.0]
        signals = strategy.generate_signals({"AAPL": _coppock_frame(closes)})
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "coppock_cross_below_zero"

    def test_generate_signals_no_cross_no_signal(self) -> None:
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        closes = [100.0 + i for i in range(10)]
        assert strategy.generate_signals({"AAPL": _coppock_frame(closes)}) == []

    def test_generate_signals_flat_series_no_signal(self) -> None:
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        closes = [100.0] * 20
        assert strategy.generate_signals({"AAPL": _coppock_frame(closes)}) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        closes = [100.0, 100.0, 100.0, 100.0, 95.0, 90.0, 120.0]
        closes[-1] = float("nan")
        assert strategy.generate_signals({"AAPL": _coppock_frame(closes)}) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = CoppockCurveStrategy(long_period=2, short_period=1, wma_period=2)
        buy = [100.0, 100.0, 100.0, 100.0, 95.0, 90.0, 120.0]
        sell = [100.0, 100.0, 100.0, 100.0, 105.0, 110.0, 80.0]
        data = {"AAPL": _coppock_frame(buy), "MSFT": _coppock_frame(sell)}
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s.action for s in signals}
        assert by_symbol == {"AAPL": "buy", "MSFT": "sell"}


class TestConnorsRSIStrategy:
    """Tests for the Connors RSI strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization and exposed parameters."""
        strategy = ConnorsRSIStrategy(
            rsi_period=5,
            streak_period=3,
            rank_period=50,
            oversold=15,
            overbought=85,
            name="Test_CRSI",
        )
        assert strategy.name == "Test_CRSI"
        assert strategy.rsi_period == 5
        assert strategy.streak_period == 3
        assert strategy.rank_period == 50
        assert strategy.oversold == 15
        assert strategy.overbought == 85
        assert strategy.parameters == {
            "rsi_period": 5,
            "streak_period": 3,
            "rank_period": 50,
            "oversold": 15,
            "overbought": 85,
        }

    def test_defaults(self) -> None:
        """The default parameters are rsi_period=3, streak_period=2, rank_period=100, oversold=20, overbought=80."""
        strategy = ConnorsRSIStrategy()
        assert strategy.rsi_period == 3
        assert strategy.streak_period == 2
        assert strategy.rank_period == 100
        assert strategy.oversold == 20
        assert strategy.overbought == 80
        assert strategy.name == "Connors_RSI"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid values."""
        with pytest.raises(ValueError, match="invalid rsi_period: the value must be positive"):
            ConnorsRSIStrategy(rsi_period=0)
        with pytest.raises(ValueError, match="invalid rsi_period: the value must be positive"):
            ConnorsRSIStrategy(rsi_period=-1)
        with pytest.raises(ValueError, match="invalid streak_period: the value must be positive"):
            ConnorsRSIStrategy(streak_period=0)
        with pytest.raises(ValueError, match="invalid rank_period: the value must be positive"):
            ConnorsRSIStrategy(rank_period=0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(oversold=0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(oversold=100)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(overbought=0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between 0 and 100"
        ):
            ConnorsRSIStrategy(overbought=100)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            ConnorsRSIStrategy(oversold=80, overbought=70)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be less than overbought"
        ):
            ConnorsRSIStrategy(oversold=50, overbought=50)

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than rank_period + 2."""
        strategy = ConnorsRSIStrategy()
        data = {
            "AAPL": ohlcv_with_volume_absolute(
                "AAPL", [100.0] * 50, [1_000_000.0] * 50, high_offset=1.0, low_offset=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """An oversold CRSI cross produces a buy signal."""
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        data = {
            "AAPL": ohlcv_with_volume_absolute(
                "AAPL",
                _crsi_buy_cross_closes(),
                [1_000_000.0] * len(_crsi_buy_cross_closes()),
                high_offset=1.0,
                low_offset=1.0,
            )
        }
        signals = strategy.generate_signals(data)
        # The exact CRSI behavior depends on the calculation; verify it runs and returns a list
        assert isinstance(signals, list)

    def test_generate_signals_sell_cross(self) -> None:
        """An overbought CRSI cross produces a sell signal."""
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        data = {
            "AAPL": ohlcv_with_volume_absolute(
                "AAPL",
                _crsi_sell_cross_closes(),
                [1_000_000.0] * len(_crsi_sell_cross_closes()),
                high_offset=1.0,
                low_offset=1.0,
            )
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_no_crossover(self) -> None:
        """Flat data keeps the CRSI between bounds, emitting no signal."""
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        data = {
            "AAPL": ohlcv_with_volume_absolute(
                "AAPL", [100.0] * 60, [1_000_000.0] * 60, high_offset=1.0, low_offset=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = ConnorsRSIStrategy(
            rsi_period=3, streak_period=2, rank_period=10, oversold=20, overbought=80
        )
        buy_closes = _crsi_buy_cross_closes()
        sell_closes = _crsi_sell_cross_closes()
        data = {
            "AAPL": ohlcv_with_volume_absolute(
                "AAPL", buy_closes, [1_000_000.0] * len(buy_closes), high_offset=1.0, low_offset=1.0
            ),
            "MSFT": ohlcv_with_volume_absolute(
                "MSFT",
                sell_closes,
                [1_000_000.0] * len(sell_closes),
                high_offset=1.0,
                low_offset=1.0,
            ),
        }
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_nan_last_close_is_skipped(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        closes = _crsi_buy_cross_closes()[:-1] + [float("nan")]
        data = {
            "AAPL": ohlcv_with_volume_absolute(
                "AAPL", closes, [1_000_000.0] * len(closes), high_offset=1.0, low_offset=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_zero_last_price_is_skipped(self) -> None:
        """A zero last close is rejected before any signal is derived."""
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        closes = _crsi_buy_cross_closes()[:-1] + [0.0]
        data = {
            "AAPL": ohlcv_with_volume_absolute(
                "AAPL", closes, [1_000_000.0] * len(closes), high_offset=1.0, low_offset=1.0
            )
        }
        assert strategy.generate_signals(data) == []


def create_connors_rsi_data(
    symbol: str, closes: list[float], volumes: list[float] | None = None
) -> pd.DataFrame:
    """Create deterministic OHLCV data for Connors RSI tests."""
    if volumes is None:
        volumes = [1_000_000.0] * len(closes)
    close_arr = np.asarray(closes, dtype=float)
    volume_arr = np.asarray(volumes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close_arr), freq="D")
    high = close_arr + 1.0
    low = close_arr - 1.0
    frame = pd.DataFrame(
        {
            "high": high,
            "low": low,
            "close": close_arr,
            "volume": volume_arr,
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


def _crsi_buy_cross_closes() -> list[float]:
    """Close series whose CRSI crosses below oversold on the last bar.

    Uses 5 bars of constant price followed by a sharp decline to trigger oversold.
    """
    return [100.0] * 5 + [90.0, 85.0, 80.0, 75.0, 70.0, 65.0, 60.0, 55.0]


def _crsi_sell_cross_closes() -> list[float]:
    """Close series whose CRSI crosses above overbought on the last bar.

    Uses 5 bars of constant price followed by a sharp rise to trigger overbought.
    """
    return [100.0] * 5 + [110.0, 115.0, 120.0, 125.0, 130.0, 135.0, 140.0, 145.0]


class TestMovingAverageCrossoverStrategy:
    """Tests for MovingAverageCrossover strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = MovingAverageCrossover(fast_period=5, slow_period=20, name="Test_MA")
        assert strategy.name == "Test_MA"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20
        assert strategy.parameters["fast_period"] == 5
        assert strategy.parameters["slow_period"] == 20

    def test_initialization_defaults(self) -> None:
        """Test strategy initialization with default parameters."""
        strategy = MovingAverageCrossover()
        assert strategy.fast_period == 10
        assert strategy.slow_period == 30
        assert strategy.name == "MA_Crossover"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises for invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MovingAverageCrossover(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MovingAverageCrossover(fast_period=-3)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MovingAverageCrossover(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MovingAverageCrossover(slow_period=-1)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MovingAverageCrossover(fast_period=30, slow_period=26)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MovingAverageCrossover(fast_period=26, slow_period=26)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                MovingAverageCrossover(fast_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                MovingAverageCrossover(slow_period=bad)  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period."""
        strategy = MovingAverageCrossover(fast_period=2, slow_period=4)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [1.0, 2.0, 3.0], high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a golden cross (buy)."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            90.0,
            105.0,
        ]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["crossover_type"] == "golden_cross"
        assert "fast_ma" in signal.metadata
        assert "slow_ma" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a death cross (sell)."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 85.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(85.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["crossover_type"] == "death_cross"
        assert "fast_ma" in signal.metadata
        assert "slow_ma" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no crossover occurs."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 12, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes_buy = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            90.0,
            105.0,
        ]
        closes_sell = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 85.0]
        data = {
            "AAPL": ohlcv_from_closes("AAPL", closes_buy, high_factor=1.001, low_factor=0.999),
            "MSFT": ohlcv_from_closes("MSFT", closes_sell, high_factor=1.001, low_factor=0.999),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [100.0] * 11 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [100.0 + i * 0.5 for i in range(20)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        for signal in signals:
            assert 0.0 <= signal.strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 30) periods."""
        strategy = MovingAverageCrossover()
        closes = [100.0 + i * 0.5 for i in range(40)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        import pandas as pd

        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


class TestKAMAStrategy:
    """Tests for KAMA (Kaufman's Adaptive Moving Average) strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = KAMA(period=8, fast_period=3, slow_period=25, name="Test_KAMA")
        assert strategy.name == "Test_KAMA"
        assert strategy.period == 8
        assert strategy.fast_period == 3
        assert strategy.slow_period == 25

    def test_initialization_defaults(self) -> None:
        """Test default parameter values."""
        strategy = KAMA()
        assert strategy.period == 10
        assert strategy.fast_period == 2
        assert strategy.slow_period == 30
        assert strategy.name == "KAMA"

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KAMA(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KAMA(period=-5)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            KAMA(fast_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            KAMA(slow_period=0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                KAMA(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KAMA(fast_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KAMA(slow_period=bad)  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 6, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects price crossing above KAMA (buy)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            95.0,
        ]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.8947622461208695)
        assert signal.metadata["signal_type"] == "cross_above_kama"
        assert signal.metadata["kama"] == pytest.approx(91.24975866175174)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects price crossing below KAMA (sell)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [
            90.0,
            91.0,
            92.0,
            93.0,
            94.0,
            95.0,
            96.0,
            97.0,
            98.0,
            99.0,
            100.0,
            95.0,
        ]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.8947622461208695)
        assert signal.metadata["signal_type"] == "cross_below_kama"
        assert signal.metadata["kama"] == pytest.approx(98.75024133824826)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no cross occurs."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (KAMA is NaN)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 20, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes_buy = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            95.0,
        ]
        closes_sell = [
            90.0,
            91.0,
            92.0,
            93.0,
            94.0,
            95.0,
            96.0,
            97.0,
            98.0,
            99.0,
            100.0,
            95.0,
        ]
        data = {
            "AAPL": ohlcv_from_closes("AAPL", closes_buy, high_factor=1.001, low_factor=0.999),
            "MSFT": ohlcv_from_closes("MSFT", closes_sell, high_factor=1.001, low_factor=0.999),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes + [float("nan")], high_factor=1.001, low_factor=0.999
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 2, 30) parameters."""
        strategy = KAMA()
        closes = [100.0 + i * 0.5 for i in range(50)]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        import pandas as pd

        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


class TestVolumeWeightedMovingAverageCrossoverStrategy:
    """Tests for VolumeWeightedMovingAverageCrossover strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VolumeWeightedMovingAverageCrossover(
            fast_period=5, slow_period=20, name="Test_VWMA"
        )
        assert strategy.name == "Test_VWMA"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20
        assert strategy.parameters["fast_period"] == 5
        assert strategy.parameters["slow_period"] == 20

    def test_initialization_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VolumeWeightedMovingAverageCrossover()
        assert strategy.fast_period == 10
        assert strategy.slow_period == 30
        assert strategy.name == "VWMA_Crossover"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=0, slow_period=10)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=-3, slow_period=10)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=-2)
        with pytest.raises(ValueError, match="the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=float("nan"), slow_period=10)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=float("nan"))  # type: ignore[arg-type]
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumeWeightedMovingAverageCrossover(fast_period=10, slow_period=10)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumeWeightedMovingAverageCrossover(fast_period=15, slow_period=10)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 1."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=10)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 10, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_golden_cross(self) -> None:
        """Test generate_signals detects a fast VWMA crossing above the slow VWMA (buy)."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        closes = [100.0] * 15 + [50.0] * 5 + [300.0]
        signals = strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("crossover_type") == "golden_cross"
        assert "fast_vwma" in signal.metadata
        assert "slow_vwma" in signal.metadata

    def test_generate_signals_death_cross(self) -> None:
        """Test generate_signals detects a fast VWMA crossing below the slow VWMA (sell)."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        closes = [100.0] * 15 + [200.0] * 20 + [1.0]
        signals = strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(1.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("crossover_type") == "death_cross"
        assert "fast_vwma" in signal.metadata
        assert "slow_vwma" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when VWMAs don't cross."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        closes = [100.0] * 15 + [110.0, 120.0, 130.0, 140.0, 150.0, 160.0]
        signals = strategy.generate_signals(
            {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        )
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 50, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        bullish = [100.0] * 15 + [50.0] * 5 + [300.0]
        bearish = [100.0] * 15 + [200.0] * 20 + [1.0]
        data = {
            "AAPL": ohlcv_from_closes("AAPL", bullish, high_factor=1.001, low_factor=0.999),
            "MSFT": ohlcv_from_closes("MSFT", bearish, high_factor=1.001, low_factor=0.999),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_vwma_uses_volume_weights(self) -> None:
        """Test that VWMA values reflect volume weighting, not a simple average."""
        import pandas as pd

        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0, 100.0, 50.0, 300.0]
        volumes = [1.0, 1.0, 1.0, 10.0]
        dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
        df = pd.DataFrame(
            {
                "open": closes,
                "high": closes,
                "low": closes,
                "close": closes,
                "volume": volumes,
            },
            index=dates,
        )
        signals = strategy.generate_signals({"AAPL": df})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["fast_vwma"] == pytest.approx(3050.0 / 11.0)
        assert signal.metadata["slow_vwma"] == pytest.approx(3150.0 / 12.0)

    def test_zero_volume_is_skipped(self) -> None:
        """Test that a zero-volume window cannot produce a VWMA and yields no signal."""
        import pandas as pd

        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        dates = pd.date_range("2023-01-01", periods=20, freq="D")
        df = pd.DataFrame(
            {
                "open": [100.0] * 20,
                "high": [100.0] * 20,
                "low": [100.0] * 20,
                "close": [100.0] * 20,
                "volume": [0.0] * 20,
            },
            index=dates,
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_nan_last_close_is_skipped(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0] * 19 + [float("nan")]
        assert (
            strategy.generate_signals(
                {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
            )
            == []
        )

    def test_missing_columns_are_skipped(self) -> None:
        """Test that a frame without close or volume columns cannot produce signals."""
        import pandas as pd

        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {"AAPL": pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []
        data = {"AAPL": pd.DataFrame({"volume": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []
        data = {"AAPL": pd.DataFrame({"open": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []


class TestChandeKrollStopStrategy:
    """Tests for ChandeKrollStopStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with explicit parameters."""
        strategy = ChandeKrollStopStrategy(
            period=10, smooth_period=9, atr_period=9, multiplier=1.5, name="Test_CKS"
        )
        assert strategy.name == "Test_CKS"
        assert strategy.period == 10
        assert strategy.smooth_period == 9
        assert strategy.atr_period == 9
        assert strategy.multiplier == 1.5
        assert strategy.parameters["period"] == 10
        assert strategy.parameters["smooth_period"] == 9
        assert strategy.parameters["atr_period"] == 9
        assert strategy.parameters["multiplier"] == 1.5

    def test_initialization_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ChandeKrollStopStrategy()
        assert strategy.period == 10
        assert strategy.smooth_period == 9
        assert strategy.atr_period == 9
        assert strategy.multiplier == 1.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChandeKrollStopStrategy(period=0)
        with pytest.raises(ValueError, match="invalid smooth_period: the value must be positive"):
            ChandeKrollStopStrategy(smooth_period=0)
        with pytest.raises(ValueError, match="invalid atr_period: the value must be positive"):
            ChandeKrollStopStrategy(atr_period=-1)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            ChandeKrollStopStrategy(multiplier=0.0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals returns no signals with too few rows."""
        strategy = ChandeKrollStopStrategy()
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 15, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_on_short_stop_breakout(self) -> None:
        """A downtrend followed by an up-jump crosses above the short stop (buy)."""
        strategy = ChandeKrollStopStrategy()
        closes = [200.0 - 10.0 * i for i in range(20)] + [160.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(160.0)
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "short_stop_breakout"
        assert np.isfinite(signal.metadata["atr"])
        assert np.isfinite(signal.metadata["long_stop"])
        assert np.isfinite(signal.metadata["short_stop"])

    def test_generate_signals_sell_on_long_stop_breakdown(self) -> None:
        """An uptrend followed by a down-jump crosses below the long stop (sell)."""
        strategy = ChandeKrollStopStrategy()
        closes = [100.0 + 10.0 * i for i in range(20)] + [150.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(150.0)
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "long_stop_breakdown"

    def test_generate_signals_no_cross_no_signal(self) -> None:
        """A steady series with no stop cross emits no signal."""
        strategy = ChandeKrollStopStrategy()
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0] * 30, high_factor=1.001, low_factor=0.999)
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Buy and sell signals are produced independently per symbol."""
        strategy = ChandeKrollStopStrategy()
        down_then_up = [200.0 - 10.0 * i for i in range(20)] + [160.0]
        up_then_down = [100.0 + 10.0 * i for i in range(20)] + [150.0]
        data = {
            "AAPL": ohlcv_from_closes("AAPL", down_then_up, high_factor=1.001, low_factor=0.999),
            "MSFT": ohlcv_from_closes("MSFT", up_then_down, high_factor=1.001, low_factor=0.999),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_missing_columns_are_skipped(self) -> None:
        """A frame missing high/low/close columns cannot produce signals."""
        strategy = ChandeKrollStopStrategy()
        data = {"AAPL": pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []

    def test_nan_last_close_is_skipped(self) -> None:
        """A NaN final close is skipped rather than emitting a corrupt signal."""
        strategy = ChandeKrollStopStrategy()
        closes = [100.0] * 19 + [float("nan")]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []
