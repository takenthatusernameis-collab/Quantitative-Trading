"""Example trading strategies."""

import math
import numbers
from typing import Any, cast

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from .base import Signal, Strategy

__all__ = [
    "KAMA",
    "PPO",
    "PVO",
    "ADXStrategy",
    "AccumulationDistributionStrategy",
    "AnchoredVWAPStrategy",
    "AroonStrategy",
    "AverageTrueRangeStrategy",
    "AwesomeOscillatorStrategy",
    "BollingerBandWidthStrategy",
    "BollingerBandsStrategy",
    "BollingerPercentBStrategy",
    "CCIStrategy",
    "ChaikinMoneyFlowStrategy",
    "ChaikinOscillatorStrategy",
    "ChaikinVolatilityStrategy",
    "ChandeKrollStopStrategy",
    "ChandeMomentumOscillatorStrategy",
    "ChoppinessIndexStrategy",
    "ConnorsRSIStrategy",
    "CoppockCurveStrategy",
    "DetrendedPriceOscillatorStrategy",
    "DonchianChannelStrategy",
    "EMACrossover",
    "EaseOfMovementStrategy",
    "ElderRayStrategy",
    "FisherTransformStrategy",
    "ForceIndexStrategy",
    "HullMovingAverageStrategy",
    "IchimokuCloudStrategy",
    "KSTStrategy",
    "KaufmanEfficiencyRatioStrategy",
    "KeltnerChannelStrategy",
    "KlingerOscillatorStrategy",
    "LinearRegressionChannelStrategy",
    "MACDHistogramStrategy",
    "MACDStrategy",
    "MomentumStrategy",
    "MoneyFlowIndexStrategy",
    "MovingAverageCrossover",
    "MovingAverageEnvelopeStrategy",
    "NegativeVolumeIndexStrategy",
    "OBVStrategy",
    "PPOStrategy",
    "PVOStrategy",
    "ParabolicSARStrategy",
    "PercentagePriceOscillatorStrategy",
    "PercentageVolumeOscillatorStrategy",
    "PositiveVolumeIndexStrategy",
    "RSIStrategy",
    "RateOfChangeStrategy",
    "RelativeVigorIndexStrategy",
    "StochRSIStrategy",
    "StochasticMomentumIndexStrategy",
    "StochasticOscillatorStrategy",
    "SuperTrendStrategy",
    "TrixStrategy",
    "TrueStrengthIndexStrategy",
    "UltimateOscillatorStrategy",
    "VWAPBandsStrategy",
    "VWAPStrategy",
    "VWMAEnvelopeStrategy",
    "VolumeOscillatorStrategy",
    "VolumePriceTrendStrategy",
    "VolumeRateOfChangeStrategy",
    "VolumeWeightedMovingAverageCrossover",
    "VortexStrategy",
    "WilliamsRStrategy",
]


def _validate_init_param(value: Any, name: str, predicate: Any, message: str) -> None:
    """Validate a numeric strategy parameter at construction time.

    Rejects booleans, non-numeric values, and non-finite numbers, then applies
    ``predicate``. Bool is rejected even though it is a subclass of int, so
    ``True``/``False`` are never silently coerced to ``1``/``0``. Any
    ``numbers.Real`` is accepted, so numpy scalars (``np.int64``, ``np.float32``,
    ...) behave like their Python counterparts; a bare
    ``isinstance(value, (int, float))`` check would reject numpy integers,
    which are not Python ``int`` subclasses.

    Args:
        value: The raw parameter value.
        name: Parameter name, used in the error message.
        predicate: Callable accepting a number and returning ``True`` when valid.
        message: Requirement fragment included in the error message.

    Raises:
        ValueError: When ``value`` is a boolean, non-numeric, non-finite, or
            fails ``predicate``.

    Examples:
        >>> _validate_init_param(30, "oversold", lambda v: 0 < v < 100, "the value must be between 0 and 100")
        >>> _validate_init_param(np.int64(30), "oversold", lambda v: 0 < v < 100, "the value must be between 0 and 100")
        >>> _validate_init_param(True, "oversold", lambda v: 0 < v < 100, "the value must be between 0 and 100")
        Traceback (most recent call last):
            ...
        ValueError: invalid oversold: the value must be between 0 and 100 (got True)
        >>> _validate_init_param("abc", "oversold", lambda v: 0 < v < 100, "the value must be between 0 and 100")
        Traceback (most recent call last):
            ...
        ValueError: invalid oversold: the value must be between 0 and 100 (got abc)
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, numbers.Real)
        or not math.isfinite(value)
        or not predicate(value)
    ):
        raise ValueError(f"invalid {name}: {message} (got {value})")


def _validate_int_init_param(value: Any, name: str, predicate: Any, message: str) -> int:
    """Validate an integer strategy parameter at construction time.

    Applies the same checks as :func:`_validate_init_param`, then additionally
    rejects fractional values and coerces integer-valued floats to ``int``.
    Period parameters are used as rolling-window sizes, and pandas requires
    an integer window, so a fractional (or float-typed) period that passed
    the range predicate alone would otherwise crash later in
    ``generate_signals``. This matches the convention used for integer
    parameters elsewhere in the framework (e.g. ``periods_per_year``).

    Args:
        value: The raw parameter value.
        name: Parameter name, used in the error message.
        predicate: Callable accepting a number and returning ``True`` when valid.
        message: Requirement fragment included in the error message.

    Returns:
        The validated value as an ``int``.

    Raises:
        ValueError: When ``value`` is a boolean, non-numeric, non-finite,
            fails ``predicate``, or is fractional.

    Examples:
        >>> _validate_int_init_param(14, "period", lambda v: v > 0, "the value must be positive")
        14
        >>> _validate_int_init_param(14.0, "period", lambda v: v > 0, "the value must be positive")
        14
        >>> _validate_int_init_param(np.int64(14), "period", lambda v: v > 0, "the value must be positive")
        14
        >>> _validate_int_init_param(np.float32(14.0), "period", lambda v: v > 0, "the value must be positive")
        14
        >>> _validate_int_init_param(14.5, "period", lambda v: v > 0, "the value must be positive")
        Traceback (most recent call last):
            ...
        ValueError: invalid period: the value must be an integer (got 14.5)
        >>> _validate_int_init_param(True, "period", lambda v: v > 0, "the value must be positive")
        Traceback (most recent call last):
            ...
        ValueError: invalid period: the value must be positive (got True)
    """
    if (
        isinstance(value, bool)
        or not isinstance(value, numbers.Real)
        or not math.isfinite(value)
        or not predicate(value)
    ):
        raise ValueError(f"invalid {name}: {message} (got {value})")
    # int() has no overload accepting numbers.Real statically, hence the cast.
    int_value = int(cast(Any, value))
    if int_value != value:
        raise ValueError(f"invalid {name}: the value must be an integer (got {value})")
    return int_value


class MovingAverageCrossover(Strategy):
    """Moving Average Crossover Strategy.

    Generates buy signals when fast MA crosses above slow MA,
    and sell signals when fast MA crosses below slow MA.

    Examples:
        >>> from quant_trading.strategies.examples import MovingAverageCrossover
        >>> s = MovingAverageCrossover(fast_period=3, slow_period=5)
        >>> s.fast_period, s.slow_period
        (3, 5)
    """

    def __init__(
        self,
        fast_period: int = 10,
        slow_period: int = 30,
        name: str = "MA_Crossover",
    ) -> None:
        """Initialize the Moving Average Crossover strategy.

        Args:
            fast_period: Lookback window for the fast moving average.
            slow_period: Lookback window for the slow moving average; must
                exceed ``fast_period``.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()
        self._ma_state: dict[str, dict[str, Any]] = {}

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period`` or ``slow_period`` is non-positive,
                or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from fast/slow MA crossovers.

        A golden cross (fast MA crossing above the slow MA) produces a buy
        signal; a death cross (fast MA crossing below the slow MA) produces a
        sell signal.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose moving averages
            cross between the last two bars.

        """
        signals = []

        for symbol, df in data.items():
            if len(df) < self.slow_period:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price):
                continue

            state = self._ma_state.get(symbol)
            n = len(close)
            if state is not None and state.get("n") == n:
                # Same-length repeat: recompute only the last two windows.
                # The moving averages at the final two bars depend solely on
                # those windows, so this matches a full rolling recompute
                # while avoiding O(n) work when the same data is replayed.
                fast_sum, slow_sum, fast_prev, slow_prev, fast_current, slow_current = (
                    self._ma_last_two_windows(close, n)
                )
                self._ma_state[symbol] = {
                    "n": n,
                    "fast_sum": fast_sum,
                    "slow_sum": slow_sum,
                    "fast_current": fast_current,
                    "slow_current": slow_current,
                }
            elif (
                state is not None
                and state.get("n") == n - 1
                and "fast_sum" in state
                and "slow_sum" in state
            ):
                # Incremental update
                # Remove oldest values leaving window if they exist
                fast_old = (
                    float(close.iloc[n - 1 - self.fast_period])
                    if n - 1 - self.fast_period >= 0
                    else None
                )
                slow_old = (
                    float(close.iloc[n - 1 - self.slow_period])
                    if n - 1 - self.slow_period >= 0
                    else None
                )
                curr_close = float(close.iloc[-1])
                fast_sum = state["fast_sum"]
                slow_sum = state["slow_sum"]
                if fast_old is not None and (n - 1) >= self.fast_period:  # had full window
                    fast_sum = fast_sum - fast_old + curr_close
                else:
                    fast_sum = fast_sum + curr_close  # window still growing
                if slow_old is not None and (n - 1) >= self.slow_period:
                    slow_sum = slow_sum - slow_old + curr_close
                else:
                    slow_sum = slow_sum + curr_close
                fast_current = fast_sum / self.fast_period if self.fast_period > 0 else curr_close
                slow_current = slow_sum / self.slow_period if self.slow_period > 0 else curr_close
                fast_prev = state.get("fast_current")
                slow_prev = state.get("slow_current")
                self._ma_state[symbol] = {
                    "n": n,
                    "fast_sum": fast_sum,
                    "slow_sum": slow_sum,
                    "fast_current": fast_current,
                    "slow_current": slow_current,
                }
            else:
                fast_sum, slow_sum, fast_prev, slow_prev, fast_current, slow_current = (
                    self._ma_last_two_windows(close, n)
                )
                self._ma_state[symbol] = {
                    "n": n,
                    "fast_sum": fast_sum,
                    "slow_sum": slow_sum,
                    "fast_current": fast_current,
                    "slow_current": slow_current,
                }
            if (
                pd.isna(fast_current)
                or pd.isna(fast_prev)
                or pd.isna(slow_current)
                or pd.isna(slow_prev)
                or fast_prev is None
                or fast_current is None
                or slow_prev is None
                or slow_current is None
            ):
                continue
            timestamp = df.index[-1]

            # Crossover detection
            if fast_prev <= slow_prev and fast_current > slow_current:
                # Golden cross - buy signal
                if slow_current and slow_current != 0:
                    strength = min(1.0, (fast_current - slow_current) / slow_current * 10)
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fast_ma": fast_current,
                            "slow_ma": slow_current,
                            "crossover_type": "golden_cross",
                        },
                    )
                )
            elif fast_prev >= slow_prev and fast_current < slow_current:
                # Death cross - sell signal
                if slow_current and slow_current != 0:
                    strength = min(1.0, (slow_current - fast_current) / slow_current * 10)
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fast_ma": fast_current,
                            "slow_ma": slow_current,
                            "crossover_type": "death_cross",
                        },
                    )
                )

        return signals

    def _ma_last_two_windows(
        self, close: pd.Series, n: int
    ) -> tuple[float, float, float | None, float | None, float, float]:
        """Compute the current and previous fast/slow averages from the last windows.

        The moving averages at the final two bars depend only on the last
        ``fast_period`` / ``slow_period`` closes, so this is equivalent to a
        full rolling recompute while avoiding O(n) work on repeated same-length
        calls. Both the cold start and the fast path use this helper so
        repeated calls are bitwise identical.

        Args:
            close: Price series whose final two windows are inspected.
            n: Number of bars in ``close``; must be at least ``slow_period``.

        Returns:
            Tuple of ``(fast_sum, slow_sum, fast_prev, slow_prev,
            fast_current, slow_current)``.

        Examples:
            >>> import pandas as pd
            >>> strategy = MovingAverageCrossover(fast_period=2, slow_period=3)
            >>> strategy._ma_last_two_windows(pd.Series([1.0, 2.0, 3.0, 4.0]), 4)
            (7.0, 9.0, 2.5, 2.0, 3.5, 3.0)
        """
        fast_sum = float(close.iloc[n - self.fast_period : n].sum(skipna=False))
        slow_sum = float(close.iloc[n - self.slow_period : n].sum(skipna=False))
        fast_prev: float | None = (
            float(close.iloc[n - 1 - self.fast_period : n - 1].sum(skipna=False)) / self.fast_period
        )
        if n > self.slow_period:
            slow_prev: float | None = (
                float(close.iloc[n - 1 - self.slow_period : n - 1].sum(skipna=False))
                / self.slow_period
            )
        else:
            slow_prev = float("nan")
        fast_current = fast_sum / self.fast_period
        slow_current = slow_sum / self.slow_period
        return fast_sum, slow_sum, fast_prev, slow_prev, fast_current, slow_current


class VolumeWeightedMovingAverageCrossover(Strategy):
    """Volume-weighted moving average (VWMA) crossover strategy.

    The VWMA weights each close by the volume traded in the same bar::

        VWMA_t = sum(close_i * volume_i) / sum(volume_i)

    over the trailing ``n`` bars. A fast VWMA crossing above the slow VWMA is
    treated as a golden cross (buy), and a fast VWMA crossing below the slow
    VWMA as a death cross (sell).

    Examples:
        >>> from quant_trading.strategies.examples import VolumeWeightedMovingAverageCrossover
        >>> s = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=20)
        >>> s.fast_period, s.slow_period
        (5, 20)

    """

    def __init__(
        self,
        fast_period: int = 10,
        slow_period: int = 30,
        name: str = "VWMA_Crossover",
    ) -> None:
        """Initialize the volume-weighted moving average crossover strategy.

        Args:
            fast_period: Lookback window for the fast VWMA.
            slow_period: Lookback window for the slow VWMA; must exceed
                ``fast_period``.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period`` or ``slow_period`` is non-positive,
                or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from fast/slow VWMA crossovers.

        The crossover is measured between the last two VWMA values, so the
        signal describes the move that completed on the most recent bar. Bars
        with a non-numeric close or volume, or with a zero total volume in the
        relevant window, cannot produce a VWMA and are skipped.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"close"`` and ``"volume"`` columns indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose VWMA cross
            between the last two bars.

        """
        signals = []

        for symbol, df in data.items():
            if len(df) < self.slow_period + 1:
                continue
            if "close" not in df.columns or "volume" not in df.columns:
                continue

            close = pd.to_numeric(df["close"], errors="coerce")
            volume = pd.to_numeric(df["volume"], errors="coerce")
            current_price = close.iloc[-1]
            if pd.isna(current_price) or pd.isna(volume.iloc[-1]):
                continue

            close_volume = close * volume
            fast_vwma = close_volume.rolling(window=self.fast_period).sum() / volume.rolling(
                window=self.fast_period
            ).sum().replace(0, np.nan)
            slow_vwma = close_volume.rolling(window=self.slow_period).sum() / volume.rolling(
                window=self.slow_period
            ).sum().replace(0, np.nan)

            fast_current = fast_vwma.iloc[-1]
            fast_prev = fast_vwma.iloc[-2]
            slow_current = slow_vwma.iloc[-1]
            slow_prev = slow_vwma.iloc[-2]

            values = (fast_current, fast_prev, slow_current, slow_prev)
            if any(pd.isna(value) or not np.isfinite(value) for value in values):
                continue

            timestamp = df.index[-1]

            if fast_prev <= slow_prev and fast_current > slow_current:
                strength = (
                    min(1.0, abs(fast_current - slow_current) / abs(slow_current) * 10)
                    if slow_current != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fast_vwma": fast_current,
                            "slow_vwma": slow_current,
                            "crossover_type": "golden_cross",
                        },
                    )
                )
            elif fast_prev >= slow_prev and fast_current < slow_current:
                strength = (
                    min(1.0, abs(slow_current - fast_current) / abs(slow_current) * 10)
                    if slow_current != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fast_vwma": fast_current,
                            "slow_vwma": slow_current,
                            "crossover_type": "death_cross",
                        },
                    )
                )

        return signals


class VWMAEnvelopeStrategy(Strategy):
    """Volume-Weighted Moving Average Envelope Strategy.

    Envelopes are percentage-based bands above and below a volume-weighted
    moving average (VWMA)::

        VWMA_t = sum(close_i * volume_i) / sum(volume_i)
        upper = VWMA * (1 + percentage / 100)
        lower = VWMA * (1 - percentage / 100)

    The strategy is mean-reverting: it buys when the price crosses below the
    lower envelope (oversold) and sells when the price crosses above the
    upper envelope (overbought). Only the crossover between the last two bars
    emits a signal, so a price that lingers outside a band does not repeat.

    Requires ``"close"`` and ``"volume"`` columns.

    Examples:
        >>> from quant_trading.strategies.examples import VWMAEnvelopeStrategy
        >>> s = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        >>> s.period, s.percentage
        (20, 2.5)
    """

    def __init__(
        self,
        period: int = 20,
        percentage: float = 2.5,
        name: str = "VWMA_Envelope",
    ) -> None:
        """Initialize the volume-weighted moving average envelope strategy.

        Args:
            period: Lookback window for the volume-weighted moving average.
            percentage: Band width as a percent of the VWMA; must be positive.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is non-positive or ``percentage`` is not
                positive and finite.

        """
        super().__init__(
            name,
            {
                "period": period,
                "percentage": percentage,
            },
        )
        self.period = period
        self.percentage = percentage
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive or ``percentage`` is not
                positive and finite.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.percentage,
            "percentage",
            lambda v: v > 0,
            "the value must be positive",
        )

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from VWMA envelope crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"close"`` and ``"volume"`` columns indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose close crosses
            the lower envelope (buy) or upper envelope (sell) between the
            last two bars.

        """
        signals: list[Signal] = []
        band = self.percentage / 100.0

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue
            if "close" not in df.columns or "volume" not in df.columns:
                continue

            close = pd.to_numeric(df["close"], errors="coerce")
            volume = pd.to_numeric(df["volume"], errors="coerce")
            current_price = float(close.iloc[-1])
            prev_price = float(close.iloc[-2])
            if pd.isna(current_price) or pd.isna(prev_price) or current_price == 0:
                continue

            close_volume = close * volume
            vwma = close_volume.rolling(window=self.period).sum() / volume.rolling(
                window=self.period
            ).sum().replace(0, np.nan)

            current_vwma = float(vwma.iloc[-1])
            prev_vwma = float(vwma.iloc[-2])
            if pd.isna(current_vwma) or pd.isna(prev_vwma):
                continue

            current_upper = current_vwma * (1.0 + band)
            current_lower = current_vwma * (1.0 - band)
            prev_upper = prev_vwma * (1.0 + band)
            prev_lower = prev_vwma * (1.0 - band)

            timestamp = df.index[-1]

            # Buy: price crosses below the lower envelope (oversold).
            if prev_price >= prev_lower and current_price < current_lower:
                strength = (
                    min(1.0, (prev_lower - current_price) / prev_lower + 0.5) if prev_lower else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vwma": current_vwma,
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "period": self.period,
                            "percentage": self.percentage,
                            "signal_type": "lower_envelope_cross",
                        },
                    )
                )
            # Sell: price crosses above the upper envelope (overbought).
            elif prev_price <= prev_upper and current_price > current_upper:
                strength = (
                    min(1.0, (current_price - prev_upper) / prev_upper + 0.5) if prev_upper else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vwma": current_vwma,
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "period": self.period,
                            "percentage": self.percentage,
                            "signal_type": "upper_envelope_cross",
                        },
                    )
                )

        return signals


class RSIStrategy(Strategy):
    """RSI Mean Reversion Strategy.

    Buys when RSI is oversold (< 30), sells when overbought (> 70).

    Examples:
        >>> from quant_trading.strategies.examples import RSIStrategy
        >>> s = RSIStrategy(period=14, oversold=30, overbought=70)
        >>> s.oversold, s.overbought
        (30, 70)
    """

    def __init__(
        self,
        period: int = 14,
        oversold: float = 30,
        overbought: float = 70,
        name: str = "RSI_MeanReversion",
    ) -> None:
        """Initialize the RSI mean reversion strategy.

        Args:
            period: Lookback window for the RSI calculation.
            oversold: RSI level below which an asset is considered oversold.
            overbought: RSI level above which an asset is considered overbought.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "oversold": oversold,
                "overbought": overbought,
            },
        )
        self.period = period
        self.oversold = oversold
        self.overbought = overbought
        self.validate_parameters()
        # state: symbol -> {n, avg_gain, avg_loss, last_close}
        self._rsi_state: dict[str, dict[str, Any]] = {}

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive, thresholds are outside
                ``(0, 100)``, or ``oversold`` is not less than ``overbought``.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.oversold,
            "oversold",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        _validate_init_param(
            self.overbought,
            "overbought",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        if self.oversold >= self.overbought:
            raise ValueError("invalid oversold: the value must be less than overbought")

    def _calculate_rsi(self, close: pd.Series) -> pd.Series:
        """Calculate the Relative Strength Index for a price series.

        Args:
            close: Series of close prices.

        Returns:
            Series of RSI values aligned with ``close``.

        """
        delta = close.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=self.period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=self.period).mean()
        rs = gain / loss
        rsi: pd.Series = 100 - (100 / (1 + rs))
        return rsi

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from RSI crossovers of thresholds.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose RSI crosses the
            oversold or overbought thresholds between the last two bars.

        """
        signals = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            if "close" not in df.columns:
                continue

            close = df["close"]
            state = self._rsi_state.get(symbol)
            n = len(close)
            if state is not None and state.get("n") == n - 1:
                # Incremental update: rolling mean of gains/losses over the
                # last ``period`` deltas, matching _calculate_rsi exactly.
                last_close = state["last_close"]
                curr_close = float(close.iloc[-1])
                delta = curr_close - last_close
                gain = max(delta, 0.0) if pd.notna(delta) else 0.0
                loss = max(-delta, 0.0) if pd.notna(delta) else 0.0

                gain_hist = state["gain_hist"]
                loss_hist = state["loss_hist"]
                gain_sum = state["gain_sum"] + gain
                loss_sum = state["loss_sum"] + loss
                gain_hist.append(gain)
                loss_hist.append(loss)
                if len(gain_hist) > self.period:
                    gain_sum -= gain_hist.pop(0)
                    loss_sum -= loss_hist.pop(0)

                avg_gain = gain_sum / self.period
                avg_loss = loss_sum / self.period
                if avg_loss == 0 and avg_gain == 0:
                    curr_rsi = float("nan")
                elif avg_loss == 0:
                    curr_rsi = 100.0
                else:
                    rs = avg_gain / avg_loss
                    curr_rsi = 100 - (100 / (1 + rs))
                prev_rsi = state.get("curr_rsi")
                self._rsi_state[symbol] = {
                    "n": n,
                    "gain_hist": gain_hist,
                    "loss_hist": loss_hist,
                    "gain_sum": gain_sum,
                    "loss_sum": loss_sum,
                    "last_close": curr_close,
                    "curr_rsi": curr_rsi,
                }
                current_rsi = curr_rsi
                current_price = curr_close
                if pd.isna(prev_rsi) or pd.isna(current_rsi) or pd.isna(current_price):
                    continue
                if prev_rsi is None or current_rsi is None or current_price is None:
                    continue  # pragma: no cover
                timestamp = df.index[-1]
                # Check signals
                if prev_rsi <= self.oversold and current_rsi > self.oversold:
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=min(1.0, (self.oversold - prev_rsi) / self.oversold + 0.5),
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "rsi": current_rsi,
                                "signal_type": "oversold_bounce",
                            },
                        )
                    )
                elif prev_rsi >= self.overbought and current_rsi < self.overbought:
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=min(
                                1.0, (prev_rsi - self.overbought) / (100 - self.overbought) + 0.5
                            ),
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "rsi": current_rsi,
                                "signal_type": "overbought_rejection",
                            },
                        )
                    )
                continue
            else:
                # Compute full RSI
                rsi = self._calculate_rsi(close)
                current_rsi = rsi.iloc[-1]
                prev_rsi = rsi.iloc[-2]
                current_price = close.iloc[-1]
                # Initialize state for future increments (rolling means of
                # gains/losses over the last ``period`` deltas).
                delta = close.diff()
                gain_seq = delta.where(delta > 0, 0.0)
                loss_seq = -delta.where(delta < 0, 0.0)
                gain_hist = gain_seq.iloc[-self.period :].tolist()
                loss_hist = loss_seq.iloc[-self.period :].tolist()
                self._rsi_state[symbol] = {
                    "n": n,
                    "gain_hist": gain_hist,
                    "loss_hist": loss_hist,
                    "gain_sum": float(sum(gain_hist)),
                    "loss_sum": float(sum(loss_hist)),
                    "last_close": float(current_price),
                    "curr_rsi": float(current_rsi) if pd.notna(current_rsi) else current_rsi,
                }
                if pd.isna(current_rsi) or pd.isna(prev_rsi) or pd.isna(current_price):
                    continue
                timestamp = df.index[-1]

                # Oversold - buy signal
                if prev_rsi <= self.oversold and current_rsi > self.oversold:
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=min(1.0, (self.oversold - prev_rsi) / self.oversold + 0.5),
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "rsi": current_rsi,
                                "signal_type": "oversold_bounce",
                            },
                        )
                    )
                # Overbought - sell signal
                elif prev_rsi >= self.overbought and current_rsi < self.overbought:
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=min(
                                1.0, (prev_rsi - self.overbought) / (100 - self.overbought) + 0.5
                            ),
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "rsi": current_rsi,
                                "signal_type": "overbought_rejection",
                            },
                        )
                    )

        return signals


class BollingerBandsStrategy(Strategy):
    """Bollinger Bands Mean Reversion Strategy.

    Buys when price touches lower band, sells when price touches upper band.

    Examples:
        >>> from quant_trading.strategies.examples import BollingerBandsStrategy
        >>> s = BollingerBandsStrategy(period=20, std_dev=2.0)
        >>> s.period, s.std_dev
        (20, 2.0)
    """

    def __init__(
        self,
        period: int = 20,
        std_dev: float = 2.0,
        name: str = "Bollinger_Bands",
    ) -> None:
        """Initialize the Bollinger Bands mean reversion strategy.

        Args:
            period: Lookback window for the moving average and standard deviation.
            std_dev: Number of standard deviations for the bands.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "std_dev": std_dev,
            },
        )
        self.period = period
        self.std_dev = std_dev
        self.validate_parameters()
        self._bb_state: dict[str, dict[str, Any]] = {}

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``std_dev`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.std_dev,
            "std_dev",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _bb_last_window(self, close: pd.Series) -> tuple[float, float, list[float], float, float]:
        """Compute the last-bar SMA/std and window sums from the final window.

        The bands at the last bar depend only on the final ``period`` closes,
        so this is equivalent to a full rolling recompute while avoiding O(n)
        work on repeated same-length calls. Both the cold start and the fast
        path use this helper so repeated calls are bitwise identical.

        Args:
            close: Price series whose final window is inspected.

        Returns:
            Tuple of ``(current_sma, current_std, last_closes, s_sum,
            s_sumsq)`` for the final ``period`` closes.

        Examples:
            >>> import pandas as pd
            >>> strategy = BollingerBandsStrategy(period=3, std_dev=2.0)
            >>> strategy._bb_last_window(pd.Series([1.0, 2.0, 3.0, 4.0]))
            (3.0, 1.0, [2.0, 3.0, 4.0], 9.0, 29.0)
        """
        last_closes = [float(x) for x in close.iloc[-self.period :].tolist()]
        s_sum = float(sum(last_closes))
        s_sumsq = float(sum(x * x for x in last_closes))
        if self.period < 2:
            # A one-bar window has no dispersion (pandas rolling(1).std()
            # is NaN); keep bands NaN so the bar is skipped, matching
            # the full-recompute branch.
            std_val = float("nan")
        else:
            var = (s_sumsq - (s_sum * s_sum) / self.period) / (self.period - 1)
            if var < 0:
                var = 0.0
            std_val = var**0.5
        current_sma = s_sum / self.period
        return current_sma, std_val, last_closes, s_sum, s_sumsq

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Bollinger Band touches.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose price touches
            the lower or upper Bollinger band.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period:
                continue

            close = df["close"]
            n = len(close)
            state = self._bb_state.get(symbol)
            if state is not None and state.get("n") == n:
                # Same-length repeat: recompute the bands from the final window
                # directly. The last bar's bands depend only on the final
                # ``period`` closes, so this matches the cold-start computation
                # while avoiding O(n) work when the same data is replayed.
                current_sma, current_std, last_closes, s_sum, s_sumsq = self._bb_last_window(close)
                current_price = float(close.iloc[-1])
                current_upper = current_sma + (current_std * self.std_dev)
                current_lower = current_sma - (current_std * self.std_dev)
                self._bb_state[symbol] = {
                    "n": n,
                    "last_closes": last_closes,
                    "sum": s_sum,
                    "sumsq": s_sumsq,
                }
            elif state is not None and state.get("n") == n - 1:
                last_closes = state["last_closes"]
                s_sum = state["sum"]
                s_sumsq = state["sumsq"]
                curr_close = float(close.iloc[-1])
                last_closes.append(curr_close)
                s_sum += curr_close
                s_sumsq += curr_close * curr_close
                if len(last_closes) > self.period:
                    old_val = last_closes.pop(0)
                    s_sum -= old_val
                    s_sumsq -= old_val * old_val
                sma_val = s_sum / self.period
                if self.period < 2:
                    # A one-bar window has no dispersion (pandas rolling(1).std()
                    # is NaN); keep bands NaN so the bar is skipped, matching
                    # the full-recompute branch.
                    std_val = float("nan")
                else:
                    var = (s_sumsq - (s_sum * s_sum) / self.period) / (self.period - 1)
                    if var < 0:
                        var = 0.0
                    std_val = var**0.5
                self._bb_state[symbol] = {
                    "n": n,
                    "last_closes": last_closes,
                    "sum": s_sum,
                    "sumsq": s_sumsq,
                }
                current_sma = sma_val
                current_std = std_val
                current_price = curr_close
                upper_band_val = current_sma + (current_std * self.std_dev)
                lower_band_val = current_sma - (current_std * self.std_dev)
                current_upper = upper_band_val
                current_lower = lower_band_val
            else:
                current_sma, current_std, last_closes, s_sum, s_sumsq = self._bb_last_window(close)
                current_price = float(close.iloc[-1])
                current_upper = current_sma + (current_std * self.std_dev)
                current_lower = current_sma - (current_std * self.std_dev)
                self._bb_state[symbol] = {
                    "n": n,
                    "last_closes": last_closes,
                    "sum": s_sum,
                    "sumsq": s_sumsq,
                }
            timestamp = df.index[-1]

            if (
                pd.isna(current_price)
                or pd.isna(current_upper)
                or pd.isna(current_lower)
                or pd.isna(current_sma)
                or current_price == 0
                or current_lower == 0
                or current_upper == 0
            ):
                continue

            # Price at lower band - buy signal
            if current_price <= current_lower * 1.005:  # Small buffer
                strength = min(1.0, (current_lower - current_price) / current_lower + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "sma": current_sma,
                            "signal_type": "lower_band_touch",
                        },
                    )
                )
            # Price at upper band - sell signal
            elif current_price >= current_upper * 0.995:  # Small buffer
                strength = min(1.0, (current_price - current_upper) / current_upper + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "sma": current_sma,
                            "signal_type": "upper_band_touch",
                        },
                    )
                )

        return signals


class BollingerPercentBStrategy(Strategy):
    """Bollinger Bands %B (%B) Strategy.

    The Bollinger Bands %B indicator shows where the close sits relative to
    the Bollinger Bands, computed as ``(close - lower_band) / (upper_band -
    lower_band)``. A value below ``oversold`` means the price is at or below
    the lower band; a value above ``overbought`` means it is at or above the
    upper band. The strategy emits a buy when %B crosses below the oversold
    threshold and a sell when it crosses above the overbought threshold.

    Requires a ``"close"`` column.

    Examples:
        >>> from quant_trading.strategies.examples import BollingerPercentBStrategy
        >>> s = BollingerPercentBStrategy(period=20, std_dev=2.0, oversold=0.2, overbought=0.8)
        >>> s.period, s.std_dev, s.oversold, s.overbought
        (20, 2.0, 0.2, 0.8)
    """

    def __init__(
        self,
        period: int = 20,
        std_dev: float = 2.0,
        oversold: float = 0.2,
        overbought: float = 0.8,
        name: str = "Bollinger_Percent_B",
    ) -> None:
        """Initialize the Bollinger Bands %B strategy.

        Args:
            period: Lookback window for the moving average and standard
                deviation used to build the bands.
            std_dev: Number of standard deviations for the bands.
            oversold: %B threshold below which a buy signal fires.
            overbought: %B threshold above which a sell signal fires.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "std_dev": std_dev,
                "oversold": oversold,
                "overbought": overbought,
            },
        )
        self.period = period
        self.std_dev = std_dev
        self.oversold = oversold
        self.overbought = overbought
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``std_dev`` is non-positive, or if
                ``oversold``/``overbought`` are not ordered thresholds in
                ``[0, 1]``.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.std_dev,
            "std_dev",
            lambda v: v > 0,
            "the value must be positive",
        )
        if not (0.0 <= self.oversold < self.overbought <= 1.0):
            raise ValueError(
                "invalid oversold: the value must be in [0, 1) and below overbought in (0, 1]"
            )

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from %B threshold crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose %B crossed the
            oversold/overbought threshold between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue

            sma = close.rolling(window=self.period).mean()
            std = close.rolling(window=self.period).std()
            upper_band = sma + (std * self.std_dev)
            lower_band = sma - (std * self.std_dev)
            band_width = upper_band - lower_band
            # %B is undefined when the bands collapse; treat those bars as NaN.
            pct_b = (close - lower_band) / band_width.replace(0, np.nan)

            pb_current = pct_b.iloc[-1]
            pb_prev = pct_b.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(pb_current) or pd.isna(pb_prev):
                continue

            # Buy: %B crosses below the oversold threshold.
            if pb_prev >= self.oversold and pb_current < self.oversold:
                strength = (
                    min(1.0, (self.oversold - pb_current) / self.oversold)
                    if self.oversold > 0
                    else 1.0
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "pct_b": float(pb_current),
                            "upper_band": float(upper_band.iloc[-1]),
                            "lower_band": float(lower_band.iloc[-1]),
                            "sma": float(sma.iloc[-1]),
                            "period": self.period,
                            "std_dev": self.std_dev,
                            "oversold": self.oversold,
                            "overbought": self.overbought,
                            "signal_type": "percent_b_oversold",
                        },
                    )
                )
            # Sell: %B crosses above the overbought threshold.
            elif pb_prev <= self.overbought and pb_current > self.overbought:
                strength = (
                    min(1.0, (pb_current - self.overbought) / (1.0 - self.overbought))
                    if self.overbought < 1.0
                    else 1.0
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "pct_b": float(pb_current),
                            "upper_band": float(upper_band.iloc[-1]),
                            "lower_band": float(lower_band.iloc[-1]),
                            "sma": float(sma.iloc[-1]),
                            "period": self.period,
                            "std_dev": self.std_dev,
                            "oversold": self.oversold,
                            "overbought": self.overbought,
                            "signal_type": "percent_b_overbought",
                        },
                    )
                )

        return signals


class SuperTrendStrategy(Strategy):
    """SuperTrend Strategy.

    Trend-following indicator using Average True Range (ATR) for volatility-adjusted
    trailing stops. Generates buy signals when price crosses above the SuperTrend line
    (trend turns bullish) and sell signals when price crosses below (trend turns bearish).

    The SuperTrend line acts as a dynamic support/resistance level that trails price
    based on volatility.

    Examples:
        >>> from quant_trading.strategies.examples import SuperTrendStrategy
        >>> s = SuperTrendStrategy(period=10, multiplier=3.0)
        >>> s.period, s.multiplier
        (10, 3.0)
    """

    def __init__(
        self,
        period: int = 10,
        multiplier: float = 3.0,
        name: str = "SuperTrend",
    ) -> None:
        """Initialize the SuperTrend strategy.

        Args:
            period: Lookback window for Average True Range calculation.
            multiplier: Multiplier applied to ATR for band width.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "multiplier": multiplier,
            },
        )
        self.period = period
        self.multiplier = multiplier
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``multiplier`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.multiplier,
            "multiplier",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_atr(self, df: pd.DataFrame, period: int) -> pd.Series:
        """Calculate Average True Range (ATR).

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"``, and
                ``"close"`` columns.
            period: Lookback window for ATR calculation.

        Returns:
            Series of ATR values aligned with ``df`` index.

        """
        high = df["high"]
        low = df["low"]
        close = df["close"]

        # True Range = max(high - low, |high - prev_close|, |low - prev_close|)
        prev_close = close.shift(1)
        tr1 = high - low
        tr2 = (high - prev_close).abs()
        tr3 = (low - prev_close).abs()
        true_range = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

        # ATR is the rolling average of True Range
        atr = true_range.rolling(window=period).mean()
        return atr

    def _calculate_supertrend(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        """Calculate SuperTrend indicator.

        Returns:
            Tuple of (supertrend_line, trend_direction) where trend_direction is
            1 for bullish (supertrend is support), -1 for bearish (supertrend is resistance).

        """
        df = df[~df.index.duplicated(keep="last")]
        atr = self._calculate_atr(df, self.period)
        hl2 = (df["high"] + df["low"]) / 2

        basic_upper = hl2 + self.multiplier * atr
        basic_lower = hl2 - self.multiplier * atr

        upper = basic_upper.to_numpy(dtype=float, copy=False)
        lower = basic_lower.to_numpy(dtype=float, copy=False)
        close = df["close"].to_numpy(dtype=float, copy=False)
        count = len(df)

        final_upper = upper.copy()
        final_lower = lower.copy()
        supertrend = np.full(count, np.nan, dtype=float)
        trend = np.full(count, -1, dtype=float)

        # Find first valid index (where ATR is not NaN)
        valid_idx = atr.first_valid_index()
        if valid_idx is None:
            # No valid ATR values, return all NaN
            trend_series = pd.Series(index=df.index, dtype=int)
            trend_series.iloc[:] = trend
            return pd.Series(supertrend, index=df.index), trend_series

        start_i = df.index.get_loc(valid_idx)
        assert isinstance(start_i, int)

        # Initialize at start_i
        final_upper[start_i] = upper[start_i]
        final_lower[start_i] = lower[start_i]
        supertrend[start_i] = final_upper[start_i]
        trend[start_i] = -1  # Start bearish

        # Calculate for remaining rows
        for i in range(start_i + 1, count):
            prev_close = close[i - 1]
            prev_final_upper = final_upper[i - 1]
            prev_final_lower = final_lower[i - 1]
            prev_trend = trend[i - 1]

            # Final upper band
            if upper[i] < prev_final_upper or prev_close > prev_final_upper:
                final_upper[i] = upper[i]
            else:
                final_upper[i] = prev_final_upper

            # Final lower band
            if lower[i] > prev_final_lower or prev_close < prev_final_lower:
                final_lower[i] = lower[i]
            else:
                final_lower[i] = prev_final_lower

            # Determine trend and supertrend value
            if prev_trend == -1 and close[i] > prev_final_upper:
                # Trend change: bearish to bullish
                trend[i] = 1
                supertrend[i] = final_lower[i]
            elif prev_trend == 1 and close[i] < prev_final_lower:
                # Trend change: bullish to bearish
                trend[i] = -1
                supertrend[i] = final_upper[i]
            elif prev_trend == 1:
                # Continue bullish
                trend[i] = 1
                supertrend[i] = final_lower[i]
            else:
                # Continue bearish
                trend[i] = -1
                supertrend[i] = final_upper[i]

        trend_series = pd.Series(index=df.index, dtype=int)
        trend_series.iloc[:] = trend
        return pd.Series(supertrend, index=df.index), trend_series

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from SuperTrend trend reversals.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"close"``, ``"high"``, and ``"low"`` columns indexed by
                timestamp.

        Returns:
            List of :class:`Signal` objects representing trend reversals.

        """
        signals = []

        for symbol, df in data.items():
            df = df[~df.index.duplicated(keep="last")]
            min_required = self.period + 2
            if len(df) < min_required:
                continue

            supertrend, trend = self._calculate_supertrend(df)

            current_price = df["close"].iloc[-1]
            current_supertrend = supertrend.iloc[-1]
            current_trend = trend.iloc[-1]
            prev_trend = trend.iloc[-2]
            timestamp = df.index[-1]

            if (
                pd.isna(current_price)
                or pd.isna(current_supertrend)
                or pd.isna(current_trend)
                or pd.isna(prev_trend)
                or current_price == 0
            ):
                continue

            # Trend change detection
            if prev_trend == -1 and current_trend == 1:
                # Bullish reversal - buy signal
                strength = min(1.0, (current_price - current_supertrend) / current_price * 20 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "supertrend": current_supertrend,
                            "trend": "bullish",
                            "signal_type": "trend_reversal_bullish",
                        },
                    )
                )
            elif prev_trend == 1 and current_trend == -1:
                # Bearish reversal - sell signal
                strength = min(1.0, (current_supertrend - current_price) / current_price * 20 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "supertrend": current_supertrend,
                            "trend": "bearish",
                            "signal_type": "trend_reversal_bearish",
                        },
                    )
                )

        return signals


class MACDStrategy(Strategy):
    """MACD (Moving Average Convergence Divergence) Strategy.

    Generates buy signals when the MACD line crosses above the signal line
    (bullish crossover), and sell signals when the MACD line crosses below the
    signal line (bearish crossover). Optionally also reacts to the MACD line
    crossing the zero axis.

    Examples:
        >>> from quant_trading.strategies.examples import MACDStrategy
        >>> s = MACDStrategy(fast_period=12, slow_period=26, signal_period=9)
        >>> s.fast_period, s.slow_period, s.signal_period
        (12, 26, 9)
    """

    def __init__(
        self,
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
        use_zero_line: bool = False,
        name: str = "MACD",
    ) -> None:
        """Initialize the MACD strategy.

        Args:
            fast_period: Lookback window for the fast EMA.
            slow_period: Lookback window for the slow EMA; must exceed ``fast_period``.
            signal_period: Lookback window for the signal line EMA.
            use_zero_line: If ``True``, also emit signals on MACD zero-axis crossovers.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
                "signal_period": signal_period,
                "use_zero_line": use_zero_line,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.signal_period = signal_period
        self.use_zero_line = use_zero_line
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period``, ``slow_period``, or ``signal_period``
                is non-positive, or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _ema(self, close: pd.Series, period: int) -> pd.Series:
        """Calculate an Exponential Moving Average.

        Args:
            close: Series of close prices.
            period: Lookback window for the EMA.

        Returns:
            Series of EMA values aligned with ``close``.

        """
        return close.ewm(span=period, adjust=False).mean()

    def _calculate_macd(self, close: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Calculate the MACD line, signal line, and histogram.

        Args:
            close: Series of close prices.

        Returns:
            Tuple of (macd_line, signal_line, histogram).

        """
        fast_ema = self._ema(close, self.fast_period)
        slow_ema = self._ema(close, self.slow_period)
        macd_line = fast_ema - slow_ema
        signal_line = self._ema(macd_line, self.signal_period)
        histogram = macd_line - signal_line
        return macd_line, signal_line, histogram

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from MACD line and zero-axis crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose MACD line crosses
            the signal line (or, when ``use_zero_line`` is set, the zero axis).

        """
        signals = []

        for symbol, df in data.items():
            # Need enough data for the slow EMA plus signal smoothing
            min_required = self.slow_period + self.signal_period + 2
            if len(df) < min_required:
                continue

            close = df["close"]
            macd_line, signal_line, histogram = self._calculate_macd(close)

            macd_current = macd_line.iloc[-1]
            macd_prev = macd_line.iloc[-2]
            signal_current = signal_line.iloc[-1]
            signal_prev = signal_line.iloc[-2]
            hist_current = histogram.iloc[-1]

            current_price = close.iloc[-1]
            timestamp = df.index[-1]

            if (
                pd.isna(macd_current)
                or pd.isna(macd_prev)
                or pd.isna(signal_current)
                or pd.isna(signal_prev)
                or pd.isna(hist_current)
                or pd.isna(current_price)
                or current_price == 0
            ):
                continue

            # Bullish crossover: MACD line crosses above signal line
            if macd_prev <= signal_prev and macd_current > signal_current:
                strength = (
                    min(1.0, abs(macd_current - signal_current) / abs(signal_current) + 0.5)
                    if signal_current != 0
                    else 0.5
                )
                metadata = {
                    "macd": macd_current,
                    "signal": signal_current,
                    "histogram": hist_current,
                    "crossover_type": "bullish",
                }
                if self.use_zero_line and macd_current > 0:
                    metadata["zero_line"] = "above"
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata=metadata,
                    )
                )
            # Bearish crossover: MACD line crosses below signal line
            elif macd_prev >= signal_prev and macd_current < signal_current:
                strength = (
                    min(1.0, abs(signal_current - macd_current) / abs(signal_current) + 0.5)
                    if signal_current != 0
                    else 0.5
                )
                metadata = {
                    "macd": macd_current,
                    "signal": signal_current,
                    "histogram": hist_current,
                    "crossover_type": "bearish",
                }
                if self.use_zero_line and macd_current < 0:
                    metadata["zero_line"] = "below"
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata=metadata,
                    )
                )
            # Optional zero-line crossover when no signal-line crossover occurred
            elif self.use_zero_line:
                if macd_prev <= 0 and macd_current > 0:
                    # Strength based on MACD magnitude relative to signal line
                    ref = abs(signal_current) if signal_current != 0 else abs(macd_current)
                    strength = (
                        min(1.0, abs(macd_current) / ref * 0.5 + 0.3) if ref > 0 else 0.5
                    )  # pragma: no cover
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "macd": macd_current,
                                "signal": signal_current,
                                "histogram": hist_current,
                                "crossover_type": "zero_line_bullish",
                            },
                        )
                    )
                elif macd_prev >= 0 and macd_current < 0:
                    ref = abs(signal_current) if signal_current != 0 else abs(macd_current)
                    strength = (
                        min(1.0, abs(macd_current) / ref * 0.5 + 0.3) if ref > 0 else 0.5
                    )  # pragma: no cover
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "macd": macd_current,
                                "signal": signal_current,
                                "histogram": hist_current,
                                "crossover_type": "zero_line_bearish",
                            },
                        )
                    )
                else:  # pragma: no cover
                    pass
            else:  # pragma: no cover
                pass

        return signals


class MACDHistogramStrategy(Strategy):
    """MACD Histogram Strategy.

    The MACD histogram is the difference between the MACD line and its signal
    line::

        macd = EMA(close, fast) - EMA(close, slow)
        signal = EMA(macd, signal_period)
        histogram = macd - signal

    The histogram measures the momentum of the MACD line: it is positive when
    the MACD line is above its signal (bullish momentum) and negative when it is
    below (bearish momentum). The strategy is a momentum/reversal play on the
    histogram crossing the zero axis: it buys when the histogram crosses above
    zero (momentum turning bullish) and sells when it crosses below zero
    (momentum turning bearish). Only the crossover between the last two bars
    emits a signal, so a histogram that lingers on one side of zero does not
    repeat.

    Requires a ``"close"`` column.

    Examples:
        >>> from quant_trading.strategies.examples import MACDHistogramStrategy
        >>> s = MACDHistogramStrategy(fast_period=12, slow_period=26, signal_period=9)
        >>> s.fast_period, s.slow_period, s.signal_period
        (12, 26, 9)
    """

    def __init__(
        self,
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
        name: str = "MACD_Histogram",
    ) -> None:
        """Initialize the MACD Histogram strategy.

        Args:
            fast_period: Lookback window for the fast EMA.
            slow_period: Lookback window for the slow EMA; must exceed ``fast_period``.
            signal_period: Lookback window for the signal line EMA.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
                "signal_period": signal_period,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.signal_period = signal_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period``, ``slow_period``, or ``signal_period``
                is non-positive, or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _ema(self, close: pd.Series, period: int) -> pd.Series:
        """Calculate an Exponential Moving Average.

        Args:
            close: Series of close prices.
            period: Lookback window for the EMA.

        Returns:
            Series of EMA values aligned with ``close``.

        """
        return close.ewm(span=period, adjust=False).mean()

    def _calculate_histogram(self, close: pd.Series) -> pd.Series:
        """Calculate the MACD histogram (MACD line minus signal line).

        Args:
            close: Series of close prices.

        Returns:
            Series of histogram values aligned with ``close``.

        """
        fast_ema = self._ema(close, self.fast_period)
        slow_ema = self._ema(close, self.slow_period)
        macd_line = fast_ema - slow_ema
        signal_line = self._ema(macd_line, self.signal_period)
        return macd_line - signal_line

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from MACD histogram zero-axis crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose MACD histogram
            crosses above zero (buy) or below zero (sell) between the last two
            bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            # Need enough data for the slow EMA plus signal smoothing.
            min_required = self.slow_period + self.signal_period + 2
            if len(df) < min_required:
                continue
            if "close" not in df.columns:
                continue

            close = pd.to_numeric(df["close"], errors="coerce")
            histogram = self._calculate_histogram(close)

            hist_current = float(histogram.iloc[-1])
            hist_prev = float(histogram.iloc[-2])
            current_price = float(close.iloc[-1])
            if pd.isna(hist_current) or pd.isna(hist_prev) or pd.isna(current_price):
                continue
            if current_price == 0:
                continue

            timestamp = df.index[-1]

            # Bullish: histogram crosses above zero (momentum turning bullish).
            if hist_prev <= 0.0 and hist_current > 0.0:
                denom = abs(hist_prev) + abs(hist_current)
                strength = min(1.0, abs(hist_current) / denom + 0.5) if denom > 0 else 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "histogram": hist_current,
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_period": self.signal_period,
                            "signal_type": "histogram_zero_bullish",
                        },
                    )
                )
            # Bearish: histogram crosses below zero (momentum turning bearish).
            elif hist_prev >= 0.0 and hist_current < 0.0:
                denom = abs(hist_prev) + abs(hist_current)
                strength = min(1.0, abs(hist_current) / denom + 0.5) if denom > 0 else 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "histogram": hist_current,
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_period": self.signal_period,
                            "signal_type": "histogram_zero_bearish",
                        },
                    )
                )

        return signals


class DonchianChannelStrategy(Strategy):
    """Donchian Channel Breakout Strategy.

    Generates buy signals when price breaks above the upper channel (highest high
    over the lookback period), and sell signals when price breaks below the lower
    channel (lowest low over the lookback period).

    The Donchian Channel consists of three lines:
    - Upper Band: Highest high over N periods
    - Lower Band: Lowest low over N periods
    - Middle Band: Average of upper and lower bands

    This is a classic trend-following breakout strategy.

    Examples:
        >>> from quant_trading.strategies.examples import DonchianChannelStrategy
        >>> s = DonchianChannelStrategy(period=20, exit_period=10)
        >>> s.period, s.exit_period
        (20, 10)
    """

    def __init__(
        self,
        period: int = 20,
        exit_period: int | None = None,
        name: str = "Donchian_Channel",
    ) -> None:
        """Initialize the Donchian Channel breakout strategy.

        Args:
            period: Lookback window for the entry Donchian channels.
            exit_period: Optional separate lookback window for the exit
                channels. When ``None``, defaults to ``period``.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "exit_period": exit_period,
            },
        )
        self.period = period
        # Use separate exit period for tighter exits (classic turtle trading uses shorter exit)
        self.exit_period = exit_period if exit_period is not None else period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``exit_period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.exit_period = _validate_int_init_param(
            self.exit_period,
            "exit_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate breakout and exit signals from Donchian Channel levels.

        Entry signals fire when price breaks above the upper channel (buy) or
        below the lower channel (sell). Exit signals fire for existing long or
        short positions when price crosses the middle band or the exit
        channel boundary.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"``, and ``"close"`` columns indexed by
                timestamp.

        Returns:
            List of :class:`Signal` objects for breakout and exit events.

        """
        signals = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]

            # Calculate Donchian Channels (shifted by one bar so breakouts
            # are measured against prior bars; including the current bar
            # would make close > upper_band impossible since high >= close)
            upper_band = high.rolling(window=self.period).max().shift(1)
            lower_band = low.rolling(window=self.period).min().shift(1)
            middle_band = (upper_band + lower_band) / 2

            # Exit channels (shorter period for tighter exits)
            exit_upper = high.rolling(window=self.exit_period).max().shift(1)
            exit_lower = low.rolling(window=self.exit_period).min().shift(1)

            current_price = close.iloc[-1]
            current_upper = upper_band.iloc[-1]
            current_lower = lower_band.iloc[-1]
            current_middle = middle_band.iloc[-1]
            current_exit_upper = exit_upper.iloc[-1]
            current_exit_lower = exit_lower.iloc[-1]

            prev_price = close.iloc[-2]
            prev_upper = upper_band.iloc[-2]
            prev_lower = lower_band.iloc[-2]
            prev_middle = middle_band.iloc[-2]
            prev_exit_upper = exit_upper.iloc[-2]
            prev_exit_lower = exit_lower.iloc[-2]

            timestamp = df.index[-1]

            # Skip if any required values are NaN or zero (avoid division by zero)
            if (
                pd.isna(current_price)
                or pd.isna(current_upper)
                or pd.isna(current_lower)
                or pd.isna(current_middle)
                or pd.isna(current_exit_upper)
                or pd.isna(current_exit_lower)
                or pd.isna(prev_price)
                or pd.isna(prev_upper)
                or pd.isna(prev_lower)
                or pd.isna(prev_middle)
                or pd.isna(prev_exit_upper)
                or pd.isna(prev_exit_lower)
                or current_upper == 0
                or current_lower == 0
                or current_middle == 0
                or current_exit_upper == 0
                or current_exit_lower == 0
            ):
                continue

            # Check current position for this symbol
            position = self.positions.get(symbol)
            is_long = position is not None and position.quantity > 0
            is_short = position is not None and position.quantity < 0

            # Entry signals: breakout above upper band / below lower band
            if prev_price <= prev_upper and current_price > current_upper:
                # Bullish breakout - buy signal
                strength = min(1.0, (current_price - current_upper) / current_upper * 10 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "middle_band": current_middle,
                            "exit_upper": current_exit_upper,
                            "exit_lower": current_exit_lower,
                            "signal_type": "upper_breakout",
                        },
                    )
                )
            elif prev_price >= prev_lower and current_price < current_lower:
                # Bearish breakdown - sell signal
                strength = min(1.0, (current_lower - current_price) / current_lower * 10 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "middle_band": current_middle,
                            "exit_upper": current_exit_upper,
                            "exit_lower": current_exit_lower,
                            "signal_type": "lower_breakdown",
                        },
                    )
                )

            # Exit signals for long positions
            if is_long:
                # Exit 1: Price crosses below middle band (mean reversion)
                if prev_price >= prev_middle and current_price < current_middle:
                    strength = min(
                        1.0, (current_middle - current_price) / current_middle * 10 + 0.5
                    )
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "upper_band": current_upper,
                                "lower_band": current_lower,
                                "middle_band": current_middle,
                                "exit_upper": current_exit_upper,
                                "exit_lower": current_exit_lower,
                                "signal_type": "middle_band_exit_long",
                            },
                        )
                    )
                # Exit 2: Price breaks below exit lower band (trend-following exit)
                elif prev_price >= prev_exit_lower and current_price < current_exit_lower:
                    strength = min(
                        1.0, (current_exit_lower - current_price) / current_exit_lower * 10 + 0.5
                    )
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "upper_band": current_upper,
                                "lower_band": current_lower,
                                "middle_band": current_middle,
                                "exit_upper": current_exit_upper,
                                "exit_lower": current_exit_lower,
                                "signal_type": "exit_channel_breakdown",
                            },
                        )
                    )

            # Exit signals for short positions
            elif is_short:
                # Exit 1: Price crosses above middle band (mean reversion)
                if prev_price <= prev_middle and current_price > current_middle:
                    strength = min(
                        1.0, (current_price - current_middle) / current_middle * 10 + 0.5
                    )
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "upper_band": current_upper,
                                "lower_band": current_lower,
                                "middle_band": current_middle,
                                "exit_upper": current_exit_upper,
                                "exit_lower": current_exit_lower,
                                "signal_type": "middle_band_exit_short",
                            },
                        )
                    )
                # Exit 2: Price breaks above exit upper band (trend-following exit)
                elif prev_price <= prev_exit_upper and current_price > current_exit_upper:
                    strength = min(
                        1.0, (current_price - current_exit_upper) / current_exit_upper * 10 + 0.5
                    )
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "upper_band": current_upper,
                                "lower_band": current_lower,
                                "middle_band": current_middle,
                                "exit_upper": current_exit_upper,
                                "exit_lower": current_exit_lower,
                                "signal_type": "exit_channel_breakout",
                            },
                        )
                    )

        return signals


class AroonStrategy(Strategy):
    """Aroon Trend Strategy.

    The Aroon indicator consists of two lines:
    - Aroon Up: Measures how many periods since the highest high occurred (in the lookback period)
    - Aroon Down: Measures how many periods since the lowest low occurred (in the lookback period)

    Aroon Up = ((period - periods since highest high) / period) * 100
    Aroon Down = ((period - periods since lowest low) / period) * 100

    Trading signals:
    - When Aroon Up crosses above Aroon Down: potential uptrend (buy signal)
    - When Aroon Down crosses above Aroon Up: potential downtrend (sell signal)
    - Extreme values (>70) indicate strong trends
    - Values near 0 indicate weak trends or consolidation

    Examples:
        >>> from quant_trading.strategies.examples import AroonStrategy
        >>> s = AroonStrategy(period=25)
        >>> s.period
        25
    """

    def __init__(
        self,
        period: int = 25,
        name: str = "Aroon",
    ) -> None:
        """Initialize the Aroon strategy.

        Args:
            period: Number of periods for Aroon calculation. Defaults to 25.
            name: Strategy name. Defaults to "Aroon".

        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any parameter is invalid.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_aroon(self, high: pd.Series, low: pd.Series) -> tuple[pd.Series, pd.Series]:
        """Calculate Aroon Up and Aroon Down indicators.

        Returns:
            Tuple of (aroon_up, aroon_down) where:
            - aroon_up: ((period - periods since highest high) / period) * 100
            - aroon_down: ((period - periods since lowest low) / period) * 100

        The number of periods since the last occurrence of the window's max/min
        is computed vectorized with a sliding-window view over the reversed
        window (``argmax``/``argmin`` from the end), which yields the most
        recent occurrence on ties and matches the previous
        ``rolling().apply`` semantics, including NaN propagation.
        """
        period = self.period

        def periods_since(arr: np.ndarray, use_min: bool) -> np.ndarray:
            n = arr.shape[0]
            out = np.full(n, np.nan, dtype=np.float64)
            if n < period:
                return out
            view = sliding_window_view(arr, period)
            rev = view[:, ::-1]
            pos = np.argmin(rev, axis=1) if use_min else np.argmax(rev, axis=1)
            has_nan = sliding_window_view(np.isnan(arr), period).sum(axis=1) > 0
            pos = np.where(has_nan, np.nan, pos)
            out[period - 1 :] = pos
            return out

        high_arr = np.asarray(high, dtype=np.float64)
        low_arr = np.asarray(low, dtype=np.float64)
        periods_since_high = periods_since(high_arr, use_min=False)
        periods_since_low = periods_since(low_arr, use_min=True)

        aroon_up = ((period - periods_since_high) / period) * 100.0
        aroon_down = ((period - periods_since_low) / period) * 100.0
        return pd.Series(aroon_up, index=high.index), pd.Series(aroon_down, index=low.index)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals based on Aroon indicator crossovers.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]

            # Calculate Aroon indicators
            aroon_up, aroon_down = self._calculate_aroon(high, low)

            current_aroon_up = aroon_up.iloc[-1]
            current_aroon_down = aroon_down.iloc[-1]
            prev_aroon_up = aroon_up.iloc[-2]
            prev_aroon_down = aroon_down.iloc[-2]
            current_price = close.iloc[-1]
            timestamp = df.index[-1]

            # Skip if any values are NaN (insufficient data for calculation)
            if (
                pd.isna(current_aroon_up)
                or pd.isna(current_aroon_down)
                or pd.isna(prev_aroon_up)
                or pd.isna(prev_aroon_down)
            ):
                continue

            # Aroon Up crosses above Aroon Down - bullish signal (buy)
            if prev_aroon_up <= prev_aroon_down and current_aroon_up > current_aroon_down:
                # Strength based on how strong the crossover is and the Aroon Up value
                strength = min(1.0, (current_aroon_up - current_aroon_down) / 100 * 2 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "aroon_up": current_aroon_up,
                            "aroon_down": current_aroon_down,
                            "crossover_type": "bullish",
                        },
                    )
                )
            # Aroon Down crosses above Aroon Up - bearish signal (sell)
            elif prev_aroon_down <= prev_aroon_up and current_aroon_down > current_aroon_up:
                # Strength based on how strong the crossover is and the Aroon Down value
                strength = min(1.0, (current_aroon_down - current_aroon_up) / 100 * 2 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "aroon_up": current_aroon_up,
                            "aroon_down": current_aroon_down,
                            "crossover_type": "bearish",
                        },
                    )
                )

        return signals


class KeltnerChannelStrategy(Strategy):
    """Keltner Channel Strategy.

    The Keltner Channel is a volatility-based envelope set above and below an
    exponential moving average (EMA). The channels are typically set at a
    multiple of the Average True Range (ATR) above and below the EMA.

    Trading signals:
    - Buy when price closes above the upper channel (breakout)
    - Sell when price closes below the lower channel (breakdown)
    - Optional: Buy when price crosses above the middle EMA (trend change)
    - Optional: Sell when price crosses below the middle EMA (trend change)

    Examples:
        >>> from quant_trading.strategies.examples import KeltnerChannelStrategy
        >>> s = KeltnerChannelStrategy(ema_period=20, atr_period=10, multiplier=2.0)
        >>> s.ema_period, s.atr_period, s.multiplier
        (20, 10, 2.0)
    """

    def __init__(
        self,
        ema_period: int = 20,
        atr_period: int = 10,
        multiplier: float = 2.0,
        use_middle_cross: bool = False,
        name: str = "Keltner_Channel",
    ) -> None:
        """Initialize the Keltner Channel strategy.

        Args:
            ema_period: Period for EMA calculation. Defaults to 20.
            atr_period: Period for ATR calculation. Defaults to 10.
            multiplier: ATR multiplier for channel width. Defaults to 2.0.
            use_middle_cross: Whether to use middle EMA crossovers for signals.
                Defaults to False.
            name: Strategy name. Defaults to "Keltner_Channel".

        """
        super().__init__(
            name,
            {
                "ema_period": ema_period,
                "atr_period": atr_period,
                "multiplier": multiplier,
                "use_middle_cross": use_middle_cross,
            },
        )
        self.ema_period = ema_period
        self.atr_period = atr_period
        self.multiplier = multiplier
        self.use_middle_cross = use_middle_cross
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any parameter is invalid.

        """
        self.ema_period = _validate_int_init_param(
            self.ema_period,
            "ema_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.atr_period = _validate_int_init_param(
            self.atr_period,
            "atr_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.multiplier,
            "multiplier",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _ema(self, close: pd.Series, period: int) -> pd.Series:
        """Calculate Exponential Moving Average.

        Args:
            close: Closing price series.
            period: EMA period.

        Returns:
            EMA series.

        """
        return close.ewm(span=period, adjust=False).mean()

    def _atr(self, df: pd.DataFrame, period: int) -> pd.Series:
        """Calculate Average True Range (ATR).

        Args:
            df: OHLC DataFrame.
            period: ATR period.

        Returns:
            ATR series.

        """
        high = df["high"]
        low = df["low"]
        close = df["close"]

        # True Range = max(high - low, |high - prev_close|, |low - prev_close|)
        prev_close = close.shift(1)
        tr1 = high - low
        tr2 = (high - prev_close).abs()
        tr3 = (low - prev_close).abs()
        true_range = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

        # ATR is the rolling average of True Range
        atr = true_range.rolling(window=period).mean()
        return atr

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals based on Keltner Channel.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            # Need enough data for EMA and ATR calculations
            min_required = max(self.ema_period, self.atr_period) + 1
            if len(df) < min_required:
                continue

            close = df["close"]

            # Calculate EMA (middle line)
            ema = self._ema(close, self.ema_period)

            # Calculate ATR
            atr = self._atr(df, self.atr_period)

            # Calculate upper and lower channels
            upper_channel = ema + (self.multiplier * atr)
            lower_channel = ema - (self.multiplier * atr)

            current_price = close.iloc[-1]
            current_ema = ema.iloc[-1]
            current_upper = upper_channel.iloc[-1]
            current_lower = lower_channel.iloc[-1]
            prev_price = close.iloc[-2]
            prev_ema = ema.iloc[-2]
            prev_upper = upper_channel.iloc[-2]
            prev_lower = lower_channel.iloc[-2]
            timestamp = df.index[-1]

            # Skip if any required values are NaN or zero (avoid division by zero)
            if (
                pd.isna(current_price)
                or pd.isna(current_ema)
                or pd.isna(current_upper)
                or pd.isna(current_lower)
                or pd.isna(prev_price)
                or pd.isna(prev_ema)
                or pd.isna(prev_upper)
                or pd.isna(prev_lower)
                or current_ema == 0
                or current_upper == 0
                or current_lower == 0
            ):
                continue

            # Channel breakout signals
            if prev_price <= prev_upper and current_price > current_upper:
                # Buy signal: price broke above upper channel
                strength = min(1.0, (current_price - current_upper) / current_upper * 10 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ema": current_ema,
                            "upper_channel": current_upper,
                            "lower_channel": current_lower,
                            "atr": atr.iloc[-1],
                            "signal_type": "upper_breakout",
                        },
                    )
                )
            elif prev_price >= prev_lower and current_price < current_lower:
                # Sell signal: price broke below lower channel
                strength = min(1.0, (current_lower - current_price) / current_lower * 10 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ema": current_ema,
                            "upper_channel": current_upper,
                            "lower_channel": current_lower,
                            "atr": atr.iloc[-1],
                            "signal_type": "lower_breakout",
                        },
                    )
                )

            # Optional middle line crossover signals
            if self.use_middle_cross:
                if prev_price <= prev_ema and current_price > current_ema:
                    # Buy signal: price crossed above EMA
                    strength = min(1.0, (current_price - current_ema) / current_ema * 10 + 0.5)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "ema": current_ema,
                                "upper_channel": current_upper,
                                "lower_channel": current_lower,
                                "atr": atr.iloc[-1],
                                "signal_type": "middle_cross_up",
                            },
                        )
                    )
                elif prev_price >= prev_ema and current_price < current_ema:
                    # Sell signal: price crossed below EMA
                    strength = min(1.0, (current_ema - current_price) / current_ema * 10 + 0.5)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "ema": current_ema,
                                "upper_channel": current_upper,
                                "lower_channel": current_lower,
                                "atr": atr.iloc[-1],
                                "signal_type": "middle_cross_down",
                            },
                        )
                    )

        return signals


class StochasticOscillatorStrategy(Strategy):
    """Stochastic Oscillator Strategy.

    The Stochastic Oscillator compares a security's closing price to its price
    range over a given period. It consists of two lines:
    - %K (Fast Stochastic): The raw stochastic value
    - %D (Slow Stochastic): A moving average of %K (typically 3-period SMA)

    Trading signals:
    - Buy when %K crosses above %D in oversold territory (< 20)
    - Sell when %K crosses below %D in overbought territory (> 80)
    - Optional: Buy/sell on %K crossing the 50 level (mid-line)

    Examples:
        >>> from quant_trading.strategies.examples import StochasticOscillatorStrategy
        >>> s = StochasticOscillatorStrategy(k_period=14, d_period=3, oversold=20, overbought=80)
        >>> s.k_period, s.d_period, s.oversold, s.overbought
        (14, 3, 20, 80)
    """

    def __init__(
        self,
        k_period: int = 14,
        d_period: int = 3,
        oversold: float = 20,
        overbought: float = 80,
        use_midline: bool = False,
        name: str = "Stochastic_Oscillator",
    ) -> None:
        """Initialize the Stochastic Oscillator strategy.

        Args:
            k_period: Period for %K calculation. Defaults to 14.
            d_period: Period for %D (SMA of %K). Defaults to 3.
            oversold: Oversold threshold. Defaults to 20.
            overbought: Overbought threshold. Defaults to 80.
            use_midline: Whether to use midline crossovers. Defaults to False.
            name: Strategy name. Defaults to "Stochastic_Oscillator".

        """
        super().__init__(
            name,
            {
                "k_period": k_period,
                "d_period": d_period,
                "oversold": oversold,
                "overbought": overbought,
                "use_midline": use_midline,
            },
        )
        self.k_period = k_period
        self.d_period = d_period
        self.oversold = oversold
        self.overbought = overbought
        self.use_midline = use_midline
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any parameter is invalid.

        """
        self.k_period = _validate_int_init_param(
            self.k_period,
            "k_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.d_period = _validate_int_init_param(
            self.d_period,
            "d_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.oversold,
            "oversold",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        _validate_init_param(
            self.overbought,
            "overbought",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        if self.oversold >= self.overbought:
            raise ValueError("invalid oversold: the value must be less than overbought")

    def _calculate_stochastic(
        self, high: pd.Series, low: pd.Series, close: pd.Series
    ) -> tuple[pd.Series, pd.Series]:
        """Calculate %K and %D lines of the Stochastic Oscillator.

        Returns:
            Tuple of (k_percent, d_percent) where:
            - k_percent: Fast %K = 100 * (close - lowest low) / (highest high - lowest low)
            - d_percent: Slow %D = SMA of %K over d_period

        """
        lowest_low = low.rolling(window=self.k_period).min()
        highest_high = high.rolling(window=self.k_period).max()

        # %K calculation
        k_percent = 100 * (close - lowest_low) / (highest_high - lowest_low)

        # %D calculation (SMA of %K)
        d_percent = k_percent.rolling(window=self.d_period).mean()

        return k_percent, d_percent

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals based on Stochastic Oscillator.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals = []

        for symbol, df in data.items():
            min_required = self.k_period + self.d_period + 1
            if len(df) < min_required:
                continue

            if not {"high", "low", "close"}.issubset(df.columns):
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]

            # Calculate Stochastic Oscillator
            k_percent, d_percent = self._calculate_stochastic(high, low, close)

            current_k = k_percent.iloc[-1]
            current_d = d_percent.iloc[-1]
            prev_k = k_percent.iloc[-2]
            prev_d = d_percent.iloc[-2]
            current_price = close.iloc[-1]
            timestamp = df.index[-1]

            # Skip if any values are NaN
            if pd.isna(current_k) or pd.isna(current_d) or pd.isna(prev_k) or pd.isna(prev_d):
                continue

            # Bullish crossover in oversold territory: %K crosses above %D when both are oversold
            if prev_k <= prev_d and current_k > current_d and current_k < self.oversold:
                strength = min(1.0, (self.oversold - current_k) / self.oversold + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "k_percent": current_k,
                            "d_percent": current_d,
                            "signal_type": "oversold_crossover",
                        },
                    )
                )
            # Bearish crossover in overbought territory: %K crosses below %D when both are overbought
            elif prev_k >= prev_d and current_k < current_d and current_k > self.overbought:
                strength = min(1.0, (current_k - self.overbought) / (100 - self.overbought) + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "k_percent": current_k,
                            "d_percent": current_d,
                            "signal_type": "overbought_crossover",
                        },
                    )
                )
            # Optional midline crossover signals
            elif self.use_midline:
                # Buy when %K crosses above 50
                if prev_k <= 50 and current_k > 50:
                    strength = min(1.0, abs(current_k - 50) / 50 * 0.5 + 0.3)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "k_percent": current_k,
                                "d_percent": current_d,
                                "signal_type": "midline_cross_up",
                            },
                        )
                    )
                # Sell when %K crosses below 50
                elif prev_k >= 50 and current_k < 50:
                    strength = min(1.0, abs(50 - current_k) / 50 * 0.5 + 0.3)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "k_percent": current_k,
                                "d_percent": current_d,
                                "signal_type": "midline_cross_down",
                            },
                        )
                    )

        return signals


class IchimokuCloudStrategy(Strategy):
    """Ichimoku Cloud Strategy.

    The Ichimoku Cloud (Ichimoku Kinko Hyo) is a collection of technical indicators
    that show support and resistance levels, momentum, and trend direction.
    It consists of five lines:
    1. Tenkan-sen (Conversion Line): (Highest High + Lowest Low) / 2 for the last 9 periods
    2. Kijun-sen (Base Line): (Highest High + Lowest Low) / 2 for the last 26 periods
    3. Senkou Span A (Leading Span A): (Tenkan-sen + Kijun-sen) / 2, plotted 26 periods ahead
    4. Senkou Span B (Leading Span B): (Highest High + Lowest Low) / 2 for the last 52 periods, plotted 26 periods ahead
    5. Chikou Span (Lagging Span): Close price plotted 26 periods behind

    Trading signals:
    - Buy when Tenkan-sen crosses above Kijun-sen and price is above the cloud
    - Sell when Tenkan-sen crosses below Kijun-sen and price is below the cloud

    Examples:
        >>> from quant_trading.strategies.examples import IchimokuCloudStrategy
        >>> s = IchimokuCloudStrategy(tenkan_period=9, kijun_period=26, senkou_b_period=52)
        >>> s.tenkan_period, s.kijun_period, s.senkou_b_period
        (9, 26, 52)
    """

    def __init__(
        self,
        tenkan_period: int = 9,
        kijun_period: int = 26,
        senkou_b_period: int = 52,
        name: str = "Ichimoku_Cloud",
    ) -> None:
        """Initialize the Ichimoku Cloud strategy.

        Args:
            tenkan_period: Period for Tenkan-sen. Defaults to 9.
            kijun_period: Period for Kijun-sen. Defaults to 26.
            senkou_b_period: Period for Senkou Span B. Defaults to 52.
            name: Strategy name. Defaults to "Ichimoku_Cloud".

        """
        super().__init__(
            name,
            {
                "tenkan_period": tenkan_period,
                "kijun_period": kijun_period,
                "senkou_b_period": senkou_b_period,
            },
        )
        self.tenkan_period = tenkan_period
        self.kijun_period = kijun_period
        self.senkou_b_period = senkou_b_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any parameter is invalid.

        """
        self.tenkan_period = _validate_int_init_param(
            self.tenkan_period,
            "tenkan_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.kijun_period = _validate_int_init_param(
            self.kijun_period,
            "kijun_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.senkou_b_period = _validate_int_init_param(
            self.senkou_b_period,
            "senkou_b_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals based on Ichimoku Cloud.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals = []

        for symbol, df in data.items():
            # We need enough data for the longest period and the forward shift
            min_required = max(self.senkou_b_period, self.kijun_period) + self.kijun_period
            if len(df) < min_required:
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]

            # Calculate Tenkan-sen (Conversion Line)
            tenkan_high = high.rolling(window=self.tenkan_period).max()
            tenkan_low = low.rolling(window=self.tenkan_period).min()
            tenkan_sen = (tenkan_high + tenkan_low) / 2

            # Calculate Kijun-sen (Base Line)
            kijun_high = high.rolling(window=self.kijun_period).max()
            kijun_low = low.rolling(window=self.kijun_period).min()
            kijun_sen = (kijun_high + kijun_low) / 2

            # Calculate Senkou Span A (Leading Span A)
            senkou_a = ((tenkan_sen + kijun_sen) / 2).shift(self.kijun_period)

            # Calculate Senkou Span B (Leading Span B)
            senkou_b_high = high.rolling(window=self.senkou_b_period).max()
            senkou_b_low = low.rolling(window=self.senkou_b_period).min()
            senkou_b = ((senkou_b_high + senkou_b_low) / 2).shift(self.kijun_period)

            current_price = close.iloc[-1]
            current_tenkan = tenkan_sen.iloc[-1]
            current_kijun = kijun_sen.iloc[-1]
            current_senkou_a = senkou_a.iloc[-1]
            current_senkou_b = senkou_b.iloc[-1]
            prev_tenkan = tenkan_sen.iloc[-2]
            prev_kijun = kijun_sen.iloc[-2]
            timestamp = df.index[-1]

            # Skip if any values are NaN or zero (avoid division by zero)
            if (
                pd.isna(current_price)
                or pd.isna(current_tenkan)
                or pd.isna(current_kijun)
                or pd.isna(current_senkou_a)
                or pd.isna(current_senkou_b)
                or pd.isna(prev_tenkan)
                or pd.isna(prev_kijun)
                or current_kijun == 0
            ):
                continue

            # Determine cloud boundaries (upper and lower)
            cloud_top = max(current_senkou_a, current_senkou_b)
            cloud_bottom = min(current_senkou_a, current_senkou_b)

            # Bullish signal: Tenkan crosses above Kijun AND price above cloud
            if (
                prev_tenkan <= prev_kijun
                and current_tenkan > current_kijun
                and current_price > cloud_top
            ):
                strength = min(1.0, (current_tenkan - current_kijun) / current_kijun * 10 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "tenkan_sen": current_tenkan,
                            "kijun_sen": current_kijun,
                            "senkou_span_a": current_senkou_a,
                            "senkou_span_b": current_senkou_b,
                            "cloud_top": cloud_top,
                            "cloud_bottom": cloud_bottom,
                            "signal_type": "tenkan_kijun_bullish_crossover",
                        },
                    )
                )
            # Bearish signal: Tenkan crosses below Kijun AND price below cloud
            elif (
                prev_tenkan >= prev_kijun
                and current_tenkan < current_kijun
                and current_price < cloud_bottom
            ):
                strength = min(1.0, (current_kijun - current_tenkan) / current_kijun * 10 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "tenkan_sen": current_tenkan,
                            "kijun_sen": current_kijun,
                            "senkou_span_a": current_senkou_a,
                            "senkou_span_b": current_senkou_b,
                            "cloud_top": cloud_top,
                            "cloud_bottom": cloud_bottom,
                            "signal_type": "tenkan_kijun_bearish_crossover",
                        },
                    )
                )

        return signals


class VWAPStrategy(Strategy):
    """Volume Weighted Average Price (VWAP) Strategy.

    The VWAP strategy generates signals based on price crossing the VWAP line.
    VWAP is calculated as the cumulative (typical price * volume) divided by
    cumulative volume, where typical price = (high + low + close) / 3.

    Trading signals:
    - Buy when price crosses above VWAP
    - Sell when price crosses below VWAP

    Examples:
        >>> from quant_trading.strategies.examples import VWAPStrategy
        >>> s = VWAPStrategy()
        >>> s.name
        'VWAP'
    """

    def __init__(self, name: str = "VWAP") -> None:
        """Initialize the VWAP strategy.

        Args:
            name: Strategy name. Defaults to "VWAP".

        """
        super().__init__(name, {})
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        VWAP strategy has no parameters to validate.
        """

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals based on VWAP crossovers.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < 2:
                continue

            # Calculate typical price and VWAP
            typical_price = (df["high"] + df["low"] + df["close"]) / 3
            vwap = (typical_price * df["volume"]).cumsum() / df["volume"].cumsum()

            # Current and previous values
            current_price = df["close"].iloc[-1]
            current_vwap = vwap.iloc[-1]
            prev_price = df["close"].iloc[-2]
            prev_vwap = vwap.iloc[-2]
            timestamp = df.index[-1]

            # Skip if VWAP is NaN or zero (insufficient data / degenerate input)
            if (
                not np.isfinite(current_vwap)
                or not np.isfinite(prev_vwap)
                or not np.isfinite(current_price)
                or not np.isfinite(prev_price)
                or current_vwap == 0
                or current_price == 0
            ):
                continue

            # Crossover detection
            if prev_price <= prev_vwap and current_price > current_vwap:
                # Price crossed above VWAP - buy signal
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=min(1.0, (current_price - current_vwap) / current_vwap * 10),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vwap": current_vwap,
                            "signal_type": "price_above_vwap",
                        },
                    )
                )
            elif prev_price >= prev_vwap and current_price < current_vwap:
                # Price crossed below VWAP - sell signal
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=min(1.0, (current_vwap - current_price) / current_vwap * 10),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vwap": current_vwap,
                            "signal_type": "price_below_vwap",
                        },
                    )
                )

        return signals


class AnchoredVWAPStrategy(Strategy):
    """Anchored Volume Weighted Average Price (VWAP) Strategy.

    Anchored VWAP is the cumulative VWAP calculated from a fixed anchor date
    rather than from the beginning of the chart::

        typical_price = (high + low + close) / 3
        anchored_vwap = cumulative(typical_price * volume) / cumulative(volume)

    The cumulative sums restart at ``anchor_date`` (the first bar on or after
    the anchor), so the anchored VWAP reflects the average price paid since
    that anchor rather than since the start of the history. When no anchor date
    is given it behaves like the standard cumulative VWAP over the full history.

    Trading signals:
    - Buy when price crosses above the anchored VWAP
    - Sell when price crosses below the anchored VWAP

    Requires ``"high"``, ``"low"``, ``"close"`` and ``"volume"`` columns.

    Examples:
        >>> from quant_trading.strategies.examples import AnchoredVWAPStrategy
        >>> s = AnchoredVWAPStrategy()
        >>> s.name
        'Anchored_VWAP'
    """

    def __init__(self, anchor_date: str | None = None, name: str = "Anchored_VWAP") -> None:
        """Initialize the Anchored VWAP strategy.

        Args:
            anchor_date: Optional anchor date (ISO 8601, e.g. ``"2024-01-01"``).
                The VWAP is computed cumulatively from the first bar on or after
                this date. When ``None`` the VWAP covers the full history.
            name: Human-readable name of the strategy. Defaults to "Anchored_VWAP".

        Raises:
            ValueError: If ``anchor_date`` is provided but cannot be parsed as a date.

        """
        super().__init__(name, {"anchor_date": anchor_date} if anchor_date is not None else {})
        self.anchor_date = anchor_date
        self._anchor_ts: pd.Timestamp | None = None
        if anchor_date is not None:
            self._anchor_ts = self._parse_anchor_date(anchor_date)
        self.validate_parameters()

    def _parse_anchor_date(self, anchor_date: str) -> pd.Timestamp:
        """Parse and validate the anchor date string.

        Args:
            anchor_date: ISO 8601 date string.

        Returns:
            The parsed anchor timestamp.

        Raises:
            ValueError: If ``anchor_date`` is not a non-empty string or cannot be
                parsed as a calendar date.

        """
        if not isinstance(anchor_date, str) or not anchor_date.strip():
            raise ValueError(f"invalid anchor_date: could not parse {anchor_date!r} as a date")
        try:
            parsed: pd.Timestamp = pd.Timestamp(anchor_date)
        except (ValueError, TypeError) as exc:
            raise ValueError(
                f"invalid anchor_date: could not parse {anchor_date!r} as a date"
            ) from exc
        if pd.isna(parsed):
            raise ValueError(f"invalid anchor_date: could not parse {anchor_date!r} as a date")
        return parsed

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``anchor_date`` is set but is not a parseable date.

        """
        if self.anchor_date is not None:
            self._parse_anchor_date(self.anchor_date)

    def _anchored_vwap(self, df: pd.DataFrame) -> pd.Series | None:
        """Calculate the anchored VWAP for a frame.

        Rows before the anchor date are excluded so the cumulative sums restart
        at the anchor. Returns ``None`` when there is insufficient data to
        compute a VWAP.

        Args:
            df: OHLCV DataFrame for a single symbol.

        Returns:
            Series of anchored VWAP values aligned with ``df``, or ``None`` when
            there are fewer than two bars on or after the anchor.

        """
        data = df
        if self._anchor_ts is not None:
            data = df[df.index >= self._anchor_ts]
            if len(data) < 2:
                return None

        typical_price = (data["high"] + data["low"] + data["close"]) / 3
        volume = data["volume"]
        total_volume = volume.cumsum().iloc[-1]
        if not np.isfinite(total_volume) or total_volume == 0:
            return None
        vwap = (typical_price * volume).cumsum() / volume.cumsum()
        return vwap

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from anchored VWAP crossovers.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals for symbols whose price crosses the anchored
            VWAP between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            required = {"high", "low", "close", "volume"}
            if not required.issubset(df.columns):
                continue
            if len(df) < 2:
                continue

            vwap = self._anchored_vwap(df)
            if vwap is None:
                continue

            current_price = df["close"].iloc[-1]
            current_vwap = vwap.iloc[-1]
            prev_price = df["close"].iloc[-2]
            prev_vwap = vwap.iloc[-2]
            timestamp = df.index[-1]

            if (
                not np.isfinite(current_vwap)
                or not np.isfinite(prev_vwap)
                or not np.isfinite(current_price)
                or not np.isfinite(prev_price)
                or current_vwap == 0
                or current_price == 0
                or prev_vwap == 0
                or prev_price == 0
            ):
                continue

            if prev_price <= prev_vwap and current_price > current_vwap:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=min(1.0, (current_price - current_vwap) / current_vwap * 10),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "anchored_vwap": current_vwap,
                            "signal_type": "price_above_anchored_vwap",
                        },
                    )
                )
            elif prev_price >= prev_vwap and current_price < current_vwap:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=min(1.0, (current_vwap - current_price) / current_vwap * 10),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "anchored_vwap": current_vwap,
                            "signal_type": "price_below_anchored_vwap",
                        },
                    )
                )

        return signals


class VWAPBandsStrategy(Strategy):
    """VWAP Bands Strategy.

    VWAP Bands are standard deviation bands around the Volume Weighted Average
    Price (VWAP), similar to Bollinger Bands but anchored to the VWAP line.
    The bands are calculated as:

        VWAP = cumulative(typical_price * volume) / cumulative(volume)
        typical_price = (high + low + close) / 3
        upper_band = VWAP + (std_dev * std)
        lower_band = VWAP - (std_dev * std)

    where std is the rolling standard deviation of the typical price.

    The strategy is mean-reverting: it buys when the price crosses below the
    lower band (oversold) and sells when the price crosses above the upper band
    (overbought). Only the crossover between the last two bars emits a signal,
    so a price that lingers outside a band does not repeat.

    Requires ``"high"``, ``"low"``, ``"close"``, and ``"volume"`` columns.

    Examples:
        >>> from quant_trading.strategies.examples import VWAPBandsStrategy
        >>> s = VWAPBandsStrategy(period=20, std_dev=2.0)
        >>> s.period, s.std_dev
        (20, 2.0)
    """

    def __init__(
        self,
        period: int = 20,
        std_dev: float = 2.0,
        name: str = "VWAP_Bands",
    ) -> None:
        """Initialize the VWAP Bands strategy.

        Args:
            period: Lookback window for the standard deviation calculation.
            std_dev: Number of standard deviations for the bands.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "std_dev": std_dev,
            },
        )
        self.period = period
        self.std_dev = std_dev
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``std_dev`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.std_dev,
            "std_dev",
            lambda v: v > 0,
            "the value must be positive",
        )

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from VWAP Band crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"``, ``"close"``, and ``"volume"`` columns
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose close crosses
            the lower band (buy) or upper band (sell) between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue
            required_cols = {"high", "low", "close", "volume"}
            if not required_cols.issubset(df.columns):
                continue

            typical_price = (df["high"] + df["low"] + df["close"]) / 3
            vwap = (typical_price * df["volume"]).cumsum() / df["volume"].cumsum()

            # Rolling std of typical price over the lookback period
            std = typical_price.rolling(window=self.period).std()
            upper_band = vwap + (std * self.std_dev)
            lower_band = vwap - (std * self.std_dev)

            current_price = float(df["close"].iloc[-1])
            prev_price = float(df["close"].iloc[-2])
            current_upper = float(upper_band.iloc[-1])
            prev_upper = float(upper_band.iloc[-2])
            current_lower = float(lower_band.iloc[-1])
            prev_lower = float(lower_band.iloc[-2])
            current_vwap = float(vwap.iloc[-1])

            if any(
                not np.isfinite(v)
                for v in (
                    current_price,
                    prev_price,
                    current_upper,
                    prev_upper,
                    current_lower,
                    prev_lower,
                    current_vwap,
                )
            ):
                continue
            # Skip zero price to avoid division by zero in strength calculation
            if current_price == 0.0:
                continue

            timestamp = df.index[-1]

            # Buy: price crosses below the lower band (oversold).
            if prev_price >= prev_lower and current_price < current_lower:
                strength = (
                    min(1.0, (prev_lower - current_price) / prev_lower + 0.5) if prev_lower else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vwap": current_vwap,
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "period": self.period,
                            "std_dev": self.std_dev,
                            "signal_type": "lower_band_cross",
                        },
                    )
                )
            # Sell: price crosses above the upper band (overbought).
            elif prev_price <= prev_upper and current_price > current_upper:
                strength = (
                    min(1.0, (current_price - prev_upper) / prev_upper + 0.5) if prev_upper else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vwap": current_vwap,
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "period": self.period,
                            "std_dev": self.std_dev,
                            "signal_type": "upper_band_cross",
                        },
                    )
                )

        return signals


class ParabolicSARStrategy(Strategy):
    """Parabolic SAR (Stop and Reverse) Strategy.

    The Parabolic SAR is a trend-following indicator that provides entry and exit
    points based on a parabolic curve that trails price. It is particularly
    effective in trending markets.

    The SAR is calculated as:
        SAR_t = SAR_{t-1} + AF * (EP - SAR_{t-1})
    where:
        AF is the acceleration factor (starts at step, increases by step each time
            a new extreme point is reached, up to max_step)
        EP is the extreme point (highest high for long trend, lowest low for short trend)

    Trading signals:
        - Buy when price crosses above the SAR (trend changes to bullish)
        - Sell when price crosses below the SAR (trend changes to bearish)

    Examples:
        >>> from quant_trading.strategies.examples import ParabolicSARStrategy
        >>> s = ParabolicSARStrategy(step=0.02, max_step=0.20)
        >>> s.step, s.max_step
        (0.02, 0.2)
    """

    def __init__(
        self,
        step: float = 0.02,
        max_step: float = 0.20,
        name: str = "Parabolic_SAR",
    ) -> None:
        """Initialize the Parabolic SAR strategy.

        Args:
            step: Initial step/acceleration factor. Defaults to 0.02.
            max_step: Maximum step/acceleration factor. Defaults to 0.20.
            name: Strategy name. Defaults to "Parabolic_SAR".

        """
        super().__init__(
            name,
            {
                "step": step,
                "max_step": max_step,
            },
        )
        self.step = step
        self.max_step = max_step
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any parameter is invalid.

        """
        _validate_init_param(
            self.step,
            "step",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.max_step,
            "max_step",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.step > self.max_step:
            raise ValueError("invalid step: the value must be less than or equal to max_step")

    def _calculate_sar(self, high: pd.Series, low: pd.Series) -> tuple[pd.Series, pd.Series]:
        """Calculate Parabolic SAR and trend.

        Returns:
            Tuple of (sar, trend) where:
                sar: Parabolic SAR values
                trend: 1 for bullish (SAR below price), -1 for bearish (SAR above price)

        """
        n = len(high)
        # Initialize arrays
        sar = pd.Series(index=high.index, dtype=float)
        trend = pd.Series(index=high.index, dtype=int)

        # Need at least two periods to initialize
        if n < 2:
            # Not enough data, return all NaN
            sar.iloc[:] = np.nan
            trend.iloc[:] = 0
            return sar, trend

        # Use numpy arrays for performance
        high_arr = high.to_numpy(dtype=float)
        low_arr = low.to_numpy(dtype=float)
        sar_arr = np.empty(n, dtype=float)
        trend_arr = np.empty(n, dtype=int)
        ep_arr = np.empty(n, dtype=float)
        af_arr = np.empty(n, dtype=float)

        # Initialize for the first day
        # We'll assume the initial trend based on the first two periods
        if high_arr[1] > high_arr[0]:
            # Start with a long trend
            trend_arr[0] = 1
            sar_arr[0] = low_arr[0]  # SAR starts at the low of the first period
            ep_arr[0] = high_arr[0]  # EP is the high of the first period
            af_arr[0] = self.step
        else:
            # Start with a short trend
            trend_arr[0] = -1
            sar_arr[0] = high_arr[0]  # SAR starts at the high of the first period
            ep_arr[0] = low_arr[0]  # EP is the low of the first period
            af_arr[0] = self.step

        # Calculate for each subsequent period
        for i in range(1, n):
            # Previous values
            prev_sar = sar_arr[i - 1]
            prev_trend = trend_arr[i - 1]
            prev_ep = ep_arr[i - 1]
            prev_af = af_arr[i - 1]

            # Current SAR
            if np.isfinite(prev_sar) and np.isfinite(prev_af) and np.isfinite(prev_ep):
                sar_arr[i] = prev_sar + prev_af * (prev_ep - prev_sar)
            else:
                sar_arr[i] = np.nan

            # Check if we need to reverse the trend
            if prev_trend == 1:  # Currently long
                # SAR should be below the low
                if sar_arr[i] > low_arr[i]:
                    # Trend reversal to short
                    trend_arr[i] = -1
                    sar_arr[i] = prev_ep  # SAR becomes the previous EP
                    ep_arr[i] = low_arr[i]  # EP is the low of this period
                    af_arr[i] = self.step  # Reset AF
                else:
                    # Continue long
                    trend_arr[i] = 1
                    # Update EP if we have a new high
                    if high_arr[i] > prev_ep:
                        ep_arr[i] = high_arr[i]
                        # Increase AF, but not beyond max_step
                        af_arr[i] = min(prev_af + self.step, self.max_step)
                    else:
                        ep_arr[i] = prev_ep
                        af_arr[i] = prev_af
            else:  # Currently short
                # SAR should be above the high
                if sar_arr[i] < high_arr[i]:
                    # Trend reversal to long
                    trend_arr[i] = 1
                    sar_arr[i] = prev_ep  # SAR becomes the previous EP
                    ep_arr[i] = high_arr[i]  # EP is the high of this period
                    af_arr[i] = self.step  # Reset AF
                else:
                    # Continue short
                    trend_arr[i] = -1
                    # Update EP if we have a new low
                    if low_arr[i] < prev_ep:
                        ep_arr[i] = low_arr[i]
                        # Increase AF, but not beyond max_step
                        af_arr[i] = min(prev_af + self.step, self.max_step)
                    else:
                        ep_arr[i] = prev_ep
                        af_arr[i] = prev_af

        sar.iloc[:] = sar_arr
        trend.iloc[:] = trend_arr
        return sar, trend

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals based on Parabolic SAR trend reversals.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals = []

        for symbol, df in data.items():
            if len(df) < 2:
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]

            sar, trend = self._calculate_sar(high, low)

            current_price = close.iloc[-1]
            current_sar = sar.iloc[-1]
            current_trend = trend.iloc[-1]
            prev_trend = trend.iloc[-2] if len(trend) > 1 else current_trend
            timestamp = df.index[-1]

            # Skip if SAR is NaN or price is NaN/zero (insufficient data / degenerate input)
            if (
                pd.isna(current_sar)
                or pd.isna(current_trend)
                or pd.isna(prev_trend)
                or pd.isna(current_price)
                or current_price == 0
            ):
                continue

            # Check for trend reversal
            if current_trend != prev_trend:
                if current_trend == 1 and prev_trend == -1:
                    # Short to long reversal - bullish buy signal
                    strength = 1.0
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "signal_type": "trend_reversal_bullish",
                                "trend": "bullish",
                                "sar": float(current_sar),
                                "current_trend": int(current_trend),
                                "prev_trend": int(prev_trend),
                            },
                        )
                    )
                # The fall-through of this elif is unreachable: _calculate_sar only
                # emits trend values of +1/-1, so a trend change always matches
                # exactly one of the two reversal patterns.
                elif current_trend == -1 and prev_trend == 1:  # pragma: no branch
                    # Long to short reversal - bearish sell signal
                    strength = 1.0
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "signal_type": "trend_reversal_bearish",
                                "trend": "bearish",
                                "sar": float(current_sar),
                                "current_trend": int(current_trend),
                                "prev_trend": int(prev_trend),
                            },
                        )
                    )

        return signals


class EMACrossover(Strategy):
    """Exponential Moving Average (EMA) crossover strategy.

    Signals:
        - Buy when fast EMA crosses above slow EMA
        - Sell when fast EMA crosses below slow EMA

    Parameters:
        fast_period (int | float): Lookback window for the fast EMA (default: 12).
            Must be a finite positive number; finite floats are accepted (pandas
            ``ewm`` accepts float spans) but booleans and non-finite values are
            rejected.
        slow_period (int | float): Lookback window for the slow EMA (default: 26).
            Must be a finite positive number; finite floats are accepted but
            booleans and non-finite values are rejected.

    Examples:
        >>> from quant_trading.strategies.examples import EMACrossover
        >>> s = EMACrossover(fast_period=12, slow_period=26)
        >>> s.fast_period, s.slow_period
        (12, 26)

    """

    def __init__(
        self,
        fast_period: int = 12,
        slow_period: int = 26,
        name: str = "EMA_Crossover",
        **kwargs: Any,
    ) -> None:
        """Initialize the EMA crossover strategy.

        Args:
            fast_period: Lookback window for the fast EMA.
            slow_period: Lookback window for the slow EMA; must exceed ``fast_period``.
            name: Strategy name.
            **kwargs: Additional arguments.

        Raises:
            ValueError: If parameters are invalid.

        """

        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters."""

        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals based on EMA crossover.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals = []

        for symbol, df in data.items():
            if len(df) < self.slow_period:
                continue

            close = df["close"]
            fast_ema = close.ewm(span=self.fast_period, min_periods=self.fast_period).mean()
            slow_ema = close.ewm(span=self.slow_period, min_periods=self.slow_period).mean()

            timestamp = df.index[-1]
            current_price = close.iloc[-1]
            current_fast = fast_ema.iloc[-1]
            current_slow = slow_ema.iloc[-1]
            prev_fast = fast_ema.iloc[-2] if len(fast_ema) > 1 else current_fast
            prev_slow = slow_ema.iloc[-2] if len(slow_ema) > 1 else current_slow

            if (
                pd.isna(current_fast)
                or pd.isna(current_slow)
                or pd.isna(prev_fast)
                or pd.isna(prev_slow)
                or pd.isna(current_price)
            ):
                continue

            # Buy when fast EMA crosses above slow EMA
            if prev_fast <= prev_slow and current_fast > current_slow:
                strength = (
                    min(1.0, (current_fast - current_slow) / current_price * 10.0 + 0.5)
                    if current_price
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fast_ema": current_fast,
                            "slow_ema": current_slow,
                            "signal_type": "ema_crossover_bullish",
                        },
                    )
                )
            # Sell when fast EMA crosses below slow EMA
            elif prev_fast >= prev_slow and current_fast < current_slow:
                strength = (
                    min(1.0, (current_slow - current_fast) / current_price * 10.0 + 0.5)
                    if current_price
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fast_ema": current_fast,
                            "slow_ema": current_slow,
                            "signal_type": "ema_crossover_bearish",
                        },
                    )
                )

        return signals


class MomentumStrategy(Strategy):
    """Momentum Strategy.

    A simple momentum-based strategy that generates signals based on price
    momentum relative to a lookback period. Buy signals are generated when
    momentum is positive and above a threshold, sell signals when momentum
    is negative.

    Momentum is calculated as:
        Momentum = (Close_t / Close_{t-n}) - 1

    Trading signals:
        - Buy when momentum > threshold (positive momentum)
        - Sell when momentum < -threshold (negative momentum)

    Examples:
        >>> from quant_trading.strategies.examples import MomentumStrategy
        >>> s = MomentumStrategy(period=10, threshold=0.01)
        >>> s.period, s.threshold
        (10, 0.01)
    """

    def __init__(
        self,
        period: int = 10,
        threshold: float = 0.01,
        name: str = "Momentum",
    ) -> None:
        """Initialize the Momentum strategy.

        Args:
            period: Lookback period for momentum calculation. Defaults to 10.
            threshold: Threshold for signal generation. Defaults to 0.01 (1%).
            name: Strategy name. Defaults to "Momentum".

        Raises:
            ValueError: If parameters are invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "threshold": threshold,
            },
        )
        self.period = period
        self.threshold = threshold
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If period is non-positive or threshold is negative.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.threshold,
            "threshold",
            lambda v: v >= 0,
            "the value must be non-negative",
        )

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals based on momentum.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            prev_price = close.iloc[-(self.period + 1)]
            timestamp = df.index[-1]

            if pd.isna(current_price) or pd.isna(prev_price) or prev_price == 0:
                continue

            momentum = (current_price / prev_price) - 1.0

            if momentum > self.threshold:
                strength = min(1.0, abs(momentum) / self.threshold)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "momentum": momentum,
                            "period": self.period,
                            "signal_type": "positive_momentum",
                        },
                    )
                )
            elif momentum < -self.threshold:
                strength = min(1.0, abs(momentum) / self.threshold)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "momentum": momentum,
                            "period": self.period,
                            "signal_type": "negative_momentum",
                        },
                    )
                )

        return signals


class AverageTrueRangeStrategy(Strategy):
    """Average True Range Channel Breakout Strategy.

    The Average True Range (ATR) measures volatility. The strategy builds an
    ATR channel around the close -- an upper band at ``close + multiplier *
    ATR`` and a lower band at ``close - multiplier * ATR`` -- and fires
    breakout signals:

    - Buy when the close crosses above the upper band (volatility expanding
      to the upside).
    - Sell when the close crosses below the lower band (volatility expanding
      to the downside).

    Requires ``"high"``, ``"low"`` and ``"close"`` columns.

    Examples:
        >>> from quant_trading.strategies.examples import AverageTrueRangeStrategy
        >>> s = AverageTrueRangeStrategy(period=14, atr_multiplier=2.0)
        >>> s.period, s.atr_multiplier
        (14, 2.0)
    """

    def __init__(
        self,
        period: int = 14,
        atr_multiplier: float = 2.0,
        name: str = "Average_True_Range",
    ) -> None:
        """Initialize the Average True Range strategy.

        Args:
            period: Lookback window for the ATR calculation.
            atr_multiplier: Channel width as a multiple of ATR; must be
                positive.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "atr_multiplier": atr_multiplier,
            },
        )
        self.period = period
        self.atr_multiplier = atr_multiplier
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``atr_multiplier`` is not positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.atr_multiplier,
            "atr_multiplier",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _true_range(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the per-bar true range.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"`` and
                ``"close"`` columns.

        Returns:
            Series of true range values aligned with ``df`` index.

        """
        high = df["high"]
        low = df["low"]
        close = df["close"]
        prev_close = close.shift(1)
        tr = pd.concat(
            [
                high - low,
                (high - prev_close).abs(),
                (low - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        return tr.fillna(0.0)

    def _atr(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Average True Range series.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"`` and
                ``"close"`` columns.

        Returns:
            Series of ATR values aligned with ``df`` index.

        """
        return self._true_range(df).ewm(span=self.period, adjust=False).mean()

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from ATR channel breakouts.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"`` and ``"close"`` columns indexed by
                timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose close crosses
            the ATR channel between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            atr = self._atr(df)
            # Anchor the channel on the previous close so the current close can
            # actually break out of it.
            prev_close_series = close.shift(1)
            upper_band = prev_close_series + self.atr_multiplier * atr
            lower_band = prev_close_series - self.atr_multiplier * atr

            prev_close = close.iloc[-2]
            prev_upper = upper_band.iloc[-2]
            prev_lower = lower_band.iloc[-2]
            current_upper = upper_band.iloc[-1]
            current_lower = lower_band.iloc[-1]
            timestamp = df.index[-1]

            if (
                pd.isna(prev_close)
                or pd.isna(prev_upper)
                or pd.isna(prev_lower)
                or pd.isna(current_upper)
                or pd.isna(current_lower)
            ):
                continue

            # Bullish breakout: close crosses above the upper ATR band.
            if prev_close <= prev_upper and current_price > current_upper:
                strength = (
                    min(
                        1.0,
                        abs(float(current_price - current_upper))
                        / (abs(float(current_price)) + abs(float(current_upper))),
                    )
                    if current_price != 0 or current_upper != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "atr": float(atr.iloc[-1]),
                            "upper_band": float(current_upper),
                            "lower_band": float(current_lower),
                            "period": self.period,
                            "atr_multiplier": self.atr_multiplier,
                            "signal_type": "atr_bullish_breakout",
                        },
                    )
                )
            # Bearish breakout: close crosses below the lower ATR band.
            elif prev_close >= prev_lower and current_price < current_lower:
                strength = (
                    min(
                        1.0,
                        abs(float(current_lower - current_price))
                        / (abs(float(current_price)) + abs(float(current_lower))),
                    )
                    if current_price != 0 or current_lower != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "atr": float(atr.iloc[-1]),
                            "upper_band": float(current_upper),
                            "lower_band": float(current_lower),
                            "period": self.period,
                            "atr_multiplier": self.atr_multiplier,
                            "signal_type": "atr_bearish_breakout",
                        },
                    )
                )

        return signals


class ADXStrategy(Strategy):
    """Average Directional Index Strategy.

    Measures trend strength with the Average Directional Index (ADX) using
    Wilder's smoothing. The strategy buys when ADX is above the trend
    threshold and the positive directional index exceeds the negative one
    (bullish trend), and sells when ADX is above the threshold and the
    negative directional index exceeds the positive one (bearish trend).
    While ADX is at or below the threshold the market lacks a strong trend
    and no signal is emitted.

    The directional indicators are:

    * ``+DI``: smoothed upward directional movement over ``period`` bars.
    * ``-DI``: smoothed downward directional movement over ``period`` bars.
    * ``ADX``: smoothed average of the directional index ``DX = 100 * |
      +DI - -DI | / (+DI + -DI)``.

    Examples:
        >>> from quant_trading.strategies.examples import ADXStrategy
        >>> s = ADXStrategy(period=14, threshold=25.0)
        >>> s.period, s.threshold
        (14, 25.0)
    """

    def __init__(
        self,
        period: int = 14,
        threshold: float = 25.0,
        name: str = "ADX",
    ) -> None:
        """Initialize the ADX strategy.

        Args:
            period: Lookback period for the directional indicators.
            threshold: ADX level above which a trend is considered strong.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is non-positive or ``threshold`` is not
                strictly between 0 and 100.

        """
        super().__init__(
            name,
            {
                "period": period,
                "threshold": threshold,
            },
        )
        self.period = period
        self.threshold = threshold
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive or ``threshold`` is not
                strictly between 0 and 100.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.threshold,
            "threshold",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )

    def _calculate_adx(
        self,
        high: pd.Series,
        low: pd.Series,
        close: pd.Series,
    ) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Calculate ADX, +DI, and -DI using Wilder's smoothing.

        Args:
            high: Series of high prices.
            low: Series of low prices.
            close: Series of close prices.

        Returns:
            Tuple of ``(adx, plus_di, minus_di)`` series aligned with the
            inputs. Values are undefined before enough history is available
            for the first ADX value.
        """
        period = self.period

        if close.index.has_duplicates:
            keep = ~close.index.duplicated(keep="last")
            high = high[keep]
            low = low[keep]
            close = close[keep]

        up_move = high.diff()
        down_move = low.shift(1) - low
        plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
        minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)

        previous_close = close.shift(1)
        true_range = pd.concat(
            [high - low, (high - previous_close).abs(), (low - previous_close).abs()],
            axis=1,
        ).max(axis=1)

        def wilder_smooth(values: pd.Series) -> pd.Series:
            arr = values.to_numpy(dtype=float).copy()
            smoothed = np.full(len(values), np.nan, dtype=float)
            if len(values) >= period:
                smoothed[period - 1] = np.nansum(arr[:period])
                for index in range(period, len(values)):
                    smoothed[index] = (
                        smoothed[index - 1] - smoothed[index - 1] / period + arr[index]
                    )
            return cast(pd.Series, pd.Series(smoothed, index=values.index))

        smoothed_tr = wilder_smooth(true_range)
        smoothed_plus_dm = wilder_smooth(plus_dm)
        smoothed_minus_dm = wilder_smooth(minus_dm)

        with np.errstate(divide="ignore", invalid="ignore"):
            plus_di = 100.0 * smoothed_plus_dm / smoothed_tr
            minus_di = 100.0 * smoothed_minus_dm / smoothed_tr
            dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di)

        plus_di = plus_di.fillna(0.0)
        minus_di = minus_di.fillna(0.0)
        dx = dx.fillna(0.0)

        adx_arr = dx.to_numpy(dtype=float).copy()
        first_adx = 2 * period - 1
        if len(adx_arr) > first_adx:
            adx_arr[:first_adx] = np.nan
            adx_arr[first_adx] = dx.iloc[period - 1 : 2 * period - 1].mean()
            for index in range(first_adx + 1, len(adx_arr)):
                adx_arr[index] = (adx_arr[index - 1] * (period - 1) + dx.iloc[index]) / period
        adx = pd.Series(adx_arr, index=dx.index)

        return adx, plus_di, minus_di

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trend-following signals from the ADX.

        Args:
            data: Mapping of symbol to an OHLCV DataFrame containing at
                least ``"high"``, ``"low"``, and ``"close"`` columns.

        Returns:
            List of :class:`Signal` objects. A buy signal is emitted when
            ADX exceeds the threshold with +DI above -DI; a sell signal when
            ADX exceeds the threshold with -DI above +DI. No signal is
            emitted while ADX is at or below the threshold.
        """
        signals: list[Signal] = []
        min_bars = 2 * self.period

        for symbol, df in data.items():
            if len(df) < min_bars:
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]
            adx, plus_di, minus_di = self._calculate_adx(high, low, close)

            current_adx = adx.iloc[-1]
            current_price = close.iloc[-1]
            if pd.isna(current_adx) or pd.isna(current_price):
                continue  # pragma: no cover

            current_plus = plus_di.iloc[-1]
            current_minus = minus_di.iloc[-1]
            if pd.isna(current_plus) or pd.isna(current_minus):
                continue  # pragma: no cover

            timestamp = df.index[-1]

            if current_adx <= self.threshold:
                continue

            strength = min(
                1.0,
                max(0.0, (current_adx - self.threshold) / (100.0 - self.threshold)),
            )
            metadata = {
                "adx": current_adx,
                "plus_di": current_plus,
                "minus_di": current_minus,
                "period": self.period,
                "threshold": self.threshold,
            }

            if current_plus > current_minus:
                metadata["signal_type"] = "bullish_trend"
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata=metadata,
                    )
                )
            elif current_minus > current_plus:
                metadata["signal_type"] = "bearish_trend"  # pragma: no cover
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata=metadata,
                    )
                )

        return signals


class CCIStrategy(Strategy):
    """Commodity Channel Index strategy.

    The Commodity Channel Index (CCI) measures the deviation of the typical
    price from its simple moving average relative to the mean deviation.
    Values above ``+threshold`` indicate a strong bullish trend and values
    below ``-threshold`` indicate a strong bearish trend.

    Examples:
        >>> from quant_trading.strategies.examples import CCIStrategy
        >>> s = CCIStrategy(period=20, threshold=100.0)
        >>> s.period, s.threshold
        (20, 100.0)
    """

    def __init__(
        self,
        period: int = 20,
        threshold: float = 100.0,
        name: str = "CCI",
    ) -> None:
        super().__init__(
            name,
            {
                "period": period,
                "threshold": threshold,
            },
        )
        self.period = period
        self.threshold = threshold
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.threshold,
            "threshold",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_cci(self, high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
        typical = (high + low + close) / 3.0
        sma = typical.rolling(window=self.period).mean()
        mean_dev = typical.rolling(window=self.period).apply(
            lambda x: (np.abs(x - x.mean())).mean(), raw=True
        )
        cci = (typical - sma) / (0.015 * mean_dev)
        return cci

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals = []
        min_bars = self.period

        for symbol, df in data.items():
            if len(df) < min_bars:
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]
            cci = self._calculate_cci(high, low, close)

            current_cci = cci.iloc[-1]
            current_price = close.iloc[-1]
            if pd.isna(current_cci) or pd.isna(current_price):
                continue

            timestamp = df.index[-1]

            if current_cci > self.threshold:
                strength = min(1.0, (current_cci - self.threshold) / 100.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=max(0.0, strength),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cci": current_cci,
                            "period": self.period,
                            "threshold": self.threshold,
                            "signal_type": "bullish",
                        },
                    )
                )
            elif current_cci < -self.threshold:
                strength = min(1.0, (-current_cci - self.threshold) / 100.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=max(0.0, strength),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cci": current_cci,
                            "period": self.period,
                            "threshold": self.threshold,
                            "signal_type": "bearish",
                        },
                    )
                )

        return signals


class WilliamsRStrategy(Strategy):
    """Williams %R strategy.

    Williams %R is a momentum oscillator that measures where the close lies
    between the highest high and lowest low over a lookback period. Values
    range from -100 to 0:     readings below ``oversold`` indicate an oversold
    market (buy), readings above ``overbought`` indicate an overbought
    market (sell).

    Examples:
        >>> from quant_trading.strategies.examples import WilliamsRStrategy
        >>> s = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        >>> s.period, s.overbought, s.oversold
        (14, -20.0, -80.0)
    """

    def __init__(
        self,
        period: int = 14,
        overbought: float = -20.0,
        oversold: float = -80.0,
        name: str = "Williams %R",
    ) -> None:
        super().__init__(
            name,
            {
                "period": period,
                "overbought": overbought,
                "oversold": oversold,
            },
        )
        self.period = period
        self.overbought = overbought
        self.oversold = oversold
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.overbought,
            "overbought",
            lambda v: -100.0 < v < 0.0,
            "the value must be between -100 and 0",
        )
        _validate_init_param(
            self.oversold,
            "oversold",
            lambda v: -100.0 < v < 0.0,
            "the value must be between -100 and 0",
        )
        if self.oversold >= self.overbought:
            raise ValueError("invalid oversold: the value must be below overbought")

    def _calculate_williams_r(self, high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
        highest = high.rolling(window=self.period).max()
        lowest = low.rolling(window=self.period).min()
        denominator = highest - lowest
        williams_r = (highest - close) / denominator.replace(0, np.nan) * -100.0
        return cast(pd.Series, williams_r)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals = []
        min_bars = self.period

        for symbol, df in data.items():
            if len(df) < min_bars:
                continue

            high = df["high"]
            low = df["low"]
            close = df["close"]
            williams_r = self._calculate_williams_r(high, low, close)

            current_williams_r = williams_r.iloc[-1]
            current_price = close.iloc[-1]
            if pd.isna(current_williams_r) or pd.isna(current_price):
                continue

            timestamp = df.index[-1]

            if current_williams_r < self.oversold:
                strength = min(1.0, (self.oversold - current_williams_r) / 100.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=max(0.0, strength),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "williams_r": current_williams_r,
                            "period": self.period,
                            "overbought": self.overbought,
                            "oversold": self.oversold,
                            "signal_type": "oversold",
                        },
                    )
                )
            elif current_williams_r > self.overbought:
                strength = min(1.0, (current_williams_r - self.overbought) / 100.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=max(0.0, strength),
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "williams_r": current_williams_r,
                            "period": self.period,
                            "overbought": self.overbought,
                            "oversold": self.oversold,
                            "signal_type": "overbought",
                        },
                    )
                )

        return signals


class OBVStrategy(Strategy):
    """On-Balance Volume (OBV) Strategy.

    On-Balance Volume is a volume-based momentum indicator that cumulatively
    adds volume on up days and subtracts volume on down days:

    - OBV_t = OBV_{t-1} + volume_t when close_t > close_{t-1}
    - OBV_t = OBV_{t-1} - volume_t when close_t < close_{t-1}
    - OBV_t = OBV_{t-1} when close_t == close_{t-1}

    The strategy compares OBV to its signal line (a simple moving average of
    OBV over ``signal_period`` bars) and emits:

    - A buy signal when OBV crosses above its signal line (increasing buying
      pressure).
    - A sell signal when OBV crosses below its signal line (increasing selling
      pressure).

    Examples:
        >>> from quant_trading.strategies.examples import OBVStrategy
        >>> s = OBVStrategy(signal_period=20)
        >>> s.signal_period
        20
    """

    def __init__(self, signal_period: int = 20, name: str = "OBV") -> None:
        """Initialize the On-Balance Volume strategy.

        Args:
            signal_period: Lookback window for the OBV signal line (SMA of
                OBV). Defaults to 20.
            name: Strategy name. Defaults to "OBV".

        Raises:
            ValueError: If ``signal_period`` is non-positive.

        """
        super().__init__(
            name,
            {
                "signal_period": signal_period,
            },
        )
        self.signal_period = signal_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``signal_period`` is non-positive.

        """
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_obv(self, close: pd.Series, volume: pd.Series) -> pd.Series:
        """Calculate the On-Balance Volume series.

        Args:
            close: Series of close prices.
            volume: Series of volumes aligned with ``close``.

        Returns:
            Series of OBV values aligned with the inputs, starting at 0.

        """
        obv: pd.Series = pd.Series(index=close.index, dtype=float)
        diff = close.diff()
        sign: np.ndarray = (diff > 0).to_numpy(dtype=float) - (diff < 0).to_numpy(dtype=float)
        changes = sign * volume.to_numpy(dtype=float)
        changes[sign == 0] = 0.0
        obv[:] = np.cumsum(changes)
        return obv

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from OBV crossovers of its signal line.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"close"`` and ``"volume"`` columns indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose OBV crosses its
            signal line between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.signal_period + 1:
                continue

            if not {"close", "volume"}.issubset(df.columns):
                continue

            close = df["close"]
            volume = df["volume"]

            obv = self._calculate_obv(close, volume)
            signal_line = obv.rolling(window=self.signal_period).mean()

            current_obv = obv.iloc[-1]
            current_signal = signal_line.iloc[-1]
            prev_obv = obv.iloc[-2]
            prev_signal = signal_line.iloc[-2]
            current_price = close.iloc[-1]
            timestamp = df.index[-1]

            if (
                pd.isna(current_obv)
                or pd.isna(current_signal)
                or pd.isna(prev_obv)
                or pd.isna(prev_signal)
                or pd.isna(current_price)
                or current_price == 0
            ):
                continue

            # OBV crosses above its signal line - rising buying pressure
            if prev_obv <= prev_signal and current_obv > current_signal:
                if current_signal != 0:
                    strength = min(
                        1.0,
                        abs(current_obv - current_signal) / abs(current_signal) + 0.5,
                    )
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "obv": current_obv,
                            "signal_line": current_signal,
                            "signal_period": self.signal_period,
                            "signal_type": "obv_cross_above",
                        },
                    )
                )
            # OBV crosses below its signal line - rising selling pressure
            elif prev_obv >= prev_signal and current_obv < current_signal:
                if current_signal != 0:
                    strength = min(
                        1.0,
                        abs(current_signal - current_obv) / abs(current_signal) + 0.5,
                    )
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "obv": current_obv,
                            "signal_line": current_signal,
                            "signal_period": self.signal_period,
                            "signal_type": "obv_cross_below",
                        },
                    )
                )

        return signals


class ChaikinMoneyFlowStrategy(Strategy):
    """Chaikin Money Flow Strategy.

    Chaikin Money Flow (CMF) is a volume-weighted momentum oscillator that
    measures buying and selling pressure over a lookback period:

    - Money Flow Multiplier = ((close - low) - (high - close)) / (high - low)
    - Money Flow Volume = Money Flow Multiplier * volume
    - CMF = sum(Money Flow Volume, period) / sum(volume, period)

    CMF oscillates between -1 and +1. Positive values indicate buying
    pressure (close in the upper part of the range on volume), negative values
    indicate selling pressure.

    Trading signals:
    - Buy when CMF crosses above zero (selling pressure turns to buying pressure).
    - Sell when CMF crosses below zero (buying pressure turns to selling pressure).

    Examples:
        >>> from quant_trading.strategies.examples import ChaikinMoneyFlowStrategy
        >>> s = ChaikinMoneyFlowStrategy(period=20)
        >>> s.period
        20
    """

    def __init__(self, period: int = 20, name: str = "Chaikin_Money_Flow") -> None:
        """Initialize the Chaikin Money Flow strategy.

        Args:
            period: Lookback window for the CMF calculation. Defaults to 20.
            name: Strategy name. Defaults to "Chaikin_Money_Flow".

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_cmf(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Chaikin Money Flow series.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"``,
                ``"close"``, and ``"volume"`` columns.

        Returns:
            Series of CMF values aligned with ``df`` index, bounded in [-1, 1].

        """
        high = df["high"]
        low = df["low"]
        close = df["close"]
        volume = df["volume"]

        high_minus_low = high - low
        money_flow_multiplier = ((close - low) - (high - close)) / high_minus_low.replace(0, np.nan)
        money_flow_volume = money_flow_multiplier * volume

        cmf: pd.Series = money_flow_volume.rolling(window=self.period).sum() / volume.rolling(
            window=self.period
        ).sum().replace(0, np.nan)
        return cmf

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from CMF zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"``, ``"close"``, and ``"volume"`` columns
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose CMF crosses the
            zero line between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            cmf = self._calculate_cmf(df)
            current_cmf = cmf.iloc[-1]
            prev_cmf = cmf.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_cmf) or pd.isna(prev_cmf):
                continue

            # CMF crosses above zero - buying pressure takes over
            if prev_cmf <= 0 and current_cmf > 0:
                strength = min(1.0, abs(current_cmf) + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cmf": current_cmf,
                            "period": self.period,
                            "signal_type": "cmf_cross_above_zero",
                        },
                    )
                )
            # CMF crosses below zero - selling pressure takes over
            elif prev_cmf >= 0 and current_cmf < 0:
                strength = min(1.0, abs(current_cmf) + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cmf": current_cmf,
                            "period": self.period,
                            "signal_type": "cmf_cross_below_zero",
                        },
                    )
                )

        return signals


class ForceIndexStrategy(Strategy):
    """Force Index Strategy.

    The Force Index (FI) combines price change and volume to measure buying
    and selling pressure:

    - Force Index = (Close - Close_prev) * Volume
    - Often smoothed with an EMA over ``period`` days.

    Trading signals (common approach):
    - Buy when the smoothed Force Index crosses above zero (bullish pressure).
    - Sell when the smoothed Force Index crosses below zero (bearish pressure).


    Examples:
        >>> from quant_trading.strategies.examples import ForceIndexStrategy
        >>> s = ForceIndexStrategy(period=13)
        >>> s.period
        13
    """

    def __init__(self, period: int = 13, name: str = "Force_Index") -> None:
        """Initialize the Force Index strategy.

        Args:
            period: Lookback window for EMA smoothing of Force Index.
                Defaults to 13.
            name: Strategy name. Defaults to "Force_Index".

        Raises:
            ValueError: If ``period`` is non-positive.
        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive.
        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_force_index(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the smoothed Force Index series.

        Args:
            df: DataFrame containing at least ``"close"`` and ``"volume"``
                columns.

        Returns:
            Series of smoothed Force Index values aligned with ``df`` index.
        """
        close = df["close"]
        volume = df["volume"]
        force_index = (close - close.shift(1)) * volume
        # Use EMA smoothing (span = period)
        smoothed_force_index = force_index.ewm(span=self.period, adjust=False).mean()
        return smoothed_force_index

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Force Index zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"close"`` and ``"volume"`` columns indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose smoothed Force
            Index crosses the zero line between the last two bars.
        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue

            force_index = self._calculate_force_index(df)
            current_fi = force_index.iloc[-1]
            prev_fi = force_index.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_fi) or pd.isna(prev_fi):
                continue  # pragma: no cover

            # Cross above zero - bullish pressure
            if prev_fi <= 0 and current_fi > 0:
                strength = min(1.0, abs(float(current_fi)) / (abs(float(current_fi)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "force_index": float(current_fi),
                            "period": self.period,
                            "signal_type": "force_index_cross_above_zero",
                        },
                    )
                )
            # Cross below zero - bearish pressure
            elif prev_fi >= 0 and current_fi < 0:
                strength = min(1.0, abs(float(current_fi)) / (abs(float(current_fi)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "force_index": float(current_fi),
                            "period": self.period,
                            "signal_type": "force_index_cross_below_zero",
                        },
                    )
                )

        return signals


class MoneyFlowIndexStrategy(Strategy):
    """Money Flow Index (MFI) Strategy.

    The Money Flow Index is a volume-weighted momentum oscillator that
    combines typical price, money flow, and volume over a lookback period:

    - Typical Price = (high + low + close) / 3
    - Money Flow Multiplier = ((close - low) - (high - close)) / (high - low)
    - Money Flow Volume = Typical Price * Money Flow Multiplier * volume
    - Positive Money Flow = sum of Money Flow Volume on bars where close
      rose vs. the prior close
    - Negative Money Flow = sum of Money Flow Volume on bars where close
      fell vs. the prior close
    - MFI = 100 - (100 / (1 + Positive Money Flow / Negative Money Flow))

    MFI oscillates between 0 and 100. Values above 50 indicate buying
    pressure; values below 50 indicate selling pressure.

    Trading signals:
    - Buy when MFI crosses above 50 (selling pressure turns to buying).
    - Sell when MFI crosses below 50 (buying pressure turns to selling).


    Examples:
        >>> from quant_trading.strategies.examples import MoneyFlowIndexStrategy
        >>> s = MoneyFlowIndexStrategy(period=14)
        >>> s.period
        14
    """

    def __init__(self, period: int = 14, name: str = "Money_Flow_Index") -> None:
        """Initialize the Money Flow Index strategy.

        Args:
            period: Lookback window for the MFI calculation. Defaults to 14.
            name: Strategy name. Defaults to "Money_Flow_Index".

        Raises:
            ValueError: If ``period`` is non-positive.
        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive.
        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_mfi(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Money Flow Index series.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"``,
                ``"close"``, and ``"volume"`` columns.

        Returns:
            Series of MFI values aligned with ``df`` index, bounded in [0, 100].
        """
        high = df["high"]
        low = df["low"]
        close = df["close"]
        volume = df["volume"]

        typical_price = (high + low + close) / 3.0
        high_minus_low = high - low
        money_flow_multiplier = ((close - low) - (high - close)) / high_minus_low.replace(0, np.nan)
        money_flow_volume = typical_price * money_flow_multiplier * volume

        prior_close = close.shift(1)
        positive_money_flow = (
            money_flow_volume.where(close > prior_close, 0.0).rolling(window=self.period).sum()
        )
        negative_money_flow = (
            money_flow_volume.where(close < prior_close, 0.0).rolling(window=self.period).sum()
        )

        money_flow_ratio = positive_money_flow / negative_money_flow
        mfi: pd.Series = 100.0 - (100.0 / (1.0 + money_flow_ratio))
        return mfi

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from MFI 50-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"``, ``"close"``, and ``"volume"`` columns
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose MFI crosses the
            50 line between the last two bars.
        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            mfi = self._calculate_mfi(df)
            current_mfi = mfi.iloc[-1]
            prev_mfi = mfi.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_mfi) or pd.isna(prev_mfi):
                continue

            # MFI crosses above 50 - buying pressure takes over
            if prev_mfi <= 50 and current_mfi > 50:
                strength = min(1.0, abs(float(current_mfi) - 50.0) / 50.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "mfi": float(current_mfi),
                            "period": self.period,
                            "signal_type": "mfi_cross_above_50",
                        },
                    )
                )
            # MFI crosses below 50 - selling pressure takes over
            elif prev_mfi >= 50 and current_mfi < 50:
                strength = min(1.0, abs(float(current_mfi) - 50.0) / 50.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "mfi": float(current_mfi),
                            "period": self.period,
                            "signal_type": "mfi_cross_below_50",
                        },
                    )
                )

        return signals


class ElderRayStrategy(Strategy):
    """Elder Ray Index Strategy.

    Elder Ray Index (Bull/Bear Power) measures buying and selling pressure:

    - EMA = EMA(close, period)
    - Bull Power = high - EMA
    - Bear Power = low - EMA

    Trading signals:
    - Buy when Bull Power crosses above zero (bulls take control).
    - Sell when Bear Power crosses below zero (bears take control).


    Examples:
        >>> from quant_trading.strategies.examples import ElderRayStrategy
        >>> s = ElderRayStrategy(period=13)
        >>> s.period
        13
    """

    def __init__(self, period: int = 13, name: str = "Elder_Ray") -> None:
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        close = df["close"]
        high = df["high"]
        low = df["low"]
        ema = close.ewm(span=self.period, adjust=False).mean()
        bull_power = high - ema
        bear_power = low - ema
        return bull_power, bear_power

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            bull_power, bear_power = self._calculate(df)
            curr_bull = bull_power.iloc[-1]
            prev_bull = bull_power.iloc[-2]
            curr_bear = bear_power.iloc[-1]
            prev_bear = bear_power.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(curr_bull) or pd.isna(prev_bull) or pd.isna(curr_bear) or pd.isna(prev_bear):
                continue
            if prev_bull <= 0 and curr_bull > 0:
                strength = min(1.0, abs(float(curr_bull)) / (abs(float(curr_bull)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "bull_power": float(curr_bull),
                            "period": self.period,
                            "signal_type": "elder_ray_bull_cross",
                        },
                    )
                )
            elif prev_bear >= 0 and curr_bear < 0:
                strength = min(1.0, abs(float(curr_bear)) / (abs(float(curr_bear)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "bear_power": float(curr_bear),
                            "period": self.period,
                            "signal_type": "elder_ray_bear_cross",
                        },
                    )
                )
        return signals


class RateOfChangeStrategy(Strategy):
    """Rate of Change (ROC) Strategy.

    ROC measures the percentage change in price over a period:

    - ROC = (close - close[n]) / close[n] * 100

    Trading signals:
    - Buy when ROC crosses above zero (momentum turns positive).
    - Sell when ROC crosses below zero (momentum turns negative).


    Examples:
        >>> from quant_trading.strategies.examples import RateOfChangeStrategy
        >>> s = RateOfChangeStrategy(period=12)
        >>> s.period
        12
    """

    def __init__(self, period: int = 12, name: str = "Rate_Of_Change") -> None:
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda value: value > 0,
            "the value must be positive",
        )

    def _calculate(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"]
        prev = close.shift(self.period)
        roc = (close - prev) / prev * 100.0
        roc = roc.replace([np.inf, -np.inf], np.nan)
        return cast(pd.Series, roc)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            roc = self._calculate(df)
            curr_roc = roc.iloc[-1]
            prev_roc = roc.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(curr_roc) or pd.isna(prev_roc):
                continue
            if prev_roc <= 0 and curr_roc > 0:
                strength = min(1.0, abs(float(curr_roc)) / (abs(float(curr_roc)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "roc": float(curr_roc),
                            "period": self.period,
                            "signal_type": "roc_cross_above_zero",
                        },
                    )
                )
            elif prev_roc >= 0 and curr_roc < 0:
                strength = min(1.0, abs(float(curr_roc)) / (abs(float(curr_roc)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "roc": float(curr_roc),
                            "period": self.period,
                            "signal_type": "roc_cross_below_zero",
                        },
                    )
                )
        return signals


class VolumeRateOfChangeStrategy(Strategy):
    """Volume Rate of Change (VROC) Strategy.

    The Volume Rate of Change measures the percent change in volume over a
    lookback period, so it flags unusual volume surges or drying up without
    reference to price:

    - VROC = (volume - volume[n]) / volume[n] * 100, where n = ``period``

    VROC oscillates around zero. A positive value means volume is expanding
    relative to ``period`` bars ago; a negative value means volume is
    contracting.

    Trading signals:
    - Buy when VROC crosses above zero (volume expansion begins).
    - Sell when VROC crosses below zero (volume contraction begins).


    Examples:
        >>> from quant_trading.strategies.examples import VolumeRateOfChangeStrategy
        >>> s = VolumeRateOfChangeStrategy(period=14)
        >>> s.period
        14
    """

    def __init__(self, period: int = 14, name: str = "Volume_Rate_Of_Change") -> None:
        """Initialize the Volume Rate of Change strategy.

        Args:
            period: Lookback window for the VROC calculation. Defaults to 14.
            name: Strategy name. Defaults to "Volume_Rate_Of_Change".

        Raises:
            ValueError: If ``period`` is non-positive.
        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is not a positive finite number.
        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda value: value > 0,
            "the value must be positive",
        )

    def _calculate_vroc(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Volume Rate of Change series.

        Args:
            df: DataFrame containing at least a ``"volume"`` column.

        Returns:
            Series of VROC values aligned with ``df`` index, expressed as a
            percentage.
        """
        volume = df["volume"]
        prior_volume = volume.shift(self.period)
        vroc: pd.Series = (volume - prior_volume) / prior_volume.replace(0, np.nan) * 100.0
        return vroc

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from VROC zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"volume"`` and ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose VROC crosses the
            zero line between the last two bars.
        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            vroc = self._calculate_vroc(df)
            current_vroc = vroc.iloc[-1]
            prev_vroc = vroc.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_vroc) or pd.isna(prev_vroc):
                continue

            # VROC crosses above zero - volume expansion begins
            if prev_vroc <= 0 and current_vroc > 0:
                strength = min(1.0, abs(float(current_vroc)) / (abs(float(current_vroc)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vroc": float(current_vroc),
                            "period": self.period,
                            "signal_type": "vroc_cross_above_zero",
                        },
                    )
                )
            # VROC crosses below zero - volume contraction begins
            elif prev_vroc >= 0 and current_vroc < 0:
                strength = min(1.0, abs(float(current_vroc)) / (abs(float(current_vroc)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vroc": float(current_vroc),
                            "period": self.period,
                            "signal_type": "vroc_cross_below_zero",
                        },
                    )
                )

        return signals


class ChandeMomentumOscillatorStrategy(Strategy):
    """Chande Momentum Oscillator (CMO) Strategy.

    The Chande Momentum Oscillator measures momentum as the ratio of net
    upward price movement to total price movement over a lookback period:

    - CMO = (sum_up - sum_down) / (sum_up + sum_down) * 100

    where ``sum_up`` is the sum of positive close-to-close changes and
    ``sum_down`` is the sum of the magnitudes of negative changes over
    ``period`` bars. CMO oscillates between +100 (pure upside) and -100
    (pure downside), crossing zero when momentum changes direction.

    Trading signals:
    - Buy when CMO crosses above zero (momentum turns positive).
    - Sell when CMO crosses below zero (momentum turns negative).


    Examples:
        >>> from quant_trading.strategies.examples import ChandeMomentumOscillatorStrategy
        >>> s = ChandeMomentumOscillatorStrategy(period=14)
        >>> s.period
        14
    """

    def __init__(self, period: int = 14, name: str = "Chande_Momentum_Oscillator") -> None:
        """Initialize the Chande Momentum Oscillator strategy.

        Args:
            period: Lookback window for the CMO calculation. Defaults to 14.
            name: Strategy name. Defaults to "Chande_Momentum_Oscillator".

        Raises:
            ValueError: If ``period`` is non-positive.
        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.
        Raises:
                    ValueError: If ``period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_cmo(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Chande Momentum Oscillator series.

        Args:
            df: DataFrame containing at least a ``"close"`` column.

        Returns:
            Series of CMO values aligned with ``df`` index, expressed as a
            percentage between +100 and -100.
        """
        close = df["close"]
        delta = close.diff()
        up = delta.clip(lower=0.0)
        down = (-delta).clip(lower=0.0)
        sum_up = up.rolling(self.period).sum()
        sum_down = down.rolling(self.period).sum()
        denominator = sum_up + sum_down
        cmo: pd.Series = (sum_up - sum_down) / denominator.replace(0, np.nan) * 100.0
        return cmo

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from CMO zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose CMO crosses the
            zero line between the last two bars.
        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue

            cmo = self._calculate_cmo(df)
            current_cmo = cmo.iloc[-1]
            prev_cmo = cmo.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_cmo) or pd.isna(prev_cmo):
                continue

            # CMO crosses above zero - momentum turns positive
            if prev_cmo <= 0 and current_cmo > 0:
                strength = min(1.0, abs(float(current_cmo)) / (abs(float(current_cmo)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cmo": float(current_cmo),
                            "period": self.period,
                            "signal_type": "cmo_cross_above_zero",
                        },
                    )
                )
            # CMO crosses below zero - momentum turns negative
            elif prev_cmo >= 0 and current_cmo < 0:
                strength = min(1.0, abs(float(current_cmo)) / (abs(float(current_cmo)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cmo": float(current_cmo),
                            "period": self.period,
                            "signal_type": "cmo_cross_below_zero",
                        },
                    )
                )

        return signals


class VolumeOscillatorStrategy(Strategy):
    """Volume Oscillator Strategy.

    The Volume Oscillator is the difference between a fast and a slow
    exponential moving average of volume, expressed as a percentage of the
    slow volume EMA:

    - VOL = (fast_vol_ema - slow_vol_ema) / slow_vol_ema * 100

    where ``fast_vol_ema`` and ``slow_vol_ema`` are EMAs of the ``volume``
    column over ``fast_period`` and ``slow_period`` bars respectively. It
    oscillates around zero: a positive value means recent volume is expanding
    relative to the longer-term volume trend, a negative value means volume is
    contracting.

    Trading signals:
    - Buy when VOL crosses above zero (volume expansion accelerating).
    - Sell when VOL crosses below zero (volume contraction accelerating).


    Examples:
        >>> from quant_trading.strategies.examples import VolumeOscillatorStrategy
        >>> s = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        >>> s.fast_period, s.slow_period
        (5, 13)
    """

    def __init__(
        self,
        fast_period: int = 5,
        slow_period: int = 13,
        name: str = "Volume_Oscillator",
    ) -> None:
        """Initialize the Volume Oscillator strategy.

        Args:
            fast_period: Lookback window for the fast volume EMA.
            slow_period: Lookback window for the slow volume EMA; must
                exceed ``fast_period``.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period`` or ``slow_period`` is non-positive,
                or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _calculate_vol(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Volume Oscillator series.

        Args:
            df: DataFrame containing at least a ``"volume"`` column.

        Returns:
            Series of VOL values aligned with ``df`` index, expressed as a
            percentage.

        """
        volume = df["volume"]
        fast_ema = volume.ewm(span=self.fast_period, adjust=False).mean()
        slow_ema = volume.ewm(span=self.slow_period, adjust=False).mean()
        vol: pd.Series = (fast_ema - slow_ema) / slow_ema.replace(0, np.nan) * 100.0
        return vol

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Volume Oscillator zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"volume"`` and ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose Volume
            Oscillator crosses the zero line between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.slow_period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            vol = self._calculate_vol(df)
            current_vol = vol.iloc[-1]
            prev_vol = vol.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_vol) or pd.isna(prev_vol):
                continue

            # VOL crosses above zero - volume expansion begins
            if prev_vol <= 0 and current_vol > 0:
                strength = min(1.0, abs(float(current_vol)) / (abs(float(current_vol)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vol": float(current_vol),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "vol_cross_above_zero",
                        },
                    )
                )
            # VOL crosses below zero - volume contraction begins
            elif prev_vol >= 0 and current_vol < 0:
                strength = min(1.0, abs(float(current_vol)) / (abs(float(current_vol)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vol": float(current_vol),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "vol_cross_below_zero",
                        },
                    )
                )

        return signals


class VolumePriceTrendStrategy(Strategy):
    """Volume Price Trend (VPT) Strategy.

    The Volume Price Trend is a momentum indicator that combines price change
    with volume to gauge the strength behind a price move. It is the
    cumulative sum of the per-period volume-weighted price change:

    - VPT_t = VPT_{t-1} + volume_t * (close_t - close_{t-1}) / close_{t-1}

    The strategy computes EMAs of the VPT series over a fast and a slow
    window and fires signals on their crossovers:

    - Buy when the fast VPT EMA crosses above the slow VPT EMA
      (volume-backed momentum is accelerating upward).
    - Sell when the fast VPT EMA crosses below the slow VPT EMA
      (volume-backed momentum is decelerating).

    Requires ``"close"`` and ``"volume"`` columns.


    Examples:
        >>> from quant_trading.strategies.examples import VolumePriceTrendStrategy
        >>> s = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        >>> s.fast_period, s.slow_period
        (5, 13)
    """

    def __init__(
        self,
        fast_period: int = 5,
        slow_period: int = 13,
        name: str = "Volume_Price_Trend",
    ) -> None:
        """Initialize the Volume Price Trend strategy.

        Args:
            fast_period: Lookback window for the fast VPT EMA.
            slow_period: Lookback window for the slow VPT EMA; must
                exceed ``fast_period``.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period`` or ``slow_period`` is non-positive,
                or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _calculate_vpt(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Volume Price Trend series.

        Args:
            df: DataFrame containing at least ``"close"`` and ``"volume"``
                columns.

        Returns:
            Series of VPT values aligned with ``df`` index.

        """
        close = df["close"]
        volume = df["volume"]
        prev_close = close.shift(1)
        # Per-period volume-weighted price change; the first bar has no
        # previous close, so its contribution is zero.
        increment = volume * (close - prev_close) / prev_close.replace(0, np.nan)
        increment = increment.fillna(0.0)
        vpt: pd.Series = increment.cumsum()
        return vpt

    def _ema(self, series: pd.Series, period: int) -> pd.Series:
        """Calculate an Exponential Moving Average.

        Args:
            series: Series of values to smooth.
            period: Lookback window for the EMA.

        Returns:
            Series of EMA values aligned with ``series``.

        """
        return series.ewm(span=period, adjust=False).mean()

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from VPT EMA crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` and ``"volume"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose fast VPT EMA
            crosses the slow VPT EMA between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.slow_period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            vpt = self._calculate_vpt(df)
            fast_ema = self._ema(vpt, self.fast_period)
            slow_ema = self._ema(vpt, self.slow_period)

            fast_current = fast_ema.iloc[-1]
            fast_prev = fast_ema.iloc[-2]
            slow_current = slow_ema.iloc[-1]
            slow_prev = slow_ema.iloc[-2]
            timestamp = df.index[-1]

            if (
                pd.isna(fast_current)
                or pd.isna(fast_prev)
                or pd.isna(slow_current)
                or pd.isna(slow_prev)
            ):
                continue  # pragma: no cover

            # Bullish crossover: fast VPT EMA crosses above slow VPT EMA
            if fast_prev <= slow_prev and fast_current > slow_current:
                strength = (
                    min(
                        1.0,
                        abs(float(fast_current - slow_current))
                        / (abs(float(fast_current)) + abs(float(slow_current))),
                    )
                    if fast_current != 0 or slow_current != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vpt": float(vpt.iloc[-1]),
                            "fast_ema": float(fast_current),
                            "slow_ema": float(slow_current),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "vpt_bullish_crossover",
                        },
                    )
                )
            # Bearish crossover: fast VPT EMA crosses below slow VPT EMA
            elif fast_prev >= slow_prev and fast_current < slow_current:
                strength = (
                    min(
                        1.0,
                        abs(float(slow_current - fast_current))
                        / (abs(float(fast_current)) + abs(float(slow_current))),
                    )
                    if fast_current != 0 or slow_current != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vpt": float(vpt.iloc[-1]),
                            "fast_ema": float(fast_current),
                            "slow_ema": float(slow_current),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "vpt_bearish_crossover",
                        },
                    )
                )

        return signals


class KlingerOscillatorStrategy(Strategy):
    """Klinger Oscillator Strategy.

    The Klinger Oscillator (KVO) is a volume-based momentum indicator that
    measures the difference between a fast and a slow exponential moving
    average of the Volume Force. Volume Force incorporates price trend,
    volume, and the magnitude of price changes:

    - ``typical_price = (high + low + close) / 3``
    - ``direction = sign(typical_price - prev_typical_price)``
      (+1 for rising, -1 for falling, 0 for unchanged; first bar is 0)
    - ``volume_force = volume * direction * |typical_price - prev_typical_price| * 100``
    - ``KO = EMA(volume_force, fast_period) - EMA(volume_force, slow_period)``

    Trading signals (zero-line crossovers):
    - Buy when the KO crosses above zero (fast EMA crosses above slow EMA).
    - Sell when the KO crosses below zero (fast EMA crosses below slow EMA).

    Requires ``"high"``, ``"low"``, ``"close"`` and ``"volume"`` columns.


    Examples:
        >>> from quant_trading.strategies.examples import KlingerOscillatorStrategy
        >>> s = KlingerOscillatorStrategy(fast_period=55, slow_period=200)
        >>> s.fast_period, s.slow_period
        (55, 200)
    """

    def __init__(
        self,
        fast_period: int = 55,
        slow_period: int = 200,
        name: str = "Klinger_Oscillator",
    ) -> None:
        """Initialize the Klinger Oscillator strategy.

        Args:
            fast_period: Lookback window for the fast Klinger EMA.
            slow_period: Lookback window for the slow Klinger EMA; must
                exceed ``fast_period``.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period`` or ``slow_period`` is non-positive,
                or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _calculate_klinger(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Calculate the Volume Force, KO, and signal line series.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"``,
                ``"close"`` and ``"volume"`` columns.

        Returns:
            Tuple of (volume_force, ko, signal_line) series aligned with ``df``
            index. Bars without enough history yield ``NaN``.

        Examples:
            >>> import pandas as pd
            >>> import numpy as np
            >>> from quant_trading.strategies.examples import KlingerOscillatorStrategy
            >>> dates = pd.date_range("2023-01-01", periods=10, freq="D")
            >>> df = pd.DataFrame({
            ...     "open": [100.0] * 10,
            ...     "high": [100.0] * 10,
            ...     "low": [100.0] * 10,
            ...     "close": [100.0] * 10,
            ...     "volume": [1000.0] * 10
            ... }, index=dates)
            >>> strategy = KlingerOscillatorStrategy(fast_period=4, slow_period=8)
            >>> vf, ko, signal = strategy._calculate_klinger(df)
            >>> round(float(vf.iloc[-1]), 6)
            0.0
            >>> round(float(ko.iloc[-1]), 6)
            0.0
            >>> round(float(signal.iloc[-1]), 6)
            0.0

        """
        typical_price = (df["high"] + df["low"] + df["close"]) / 3.0
        volume = df["volume"]
        prev_typical = typical_price.shift(1)

        # Direction: +1 when typical price rises, -1 when it falls, 0 when unchanged
        direction = np.where(
            typical_price > prev_typical,
            1.0,
            np.where(typical_price < prev_typical, -1.0, 0.0),
        )

        # Volume Force = volume * direction * |price_change| * 100
        price_change = (typical_price - prev_typical).abs()
        volume_force = volume * direction * price_change * 100.0

        # KO = EMA(volume_force, fast) - EMA(volume_force, slow)
        fast_ema_vf = self._ema(volume_force, self.fast_period)
        slow_ema_vf = self._ema(volume_force, self.slow_period)
        ko = fast_ema_vf - slow_ema_vf

        # Signal line = EMA(KO, 13) - standard signal period
        signal_line = self._ema(ko, 13)

        return volume_force, ko, signal_line

    def _ema(self, series: pd.Series, period: int) -> pd.Series:
        """Calculate an Exponential Moving Average.

        Args:
            series: Series of values to smooth.
            period: Lookback window for the EMA.

        Returns:
            Series of EMA values aligned with ``series``.

        """
        return series.ewm(span=period, adjust=False).mean()

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from KO zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"high"``, ``"low"``, ``"close"`` and ``"volume"`` column
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose KO crosses
            the zero line between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.slow_period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue

            _, ko, _ = self._calculate_klinger(df)

            ko_current = ko.iloc[-1]
            ko_prev = ko.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(ko_current) or pd.isna(ko_prev):
                continue  # pragma: no cover

            # Bullish crossover: KO crosses above zero
            if ko_prev <= 0.0 and ko_current > 0.0:
                strength = min(1.0, abs(float(ko_current)) / (abs(float(ko_current)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ko": float(ko_current),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "klinger_bullish_crossover",
                        },
                    )
                )
            # Bearish crossover: KO crosses below zero
            elif ko_prev >= 0.0 and ko_current < 0.0:
                strength = min(1.0, abs(float(ko_current)) / (abs(float(ko_current)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ko": float(ko_current),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "klinger_bearish_crossover",
                        },
                    )
                )

        return signals


class HullMovingAverageStrategy(Strategy):
    """Hull Moving Average (HMA) Strategy.

    The Hull Moving Average reduces lag while remaining smooth. It is built
    from weighted moving averages:

    - ``raw = 2 * WMA(close, period // 2) - WMA(close, period)``
    - ``HMA = WMA(raw, round(sqrt(period)))``

    Trading signals:

    - Buy when the close crosses above the HMA.
    - Sell when the close crosses below the HMA.

    Requires a ``"close"`` column.


    Examples:
        >>> from quant_trading.strategies.examples import HullMovingAverageStrategy
        >>> s = HullMovingAverageStrategy(period=16)
        >>> s.period
        16
    """

    def __init__(self, period: int = 16, name: str = "Hull_Moving_Average") -> None:
        """Initialize the Hull Moving Average strategy.

        Args:
            period: Lookback window for the Hull Moving Average; must be at
                least 2.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is less than 2.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v >= 2,
            "the value must be at least 2",
        )

    def _wma(self, series: pd.Series, period: int) -> pd.Series:
        """Calculate a Weighted Moving Average.

        Args:
            series: Series of values to smooth.
            period: Lookback window; the most recent bar carries the largest
                weight.

        Returns:
            Series of WMA values aligned with ``series``.

        """
        values = series.to_numpy(dtype=float, na_value=np.nan)
        n = len(values)
        kernel = np.arange(period, 0, -1, dtype=float)
        numer = np.convolve(kernel, values, mode="full")[:n]
        length = np.minimum(np.arange(1, n + 1), period)
        denom = length * period - length * (length - 1) / 2.0
        return pd.Series(numer / denom, index=series.index)

    def _hull_moving_average(self, close: pd.Series) -> pd.Series:
        """Calculate the Hull Moving Average of ``close``.

        Args:
            close: Series of closing prices aligned with the data index.

        Returns:
            Series of HMA values aligned with ``close``.

        """
        half_period = max(1, self.period // 2)
        sqrt_period = max(1, round(self.period**0.5))
        raw = 2.0 * self._wma(close, half_period) - self._wma(close, self.period)
        return self._wma(raw, sqrt_period)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from close/HMA crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose close crosses
            the HMA between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue

            close = df["close"]
            current_price = float(close.iloc[-1])
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            hma = self._hull_moving_average(close)
            hma_current = float(hma.iloc[-1])
            hma_prev = float(hma.iloc[-2])
            prev_close = float(close.iloc[-2])
            timestamp = df.index[-1]

            if pd.isna(hma_current) or pd.isna(hma_prev):
                continue

            # Bullish cross: the close crosses above the HMA.
            if prev_close <= hma_prev and current_price > hma_current:
                strength = (
                    min(
                        1.0,
                        abs(current_price - hma_current) / (abs(current_price) + abs(hma_current)),
                    )
                    if current_price != 0 or hma_current != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "hma": hma_current,
                            "hma_prev": hma_prev,
                            "period": self.period,
                            "close": current_price,
                            "signal_type": "hma_bullish_crossover",
                        },
                    )
                )
            # Bearish cross: the close crosses below the HMA.
            elif prev_close >= hma_prev and current_price < hma_current:
                strength = (
                    min(
                        1.0,
                        abs(hma_current - current_price) / (abs(current_price) + abs(hma_current)),
                    )
                    if current_price != 0 or hma_current != 0
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "hma": hma_current,
                            "hma_prev": hma_prev,
                            "period": self.period,
                            "close": current_price,
                            "signal_type": "hma_bearish_crossover",
                        },
                    )
                )

        return signals


class ChaikinOscillatorStrategy(Strategy):
    """Chaikin Oscillator Strategy.

    The Chaikin Oscillator is the difference between a fast and a slow
    exponential moving average of the Accumulation/Distribution Line (ADL):

    - CHO = EMA(ADL, fast_period) - EMA(ADL, slow_period)

    It measures the momentum of the ADL. Trading signals:
    - Buy when CHO crosses above zero (accumulation momentum).
    - Sell when CHO crosses below zero (distribution momentum).


    Examples:
        >>> from quant_trading.strategies.examples import ChaikinOscillatorStrategy
        >>> s = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        >>> s.fast_period, s.slow_period
        (3, 10)
    """

    def __init__(
        self,
        fast_period: int = 3,
        slow_period: int = 10,
        name: str = "Chaikin_Oscillator",
    ) -> None:
        super().__init__(
            name,
            {"fast_period": fast_period, "slow_period": slow_period},
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period`` or ``slow_period`` is non-positive,
                or if ``fast_period`` is not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _calculate_adl(self, df: pd.DataFrame) -> pd.Series:
        high = df["high"]
        low = df["low"]
        close = df["close"]
        volume = df["volume"]
        hl_range = (high - low).replace(0, np.nan)
        mfv = ((close - low) - (high - close)) / hl_range * volume
        mfv = mfv.fillna(0.0)
        adl: pd.Series = mfv.cumsum()
        return adl

    def _calculate_cho(self, df: pd.DataFrame) -> pd.Series:
        adl = self._calculate_adl(df)
        fast_ema = adl.ewm(span=self.fast_period, adjust=False).mean()
        slow_ema = adl.ewm(span=self.slow_period, adjust=False).mean()
        return fast_ema - slow_ema

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.slow_period + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            cho = self._calculate_cho(df)
            current_cho = cho.iloc[-1]
            prev_cho = cho.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(current_cho) or pd.isna(prev_cho):
                continue  # pragma: no cover
            if prev_cho <= 0 and current_cho > 0:
                strength = min(1.0, abs(float(current_cho)) / (abs(float(current_cho)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cho": float(current_cho),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "cho_cross_above_zero",
                        },
                    )
                )
            elif prev_cho >= 0 and current_cho < 0:
                strength = min(1.0, abs(float(current_cho)) / (abs(float(current_cho)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cho": float(current_cho),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_type": "cho_cross_below_zero",
                        },
                    )
                )
        return signals


class EaseOfMovementStrategy(Strategy):
    """Ease of Movement (EOM) Strategy.

    Ease of Movement relates price movement to volume, oscillating around
    zero:

    - EMV = ((high + low) / 2 - (prev_high + prev_low) / 2) * (high - low)
            / volume
    - EOM = EMA(EMV, period)

    A positive EOM means price is advancing on relatively light volume (easy
    upward movement); a negative EOM means price is declining on light volume.
    The common 100,000,000 volume divisor found in some published variants is
    omitted because it only scales the magnitude and does not affect the
    zero-line crossings used for signals.

    Trading signals:
    - Buy when EOM crosses above zero.
    - Sell when EOM crosses below zero.


    Examples:
        >>> from quant_trading.strategies.examples import EaseOfMovementStrategy
        >>> s = EaseOfMovementStrategy(period=14)
        >>> s.period
        14
    """

    def __init__(self, period: int = 14, name: str = "Ease_Of_Movement") -> None:
        """Initialize the Ease of Movement strategy.

        Args:
            period: Lookback window for the EMA smoothing of EMV.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_eom(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Ease of Movement series.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"`` and
                ``"volume"`` columns indexed by timestamp.

        Returns:
            Series of EOM values aligned with ``df`` index.

        """
        high = df["high"]
        low = df["low"]
        volume = df["volume"]
        midpoint = (high + low) / 2.0
        distance = midpoint - midpoint.shift(1)
        price_range = high - low
        with np.errstate(divide="ignore", invalid="ignore"):
            emv: pd.Series = distance * price_range / volume
        emv = emv.replace([np.inf, -np.inf], np.nan)
        eom: pd.Series = emv.ewm(span=self.period, adjust=False).mean()
        return eom

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from EOM zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"``, ``"close"`` and ``"volume"`` columns
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose EOM crosses the
            zero line between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue

            eom = self._calculate_eom(df)
            current_eom = eom.iloc[-1]
            prev_eom = eom.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_eom) or pd.isna(prev_eom):
                continue  # pragma: no cover

            # EOM crosses above zero - easy upward movement begins
            if prev_eom <= 0 and current_eom > 0:
                strength = min(1.0, abs(float(current_eom)) / (abs(float(current_eom)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "eom": float(current_eom),
                            "period": self.period,
                            "signal_type": "eom_cross_above_zero",
                        },
                    )
                )
            # EOM crosses below zero - easy downward movement begins
            elif prev_eom >= 0 and current_eom < 0:
                strength = min(1.0, abs(float(current_eom)) / (abs(float(current_eom)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "eom": float(current_eom),
                            "period": self.period,
                            "signal_type": "eom_cross_below_zero",
                        },
                    )
                )

        return signals


class AwesomeOscillatorStrategy(Strategy):
    """Awesome Oscillator Strategy.

    The Awesome Oscillator (AO) is a momentum indicator that shows the
    relationship between two moving averages of a security's price over a
    given period. It is calculated as the difference between a short-term
    simple moving average (SMA) and a long-term SMA of the median price
    ((high + low) / 2). The strategy emits a buy when the AO crosses above
    the zero line and a sell when it crosses below it.



    Examples:
        >>> from quant_trading.strategies.examples import AwesomeOscillatorStrategy
        >>> s = AwesomeOscillatorStrategy(short_period=5, long_period=34)
        >>> s.short_period, s.long_period
        (5, 34)
    """

    def __init__(
        self,
        short_period: int = 5,
        long_period: int = 34,
        name: str = "Awesome_Oscillator",
    ) -> None:
        super().__init__(name, {"short_period": short_period, "long_period": long_period})
        self.short_period = short_period
        self.long_period = long_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``short_period`` or ``long_period`` is non-positive,
                or if ``short_period`` is not less than ``long_period``.

        """
        self.short_period = _validate_int_init_param(
            self.short_period,
            "short_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.long_period = _validate_int_init_param(
            self.long_period,
            "long_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.short_period >= self.long_period:
            raise ValueError("invalid short_period: the value must be less than long_period")

    def _calculate_ao(self, df: pd.DataFrame) -> pd.Series:
        median_price = (df["high"] + df["low"]) / 2.0
        short_sma = median_price.rolling(window=self.short_period).mean()
        long_sma = median_price.rolling(window=self.long_period).mean()
        return short_sma - long_sma

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals = []
        for symbol, df in data.items():
            if len(df) < self.long_period + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            ao = self._calculate_ao(df)
            current_ao = ao.iloc[-1]
            prev_ao = ao.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(current_ao) or pd.isna(prev_ao):
                continue
            if prev_ao <= 0 and current_ao > 0:
                strength = min(1.0, abs(float(current_ao)) / (abs(float(current_ao)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ao": float(current_ao),
                            "short_period": self.short_period,
                            "long_period": self.long_period,
                            "signal_type": "ao_cross_above_zero",
                        },
                    )
                )
            elif prev_ao >= 0 and current_ao < 0:
                strength = min(1.0, abs(float(current_ao)) / (abs(float(current_ao)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ao": float(current_ao),
                            "short_period": self.short_period,
                            "long_period": self.long_period,
                            "signal_type": "ao_cross_below_zero",
                        },
                    )
                )
        return signals


class VortexStrategy(Strategy):
    """Vortex Strategy.

    The Vortex Indicator compares upward and downward movement over a lookback
    period, normalized by the True Range so the two lines are directly
    comparable. It consists of two lines:

    - ``VIP+`` (Vortex Up): sum of |current high - previous low| over the
      period, divided by the sum of True Range over the period.
    - ``VIP-`` (Vortex Down): sum of |current low - previous high| over the
      period, divided by the sum of True Range over the period.

    Both lines are bounded in ``[0, 1]`` and their sum is at most 1 when the
    ranges are disjoint. Trading signals:

    - Buy when VIP+ crosses above VIP- (upward trend emerging).
    - Sell when VIP- crosses above VIP+ (downward trend emerging).


    Examples:
        >>> from quant_trading.strategies.examples import VortexStrategy
        >>> s = VortexStrategy(period=14)
        >>> s.period
        14
    """

    def __init__(
        self,
        period: int = 14,
        name: str = "Vortex",
    ) -> None:
        """Initialize the Vortex strategy.

        Args:
            period: Lookback window for the Vortex calculation.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_vortex(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        """Calculate the Vortex Up (VIP+) and Vortex Down (VIP-) lines.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"``, and
                ``"close"`` columns.

        Returns:
            Tuple of ``(vip_plus, vip_minus)`` series aligned with ``df``
            index. Values are NaN until ``period`` bars of history are
            available.

        """
        high = df["high"]
        low = df["low"]
        close = df["close"]

        prev_high = high.shift(1)
        prev_low = low.shift(1)
        prev_close = close.shift(1)

        # Positive and negative vortex movement
        vm_plus = (high - prev_low).abs()
        vm_minus = (low - prev_high).abs()

        # True Range = max(high - low, |high - prev_close|, |low - prev_close|)
        true_range = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
            axis=1,
        ).max(axis=1)

        sum_vm_plus = vm_plus.rolling(window=self.period).sum()
        sum_vm_minus = vm_minus.rolling(window=self.period).sum()
        sum_tr = true_range.rolling(window=self.period).sum()

        with np.errstate(divide="ignore", invalid="ignore"):
            vip_plus = sum_vm_plus / sum_tr.replace(0, np.nan)
            vip_minus = sum_vm_minus / sum_tr.replace(0, np.nan)

        return vip_plus, vip_minus

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Vortex line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"``, and ``"close"`` columns indexed by
                timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose Vortex Up and
            Down lines cross between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue

            vip_plus, vip_minus = self._calculate_vortex(df)

            current_plus = vip_plus.iloc[-1]
            current_minus = vip_minus.iloc[-1]
            prev_plus = vip_plus.iloc[-2]
            prev_minus = vip_minus.iloc[-2]
            current_price = df["close"].iloc[-1]
            timestamp = df.index[-1]

            if (
                pd.isna(current_plus)
                or pd.isna(current_minus)
                or pd.isna(prev_plus)
                or pd.isna(prev_minus)
                or pd.isna(current_price)
                or current_price == 0
            ):
                continue

            # Vortex Up crosses above Vortex Down - bullish signal
            if prev_plus <= prev_minus and current_plus > current_minus:
                strength = min(1.0, (current_plus - current_minus) + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vip_plus": float(current_plus),
                            "vip_minus": float(current_minus),
                            "period": self.period,
                            "signal_type": "vortex_up_cross_above_down",
                        },
                    )
                )
            # Vortex Down crosses above Vortex Up - bearish signal
            elif prev_minus <= prev_plus and current_minus > current_plus:
                strength = min(1.0, (current_minus - current_plus) + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "vip_plus": float(current_plus),
                            "vip_minus": float(current_minus),
                            "period": self.period,
                            "signal_type": "vortex_down_cross_above_up",
                        },
                    )
                )

        return signals


class TrixStrategy(Strategy):
    """TRIX (Triple Exponential Average) Strategy.

    TRIX measures the rate of change of a triple exponentially smoothed
    moving average of the close price:

    - EMA1 = EMA(close, period)
    - EMA2 = EMA(EMA1, period)
    - EMA3 = EMA(EMA2, period)
    - TRIX = (EMA3 - EMA3_prev) / EMA3_prev * 100

    Trading signals:
    - Buy when TRIX crosses above zero (momentum turning positive).
    - Sell when TRIX crosses below zero (momentum turning negative).


    Examples:
        >>> from quant_trading.strategies.examples import TrixStrategy
        >>> s = TrixStrategy(period=14)
        >>> s.period
        14
    """

    def __init__(self, period: int = 14, name: str = "TRIX") -> None:
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_trix(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"]
        ema1 = close.ewm(span=self.period, adjust=False).mean()
        ema2 = ema1.ewm(span=self.period, adjust=False).mean()
        ema3 = ema2.ewm(span=self.period, adjust=False).mean()
        trix: pd.Series = ema3.pct_change() * 100.0
        return trix

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.period * 3 + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            trix = self._calculate_trix(df)
            current_trix = trix.iloc[-1]
            prev_trix = trix.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(current_trix) or pd.isna(prev_trix):
                continue  # pragma: no cover
            if prev_trix <= 0 and current_trix > 0:
                strength = min(1.0, abs(float(current_trix)) / (abs(float(current_trix)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "trix": float(current_trix),
                            "period": self.period,
                            "signal_type": "trix_cross_above_zero",
                        },
                    )
                )
            elif prev_trix >= 0 and current_trix < 0:
                strength = min(1.0, abs(float(current_trix)) / (abs(float(current_trix)) + 1.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "trix": float(current_trix),
                            "period": self.period,
                            "signal_type": "trix_cross_below_zero",
                        },
                    )
                )
        return signals


class UltimateOscillatorStrategy(Strategy):
    """Ultimate Oscillator Strategy.

    The Ultimate Oscillator uses three timeframes (short, medium, long) to
    reduce false signals. It measures buying pressure relative to true range
    across all three periods and generates signals based on divergence from
    zero and crossover conditions.


    Examples:
        >>> from quant_trading.strategies.examples import UltimateOscillatorStrategy
        >>> s = UltimateOscillatorStrategy(short_period=7, medium_period=14, long_period=28)
        >>> s.short_period, s.medium_period, s.long_period
        (7, 14, 28)
    """

    def __init__(
        self,
        short_period: int = 7,
        medium_period: int = 14,
        long_period: int = 28,
        name: str = "Ultimate_Oscillator",
    ) -> None:
        super().__init__(
            name,
            {
                "short_period": short_period,
                "medium_period": medium_period,
                "long_period": long_period,
            },
        )
        self.short_period = short_period
        self.medium_period = medium_period
        self.long_period = long_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any period is non-positive or ``fast_period`` is
                not less than ``slow_period``.

        """
        self.short_period = _validate_int_init_param(
            self.short_period,
            "short_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.medium_period = _validate_int_init_param(
            self.medium_period,
            "medium_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.long_period = _validate_int_init_param(
            self.long_period,
            "long_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if not (self.short_period < self.medium_period < self.long_period):
            raise ValueError(
                "invalid periods: the value must be in increasing order: " "short < medium < long"
            )

    def _calculate_ultimate(self, df: pd.DataFrame) -> pd.Series:
        high = df["high"]
        low = df["low"]
        close = df["close"]
        prev_close = close.shift(1)
        bp = close - pd.concat([low, prev_close], axis=1).min(axis=1)
        tr = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
        ).max(axis=1)

        def avg_bp_tr(p: int) -> pd.Series:
            bp_sum = bp.rolling(window=p).sum()
            tr_sum = tr.rolling(window=p).sum()
            return bp_sum / tr_sum

        avg1 = avg_bp_tr(self.short_period)
        avg2 = avg_bp_tr(self.medium_period)
        avg3 = avg_bp_tr(self.long_period)
        uo = 100.0 * (4.0 * avg1 + 2.0 * avg2 + avg3) / 7.0
        return uo

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.long_period + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            uo = self._calculate_ultimate(df)
            current_uo = uo.iloc[-1]
            prev_uo = uo.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(current_uo) or pd.isna(prev_uo):
                continue  # pragma: no cover
            if current_uo < 30 and prev_uo < 30 and current_uo > prev_uo:
                strength = min(1.0, (30 - float(current_uo)) / 30.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "uo": float(current_uo),
                            "short_period": self.short_period,
                            "medium_period": self.medium_period,
                            "long_period": self.long_period,
                            "signal_type": "ultimate_oversold_rising",
                        },
                    )
                )
            elif current_uo > 70 and prev_uo > 70 and current_uo < prev_uo:
                strength = min(1.0, (float(current_uo) - 70) / 30.0)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "uo": float(current_uo),
                            "short_period": self.short_period,
                            "medium_period": self.medium_period,
                            "long_period": self.long_period,
                            "signal_type": "ultimate_overbought_falling",
                        },
                    )
                )
        return signals


class PercentagePriceOscillatorStrategy(Strategy):
    """Percentage Price Oscillator (PPO) Strategy.

    PPO is similar to MACD but expressed as a percentage:
    - PPO line = ((EMA(fast) - EMA(slow)) / EMA(slow)) * 100
    - Signal line = EMA(PPO, signal_period)
    - Histogram = PPO - Signal

    Generates buy signals when the PPO line crosses above the signal line
    (bullish crossover), and sell signals when it crosses below the signal line
    (bearish crossover). Optionally also reacts to PPO crossing the zero axis.


    Examples:
        >>> from quant_trading.strategies.examples import PercentagePriceOscillatorStrategy
        >>> s = PercentagePriceOscillatorStrategy(fast_period=12, slow_period=26, signal_period=9)
        >>> s.fast_period, s.slow_period, s.signal_period
        (12, 26, 9)
    """

    def __init__(
        self,
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
        use_zero_line: bool = False,
        name: str = "Percentage_Price_Oscillator",
    ) -> None:
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
                "signal_period": signal_period,
                "use_zero_line": use_zero_line,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.signal_period = signal_period
        self.use_zero_line = use_zero_line
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any period is non-positive or ``fast_period`` is
                not less than ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _ema(self, close: pd.Series, period: int) -> pd.Series:
        return close.ewm(span=period, adjust=False).mean()

    def _calculate_ppo(self, close: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
        fast_ema = self._ema(close, self.fast_period)
        slow_ema = self._ema(close, self.slow_period)
        slow_ema = slow_ema.replace(0, np.nan)
        ppo_line = (fast_ema - slow_ema) / slow_ema * 100.0
        signal_line = self._ema(ppo_line, self.signal_period)
        histogram = ppo_line - signal_line
        return ppo_line, signal_line, histogram

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.slow_period + self.signal_period + 1:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            ppo_line, signal_line, histogram = self._calculate_ppo(close)
            current_ppo = ppo_line.iloc[-1]
            prev_ppo = ppo_line.iloc[-2]
            current_signal = signal_line.iloc[-1]
            prev_signal = signal_line.iloc[-2]
            timestamp = df.index[-1]
            if (
                pd.isna(current_ppo)
                or pd.isna(prev_ppo)
                or pd.isna(current_signal)
                or pd.isna(prev_signal)
            ):
                continue  # pragma: no cover
            # Signal line crossover
            if prev_ppo <= prev_signal and current_ppo > current_signal:
                strength = min(1.0, abs(float(histogram.iloc[-1])) / 2.0 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ppo": float(current_ppo),
                            "signal": float(current_signal),
                            "histogram": float(histogram.iloc[-1]),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_period": self.signal_period,
                            "signal_type": "ppo_signal_cross_above",
                        },
                    )
                )
            elif prev_ppo >= prev_signal and current_ppo < current_signal:
                strength = min(1.0, abs(float(histogram.iloc[-1])) / 2.0 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ppo": float(current_ppo),
                            "signal": float(current_signal),
                            "histogram": float(histogram.iloc[-1]),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_period": self.signal_period,
                            "signal_type": "ppo_signal_cross_below",
                        },
                    )
                )
            elif self.use_zero_line:
                if prev_ppo <= 0 and current_ppo > 0:
                    strength = min(1.0, abs(float(current_ppo)) / 5.0)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "ppo": float(current_ppo),
                                "signal": float(current_signal),
                                "histogram": float(histogram.iloc[-1]),
                                "fast_period": self.fast_period,
                                "slow_period": self.slow_period,
                                "signal_period": self.signal_period,
                                "signal_type": "ppo_zero_cross_above",
                            },
                        ),
                    )
                elif prev_ppo >= 0 and current_ppo < 0:
                    strength = min(1.0, abs(float(current_ppo)) / 5.0)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "ppo": float(current_ppo),
                                "signal": float(current_signal),
                                "histogram": float(histogram.iloc[-1]),
                                "fast_period": self.fast_period,
                                "slow_period": self.slow_period,
                                "signal_period": self.signal_period,
                                "signal_type": "ppo_zero_cross_below",
                            },
                        ),
                    )
        return signals


# Alias
PPO = PercentagePriceOscillatorStrategy
PPOStrategy = PercentagePriceOscillatorStrategy


class PercentageVolumeOscillatorStrategy(Strategy):
    """Percentage Volume Oscillator (PVO) Strategy.

    The Percentage Volume Oscillator is analogous to PPO but applied to volume:
    - PVO line = ((EMA(volume, fast) - EMA(volume, slow)) / EMA(volume, slow)) * 100
    - Signal line = EMA(PVO line, signal_period)
    - Histogram = PVO line - Signal line

    Generates buy signals when the PVO line crosses above the signal line
    (bullish crossover), and sell signals when it crosses below the signal line
    (bearish crossover). Optionally also reacts to PVO crossing the zero axis.


    Examples:
        >>> from quant_trading.strategies.examples import PercentageVolumeOscillatorStrategy
        >>> s = PercentageVolumeOscillatorStrategy(fast_period=12, slow_period=26, signal_period=9)
        >>> s.fast_period, s.slow_period, s.signal_period
        (12, 26, 9)
    """

    def __init__(
        self,
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
        use_zero_line: bool = False,
        name: str = "Percentage_Volume_Oscillator",
    ) -> None:
        super().__init__(
            name,
            {
                "fast_period": fast_period,
                "slow_period": slow_period,
                "signal_period": signal_period,
                "use_zero_line": use_zero_line,
            },
        )
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.signal_period = signal_period
        self.use_zero_line = use_zero_line
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``fast_period``, ``slow_period``, or ``signal_period``
                is non-positive, or if ``fast_period`` is not less than
                ``slow_period``.

        """
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period >= self.slow_period:
            raise ValueError("invalid fast_period: the value must be less than slow_period")

    def _ema(self, series: pd.Series, period: int) -> pd.Series:
        return series.ewm(span=period, adjust=False).mean()

    def _calculate_pvo(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
        volume = df["volume"]
        fast_ema = self._ema(volume, self.fast_period)
        slow_ema = self._ema(volume, self.slow_period)
        slow_ema = slow_ema.replace(0, np.nan)
        pvo_line = (fast_ema - slow_ema) / slow_ema * 100.0
        signal_line = self._ema(pvo_line, self.signal_period)
        histogram = pvo_line - signal_line
        return pvo_line, signal_line, histogram

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.slow_period + self.signal_period + 1:
                continue
            if "volume" not in df.columns:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            pvo_line, signal_line, histogram = self._calculate_pvo(df)
            current_pvo = pvo_line.iloc[-1]
            prev_pvo = pvo_line.iloc[-2]
            current_signal = signal_line.iloc[-1]
            prev_signal = signal_line.iloc[-2]
            timestamp = df.index[-1]
            if (
                pd.isna(current_pvo)
                or pd.isna(prev_pvo)
                or pd.isna(current_signal)
                or pd.isna(prev_signal)
            ):
                continue  # pragma: no cover
            if prev_pvo <= prev_signal and current_pvo > current_signal:
                strength = min(1.0, abs(float(histogram.iloc[-1])) / 2.0 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "pvo": float(current_pvo),
                            "signal": float(current_signal),
                            "histogram": float(histogram.iloc[-1]),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_period": self.signal_period,
                            "signal_type": "pvo_signal_cross_above",
                        },
                    )
                )
            elif prev_pvo >= prev_signal and current_pvo < current_signal:
                strength = min(1.0, abs(float(histogram.iloc[-1])) / 2.0 + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "pvo": float(current_pvo),
                            "signal": float(current_signal),
                            "histogram": float(histogram.iloc[-1]),
                            "fast_period": self.fast_period,
                            "slow_period": self.slow_period,
                            "signal_period": self.signal_period,
                            "signal_type": "pvo_signal_cross_below",
                        },
                    )
                )
            elif self.use_zero_line:
                if prev_pvo <= 0 and current_pvo > 0:
                    strength = min(1.0, abs(float(current_pvo)) / 5.0)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "pvo": float(current_pvo),
                                "signal": float(current_signal),
                                "histogram": float(histogram.iloc[-1]),
                                "fast_period": self.fast_period,
                                "slow_period": self.slow_period,
                                "signal_period": self.signal_period,
                                "signal_type": "pvo_zero_cross_above",
                            },
                        ),
                    )
                elif prev_pvo >= 0 and current_pvo < 0:
                    strength = min(1.0, abs(float(current_pvo)) / 5.0)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "pvo": float(current_pvo),
                                "signal": float(current_signal),
                                "histogram": float(histogram.iloc[-1]),
                                "fast_period": self.fast_period,
                                "slow_period": self.slow_period,
                                "signal_period": self.signal_period,
                                "signal_type": "pvo_zero_cross_below",
                            },
                        ),
                    )
        return signals


# Aliases
PVO = PercentageVolumeOscillatorStrategy
PVOStrategy = PercentageVolumeOscillatorStrategy


class DetrendedPriceOscillatorStrategy(Strategy):
    """Detrended Price Oscillator (DPO) Strategy.

    DPO attempts to remove long-term trends to identify short-term cycles:
    - DPO = close - SMA(close, period) shifted by (period // 2 + 1)

    Trading signals:
    - Buy when DPO crosses above zero (price above the displaced moving average).
    - Sell when DPO crosses below zero (price below the displaced moving average).


    Examples:
        >>> from quant_trading.strategies.examples import DetrendedPriceOscillatorStrategy
        >>> s = DetrendedPriceOscillatorStrategy(period=20)
        >>> s.period
        20
    """

    def __init__(self, period: int = 20, name: str = "Detrended_Price_Oscillator") -> None:
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"]
        sma = close.rolling(window=self.period).mean()
        shift = self.period // 2 + 1
        return close - sma.shift(shift)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.period + (self.period // 2 + 1) + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price):
                continue
            dpo = self._calculate(df)
            curr_dpo = dpo.iloc[-1]
            prev_dpo = dpo.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(curr_dpo) or pd.isna(prev_dpo):
                continue
            if prev_dpo <= 0 and curr_dpo > 0:
                strength = min(1.0, abs(float(curr_dpo)) / (abs(float(curr_dpo)) + 5.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "dpo": float(curr_dpo),
                            "period": self.period,
                            "signal_type": "dpo_cross_above_zero",
                        },
                    )
                )
            elif prev_dpo >= 0 and curr_dpo < 0:
                strength = min(1.0, abs(float(curr_dpo)) / (abs(float(curr_dpo)) + 5.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "dpo": float(curr_dpo),
                            "period": self.period,
                            "signal_type": "dpo_cross_below_zero",
                        },
                    )
                )
        return signals


class StochasticMomentumIndexStrategy(Strategy):
    """Stochastic Momentum Index (SMI) Strategy.

    The Stochastic Momentum Index is a scaled version of the Stochastic
    Oscillator that oscillates around a center line instead of the 0-100
    range, so it is easier to read momentum direction:

    - %K = 100 * (close - lowest_low) / (highest_high - lowest_low), over ``k_period``
    - %D = EMA of %K over ``signal_period`` (the signal line)
    - SMI = (%K - %D) / %D * 100

    SMI is positive when %K is above its signal line (bullish momentum) and
    negative when %K is below it (bearish momentum). A crossover of the SMI
    through the zero line marks a momentum regime change.

    Trading signals:
    - Buy when SMI crosses above zero (%K rising above its signal line).
    - Sell when SMI crosses below zero (%K falling below its signal line).


    Examples:
        >>> from quant_trading.strategies.examples import StochasticMomentumIndexStrategy
        >>> s = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        >>> s.k_period, s.signal_period
        (5, 3)
    """

    def __init__(
        self,
        k_period: int = 5,
        signal_period: int = 3,
        name: str = "Stochastic_Momentum_Index",
    ) -> None:
        """Initialize the Stochastic Momentum Index strategy.

        Args:
            k_period: Lookback window for the %K calculation. Defaults to 5.
            signal_period: Span of the EMA signal line over %K.
                Defaults to 3.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "k_period": k_period,
                "signal_period": signal_period,
            },
        )
        self.k_period = k_period
        self.signal_period = signal_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``k_period`` or ``signal_period`` is non-positive.

        """
        self.k_period = _validate_int_init_param(
            self.k_period,
            "k_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_smi(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Stochastic Momentum Index series.

        Args:
            df: DataFrame containing at least ``"high"``, ``"low"`` and
                ``"close"`` columns.

        Returns:
            Series of SMI values aligned with ``df`` index, expressed as a
            percentage around zero.

        """
        high = df["high"]
        low = df["low"]
        close = df["close"]

        lowest_low = low.rolling(window=self.k_period).min()
        highest_high = high.rolling(window=self.k_period).max()

        k_percent = 100 * (close - lowest_low) / (highest_high - lowest_low).replace(0, np.nan)
        d_percent = k_percent.ewm(span=self.signal_period, adjust=False).mean()
        smi: pd.Series = (k_percent - d_percent) / d_percent.replace(0, np.nan) * 100.0
        return smi

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from SMI zero-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"high"``, ``"low"``, ``"close"`` and ``"volume"`` column
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose SMI crosses the
            zero line between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.k_period + self.signal_period + 2:
                continue

            close = df["close"]
            current_price = close.iloc[-1]
            # The signal is emitted at the last close, so a close that is not a
            # number is rejected before anything is derived from it.
            if pd.isna(current_price) or current_price == 0:
                continue

            smi = self._calculate_smi(df)
            current_smi = smi.iloc[-1]
            prev_smi = smi.iloc[-2]
            timestamp = df.index[-1]

            if pd.isna(current_smi) or pd.isna(prev_smi):
                continue

            # SMI crosses above zero - bullish momentum begins
            if prev_smi <= 0 and current_smi > 0:
                strength = min(1.0, abs(float(current_smi)) / (abs(float(current_smi)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "smi": float(current_smi),
                            "k_period": self.k_period,
                            "signal_period": self.signal_period,
                            "signal_type": "smi_cross_above_zero",
                        },
                    )
                )
            # SMI crosses below zero - bearish momentum begins
            elif prev_smi >= 0 and current_smi < 0:
                strength = min(1.0, abs(float(current_smi)) / (abs(float(current_smi)) + 100.0))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "smi": float(current_smi),
                            "k_period": self.k_period,
                            "signal_period": self.signal_period,
                            "signal_type": "smi_cross_below_zero",
                        },
                    )
                )

        return signals


class AccumulationDistributionStrategy(Strategy):
    """Accumulation/Distribution Line Strategy.

    The Accumulation/Distribution Line (ADL) is a volume-based indicator that
    measures cumulative money flow volume. The signal is generated when ADL
    crosses its moving average.

    - Money Flow Multiplier = ((close - low) - (high - close)) / (high - low)
    - Money Flow Volume = Money Flow Multiplier * volume
    - ADL = cumulative sum of Money Flow Volume

    Trading signals:
    - Buy when ADL crosses above its signal line (accumulation).
    - Sell when ADL crosses below its signal line (distribution).


    Examples:
        >>> from quant_trading.strategies.examples import AccumulationDistributionStrategy
        >>> s = AccumulationDistributionStrategy(signal_period=21)
        >>> s.signal_period
        21
    """

    def __init__(self, signal_period: int = 21, name: str = "Accumulation_Distribution") -> None:
        """Initialize the Accumulation/Distribution Line strategy.

        Args:
            signal_period: Lookback window for the ADL signal line (MA).
            name: Strategy name. Defaults to "Accumulation_Distribution".

        Raises:
            ValueError: If ``signal_period`` is non-positive.

        """
        super().__init__(
            name,
            {
                "signal_period": signal_period,
            },
        )
        self.signal_period = signal_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``signal_period`` is non-positive.

        """
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_adl(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Accumulation/Distribution Line series."""
        high = df["high"]
        low = df["low"]
        close = df["close"]
        volume = df["volume"]

        hl_range = (high - low).replace(0, np.nan)
        money_flow_multiplier = ((close - low) - (high - close)) / hl_range
        money_flow_volume = money_flow_multiplier * volume
        money_flow_volume = money_flow_volume.fillna(0.0)
        adl: pd.Series = money_flow_volume.cumsum()
        return adl

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from ADL/signal-line crossovers."""
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.signal_period + 1:
                continue

            close = df["close"]
            volume = df["volume"] if "volume" in df.columns else None
            if volume is None:
                continue

            adl = self._calculate_adl(df)
            signal_line = adl.rolling(window=self.signal_period).mean()

            current_adl = adl.iloc[-1]
            current_signal = signal_line.iloc[-1]
            prev_adl = adl.iloc[-2]
            prev_signal = signal_line.iloc[-2]
            current_price = close.iloc[-1]
            timestamp = df.index[-1]

            if (
                pd.isna(current_adl)
                or pd.isna(current_signal)
                or pd.isna(prev_adl)
                or pd.isna(prev_signal)
                or pd.isna(current_price)
                or current_price == 0
            ):
                continue

            if prev_adl <= prev_signal and current_adl > current_signal:
                if current_signal != 0:
                    strength = min(
                        1.0,
                        abs(current_adl - current_signal) / abs(current_signal) + 0.5,
                    )
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "adl": float(current_adl),
                            "signal_line": float(current_signal),
                            "signal_period": self.signal_period,
                            "signal_type": "adl_cross_above",
                        },
                    )
                )
            elif prev_adl >= prev_signal and current_adl < current_signal:
                if current_signal != 0:
                    strength = min(
                        1.0,
                        abs(current_signal - current_adl) / abs(current_signal) + 0.5,
                    )
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "adl": float(current_adl),
                            "signal_line": float(current_signal),
                            "signal_period": self.signal_period,
                            "signal_type": "adl_cross_below",
                        },
                    )
                )

        return signals


class NegativeVolumeIndexStrategy(Strategy):
    """Negative Volume Index (NVI) Strategy.

    The Negative Volume Index tracks cumulative price change on days when
    volume decreases, starting from a base of 1000.0:

    - If volume_t < volume_{t-1}: NVI_t = NVI_{t-1} * (1 + (close_t - close_{t-1}) / close_{t-1})
    - Otherwise: NVI_t = NVI_{t-1}

    Trading signals are generated when the NVI crosses above/below its
    exponential moving average.


    Examples:
        >>> from quant_trading.strategies.examples import NegativeVolumeIndexStrategy
        >>> s = NegativeVolumeIndexStrategy(period=255)
        >>> s.period
        255
    """

    def __init__(
        self,
        period: int = 255,
        name: str = "Negative_Volume_Index",
    ) -> None:
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_nvi(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"]
        volume = df["volume"]
        nvi = pd.Series(1000.0, index=df.index, dtype=float)
        for i in range(1, len(df)):
            if volume.iloc[i] < volume.iloc[i - 1] and close.iloc[i - 1] != 0:
                nvi.iloc[i] = float(
                    nvi.iloc[i - 1]
                    * (1.0 + (close.iloc[i] - close.iloc[i - 1]) / close.iloc[i - 1])
                )
            else:
                nvi.iloc[i] = float(nvi.iloc[i - 1])
        return cast(pd.Series, nvi)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            nvi = self._calculate_nvi(df)
            ema = nvi.ewm(span=self.period, adjust=False).mean()
            current_nvi = nvi.iloc[-1]
            prev_nvi = nvi.iloc[-2]
            current_ema = ema.iloc[-1]
            prev_ema = ema.iloc[-2]
            timestamp = df.index[-1]
            if (
                pd.isna(current_nvi)
                or pd.isna(prev_nvi)
                or pd.isna(current_ema)
                or pd.isna(prev_ema)
            ):
                continue
            if prev_nvi <= prev_ema and current_nvi > current_ema:
                strength = min(
                    1.0,
                    abs(float(current_nvi - current_ema))
                    / (abs(float(current_nvi)) + abs(float(current_ema)) + 1e-12),
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={"nvi": float(current_nvi), "ema": float(current_ema)},
                    )
                )
            elif prev_nvi >= prev_ema and current_nvi < current_ema:
                strength = min(
                    1.0,
                    abs(float(current_nvi - current_ema))
                    / (abs(float(current_nvi)) + abs(float(current_ema)) + 1e-12),
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={"nvi": float(current_nvi), "ema": float(current_ema)},
                    )
                )
        return signals


class PositiveVolumeIndexStrategy(Strategy):
    """Positive Volume Index (PVI) Strategy.

    The Positive Volume Index tracks cumulative price change on days when
    volume increases, starting from a base of 1000.0:

    - If volume_t > volume_{t-1}: PVI_t = PVI_{t-1} * (1 + (close_t - close_{t-1}) / close_{t-1})
    - Otherwise: PVI_t = PVI_{t-1}

    Trading signals are generated when the PVI crosses above/below its
    exponential moving average.


    Examples:
        >>> from quant_trading.strategies.examples import PositiveVolumeIndexStrategy
        >>> s = PositiveVolumeIndexStrategy(period=255)
        >>> s.period
        255
    """

    def __init__(
        self,
        period: int = 255,
        name: str = "Positive_Volume_Index",
    ) -> None:
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_pvi(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"]
        volume = df["volume"]
        pvi = pd.Series(1000.0, index=df.index, dtype=float)
        for i in range(1, len(df)):
            if volume.iloc[i] > volume.iloc[i - 1] and close.iloc[i - 1] != 0:
                pvi.iloc[i] = pvi.iloc[i - 1] * (
                    1.0 + (close.iloc[i] - close.iloc[i - 1]) / close.iloc[i - 1]
                )
            else:
                pvi.iloc[i] = pvi.iloc[i - 1]
        return cast(pd.Series, pvi)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            pvi = self._calculate_pvi(df)
            ema = pvi.ewm(span=self.period, adjust=False).mean()
            current_pvi = pvi.iloc[-1]
            prev_pvi = pvi.iloc[-2]
            current_ema = ema.iloc[-1]
            prev_ema = ema.iloc[-2]
            timestamp = df.index[-1]
            if (
                pd.isna(current_pvi)
                or pd.isna(prev_pvi)
                or pd.isna(current_ema)
                or pd.isna(prev_ema)
            ):
                continue
            if prev_pvi <= prev_ema and current_pvi > current_ema:
                strength = min(
                    1.0,
                    abs(float(current_pvi - current_ema))
                    / (abs(float(current_pvi)) + abs(float(current_ema)) + 1e-12),
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={"pvi": float(current_pvi), "ema": float(current_ema)},
                    )
                )
            elif prev_pvi >= prev_ema and current_pvi < current_ema:
                strength = min(
                    1.0,
                    abs(float(current_pvi - current_ema))
                    / (abs(float(current_pvi)) + abs(float(current_ema)) + 1e-12),
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={"pvi": float(current_pvi), "ema": float(current_ema)},
                    )
                )
        return signals


class StochRSIStrategy(Strategy):
    """Stochastic RSI (StochRSI) Strategy.

    The Stochastic RSI applies the Stochastic Oscillator formula to RSI values
    rather than price, measuring the location of RSI relative to its high/low
    range over a given period.

    Trading signals:
    - Buy when %K crosses above %D in oversold territory (< 20)
    - Sell when %K crosses below %D in overbought territory (> 80)
    - Optional: Buy/sell on %K crossing the 50 level (mid-line)


    Examples:
        >>> from quant_trading.strategies.examples import StochRSIStrategy
        >>> s = StochRSIStrategy(rsi_period=14, stoch_period=14, k_period=3, d_period=3)
        >>> s.rsi_period, s.stoch_period, s.k_period, s.d_period
        (14, 14, 3, 3)
    """

    def __init__(
        self,
        rsi_period: int = 14,
        stoch_period: int = 14,
        k_period: int = 3,
        d_period: int = 3,
        oversold: float = 20,
        overbought: float = 80,
        use_midline: bool = False,
        name: str = "StochRSI",
    ) -> None:
        super().__init__(
            name,
            {
                "rsi_period": rsi_period,
                "stoch_period": stoch_period,
                "k_period": k_period,
                "d_period": d_period,
                "oversold": oversold,
                "overbought": overbought,
                "use_midline": use_midline,
            },
        )
        self.rsi_period = rsi_period
        self.stoch_period = stoch_period
        self.k_period = k_period
        self.d_period = d_period
        self.oversold = oversold
        self.overbought = overbought
        self.use_midline = use_midline
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.rsi_period = _validate_int_init_param(
            self.rsi_period,
            "rsi_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.stoch_period = _validate_int_init_param(
            self.stoch_period,
            "stoch_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.k_period = _validate_int_init_param(
            self.k_period,
            "k_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.d_period = _validate_int_init_param(
            self.d_period,
            "d_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.oversold,
            "oversold",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        _validate_init_param(
            self.overbought,
            "overbought",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        if self.oversold >= self.overbought:
            raise ValueError("invalid oversold: the value must be less than overbought")

    def _calculate_rsi(self, close: pd.Series) -> pd.Series:
        delta = close.diff()
        gain = delta.where(delta > 0, 0.0)
        loss = -delta.where(delta < 0, 0.0)
        avg_gain = gain.ewm(
            alpha=1.0 / self.rsi_period, min_periods=self.rsi_period, adjust=False
        ).mean()
        avg_loss = loss.ewm(
            alpha=1.0 / self.rsi_period, min_periods=self.rsi_period, adjust=False
        ).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))
        return cast(pd.Series, rsi.fillna(100.0))

    def _calculate_stoch_rsi(self, close: pd.Series) -> tuple[pd.Series, pd.Series]:
        rsi = self._calculate_rsi(close)
        rsi_min = rsi.rolling(window=self.stoch_period).min()
        rsi_max = rsi.rolling(window=self.stoch_period).max()
        stoch_rsi = 100 * (rsi - rsi_min) / (rsi_max - rsi_min)
        k_percent = stoch_rsi.rolling(window=self.k_period).mean()
        d_percent = k_percent.rolling(window=self.d_period).mean()
        return k_percent, d_percent

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals = []
        for symbol, df in data.items():
            min_required = self.rsi_period + self.stoch_period + self.k_period + self.d_period + 5
            if len(df) < min_required:
                continue
            close = df["close"]
            k_percent, d_percent = self._calculate_stoch_rsi(close)
            current_k = k_percent.iloc[-1]
            current_d = d_percent.iloc[-1]
            prev_k = k_percent.iloc[-2]
            prev_d = d_percent.iloc[-2]
            current_price = close.iloc[-1]
            timestamp = df.index[-1]
            if pd.isna(current_k) or pd.isna(current_d) or pd.isna(prev_k) or pd.isna(prev_d):
                continue
            if prev_k <= prev_d and current_k > current_d and current_k < self.oversold:
                strength = min(1.0, (self.oversold - current_k) / self.oversold + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "k_percent": float(current_k),
                            "d_percent": float(current_d),
                            "signal_type": "oversold_crossover",
                        },
                    )
                )
            elif prev_k >= prev_d and current_k < current_d and current_k > self.overbought:
                strength = min(1.0, (current_k - self.overbought) / (100 - self.overbought) + 0.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "k_percent": float(current_k),
                            "d_percent": float(current_d),
                            "signal_type": "overbought_crossover",
                        },
                    )
                )
            elif self.use_midline:
                if prev_k <= 50 and current_k > 50:
                    strength = min(1.0, abs(current_k - 50) / 50 * 0.5 + 0.3)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="buy",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "k_percent": float(current_k),
                                "d_percent": float(current_d),
                                "signal_type": "midline_cross_up",
                            },
                        )
                    )
                elif prev_k >= 50 and current_k < 50:
                    strength = min(1.0, abs(50 - current_k) / 50 * 0.5 + 0.3)
                    signals.append(
                        Signal(
                            symbol=symbol,
                            action="sell",
                            strength=strength,
                            price=current_price,
                            timestamp=timestamp,
                            metadata={
                                "k_percent": float(current_k),
                                "d_percent": float(current_d),
                                "signal_type": "midline_cross_down",
                            },
                        )
                    )
        return signals


class ChoppinessIndexStrategy(Strategy):
    """Choppiness Index strategy.

    The Choppiness Index (CHOP) measures whether the market is trending or
    choppy. Values above a high threshold indicate choppy/consolidating
    markets (range-bound), values below a low threshold indicate trending
    markets. This implementation uses a crossover approach: when CHOP crosses
    below the low threshold it suggests a trending environment (buy signal),
    when CHOP crosses above the high threshold it suggests choppy environment
    (sell signal / exit trend).


    Examples:
        >>> from quant_trading.strategies.examples import ChoppinessIndexStrategy
        >>> s = ChoppinessIndexStrategy(period=14)
        >>> s.period
        14
    """

    def __init__(
        self,
        period: int = 14,
        low_threshold: float = 38.2,
        high_threshold: float = 61.8,
        name: str = "Choppiness_Index",
    ) -> None:
        super().__init__(name=name)
        self.period = period
        self.low_threshold = low_threshold
        self.high_threshold = high_threshold
        self.parameters = {
            "period": period,
            "low_threshold": low_threshold,
            "high_threshold": high_threshold,
        }
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.low_threshold,
            "low_threshold",
            lambda v: v >= 0,
            "the value must be non-negative",
        )
        _validate_init_param(
            self.high_threshold,
            "high_threshold",
            lambda v: v <= 100,
            "the value must be at most 100",
        )
        if self.low_threshold >= self.high_threshold:
            raise ValueError("invalid low_threshold: the value must be less than high_threshold")

    def _calculate_choppiness_index(self, df: pd.DataFrame) -> pd.Series:
        """Calculate Choppiness Index."""
        high = df["high"]
        low = df["low"]
        close = df["close"]

        # True Range
        tr1 = high - low
        tr2 = abs(high - close.shift(1))
        tr3 = abs(low - close.shift(1))
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

        # Sum of True Range over period
        atr_sum = tr.rolling(window=self.period).sum()

        # Highest high and lowest low over period
        hh = high.rolling(window=self.period).max()
        ll = low.rolling(window=self.period).min()

        # Choppiness Index
        range_hl = hh - ll
        # Avoid division by zero
        range_hl = range_hl.replace(0, np.nan)

        # CHOP = 100 * LOG10( SUM(TR, n) / (Highest High(n) - Lowest Low(n)) ) / LOG10(n)
        chop = 100 * np.log10(atr_sum / range_hl) / np.log10(self.period)
        return cast(pd.Series, chop.replace([np.inf, -np.inf], np.nan))

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals = []
        self.validate_parameters()

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue
            if "high" not in df.columns or "low" not in df.columns or "close" not in df.columns:
                continue
            if pd.isna(df["close"].iloc[-1]):
                continue

            chop = self._calculate_choppiness_index(df)
            current_chop = chop.iloc[-1]
            prev_chop = chop.iloc[-2]

            if pd.isna(current_chop) or pd.isna(prev_chop):
                continue

            current_price = df["close"].iloc[-1]
            timestamp = df.index[-1]

            # Cross below low threshold - trending market (buy)
            if prev_chop >= self.low_threshold and current_chop < self.low_threshold:
                if self.low_threshold == 0:
                    strength = 0.5  # pragma: no cover
                else:
                    strength = min(
                        1.0, (self.low_threshold - current_chop) / self.low_threshold + 0.5
                    )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "choppiness_index": float(current_chop),
                            "signal_type": "cross_below_low_threshold",
                            "period": self.period,
                        },
                    )
                )
            # Cross above high threshold - choppy market (sell)
            elif prev_chop <= self.high_threshold and current_chop > self.high_threshold:
                if self.high_threshold >= 100:
                    strength = 0.5  # pragma: no cover
                else:
                    strength = min(
                        1.0,
                        (current_chop - self.high_threshold) / (100 - self.high_threshold) + 0.5,
                    )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "choppiness_index": float(current_chop),
                            "signal_type": "cross_above_high_threshold",
                            "period": self.period,
                        },
                    )
                )
        return signals


class MovingAverageEnvelopeStrategy(Strategy):
    """Moving Average Envelope Strategy.

    Envelopes are percentage-based bands above and below a simple moving
    average::

        upper = sma * (1 + percentage / 100)
        lower = sma * (1 - percentage / 100)

    The strategy is mean-reverting: it buys when the price crosses below the
    lower envelope (oversold) and sells when the price crosses above the
    upper envelope (overbought). Only the crossover between the last two bars
    emits a signal, so a price that lingers outside a band does not repeat.

    Requires a ``"close"`` column.

    Examples:
        >>> from quant_trading.strategies.examples import MovingAverageEnvelopeStrategy
        >>> s = MovingAverageEnvelopeStrategy(period=20, percentage=2.5)
        >>> s.period, s.percentage
        (20, 2.5)
    """

    def __init__(
        self,
        period: int = 20,
        percentage: float = 2.5,
        name: str = "MA_Envelope",
    ) -> None:
        """Initialize the moving average envelope strategy.

        Args:
            period: Lookback window for the simple moving average.
            percentage: Band width as a percent of the SMA; must be positive.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is non-positive or ``percentage`` is not
                positive and finite.

        """
        super().__init__(
            name,
            {
                "period": period,
                "percentage": percentage,
            },
        )
        self.period = period
        self.percentage = percentage
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is non-positive or ``percentage`` is not
                positive and finite.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.percentage,
            "percentage",
            lambda v: v > 0,
            "the value must be positive",
        )

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from envelope crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose close crosses
            the lower envelope (buy) or upper envelope (sell) between the
            last two bars.

        """
        signals: list[Signal] = []
        band = self.percentage / 100.0

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue

            close = df["close"]
            current_price = float(close.iloc[-1])
            prev_price = float(close.iloc[-2])
            if pd.isna(current_price) or pd.isna(prev_price) or current_price == 0:
                continue

            sma = close.rolling(window=self.period).mean()
            current_sma = float(sma.iloc[-1])
            prev_sma = float(sma.iloc[-2])
            if pd.isna(current_sma) or pd.isna(prev_sma):
                continue

            current_upper = current_sma * (1.0 + band)
            current_lower = current_sma * (1.0 - band)
            prev_upper = prev_sma * (1.0 + band)
            prev_lower = prev_sma * (1.0 - band)

            timestamp = df.index[-1]

            # Buy: price crosses below the lower envelope (oversold).
            if prev_price >= prev_lower and current_price < current_lower:
                strength = (
                    min(1.0, (prev_lower - current_price) / prev_lower + 0.5) if prev_lower else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "sma": current_sma,
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "period": self.period,
                            "percentage": self.percentage,
                            "signal_type": "lower_envelope_cross",
                        },
                    )
                )
            # Sell: price crosses above the upper envelope (overbought).
            elif prev_price <= prev_upper and current_price > current_upper:
                strength = (
                    min(1.0, (current_price - prev_upper) / prev_upper + 0.5) if prev_upper else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "sma": current_sma,
                            "upper_band": current_upper,
                            "lower_band": current_lower,
                            "period": self.period,
                            "percentage": self.percentage,
                            "signal_type": "upper_envelope_cross",
                        },
                    )
                )

        return signals


class FisherTransformStrategy(Strategy):
    """Fisher Transform strategy.

    The Fisher Transform turns the median price of a lookback window into an
    approximately Gaussian oscillator, which makes turning points easier to
    see than on the raw price series. The oscillator is compared with a
    one-bar signal line: a buy signal is emitted when the Fisher line crosses
    above its signal line and a sell signal when it crosses below.

    Requires ``"high"``, ``"low"`` and ``"close"`` columns.

    Examples:
        >>> from quant_trading.strategies.examples import FisherTransformStrategy
        >>> s = FisherTransformStrategy(period=9)
        >>> s.period
        9
    """

    def __init__(self, period: int = 9, name: str = "Fisher_Transform") -> None:
        """Initialize the Fisher Transform strategy.

        Args:
            period: Lookback window used to normalize the median price.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is not positive.

        """
        super().__init__(name, {"period": period})
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is not positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_fisher_transform(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Fisher Transform of the median price.

        The median price is normalized into ``[-1, 1]`` over ``period`` bars,
        smoothed recursively (Ehlers' formulation), and then mapped through
        the inverse hyperbolic tangent. Bars without a usable normalization
        window are left as ``NaN``.

        Args:
            df: DataFrame containing ``"high"`` and ``"low"`` columns.

        Returns:
            Series of Fisher Transform values indexed like ``df``.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.strategies.examples import FisherTransformStrategy
            >>> df = pd.DataFrame({"high": [10.0, 11.0, 12.0, 13.0], "low": [8.0, 9.0, 10.0, 11.0]})
            >>> fisher = FisherTransformStrategy(period=2)._calculate_fisher_transform(df)
            >>> round(float(fisher.iloc[-1]), 6)
            5.898213

        """
        median = (df["high"] + df["low"]) / 2.0
        lowest = median.rolling(window=self.period).min()
        highest = median.rolling(window=self.period).max()
        span = (highest - lowest).replace(0.0, np.nan)
        normalized = (2.0 * (median - lowest) / span - 1.0).clip(-0.999, 0.999)

        fisher_values = np.full(len(df), np.nan)
        previous_value = 0.0
        previous_fisher = 0.0
        for i, x in enumerate(normalized.to_numpy(dtype=float)):
            if not np.isfinite(x):
                continue
            previous_value = min(0.999, max(-0.999, 0.33 * 2.0 * x + 0.67 * previous_value))
            previous_fisher = (
                0.5 * math.log((1.0 + previous_value) / (1.0 - previous_value))
                + 0.5 * previous_fisher
            )
            fisher_values[i] = previous_fisher

        return cast(pd.Series, pd.Series(fisher_values, index=df.index))

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Fisher Transform crossovers.

        Args:
            data: Mapping of symbol to a DataFrame with ``"high"``, ``"low"``
                and ``"close"`` columns indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose Fisher line
            crosses its one-bar signal line on the final bar.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue
            if "high" not in df.columns or "low" not in df.columns or "close" not in df.columns:
                continue
            if pd.isna(df["close"].iloc[-1]):
                continue

            fisher = self._calculate_fisher_transform(df)
            signal_line = fisher.shift(1)

            current_fisher = fisher.iloc[-1]
            previous_fisher = fisher.iloc[-2]
            current_signal = signal_line.iloc[-1]
            previous_signal = signal_line.iloc[-2]
            if (
                pd.isna(current_fisher)
                or pd.isna(previous_fisher)
                or pd.isna(current_signal)
                or pd.isna(previous_signal)
            ):
                continue

            current_price = float(df["close"].iloc[-1])
            timestamp = df.index[-1]
            strength = float(min(1.0, abs(current_fisher - current_signal) / 2.0 + 0.5))

            if previous_fisher <= previous_signal and current_fisher > current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fisher": float(current_fisher),
                            "signal_line": float(current_signal),
                            "period": self.period,
                            "signal_type": "bullish_cross",
                        },
                    )
                )
            elif previous_fisher >= previous_signal and current_fisher < current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "fisher": float(current_fisher),
                            "signal_line": float(current_signal),
                            "period": self.period,
                            "signal_type": "bearish_cross",
                        },
                    )
                )

        return signals


class KSTStrategy(Strategy):
    """Know Sure Thing (KST) strategy.

    The KST is a smoothed momentum oscillator that combines four rate-of-change
    windows with weights that favour longer horizons:

    - KST = SMA(ROC(10), 10) + 2*SMA(ROC(15), 10) + 3*SMA(ROC(20), 10)
      + 4*SMA(ROC(30), 15)
    - signal line = SMA(KST, ``signal_period``)

    A buy signal is emitted when the KST crosses above its signal line and a
    sell signal when it crosses below. ``ROC`` values are expressed in percent.

    Requires the ``"close"`` column.

    Examples:
        >>> from quant_trading.strategies.examples import KSTStrategy
        >>> s = KSTStrategy(signal_period=9)
        >>> s.signal_period
        9
    """

    def __init__(self, signal_period: int = 9, name: str = "KST") -> None:
        """Initialize the Know Sure Thing strategy.

        Args:
            signal_period: Smoothing window for the KST signal line.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``signal_period`` is not positive.

        """
        super().__init__(name, {"signal_period": signal_period})
        self.signal_period = signal_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``signal_period`` is not positive.

        """
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_kst(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        """Calculate the KST line and its signal line.

        Args:
            df: DataFrame containing the ``"close"`` column.

        Returns:
            Tuple of the KST series and its smoothed signal series, both
            indexed like ``df`` and ``NaN`` where history is insufficient.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.strategies.examples import KSTStrategy
            >>> df = pd.DataFrame({"close": [float(i) for i in range(1, 61)]})
            >>> kst, signal = KSTStrategy(signal_period=9)._calculate_kst(df)
            >>> round(float(kst.iloc[-1]), 4), round(float(signal.iloc[-1]), 4)
            (808.0563, 985.7872)

        """
        close = df["close"]
        roc = {
            10: close.pct_change(10).rolling(window=10).mean() * 100.0,
            15: close.pct_change(15).rolling(window=10).mean() * 100.0,
            20: close.pct_change(20).rolling(window=10).mean() * 100.0,
            30: close.pct_change(30).rolling(window=15).mean() * 100.0,
        }
        kst = roc[10] + 2.0 * roc[15] + 3.0 * roc[20] + 4.0 * roc[30]
        signal_line = kst.rolling(window=self.signal_period).mean()
        return kst, signal_line

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from KST crossovers.

        Args:
            data: Mapping of symbol to a DataFrame with a ``"close"`` column
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose KST line crosses
            its signal line on the final bar.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < 30 + 15 + self.signal_period:
                continue
            if "close" not in df.columns:
                continue
            if pd.isna(df["close"].iloc[-1]):
                continue

            kst, signal_line = self._calculate_kst(df)
            current_kst = kst.iloc[-1]
            previous_kst = kst.iloc[-2]
            current_signal = signal_line.iloc[-1]
            previous_signal = signal_line.iloc[-2]
            if (
                pd.isna(current_kst)
                or pd.isna(previous_kst)
                or pd.isna(current_signal)
                or pd.isna(previous_signal)
            ):
                continue

            current_price = float(df["close"].iloc[-1])
            timestamp = df.index[-1]
            strength = float(min(1.0, abs(current_kst - current_signal) / 10.0 + 0.5))

            if previous_kst <= previous_signal and current_kst > current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "kst": float(current_kst),
                            "signal_line": float(current_signal),
                            "signal_period": self.signal_period,
                            "signal_type": "bullish_cross",
                        },
                    )
                )
            elif previous_kst >= previous_signal and current_kst < current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "kst": float(current_kst),
                            "signal_line": float(current_signal),
                            "signal_period": self.signal_period,
                            "signal_type": "bearish_cross",
                        },
                    )
                )

        return signals


class TrueStrengthIndexStrategy(Strategy):
    """True Strength Index (TSI) strategy.

    The True Strength Index is a double-smoothed momentum oscillator. Both the
    close-to-close change (momentum) and its absolute value are smoothed by two
    exponential moving averages (a fast ``short_period`` pass followed by a slow
    ``long_period`` pass), and their ratio yields an oscillator bounded between
    -100 and +100:

    - momentum = close - close.shift(1)
    - smoothed(x) = EMA(EMA(x, short_period), long_period)
    - TSI = 100 * smoothed(momentum) / smoothed(|momentum|)
    - signal line = EMA(TSI, signal_period)

    A buy signal is emitted when the TSI crosses above its signal line and a
    sell signal when it crosses below. Requires the ``"close"`` column.

    Examples:
        >>> from quant_trading.strategies.examples import TrueStrengthIndexStrategy
        >>> s = TrueStrengthIndexStrategy(short_period=3, long_period=5)
        >>> s.short_period, s.long_period
        (3, 5)
    """

    def __init__(
        self,
        long_period: int = 25,
        short_period: int = 13,
        signal_period: int = 13,
        name: str = "True_Strength_Index",
    ) -> None:
        """Initialize the True Strength Index strategy.

        Args:
            long_period: Slow EMA span applied to the first-smoothed momentum.
            short_period: Fast EMA span applied to momentum before the slow pass.
            signal_period: EMA span of the TSI signal line.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any period is not positive.

        """
        super().__init__(
            name,
            {
                "long_period": long_period,
                "short_period": short_period,
                "signal_period": signal_period,
            },
        )
        self.long_period = long_period
        self.short_period = short_period
        self.signal_period = signal_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any period is not positive.

        """
        self.long_period = _validate_int_init_param(
            self.long_period,
            "long_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.short_period = _validate_int_init_param(
            self.short_period,
            "short_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.signal_period = _validate_int_init_param(
            self.signal_period,
            "signal_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _double_smooth(self, series: pd.Series) -> pd.Series:
        """Apply the fast-then-slow exponential smoothing used by the TSI.

        Args:
            series: Series to smooth (momentum or its absolute value).

        Returns:
            Series smoothed by ``short_period`` then ``long_period`` EMAs.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.strategies.examples import TrueStrengthIndexStrategy
            >>> s = TrueStrengthIndexStrategy(long_period=3, short_period=2)
            >>> round(float(s._double_smooth(pd.Series([1.0, 2.0, 3.0])).iloc[-1]), 6)
            1.944444

        """
        fast = series.ewm(span=self.short_period, adjust=False).mean()
        return fast.ewm(span=self.long_period, adjust=False).mean()

    def _calculate_tsi(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        """Calculate the TSI line and its signal line.

        Args:
            df: DataFrame containing the ``"close"`` column.

        Returns:
            Tuple of the TSI series and its EMA signal series, both indexed like
            ``df``. Bars without history are ``NaN``; a flat price series has a
            zero denominator and therefore also yields ``NaN``.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.strategies.examples import TrueStrengthIndexStrategy
            >>> df = pd.DataFrame({"close": [1.0, 2.0, 3.0, 2.0, 1.0]})
            >>> tsi, signal = TrueStrengthIndexStrategy(long_period=3, short_period=2, signal_period=2)._calculate_tsi(df)
            >>> round(float(tsi.iloc[-1]), 6), round(float(signal.iloc[-1]), 6)
            (-22.222222, 3.703704)

        """
        momentum = df["close"].diff()
        smoothed = self._double_smooth(momentum)
        smoothed_abs = self._double_smooth(momentum.abs())
        denominator = smoothed_abs.where(smoothed_abs != 0.0)
        tsi = 100.0 * smoothed / denominator
        signal_line = tsi.ewm(span=self.signal_period, adjust=False).mean()
        return cast(pd.Series, tsi), cast(pd.Series, signal_line)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from TSI signal-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame with a ``"close"`` column
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose TSI crosses its
            signal line on the final bar.

        """
        signals: list[Signal] = []
        min_history = self.short_period + self.long_period + self.signal_period

        for symbol, df in data.items():
            if len(df) < min_history:
                continue
            if "close" not in df.columns:
                continue
            current_price = df["close"].iloc[-1]
            if pd.isna(current_price):
                continue

            tsi, signal_line = self._calculate_tsi(df)
            current_tsi = tsi.iloc[-1]
            previous_tsi = tsi.iloc[-2]
            current_signal = signal_line.iloc[-1]
            previous_signal = signal_line.iloc[-2]
            if (
                pd.isna(current_tsi)
                or pd.isna(previous_tsi)
                or pd.isna(current_signal)
                or pd.isna(previous_signal)
            ):
                continue

            timestamp = df.index[-1]
            strength = float(min(1.0, abs(current_tsi - current_signal) / 100.0 + 0.5))
            if previous_tsi <= previous_signal and current_tsi > current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "tsi": float(current_tsi),
                            "signal_line": float(current_signal),
                            "long_period": self.long_period,
                            "short_period": self.short_period,
                            "signal_period": self.signal_period,
                            "signal_type": "bullish_cross",
                        },
                    )
                )
            elif previous_tsi >= previous_signal and current_tsi < current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "tsi": float(current_tsi),
                            "signal_line": float(current_signal),
                            "long_period": self.long_period,
                            "short_period": self.short_period,
                            "signal_period": self.signal_period,
                            "signal_type": "bearish_cross",
                        },
                    )
                )

        return signals


class LinearRegressionChannelStrategy(Strategy):
    """Linear Regression Channel strategy.

    The Linear Regression Channel fits a linear regression line to the closing
    prices over a lookback period and constructs upper and lower channels at a
    specified number of standard deviations from the regression line:

    - regression = OLS(close, t) over the last ``period`` bars
    - middle = regression.predict(t)
    - std = standard deviation of residuals (close - regression.predict(t))
    - upper = middle + ``num_std`` * std
    - lower = middle - ``num_std`` * std

    Trend-following signals:
    - Buy when the regression slope is positive and price crosses below the
      lower channel (pullback in an uptrend)
    - Sell when the regression slope is negative and price crosses above the
      upper channel (rally in a downtrend)

    Requires the ``"close"`` column.

    Examples:
        >>> from quant_trading.strategies.examples import LinearRegressionChannelStrategy
        >>> s = LinearRegressionChannelStrategy(period=20, num_std=2.0)
        >>> s.period, s.num_std
        (20, 2.0)
    """

    def __init__(
        self,
        period: int = 20,
        num_std: float = 2.0,
        name: str = "Linear_Regression_Channel",
    ) -> None:
        """Initialize the Linear Regression Channel strategy.

        Args:
            period: Lookback window for the linear regression fit.
            num_std: Number of standard deviations for the channel width.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is not positive or ``num_std`` is not
                positive.

        """
        super().__init__(
            name,
            {
                "period": period,
                "num_std": num_std,
            },
        )
        self.period = period
        self.num_std = num_std
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is not positive or ``num_std`` is not
                positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.num_std,
            "num_std",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_channel(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Calculate the linear regression channel (middle, upper, lower).

        Args:
            df: DataFrame containing the ``"close"`` column.

        Returns:
            Tuple of (middle, upper, lower) series, each indexed like ``df``.
            Bars without enough history yield ``NaN``.

        Examples:
            >>> import pandas as pd
            >>> import numpy as np
            >>> from quant_trading.strategies.examples import LinearRegressionChannelStrategy
            >>> closes = np.array([100.0 + i * 0.5 + 3.0 * np.sin(i / 3.0) for i in range(30)])
            >>> df = pd.DataFrame({"close": closes})
            >>> middle, upper, lower = LinearRegressionChannelStrategy(period=10, num_std=2.0)._calculate_channel(df)
            >>> round(float(middle.iloc[-1]), 4)
            115.1699
            >>> round(float(upper.iloc[-1]), 4)
            117.1818
            >>> round(float(lower.iloc[-1]), 4)
            113.1579
        """
        close = df["close"]
        n = len(close)
        if n < self.period:
            return (
                pd.Series(np.nan, index=close.index),
                pd.Series(np.nan, index=close.index),
                pd.Series(np.nan, index=close.index),
            )

        if self.period == 1:
            return (
                pd.Series(np.nan, index=close.index),
                pd.Series(np.nan, index=close.index),
                pd.Series(np.nan, index=close.index),
            )

        x = np.arange(self.period, dtype=float)
        x_mean = x.mean()
        x_var = ((x - x_mean) ** 2).sum()

        values = close.to_numpy(dtype=float)
        finite = np.isfinite(values)
        filled = np.where(finite, values, 0.0)
        cumulative = np.concatenate(([0.0], np.cumsum(filled)))
        valid_cumulative = np.concatenate(([0.0], np.cumsum(finite)))
        positions = np.arange(n)
        valid = positions >= self.period - 1
        starts = np.maximum(positions + 1 - self.period, 0)
        right_edges = positions + 1
        counts = valid_cumulative[right_edges] - valid_cumulative[starts]
        complete = valid & (counts == self.period)
        window_sums = np.where(complete, cumulative[right_edges] - cumulative[starts], np.nan)
        means = window_sums / self.period

        weighted_sums = np.full(n, np.nan)
        weighted_sums[self.period - 1 :] = np.correlate(filled, x, mode="valid")
        weighted_sums = np.where(complete, weighted_sums, np.nan)
        covariances = weighted_sums - self.period * x_mean * means
        slopes = covariances / x_var
        intercepts = means - slopes * x_mean

        sse = np.full(n, np.nan)
        ends = np.arange(self.period - 1, n)
        max_chunk_elements = 4_000_000
        chunk_size = max(1, min(4096, max_chunk_elements // self.period))
        for start in range(0, len(ends), chunk_size):
            chunk_ends = ends[start : start + 4096]
            windows = values[chunk_ends[:, None] - self.period + 1 + np.arange(self.period)]
            predictions = intercepts[chunk_ends, None] + slopes[chunk_ends, None] * x
            residuals = windows - predictions
            residuals -= residuals.mean(axis=1, keepdims=True)
            sse[chunk_ends] = np.sum(residuals * residuals, axis=1)

        residual_stds = pd.Series(
            np.sqrt(np.clip(sse, 0.0, None) / (self.period - 1)),
            index=close.index,
        )
        middle = pd.Series(intercepts + slopes * (self.period - 1), index=close.index)
        upper = middle + self.num_std * residual_stds
        lower = middle - self.num_std * residual_stds

        return middle, upper, lower

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trend-following signals from the Linear Regression Channel.

        Buy when slope > 0 and price crosses below lower channel (pullback entry).
        Sell when slope < 0 and price crosses above upper channel (rally entry).

        Args:
            data: Mapping of symbol to a DataFrame with a ``"close"`` column
                indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols meeting the entry criteria
            on the final bar.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            if len(df) < self.period + 1:
                continue
            if "close" not in df.columns:
                continue
            current_price = df["close"].iloc[-1]
            if pd.isna(current_price):
                continue

            middle, upper, lower = self._calculate_channel(df)
            current_middle = middle.iloc[-1]
            current_upper = upper.iloc[-1]
            current_lower = lower.iloc[-1]
            previous_price = df["close"].iloc[-2]

            if pd.isna(current_middle) or pd.isna(current_upper) or pd.isna(current_lower):
                continue

            # Compute slope at current bar (from the rolling regression)
            # The slope is the derivative of the middle line
            slope = (middle.iloc[-1] - middle.iloc[-2]) if len(middle) >= 2 else 0.0
            if pd.isna(slope):
                continue

            timestamp = df.index[-1]

            # Buy: positive slope (uptrend) and price crosses below lower channel
            if slope > 0 and previous_price >= current_lower and current_price < current_lower:
                # Strength based on how far below the channel we are relative to channel width
                channel_width = current_upper - current_lower
                if channel_width > 0:
                    strength = float(
                        min(1.0, (current_lower - current_price) / channel_width + 0.5)
                    )
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "middle": float(current_middle),
                            "upper": float(current_upper),
                            "lower": float(current_lower),
                            "slope": float(slope),
                            "period": self.period,
                            "num_std": self.num_std,
                            "signal_type": "uptrend_pullback",
                        },
                    )
                )
            # Sell: negative slope (downtrend) and price crosses above upper channel
            elif slope < 0 and previous_price <= current_upper and current_price > current_upper:
                channel_width = current_upper - current_lower
                if channel_width > 0:
                    strength = float(
                        min(1.0, (current_price - current_upper) / channel_width + 0.5)
                    )
                else:
                    strength = 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "middle": float(current_middle),
                            "upper": float(current_upper),
                            "lower": float(current_lower),
                            "slope": float(slope),
                            "period": self.period,
                            "num_std": self.num_std,
                            "signal_type": "downtrend_rally",
                        },
                    )
                )

        return signals


class RelativeVigorIndexStrategy(Strategy):
    """Relative Vigor Index (RVI) strategy.

    The Relative Vigor Index is a momentum oscillator that measures the
    conviction of a price move by comparing the closing price to the opening
    price relative to the trading range. The standard formulation uses a
    4-period symmetric weighting for both numerator and denominator:

    - Numerator = (close - open) + 2*(close_{t-1} - open_{t-1}) +
                  2*(close_{t-2} - open_{t-2}) + (close_{t-3} - open_{t-3})
    - Denominator = (high - low) + 2*(high_{t-1} - low_{t-1}) +
                    2*(high_{t-2} - low_{t-2}) + (high_{t-3} - low_{t-3})
    - RVI = SMA(numerator, period) / SMA(denominator, period)
    - Signal line = (RVI + 2*RVI_{t-1} + 2*RVI_{t-2} + RVI_{t-3}) / 6

    A buy signal is emitted when the RVI crosses above its signal line and a
    sell signal when it crosses below. Requires ``"open"``, ``"high"``,
    ``"low"``, and ``"close"`` columns.

    Examples:
        >>> from quant_trading.strategies.examples import RelativeVigorIndexStrategy
        >>> s = RelativeVigorIndexStrategy(period=10)
        >>> s.period
        10
    """

    def __init__(
        self,
        period: int = 10,
        name: str = "Relative_Vigor_Index",
    ) -> None:
        """Initialize the Relative Vigor Index strategy.

        Args:
            period: Lookback window for the RVI smoothing (SMA).
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If ``period`` is not positive.

        """
        super().__init__(
            name,
            {
                "period": period,
            },
        )
        self.period = period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` is not positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_rvi(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        """Calculate the RVI line and its signal line.

        Args:
            df: DataFrame containing ``"open"``, ``"high"``, ``"low"``,
                and ``"close"`` columns.

        Returns:
            Tuple of the RVI series and its signal series, both indexed like
            ``df``. Bars without enough history yield ``NaN``; a zero
            denominator also yields ``NaN``.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.strategies.examples import RelativeVigorIndexStrategy
            >>> df = pd.DataFrame({"open": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0], "high": [101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0, 110.0], "low": [99.0, 100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0], "close": [100.5, 101.5, 102.5, 103.5, 104.5, 105.5, 106.5, 107.5, 108.5, 109.5]})
            >>> rvi, signal = RelativeVigorIndexStrategy(period=4)._calculate_rvi(df)
            >>> round(float(rvi.iloc[-1]), 6)
            0.25
            >>> round(float(signal.iloc[-1]), 6)
            0.25

        """
        close = df["close"]
        open_ = df["open"]
        high = df["high"]
        low = df["low"]

        # 4-period symmetric weighting for numerator and denominator
        num = (
            (close - open_)
            + 2.0 * (close.shift(1) - open_.shift(1))
            + 2.0 * (close.shift(2) - open_.shift(2))
            + (close.shift(3) - open_.shift(3))
        )
        den = (
            (high - low)
            + 2.0 * (high.shift(1) - low.shift(1))
            + 2.0 * (high.shift(2) - low.shift(2))
            + (high.shift(3) - low.shift(3))
        )

        num_sma = num.rolling(window=self.period, min_periods=self.period).mean()
        den_sma = den.rolling(window=self.period, min_periods=self.period).mean()

        denominator = den_sma.where(den_sma != 0.0)
        rvi = num_sma / denominator

        # Signal line: (RVI + 2*RVI_{t-1} + 2*RVI_{t-2} + RVI_{t-3}) / 6
        signal = (rvi + 2.0 * rvi.shift(1) + 2.0 * rvi.shift(2) + rvi.shift(3)) / 6.0

        return cast(pd.Series, rvi), cast(pd.Series, signal)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from RVI signal-line crossovers.

        Args:
            data: Mapping of symbol to a DataFrame with ``"open"``, ``"high"``,
                ``"low"``, and ``"close"`` columns indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose RVI crosses its
            signal line on the final bar.

        """
        signals: list[Signal] = []
        min_history = self.period + 3  # period for SMA + 3 for signal line weighting

        for symbol, df in data.items():
            if len(df) < min_history:
                continue
            required_cols = {"open", "high", "low", "close"}
            if not required_cols.issubset(df.columns):
                continue
            current_price = df["close"].iloc[-1]
            if pd.isna(current_price):
                continue

            rvi, signal_line = self._calculate_rvi(df)
            current_rvi = rvi.iloc[-1]
            previous_rvi = rvi.iloc[-2]
            current_signal = signal_line.iloc[-1]
            previous_signal = signal_line.iloc[-2]
            if (
                pd.isna(current_rvi)
                or pd.isna(previous_rvi)
                or pd.isna(current_signal)
                or pd.isna(previous_signal)
            ):
                continue

            timestamp = df.index[-1]
            strength = float(min(1.0, abs(current_rvi - current_signal) / 2.0 + 0.5))
            if previous_rvi <= previous_signal and current_rvi > current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "rvi": float(current_rvi),
                            "signal_line": float(current_signal),
                            "period": self.period,
                            "signal_type": "bullish_cross",
                        },
                    )
                )
            elif previous_rvi >= previous_signal and current_rvi < current_signal:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "rvi": float(current_rvi),
                            "signal_line": float(current_signal),
                            "period": self.period,
                            "signal_type": "bearish_cross",
                        },
                    )
                )

        return signals


class CoppockCurveStrategy(Strategy):
    """Coppock Curve Strategy.

    The Coppock Curve is a long-term momentum indicator that adds two rates of
    change together and smooths the result with a weighted moving average:

    - ``ROC_long = (close - close[long_period]) / close[long_period] * 100``
    - ``ROC_short = (close - close[short_period]) / close[short_period] * 100``
    - ``Coppock = WMA(ROC_long + ROC_short, wma_period)``

    The curve oscillates around zero. A positive reading means long-term
    momentum is expanding; a negative reading means it is contracting.

    Trading signals:
    - Buy when the Coppock Curve crosses above zero (momentum turns up).
    - Sell when the Coppock Curve crosses below zero (momentum turns down).

    Requires a ``"close"`` column.


    Examples:
        >>> from quant_trading.strategies.examples import CoppockCurveStrategy
        >>> s = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        >>> s.long_period
        14
        >>> s.short_period
        11
        >>> s.wma_period
        10
    """

    def __init__(
        self,
        long_period: int = 14,
        short_period: int = 11,
        wma_period: int = 10,
        name: str = "Coppock_Curve",
    ) -> None:
        super().__init__(
            name,
            {
                "long_period": long_period,
                "short_period": short_period,
                "wma_period": wma_period,
            },
        )
        self.long_period = long_period
        self.short_period = short_period
        self.wma_period = wma_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.long_period = _validate_int_init_param(
            self.long_period,
            "long_period",
            lambda value: value > 0,
            "the value must be positive",
        )
        self.short_period = _validate_int_init_param(
            self.short_period,
            "short_period",
            lambda value: value > 0,
            "the value must be positive",
        )
        self.wma_period = _validate_int_init_param(
            self.wma_period,
            "wma_period",
            lambda value: value > 0,
            "the value must be positive",
        )

    def _wma(self, series: pd.Series, period: int) -> pd.Series:
        values = series.to_numpy(dtype=float, na_value=np.nan)
        n = len(values)
        kernel = np.arange(period, 0, -1, dtype=float)
        numer = np.convolve(kernel, values, mode="full")[:n]
        length = np.minimum(np.arange(1, n + 1), period)
        denom = length * period - length * (length - 1) / 2.0
        return pd.Series(numer / denom, index=series.index)

    def _rate_of_change(self, close: pd.Series, period: int) -> pd.Series:
        prev = close.shift(period)
        roc = (close - prev) / prev * 100.0
        return cast(pd.Series, roc.replace([np.inf, -np.inf], np.nan))

    def _coppock_curve(self, close: pd.Series) -> pd.Series:
        roc_long = self._rate_of_change(close, self.long_period)
        roc_short = self._rate_of_change(close, self.short_period)
        combined = roc_long + roc_short
        return self._wma(combined, self.wma_period)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        min_history = self.long_period + self.wma_period + 2
        for symbol, df in data.items():
            if len(df) < min_history:
                continue
            close = df["close"]
            current_price = close.iloc[-1]
            if pd.isna(current_price) or current_price == 0:
                continue
            coppock = self._coppock_curve(close)
            curr = coppock.iloc[-1]
            prev = coppock.iloc[-2]
            timestamp = df.index[-1]
            if pd.isna(curr) or pd.isna(prev):
                continue
            strength = min(1.0, abs(float(curr)) / (abs(float(curr)) + 100.0))
            if prev <= 0 and curr > 0:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "coppock": float(curr),
                            "coppock_prev": float(prev),
                            "long_period": self.long_period,
                            "short_period": self.short_period,
                            "wma_period": self.wma_period,
                            "signal_type": "coppock_cross_above_zero",
                        },
                    )
                )
            elif prev >= 0 and curr < 0:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=float(current_price),
                        timestamp=timestamp,
                        metadata={
                            "coppock": float(curr),
                            "coppock_prev": float(prev),
                            "long_period": self.long_period,
                            "short_period": self.short_period,
                            "wma_period": self.wma_period,
                            "signal_type": "coppock_cross_below_zero",
                        },
                    )
                )
        return signals


class KAMA(Strategy):
    """Kaufman's Adaptive Moving Average (KAMA) strategy.

    Signals:
        - Buy when price crosses above the KAMA line
        - Sell when price crosses below the KAMA line

    Parameters:
        period (int): Efficiency ratio lookback (default: 10). Must be positive.
        fast_period (int): Fastest smoothing constant (default: 2). Must be positive
            and less than or equal to ``slow_period``.
        slow_period (int): Slowest smoothing constant (default: 30). Must be
            positive and greater than or equal to ``fast_period``.

    Examples:
        >>> from quant_trading.strategies.examples import KAMA
        >>> s = KAMA(period=10, fast_period=2, slow_period=30)
        >>> s.period, s.fast_period, s.slow_period
        (10, 2, 30)
    """

    def __init__(
        self,
        period: int = 10,
        fast_period: int = 2,
        slow_period: int = 30,
        name: str = "KAMA",
        **kwargs: Any,
    ) -> None:
        """Initialize the KAMA strategy.

        Args:
            period: Efficiency ratio lookback window.
            fast_period: Fastest EMA constant used in the smoothing constant.
            slow_period: Slowest EMA constant used in the smoothing constant.
            name: Strategy name.
            **kwargs: Additional arguments.

        Raises:
            ValueError: If any parameter is invalid, including when
                ``fast_period`` is greater than ``slow_period``.
        """
        super().__init__(
            name,
            {
                "period": period,
                "fast_period": fast_period,
                "slow_period": slow_period,
            },
        )
        self.period = period
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters."""
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.fast_period = _validate_int_init_param(
            self.fast_period,
            "fast_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.slow_period = _validate_int_init_param(
            self.slow_period,
            "slow_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.fast_period > self.slow_period:
            raise ValueError(
                "invalid fast_period: the value must be less than or equal to slow_period"
            )

    def _calculate_kama(self, close: pd.Series) -> pd.Series:
        """Compute Kaufman's Adaptive Moving Average for a close series.

        The efficiency ratio measures how directional price is over ``period``
        bars; the smoothing constant squares an interpolation between the
        fastest and slowest EMA constants, so KAMA tracks fast in strong trends
        and slows down in choppy ranges.

        Args:
            close: Series of closing prices.

        Returns:
            Series of KAMA values aligned with ``close``. The first
            ``period + 1`` values are NaN and KAMA is seeded at close[period].

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.strategies.examples import KAMA
            >>> close = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
            >>> KAMA()._calculate_kama(close).shape[0]
            6
        """
        period = self.period
        fastest = 2.0 / (self.fast_period + 1.0)
        slowest = 2.0 / (self.slow_period + 1.0)

        close = close.astype(float)
        direction = close.diff(period).abs()
        volatility = close.diff().abs().rolling(window=period, min_periods=period).sum()
        er = direction / volatility
        sc = (er * (fastest - slowest) + slowest) ** 2

        close_values = close.to_numpy(dtype=float, copy=False)
        sc_values = sc.to_numpy(dtype=float, copy=False)
        count = len(close_values)
        kama_values = np.full(count, np.nan, dtype=float)
        if count > period:
            kama_values[period] = close_values[period]
            for i in range(period + 1, count):
                previous = kama_values[i - 1]
                smoothing = sc_values[i]
                if np.isnan(previous) or np.isnan(smoothing):
                    kama_values[i] = np.nan
                else:
                    kama_values[i] = previous + smoothing * (close_values[i] - previous)
        return pd.Series(kama_values, index=close.index)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals based on price crossing the KAMA line.

        Args:
            data: Dictionary mapping symbols to OHLCV DataFrames.

        Returns:
            List of trading signals.
        """
        signals: list[Signal] = []
        min_required = self.period + 2
        for symbol, df in data.items():
            if len(df) < min_required:
                continue

            close = df["close"]
            kama = self._calculate_kama(close)

            timestamp = df.index[-1]
            current_price = close.iloc[-1]
            current_kama = kama.iloc[-1]
            prev_price = close.iloc[-2]
            prev_kama = kama.iloc[-2]

            if (
                pd.isna(current_price)
                or pd.isna(current_kama)
                or pd.isna(prev_price)
                or pd.isna(prev_kama)
                or current_price == 0
            ):
                continue

            # Buy when price crosses above the KAMA line.
            if prev_price <= prev_kama and current_price > current_kama:
                strength = (
                    min(1.0, abs(current_price - current_kama) / current_price * 10.0 + 0.5)
                    if current_price
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "kama": current_kama,
                            "signal_type": "cross_above_kama",
                        },
                    )
                )
            # Sell when price crosses below the KAMA line.
            elif prev_price >= prev_kama and current_price < current_kama:
                strength = (
                    min(1.0, abs(current_price - current_kama) / current_price * 10.0 + 0.5)
                    if current_price
                    else 0.5
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "kama": current_kama,
                            "signal_type": "cross_below_kama",
                        },
                    ),
                )
        return signals


class BollingerBandWidthStrategy(Strategy):
    """Bollinger Band Width Strategy.

    Bollinger Band Width (BBW) measures the width of the Bollinger Bands
    relative to the middle band::

        middle = SMA(close, period)
        upper = middle + std_dev * rolling_std(close, period)
        lower = middle - std_dev * rolling_std(close, period)
        bbw = (upper - lower) / middle

    BBW is a volatility indicator: low values signal a volatility squeeze
    (contraction), high values signal an expanded (volatile) regime. The
    strategy buys when BBW crosses below the low threshold (entering a squeeze)
    and sells when BBW crosses above the high threshold (entering expansion).
    Only the crossover between the last two bars emits a signal, so a regime
    that lingers on one side of a threshold does not repeat.

    Requires a ``"close"`` column.

    Examples:
        >>> from quant_trading.strategies.examples import BollingerBandWidthStrategy
        >>> s = BollingerBandWidthStrategy(period=20, std_dev=2.0)
        >>> s.period, s.std_dev
        (20, 2.0)
    """

    def __init__(
        self,
        period: int = 20,
        std_dev: float = 2.0,
        low_threshold: float = 0.05,
        high_threshold: float = 0.15,
        name: str = "BBW",
    ) -> None:
        """Initialize the Bollinger Band Width strategy.

        Args:
            period: Lookback window for the middle SMA and rolling standard
                deviation.
            std_dev: Number of standard deviations for the upper and lower
                bands.
            low_threshold: BBW below this level signals a volatility squeeze
                (buy zone).
            high_threshold: BBW above this level signals an expanded regime
                (sell zone).
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "std_dev": std_dev,
                "low_threshold": low_threshold,
                "high_threshold": high_threshold,
            },
        )
        self.period = period
        self.std_dev = std_dev
        self.low_threshold = low_threshold
        self.high_threshold = high_threshold
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``std_dev`` is non-positive, if
                ``low_threshold`` is negative, if ``high_threshold`` is
                non-positive, or if ``low_threshold`` is not below
                ``high_threshold``.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.std_dev,
            "std_dev",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.low_threshold,
            "low_threshold",
            lambda v: v >= 0,
            "the value must be non-negative",
        )
        _validate_init_param(
            self.high_threshold,
            "high_threshold",
            lambda v: v > 0,
            "the value must be positive",
        )
        if self.low_threshold >= self.high_threshold:
            raise ValueError("invalid low_threshold: the value must be less than high_threshold")

    def _bbw(self, close: pd.Series) -> pd.Series:
        """Calculate the Bollinger Band Width.

        Args:
            close: Series of close prices.

        Returns:
            Series of BBW values aligned with ``close``.

        """
        middle = close.rolling(window=self.period).mean()
        rolling_std = close.rolling(window=self.period).std()
        upper = middle + self.std_dev * rolling_std
        lower = middle - self.std_dev * rolling_std
        return (upper - lower) / middle

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Bollinger Band Width threshold crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose BBW crosses below
            the low threshold (buy) or above the high threshold (sell) between
            the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            # Need enough data for the bands plus the previous BBW value.
            min_required = self.period + 2
            if len(df) < min_required:
                continue
            if "close" not in df.columns:
                continue

            close = pd.to_numeric(df["close"], errors="coerce")
            bbw = self._bbw(close)

            bbw_current = float(bbw.iloc[-1])
            bbw_prev = float(bbw.iloc[-2])
            current_price = float(close.iloc[-1])
            if pd.isna(bbw_current) or pd.isna(bbw_prev) or pd.isna(current_price):
                continue
            if current_price == 0:
                continue

            timestamp = df.index[-1]

            # Buy: BBW crosses below the low threshold (volatility squeeze).
            if bbw_prev >= self.low_threshold and bbw_current < self.low_threshold:
                denom = abs(bbw_prev) + abs(bbw_current)
                strength = min(1.0, abs(bbw_current) / denom + 0.5) if denom > 0 else 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "bbw": bbw_current,
                            "period": self.period,
                            "std_dev": self.std_dev,
                            "low_threshold": self.low_threshold,
                            "high_threshold": self.high_threshold,
                            "signal_type": "bbw_below_low_threshold",
                        },
                    )
                )
            # Sell: BBW crosses above the high threshold (volatility expansion).
            elif bbw_prev <= self.high_threshold and bbw_current > self.high_threshold:
                denom = abs(bbw_prev) + abs(bbw_current)
                strength = min(1.0, abs(bbw_current) / denom + 0.5) if denom > 0 else 0.5
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "bbw": bbw_current,
                            "period": self.period,
                            "std_dev": self.std_dev,
                            "low_threshold": self.low_threshold,
                            "high_threshold": self.high_threshold,
                            "signal_type": "bbw_above_high_threshold",
                        },
                    )
                )

        return signals


class ChaikinVolatilityStrategy(Strategy):
    """Chaikin Volatility Strategy.

    Chaikin Volatility (CVI) measures the volatility of a security by
    comparing the smoothed high-low trading range across a lookback window:

    - ``range = high - low``
    - ``smooth = EMA(range, period)``
    - ``cvi = (smooth - smooth.shift(change_period)) / smooth.shift(change_period) * 100``

    CVI quantifies how much the trading range is expanding (positive) or
    contracting (negative) relative to ``change_period`` bars ago. Trading
    signals use zero-line crossings, consistent with the other range/oscillator
    strategies:

    - Buy when CVI crosses above zero (volatility expanding).
    - Sell when CVI crosses below zero (volatility contracting).

    Only the crossover between the last two bars emits a signal, so a regime
    that lingers on one side of zero does not repeat. Requires ``"high"``,
    ``"low"`` and ``"close"`` columns.

    Examples:
        >>> from quant_trading.strategies.examples import ChaikinVolatilityStrategy
        >>> s = ChaikinVolatilityStrategy(period=10, change_period=10)
        >>> s.period, s.change_period
        (10, 10)
    """

    def __init__(
        self,
        period: int = 10,
        change_period: int = 10,
        name: str = "Chaikin_Volatility",
    ) -> None:
        """Initialize the Chaikin Volatility strategy.

        Args:
            period: Lookback window for the EMA smoothing of the high-low range.
            change_period: Number of bars back used to compute the percentage
                change of the smoothed range.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {"period": period, "change_period": change_period},
        )
        self.period = period
        self.change_period = change_period
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If ``period`` or ``change_period`` is non-positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.change_period = _validate_int_init_param(
            self.change_period,
            "change_period",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_cvi(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Chaikin Volatility series.

        Args:
            df: Frame with ``"high"`` and ``"low"`` columns.

        Returns:
            Series of CVI values aligned with ``df``.

        """
        high = pd.to_numeric(df["high"], errors="coerce")
        low = pd.to_numeric(df["low"], errors="coerce")
        hl_range = high - low
        smooth = hl_range.ewm(span=self.period, adjust=False).mean()
        prev = smooth.shift(self.change_period)
        return (smooth - prev) / prev * 100.0

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Chaikin Volatility zero-line crossings.

        Args:
            data: Mapping of symbol to a DataFrame containing at least ``"high"``,
                ``"low"`` and ``"close"`` columns indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose CVI crosses above
            zero (buy) or below zero (sell) between the last two bars.

        """
        signals: list[Signal] = []

        for symbol, df in data.items():
            # Need enough bars for the EMA lookback, the change lookback and the
            # previous CVI value.
            min_required = self.period + self.change_period + 2
            if len(df) < min_required:
                continue
            if "high" not in df.columns or "low" not in df.columns:
                continue
            if "close" not in df.columns:
                continue

            close = pd.to_numeric(df["close"], errors="coerce")
            current_price = float(close.iloc[-1]) if len(close) else float("nan")
            if not np.isfinite(current_price) or current_price == 0:
                continue

            cvi = self._calculate_cvi(df)
            cvi_current = float(cvi.iloc[-1])
            cvi_prev = float(cvi.iloc[-2])
            # Guard against NaN/inf from a zero (or missing) smoothed range.
            if not np.isfinite(cvi_current) or not np.isfinite(cvi_prev):
                continue

            timestamp = df.index[-1]
            strength = min(1.0, abs(cvi_current) / (abs(cvi_current) + 1.0))

            if cvi_prev <= 0 and cvi_current > 0:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cvi": cvi_current,
                            "period": self.period,
                            "change_period": self.change_period,
                            "signal_type": "cvi_cross_above_zero",
                        },
                    )
                )
            elif cvi_prev >= 0 and cvi_current < 0:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "cvi": cvi_current,
                            "period": self.period,
                            "change_period": self.change_period,
                            "signal_type": "cvi_cross_below_zero",
                        },
                    )
                )
        return signals


class ConnorsRSIStrategy(Strategy):
    """Connors RSI (CRSI) Strategy.

    Combines three components:
    1. RSI of price (default 3-period)
    2. RSI of streak duration (default 2-period)
    3. Percent rank of current return (default 100-period)

    CRSI = (RSI(close, rsi_period) + RSI(streak, streak_period) + PercentRank(close, rank_period)) / 3

    Buys when CRSI is oversold (< oversold threshold, default 20),
    sells when CRSI is overbought (> overbought threshold, default 80).

    Examples:
        >>> from quant_trading.strategies.examples import ConnorsRSIStrategy
        >>> s = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=100, oversold=20, overbought=80)
        >>> s.rsi_period, s.streak_period, s.rank_period
        (3, 2, 100)
    """

    def __init__(
        self,
        rsi_period: int = 3,
        streak_period: int = 2,
        rank_period: int = 100,
        oversold: float = 20,
        overbought: float = 80,
        name: str = "Connors_RSI",
    ) -> None:
        """Initialize the Connors RSI strategy.

        Args:
            rsi_period: Lookback window for the RSI of price.
            streak_period: Lookback window for the RSI of streak duration.
            rank_period: Lookback window for the percent rank of returns.
            oversold: CRSI level below which an asset is considered oversold.
            overbought: CRSI level above which an asset is considered overbought.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "rsi_period": rsi_period,
                "streak_period": streak_period,
                "rank_period": rank_period,
                "oversold": oversold,
                "overbought": overbought,
            },
        )
        self.rsi_period = rsi_period
        self.streak_period = streak_period
        self.rank_period = rank_period
        self.oversold = oversold
        self.overbought = overbought
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If any period is non-positive, thresholds are outside
                ``(0, 100)``, or ``oversold`` is not less than ``overbought``.

        """
        self.rsi_period = _validate_int_init_param(
            self.rsi_period,
            "rsi_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.streak_period = _validate_int_init_param(
            self.streak_period,
            "streak_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.rank_period = _validate_int_init_param(
            self.rank_period,
            "rank_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.oversold,
            "oversold",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        _validate_init_param(
            self.overbought,
            "overbought",
            lambda v: 0 < v < 100,
            "the value must be between 0 and 100",
        )
        if self.oversold >= self.overbought:
            raise ValueError("invalid oversold: the value must be less than overbought")

    def _calculate_rsi(self, series: pd.Series, period: int) -> pd.Series:
        """Calculate the Relative Strength Index for a series.

        Args:
            series: Input series.
            period: Lookback window for the RSI calculation.

        Returns:
            Series of RSI values aligned with ``series``.

        """
        delta = series.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        rsi: pd.Series = 100 - (100 / (1 + rs))
        return rsi

    def _calculate_streak(self, close: pd.Series) -> pd.Series:
        """Calculate the streak duration series.

        A streak is the number of consecutive up or down days. Positive for
        up streaks, negative for down streaks.

        The computation is fully vectorized: each maximal run of identical
        non-zero sign in ``close.diff()`` accumulates 1, 2, 3 ... (scaled by
        the run sign), while flat or NaN days reset to 0. This matches the
        original iterative semantics, including the tie/reset behaviour on
        zero and NaN deltas.

        Args:
            close: Series of close prices.

        Returns:
            Series of streak values aligned with ``close``.

        """
        delta = close.diff().to_numpy(dtype=float)
        sign = np.sign(np.nan_to_num(delta, nan=0.0)).astype(np.int64)
        sign[0] = 0

        n = len(sign)
        is_group_start = np.empty(n, dtype=bool)
        is_group_start[0] = True
        is_group_start[1:] = sign[1:] != sign[:-1]
        group_start_idx = np.maximum.accumulate(np.where(is_group_start, np.arange(n), -1))
        position = np.arange(n) - group_start_idx + 1
        streak = (sign * position).astype(float)
        streak[sign == 0] = 0.0
        streak[0] = 0.0
        return pd.Series(streak, index=close.index)

    def _calculate_percent_rank(self, close: pd.Series, period: int) -> pd.Series:
        """Calculate the percent rank of the current return.

        Args:
            close: Series of close prices.
            period: Lookback window for the percent rank calculation.

        Returns:
            Series of percent rank values (0-100) aligned with ``close``.

        """
        returns = close.pct_change().to_numpy(dtype=float)
        n = len(returns)
        percent_rank = np.full(n, np.nan, dtype=float)
        if n > period:
            # Row k of the sliding window is returns[k : k + period], which is
            # exactly the lookback window for i = k + period; the "current"
            # return is returns[i] = returns[k + period].
            windows = sliding_window_view(returns, period)[: n - period]
            current = returns[period:]
            valid = ~np.isnan(windows)
            # NaN comparisons are False, so they are excluded from the count
            # automatically; dens counts only valid (non-NaN) window values.
            le = windows <= current[:, None]
            counts = le.sum(axis=1)
            dens = valid.sum(axis=1)
            pr_vals = np.full(n - period, 50.0, dtype=float)
            ok = (~np.isnan(current)) & (dens > 0)
            pr_vals[ok] = counts[ok] / dens[ok] * 100.0
            percent_rank[period:] = pr_vals
        return pd.Series(percent_rank, index=close.index)

    def _calculate_crsi(self, df: pd.DataFrame) -> pd.Series:
        """Calculate the Connors RSI series.

        Args:
            df: DataFrame with ``"close"`` column.

        Returns:
            Series of CRSI values aligned with ``df``.

        """
        close = pd.to_numeric(df["close"], errors="coerce")
        rsi_price = self._calculate_rsi(close, self.rsi_period)
        streak = self._calculate_streak(close)
        rsi_streak = self._calculate_rsi(streak, self.streak_period)
        percent_rank = self._calculate_percent_rank(close, self.rank_period)
        crsi = (rsi_price + rsi_streak + percent_rank) / 3.0
        return crsi

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from CRSI crossovers of thresholds.

        Args:
            data: Mapping of symbol to a DataFrame containing at least a
                ``"close"`` column indexed by timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose CRSI crosses the
            oversold or overbought thresholds between the last two bars.

        """
        signals: list[Signal] = []

        min_required = max(self.rsi_period, self.streak_period, self.rank_period) + 2

        for symbol, df in data.items():
            if len(df) < min_required:
                continue

            if "close" not in df.columns:
                continue

            close = pd.to_numeric(df["close"], errors="coerce")
            current_price = float(close.iloc[-1]) if len(close) else float("nan")
            if not np.isfinite(current_price) or current_price == 0:
                continue

            crsi = self._calculate_crsi(df)
            crsi_current = float(crsi.iloc[-1])
            crsi_prev = float(crsi.iloc[-2])

            if not np.isfinite(crsi_current) or not np.isfinite(crsi_prev):
                continue

            timestamp = df.index[-1]
            strength = min(1.0, abs(crsi_current - 50.0) / 50.0)

            if crsi_prev >= self.oversold and crsi_current < self.oversold:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "crsi": crsi_current,
                            "rsi_period": self.rsi_period,
                            "streak_period": self.streak_period,
                            "rank_period": self.rank_period,
                            "signal_type": "crsi_oversold_bounce",
                        },
                    )
                )
            elif crsi_prev <= self.overbought and crsi_current > self.overbought:
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "crsi": crsi_current,
                            "rsi_period": self.rsi_period,
                            "streak_period": self.streak_period,
                            "rank_period": self.rank_period,
                            "signal_type": "crsi_overbought_rejection",
                        },
                    )
                )

        return signals


class ChandeKrollStopStrategy(Strategy):
    """Chande Kroll Stop Strategy.

    A volatility-based trailing-stop trend strategy. Two ATR-scaled stop levels
    are built and then smoothed a second time:

    1. First stage (lookback ``period``)::

           first_high_stop = highest(high, period) - multiplier * ATR(atr_period)
           first_low_stop  = lowest(low, period)  + multiplier * ATR(atr_period)

    2. Second stage (smoothing ``smooth_period``)::

           long_stop  = highest(first_high_stop, smooth_period)
           short_stop = lowest(first_low_stop, smooth_period)

    ``long_stop`` trails a long position (exit / go short when price breaks
    below it); ``short_stop`` trails a short position (exit / go long when
    price breaks above it). A buy signal fires when price crosses above
    ``short_stop`` and a sell signal fires when price crosses below
    ``long_stop``.

    Examples:
        >>> from quant_trading.strategies.examples import ChandeKrollStopStrategy
        >>> s = ChandeKrollStopStrategy(period=10, smooth_period=9, atr_period=9, multiplier=1.0)
        >>> s.period, s.smooth_period, s.atr_period, s.multiplier
        (10, 9, 9, 1.0)
    """

    def __init__(
        self,
        period: int = 10,
        smooth_period: int = 9,
        atr_period: int = 9,
        multiplier: float = 1.0,
        name: str = "Chande_Kroll_Stop",
    ) -> None:
        """Initialize the Chande Kroll Stop strategy.

        Args:
            period: Lookback window for the highest-high / lowest-low stage.
            smooth_period: Lookback window for the second smoothing stage.
            atr_period: Lookback window for the Average True Range.
            multiplier: ATR multiplier applied to the stop distance.
            name: Human-readable name of the strategy.

        Raises:
            ValueError: If any parameter is invalid.

        """
        super().__init__(
            name,
            {
                "period": period,
                "smooth_period": smooth_period,
                "atr_period": atr_period,
                "multiplier": multiplier,
            },
        )
        self.period = period
        self.smooth_period = smooth_period
        self.atr_period = atr_period
        self.multiplier = multiplier
        self.validate_parameters()

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        Raises:
            ValueError: If a period is non-positive or the multiplier is not
                strictly positive.

        """
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.smooth_period = _validate_int_init_param(
            self.smooth_period,
            "smooth_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        self.atr_period = _validate_int_init_param(
            self.atr_period,
            "atr_period",
            lambda v: v > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.multiplier,
            "multiplier",
            lambda v: v > 0,
            "the value must be positive",
        )

    def _calculate_stops(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
        """Compute the long/short trailing stops and ATR series.

        Args:
            df: DataFrame with ``"high"``, ``"low"``, and ``"close"`` columns.

        Returns:
            A ``(long_stop, short_stop, atr)`` tuple of series aligned to ``df``.

        Examples:
            >>> import pandas as pd
            >>> df = pd.DataFrame(
            ...     {"high": [12.0, 11.0, 10.0], "low": [8.0, 7.0, 6.0], "close": [10.0, 9.0, 8.0]},
            ...     index=pd.date_range("2023-01-01", periods=3, freq="D"),
            ... )
            >>> s = ChandeKrollStopStrategy(period=2, smooth_period=2, atr_period=2, multiplier=1.0)
            >>> long_stop, short_stop, atr = s._calculate_stops(df)
            >>> bool(long_stop.notna().iloc[-1])
            True

        """
        high = df["high"]
        low = df["low"]
        close = df["close"]
        prev_close = close.shift(1)

        true_range = pd.concat(
            [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
            axis=1,
        ).max(axis=1)
        atr = true_range.rolling(window=self.atr_period).mean()

        first_high_stop = high.rolling(window=self.period).max() - self.multiplier * atr
        first_low_stop = low.rolling(window=self.period).min() + self.multiplier * atr

        long_stop = first_high_stop.rolling(window=self.smooth_period).max()
        short_stop = first_low_stop.rolling(window=self.smooth_period).min()
        return long_stop, short_stop, atr

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate buy/sell signals from Chande Kroll Stop crossovers.

        Args:
            data: Mapping of symbol to a DataFrame containing at least
                ``"high"``, ``"low"``, and ``"close"`` columns indexed by
                timestamp.

        Returns:
            List of :class:`Signal` objects for symbols whose price crosses
            above ``short_stop`` (buy) or below ``long_stop`` (sell) between
            the last two bars.

        """
        signals: list[Signal] = []
        min_required = max(self.period, self.atr_period) + self.smooth_period + 1

        for symbol, df in data.items():
            if len(df) < min_required:
                continue
            if not {"high", "low", "close"}.issubset(df.columns):
                continue

            close = pd.to_numeric(df["close"], errors="coerce")
            current_price = float(close.iloc[-1]) if len(close) else float("nan")
            prev_price = float(close.iloc[-2]) if len(close) > 1 else float("nan")
            if not np.isfinite(current_price) or not np.isfinite(prev_price):
                continue

            long_stop, short_stop, atr = self._calculate_stops(df)
            long_current = float(long_stop.iloc[-1])
            long_prev = float(long_stop.iloc[-2])
            short_current = float(short_stop.iloc[-1])
            short_prev = float(short_stop.iloc[-2])
            atr_current = float(atr.iloc[-1])

            if not all(
                np.isfinite(v)
                for v in (
                    long_current,
                    long_prev,
                    short_current,
                    short_prev,
                    atr_current,
                )
            ):
                continue
            if short_current == 0 or long_current == 0:
                continue

            timestamp = df.index[-1]
            base_metadata = {
                "atr": atr_current,
                "long_stop": long_current,
                "short_stop": short_current,
                "period": self.period,
                "smooth_period": self.smooth_period,
                "atr_period": self.atr_period,
                "multiplier": self.multiplier,
            }

            if prev_price <= short_prev and current_price > short_current:
                strength = min(1.0, abs(current_price - short_current) / short_current)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={**base_metadata, "signal_type": "short_stop_breakout"},
                    )
                )
            elif prev_price >= long_prev and current_price < long_current:
                strength = min(1.0, abs(current_price - long_current) / long_current)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={**base_metadata, "signal_type": "long_stop_breakdown"},
                    )
                )

        return signals


class KaufmanEfficiencyRatioStrategy(Strategy):
    """Kaufman Efficiency Ratio (KER) strategy.

    KER measures how much of a price move over a lookback window is net
    progress rather than sideways churn::

        ker = abs(close - close.shift(period)) /
              close.diff().abs().rolling(period).sum()

    The ratio is bounded in ``[0, 1]``. A value near ``1`` means the price
    moved almost monotonically over the window; a value near ``0`` means the
    path length was dominated by reversals. A flat window (zero path length)
    is treated as ``0``.

    Signals use a hysteresis band so a new trade requires KER to leave the
    band in the opposite direction:

    - Buy when KER crosses above ``entry_threshold``.
    - Sell when KER crosses below ``exit_threshold``.

    Examples:
        >>> from quant_trading.strategies.examples import KaufmanEfficiencyRatioStrategy
        >>> s = KaufmanEfficiencyRatioStrategy(period=20)
        >>> s.period
        20
    """

    def __init__(
        self,
        period: int = 20,
        entry_threshold: float = 0.30,
        exit_threshold: float = 0.15,
        name: str = "Kaufman_Efficiency_Ratio",
    ) -> None:
        super().__init__(
            name,
            {
                "period": period,
                "entry_threshold": entry_threshold,
                "exit_threshold": exit_threshold,
            },
        )
        self.period = period
        self.entry_threshold = entry_threshold
        self.exit_threshold = exit_threshold
        self.validate_parameters()

    def validate_parameters(self) -> None:
        self.period = _validate_int_init_param(
            self.period,
            "period",
            lambda value: value > 0,
            "the value must be positive",
        )
        _validate_init_param(
            self.entry_threshold,
            "entry_threshold",
            lambda value: 0.0 < value <= 1.0,
            "the value must be greater than 0 and at most 1",
        )
        _validate_init_param(
            self.exit_threshold,
            "exit_threshold",
            lambda value: 0.0 < value <= 1.0,
            "the value must be greater than 0 and at most 1",
        )
        if self.exit_threshold >= self.entry_threshold:
            raise ValueError("invalid exit_threshold: the value must be less than entry_threshold")

    def _calculate_ker(self, df: pd.DataFrame) -> pd.Series:
        close = df["close"]
        values = close.to_numpy(dtype="float64", na_value=np.nan, copy=False)
        n = len(values)
        out = np.full(n, np.nan, dtype="float64")
        if n <= self.period:
            return pd.Series(out, index=close.index)
        net = np.full(n, np.nan, dtype="float64")
        net[self.period :] = np.abs(values[self.period :] - values[: -self.period])
        diff = np.abs(np.diff(values))
        # pandas rolling(window=period).sum() reports NaN whenever the window
        # contains a NaN or the sum overflows to a non-finite value. Track NaN
        # presence per window and coerce non-finite sums to NaN so the fast
        # path matches the pandas reference formula exactly.
        diff_safe = np.where(np.isnan(diff), 0.0, diff)
        cs = np.concatenate(([0.0], np.cumsum(diff_safe)))
        raw_path = cs[self.period :] - cs[: -self.period]
        isnan_diff = np.isnan(diff)
        nan_cum = np.concatenate(([0], np.cumsum(isnan_diff)))
        window_has_nan = (nan_cum[self.period :] - nan_cum[: -self.period]) > 0
        path = np.full(n, np.nan, dtype="float64")
        segment = raw_path.copy()
        segment[window_has_nan] = np.nan
        segment[~np.isfinite(raw_path)] = np.nan
        path[self.period :] = segment
        ker = np.full(n, np.nan, dtype="float64")
        valid = ~np.isnan(path) & ~np.isnan(net) & (path != 0)
        ker[valid] = net[valid] / path[valid]
        ker[path == 0] = 0.0
        ker[np.isinf(ker)] = np.nan
        return pd.Series(ker, index=close.index)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        signals: list[Signal] = []
        self.validate_parameters()
        for symbol, df in data.items():
            if len(df) < self.period + 2:
                continue
            if "close" not in df.columns:
                continue
            close = df["close"]
            if pd.isna(close.iloc[-1]):
                continue

            ker = self._calculate_ker(df)
            current_ker = ker.iloc[-1]
            previous_ker = ker.iloc[-2]
            if pd.isna(current_ker) or pd.isna(previous_ker):
                continue

            current_price = float(close.iloc[-1])
            timestamp = df.index[-1]
            if previous_ker <= self.entry_threshold and current_ker > self.entry_threshold:
                strength = min(
                    1.0,
                    (float(current_ker) - self.entry_threshold) / self.entry_threshold + 0.5,
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="buy",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ker": float(current_ker),
                            "period": self.period,
                            "entry_threshold": self.entry_threshold,
                            "exit_threshold": self.exit_threshold,
                            "signal_type": "ker_cross_above_entry",
                        },
                    )
                )
            elif previous_ker >= self.exit_threshold and current_ker < self.exit_threshold:
                strength = min(
                    1.0,
                    (self.exit_threshold - float(current_ker)) / self.exit_threshold + 0.5,
                )
                signals.append(
                    Signal(
                        symbol=symbol,
                        action="sell",
                        strength=strength,
                        price=current_price,
                        timestamp=timestamp,
                        metadata={
                            "ker": float(current_ker),
                            "period": self.period,
                            "entry_threshold": self.entry_threshold,
                            "exit_threshold": self.exit_threshold,
                            "signal_type": "ker_cross_below_exit",
                        },
                    )
                )
        return signals
