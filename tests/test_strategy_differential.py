"""Differential tests for example strategies against independent references.

Each reference implementation is written directly from the indicator definition
and is deliberately structured differently from the production code (plain loops
and ``numpy``/``pandas`` primitives instead of the production rolling/ewm
helpers).  The tests use a fixed seed, so any mismatch is reproducible and does
not depend on randomness at runtime.

The references cover the last-bar signal semantics used by the example
strategies.  They are not a substitute for the per-strategy deterministic
tests; they pin the exact values and metadata so that future refactors cannot
silently change a signal.
"""

import inspect
import math
from collections.abc import Callable, Sequence
from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies import examples as examples_module
from quant_trading.strategies.base import Signal, Strategy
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


def _diff_make_ohlcv(n: int, rng: np.random.Generator) -> pd.DataFrame:
    """Build a deterministic random OHLCV frame with strictly positive prices."""
    if n == 0:
        df: pd.DataFrame = pd.DataFrame(
            {"open": [], "high": [], "low": [], "close": [], "volume": []},
            index=pd.DatetimeIndex([]),
        )
        return df
    close = 100.0 + np.cumsum(rng.normal(0.0, 1.0, n))
    close = np.abs(close) + 10.0
    high = np.maximum(close, close * (1.0 + rng.uniform(0.0, 0.01, n)))
    low = np.minimum(close, close * (1.0 - rng.uniform(0.0, 0.01, n)))
    high = np.maximum(high, close)
    low = np.minimum(low, close)
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    volume = rng.integers(1000, 100000, n).astype(float)
    index = pd.date_range("2020-01-01", periods=n, freq="D")
    df = pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=index,
    )
    return df


def _diff_signal_rows(signals: list[Signal]) -> list[tuple[str, float, str | None]]:
    """Return a comparable representation of a signal list."""
    return [
        (
            signal.action,
            float(signal.strength),
            signal.metadata.get("signal_type") or signal.metadata.get("crossover_type"),
        )
        for signal in signals
    ]


def _diff_rows_equal(
    got: Sequence[tuple[str, float, str | None]],
    expected: Sequence[tuple[str, float, str | None]],
) -> bool:
    """Compare signal rows, allowing tiny floating-point differences in strength.

    The absolute tolerance covers near-zero strengths, where a last-bit difference
    in the indicator inputs is amplified by the fast/slow difference in the
    strength numerator.
    """
    if len(got) != len(expected):
        return False
    for (got_action, got_strength, got_type), (
        exp_action,
        exp_strength,
        exp_type,
    ) in zip(got, expected):
        if got_action != exp_action or got_type != exp_type:
            return False
        if not math.isclose(got_strength, exp_strength, rel_tol=1e-12, abs_tol=1e-12):
            return False
    return True


def _diff_ichimoku(
    df: pd.DataFrame, tenkan_period: int, kijun_period: int, senkou_b_period: int
) -> list[tuple[str, float, str]]:
    """Reference Ichimoku signal from the standard tenkan/kijun/cloud definitions."""
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n = len(df)
    if n < max(senkou_b_period, kijun_period) + kijun_period:
        return []

    tenkan = np.full(n, np.nan)
    kijun = np.full(n, np.nan)
    for i in range(n):
        if i >= tenkan_period - 1:
            tenkan[i] = (
                high[i - tenkan_period + 1 : i + 1].max() + low[i - tenkan_period + 1 : i + 1].min()
            ) / 2.0
        if i >= kijun_period - 1:
            kijun[i] = (
                high[i - kijun_period + 1 : i + 1].max() + low[i - kijun_period + 1 : i + 1].min()
            ) / 2.0

    span_a = np.full(n, np.nan)
    span_b = np.full(n, np.nan)
    for i in range(n):
        if i >= kijun_period:
            span_a[i] = (tenkan[i - kijun_period] + kijun[i - kijun_period]) / 2.0
        if i >= senkou_b_period + kijun_period - 1:
            span_b[i] = (
                high[i - senkou_b_period - kijun_period + 1 : i - kijun_period + 1].max()
                + low[i - senkou_b_period - kijun_period + 1 : i - kijun_period + 1].min()
            ) / 2.0

    current_tenkan = tenkan[-1]
    current_kijun = kijun[-1]
    previous_tenkan = tenkan[-2]
    previous_kijun = kijun[-2]
    current_span_a = span_a[-1]
    current_span_b = span_b[-1]
    values = (
        current_tenkan,
        current_kijun,
        previous_tenkan,
        previous_kijun,
        current_span_a,
        current_span_b,
        close[-1],
    )
    if not all(math.isfinite(value) for value in values):
        return []

    cloud_top = max(current_span_a, current_span_b)
    cloud_bottom = min(current_span_a, current_span_b)
    if (
        previous_tenkan <= previous_kijun
        and current_tenkan > current_kijun
        and close[-1] > cloud_top
    ):
        strength = min(1.0, (current_tenkan - current_kijun) / current_kijun * 10 + 0.5)
        return [("buy", strength, "tenkan_kijun_bullish_crossover")]
    if (
        previous_tenkan >= previous_kijun
        and current_tenkan < current_kijun
        and close[-1] < cloud_bottom
    ):
        strength = min(1.0, (current_kijun - current_tenkan) / current_kijun * 10 + 0.5)
        return [("sell", strength, "tenkan_kijun_bearish_crossover")]
    return []


def _diff_donchian(
    df: pd.DataFrame, period: int, exit_period: int | None = None
) -> list[tuple[str, float, str]]:
    """Reference Donchian breakout signal using unshifted bands shifted by one."""
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n = len(df)
    exit_window = period if exit_period is None else exit_period
    if n < period + 1:
        return []

    def bands(window: int) -> tuple[np.ndarray, np.ndarray]:
        upper = np.full(n, np.nan)
        lower = np.full(n, np.nan)
        for i in range(n):
            if i >= window - 1:
                upper[i] = high[i - window + 1 : i + 1].max()
                lower[i] = low[i - window + 1 : i + 1].min()
        return upper, lower

    upper, lower = bands(period)
    bands(exit_window)

    def shifted(values: np.ndarray, index: int) -> float:
        return values[index - 1] if index - 1 >= 0 else np.nan

    current_upper = shifted(upper, n - 1)
    current_lower = shifted(lower, n - 1)
    previous_upper = shifted(upper, n - 2)
    previous_lower = shifted(lower, n - 2)
    values = (
        current_upper,
        current_lower,
        previous_upper,
        previous_lower,
        close[-1],
        close[-2],
    )
    if not all(math.isfinite(value) for value in values):
        return []

    if close[-2] <= previous_upper and close[-1] > current_upper:
        strength = min(1.0, (close[-1] - current_upper) / current_upper * 10 + 0.5)
        return [("buy", strength, "upper_breakout")]
    if close[-2] >= previous_lower and close[-1] < current_lower:
        strength = min(1.0, (current_lower - close[-1]) / current_lower * 10 + 0.5)
        return [("sell", strength, "lower_breakdown")]
    return []


def _diff_keltner(
    df: pd.DataFrame,
    ema_period: int,
    atr_period: int,
    multiplier: float,
    use_middle_cross: bool,
) -> list[tuple[str, float, str]]:
    """Reference Keltner breakout/middle-cross signal (EMA + rolling ATR)."""
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n = len(df)
    if n < max(ema_period, atr_period) + 1:
        return []

    close_series = pd.Series(close)
    ema = close_series.ewm(span=ema_period, adjust=False).mean().to_numpy()
    previous_close = np.concatenate([[np.nan], close[:-1]])
    true_range = np.maximum.reduce(
        [high - low, np.abs(high - previous_close), np.abs(low - previous_close)]
    )
    atr = pd.Series(true_range).rolling(window=atr_period).mean().to_numpy()
    upper = ema + multiplier * atr
    lower = ema - multiplier * atr

    values = (
        close[-1],
        ema[-1],
        upper[-1],
        lower[-1],
        close[-2],
        ema[-2],
        upper[-2],
        lower[-2],
    )
    if not all(math.isfinite(value) for value in values):
        return []

    out: list[tuple[str, float, str]] = []
    if close[-2] <= upper[-2] and close[-1] > upper[-1]:
        strength = min(1.0, (close[-1] - upper[-1]) / upper[-1] * 10 + 0.5)
        out.append(("buy", strength, "upper_breakout"))
    elif close[-2] >= lower[-2] and close[-1] < lower[-1]:
        strength = min(1.0, (lower[-1] - close[-1]) / lower[-1] * 10 + 0.5)
        out.append(("sell", strength, "lower_breakout"))
    if use_middle_cross:
        if close[-2] <= ema[-2] and close[-1] > ema[-1]:
            strength = min(1.0, (close[-1] - ema[-1]) / ema[-1] * 10 + 0.5)
            out.append(("buy", strength, "middle_cross_up"))
        elif close[-2] >= ema[-2] and close[-1] < ema[-1]:
            strength = min(1.0, (ema[-1] - close[-1]) / ema[-1] * 10 + 0.5)
            out.append(("sell", strength, "middle_cross_down"))
    return out


def _diff_parabolic_sar(
    df: pd.DataFrame, step: float, max_step: float
) -> list[tuple[str, float, str]]:
    """Reference Parabolic SAR using the documented two-bar initialization."""
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n = len(df)
    if n < 2:
        return []

    sar = np.empty(n)
    trend = np.empty(n, dtype=int)
    extreme = np.empty(n)
    acceleration = np.empty(n)
    if high[1] > high[0]:
        trend[0] = 1
        sar[0] = low[0]
        extreme[0] = high[0]
    else:
        trend[0] = -1
        sar[0] = high[0]
        extreme[0] = low[0]
    acceleration[0] = step

    for i in range(1, n):
        previous_sar = sar[i - 1]
        previous_trend = trend[i - 1]
        previous_extreme = extreme[i - 1]
        previous_acceleration = acceleration[i - 1]
        sar[i] = previous_sar + previous_acceleration * (previous_extreme - previous_sar)

        if previous_trend == 1:
            if sar[i] > low[i]:
                trend[i] = -1
                sar[i] = previous_extreme
                extreme[i] = low[i]
                acceleration[i] = step
            else:
                trend[i] = 1
                if high[i] > previous_extreme:
                    extreme[i] = high[i]
                    acceleration[i] = min(previous_acceleration + step, max_step)
                else:
                    extreme[i] = previous_extreme
                    acceleration[i] = previous_acceleration
        else:
            if sar[i] < high[i]:
                trend[i] = 1
                sar[i] = previous_extreme
                extreme[i] = high[i]
                acceleration[i] = step
            else:
                trend[i] = -1
                if low[i] < previous_extreme:
                    extreme[i] = low[i]
                    acceleration[i] = min(previous_acceleration + step, max_step)
                else:
                    extreme[i] = previous_extreme
                    acceleration[i] = previous_acceleration

    if not math.isfinite(sar[-1]) or not math.isfinite(close[-1]):
        return []
    previous_trend = trend[-2]
    current_trend = trend[-1]
    if current_trend != previous_trend:
        if current_trend == 1:
            return [("buy", 1.0, "trend_reversal_bullish")]
        return [("sell", 1.0, "trend_reversal_bearish")]
    return []


def _diff_cmo(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Chande Momentum Oscillator zero-cross signal."""
    close = df["close"].to_numpy()
    n = len(df)
    if n < period + 2:
        return []

    delta = np.diff(close, prepend=np.nan)
    up = np.where(delta > 0, delta, 0.0)
    down = np.where(delta < 0, -delta, 0.0)
    sum_up = np.full(n, np.nan)
    sum_down = np.full(n, np.nan)
    for i in range(n):
        if i >= period - 1:
            sum_up[i] = up[i - period + 1 : i + 1].sum()
            sum_down[i] = down[i - period + 1 : i + 1].sum()
    denominator = sum_up + sum_down
    safe_denominator = np.where(denominator != 0, denominator, 1.0)
    cmo = np.where(denominator != 0, (sum_up - sum_down) / safe_denominator * 100.0, np.nan)

    if not (math.isfinite(cmo[-1]) and math.isfinite(cmo[-2])):
        return []
    if cmo[-2] <= 0 and cmo[-1] > 0:
        strength = min(1.0, abs(cmo[-1]) / (abs(cmo[-1]) + 100.0))
        return [("buy", strength, "cmo_cross_above_zero")]
    if cmo[-2] >= 0 and cmo[-1] < 0:
        strength = min(1.0, abs(cmo[-1]) / (abs(cmo[-1]) + 100.0))
        return [("sell", strength, "cmo_cross_below_zero")]
    return []


def _diff_true_strength_index(
    df: pd.DataFrame, short_period: int, long_period: int, signal_period: int
) -> list[tuple[str, float, str]]:
    """Reference True Strength Index signal-line crossover."""
    close = df["close"].to_numpy()
    n = len(df)
    if n < short_period + long_period + signal_period:
        return []

    momentum = pd.Series(np.diff(close, prepend=np.nan))
    smoothed = (
        momentum.ewm(span=short_period, adjust=False)
        .mean()
        .ewm(span=long_period, adjust=False)
        .mean()
    )
    smoothed_abs = (
        momentum.abs()
        .ewm(span=short_period, adjust=False)
        .mean()
        .ewm(span=long_period, adjust=False)
        .mean()
    )
    denominator = smoothed_abs.where(smoothed_abs != 0.0)
    tsi = 100.0 * smoothed / denominator
    signal = tsi.ewm(span=signal_period, adjust=False).mean()

    current_tsi = tsi.to_numpy()[-1]
    previous_tsi = tsi.to_numpy()[-2]
    current_signal = signal.to_numpy()[-1]
    previous_signal = signal.to_numpy()[-2]
    if not all(
        math.isfinite(value)
        for value in (current_tsi, previous_tsi, current_signal, previous_signal)
    ):
        return []

    strength = min(1.0, abs(current_tsi - current_signal) / 100.0 + 0.5)
    if previous_tsi <= previous_signal and current_tsi > current_signal:
        return [("buy", strength, "bullish_cross")]
    if previous_tsi >= previous_signal and current_tsi < current_signal:
        return [("sell", strength, "bearish_cross")]
    return []


def _diff_relative_vigor_index(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Relative Vigor Index signal-line crossover."""
    close = df["close"].to_numpy()
    open_ = df["open"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    n = len(df)
    if n < period + 3:
        return []

    def shifted(values: np.ndarray, lag: int) -> np.ndarray:
        result = np.full(n, np.nan)
        if lag < n:
            result[lag:] = values[:-lag]
        return result

    change = close - open_
    numerator = change + 2.0 * shifted(change, 1) + 2.0 * shifted(change, 2) + shifted(change, 3)
    range_ = high - low
    denominator = range_ + 2.0 * shifted(range_, 1) + 2.0 * shifted(range_, 2) + shifted(range_, 3)
    numerator_sma = (
        pd.Series(numerator).rolling(window=period, min_periods=period).mean().to_numpy()
    )
    denominator_sma = (
        pd.Series(denominator).rolling(window=period, min_periods=period).mean().to_numpy()
    )
    safe_denominator = np.where(denominator_sma != 0, denominator_sma, np.nan)
    rvi = numerator_sma / safe_denominator
    rvi_series = pd.Series(rvi)
    signal = (
        rvi_series + 2.0 * rvi_series.shift(1) + 2.0 * rvi_series.shift(2) + rvi_series.shift(3)
    ) / 6.0

    current_rvi = rvi_series.to_numpy()[-1]
    previous_rvi = rvi_series.to_numpy()[-2]
    current_signal = signal.to_numpy()[-1]
    previous_signal = signal.to_numpy()[-2]
    if not all(
        math.isfinite(value)
        for value in (current_rvi, previous_rvi, current_signal, previous_signal)
    ):
        return []

    strength = min(1.0, abs(current_rvi - current_signal) / 2.0 + 0.5)
    if previous_rvi <= previous_signal and current_rvi > current_signal:
        return [("buy", strength, "bullish_cross")]
    if previous_rvi >= previous_signal and current_rvi < current_signal:
        return [("sell", strength, "bearish_cross")]
    return []


def _diff_macd(
    df: pd.DataFrame,
    fast_period: int,
    slow_period: int,
    signal_period: int,
    use_zero_line: bool,
) -> list[tuple[str, float, str]]:
    """Reference MACD / MACD-zero-line crossover."""
    close = df["close"].to_numpy()
    n = len(df)
    if n < slow_period + signal_period + 2:
        return []

    close_series = pd.Series(close)
    macd = (
        close_series.ewm(span=fast_period, adjust=False).mean()
        - close_series.ewm(span=slow_period, adjust=False).mean()
    )
    signal = macd.ewm(span=signal_period, adjust=False).mean()
    histogram = macd - signal

    current_macd = macd.to_numpy()[-1]
    previous_macd = macd.to_numpy()[-2]
    current_signal = signal.to_numpy()[-1]
    previous_signal = signal.to_numpy()[-2]
    current_histogram = histogram.to_numpy()[-1]
    if not all(
        math.isfinite(value)
        for value in (
            current_macd,
            previous_macd,
            current_signal,
            previous_signal,
            current_histogram,
            close[-1],
        )
    ):
        return []

    out: list[tuple[str, float, str]] = []
    if previous_macd <= previous_signal and current_macd > current_signal:
        if current_signal != 0:
            strength = min(1.0, abs(current_macd - current_signal) / abs(current_signal) + 0.5)
        else:
            strength = 0.5
        out.append(("buy", strength, "bullish"))
    elif previous_macd >= previous_signal and current_macd < current_signal:
        if current_signal != 0:
            strength = min(1.0, abs(current_signal - current_macd) / abs(current_signal) + 0.5)
        else:
            strength = 0.5
        out.append(("sell", strength, "bearish"))
    elif use_zero_line:
        if previous_macd <= 0 and current_macd > 0:
            reference = abs(current_signal) if current_signal != 0 else abs(current_macd)
            strength = min(1.0, abs(current_macd) / reference * 0.5 + 0.3) if reference > 0 else 0.5
            out.append(("buy", strength, "zero_line_bullish"))
        elif previous_macd >= 0 and current_macd < 0:
            reference = abs(current_signal) if current_signal != 0 else abs(current_macd)
            strength = min(1.0, abs(current_macd) / reference * 0.5 + 0.3) if reference > 0 else 0.5
            out.append(("sell", strength, "zero_line_bearish"))
    return out


def _diff_macd_histogram(
    df: pd.DataFrame, fast_period: int, slow_period: int, signal_period: int
) -> list[tuple[str, float, str]]:
    """Reference MACD histogram zero-axis crossover."""
    close = df["close"].to_numpy()
    n = len(df)
    if n < slow_period + signal_period + 2:
        return []

    close_series = pd.Series(close)
    macd = (
        close_series.ewm(span=fast_period, adjust=False).mean()
        - close_series.ewm(span=slow_period, adjust=False).mean()
    )
    signal = macd.ewm(span=signal_period, adjust=False).mean()
    histogram = (macd - signal).to_numpy()

    current_histogram = histogram[-1]
    previous_histogram = histogram[-2]
    if not (
        math.isfinite(current_histogram)
        and math.isfinite(previous_histogram)
        and math.isfinite(close[-1])
    ):
        return []

    denominator = abs(previous_histogram) + abs(current_histogram)
    if previous_histogram <= 0.0 and current_histogram > 0.0:
        strength = min(1.0, abs(current_histogram) / denominator + 0.5) if denominator > 0 else 0.5
        return [("buy", strength, "histogram_zero_bullish")]
    if previous_histogram >= 0.0 and current_histogram < 0.0:
        strength = min(1.0, abs(current_histogram) / denominator + 0.5) if denominator > 0 else 0.5
        return [("sell", strength, "histogram_zero_bearish")]
    return []


def _diff_ema_reference(values: np.ndarray, period: int) -> np.ndarray:
    """Recursive EMA (alpha = 2 / (period + 1)) that skips leading NaNs like pandas."""
    alpha = 2.0 / (period + 1.0)
    out = np.full(len(values), np.nan)
    state: float | None = None
    for i, value in enumerate(values):
        if math.isnan(value):
            continue
        if state is None:
            state = float(value)
        else:
            state = (1.0 - alpha) * state + alpha * float(value)
        out[i] = state
    return out


def _diff_eld_ray(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Elder Ray bull/bear power zero-cross signal."""
    if len(df) < period + 2:
        return []
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    ema = _diff_ema_reference(close, period)
    bull_power = high - ema
    bear_power = low - ema
    previous_bull, current_bull = bull_power[-2], bull_power[-1]
    previous_bear, current_bear = bear_power[-2], bear_power[-1]
    if not all(
        math.isfinite(value) for value in (previous_bull, current_bull, previous_bear, current_bear)
    ):
        return []
    if previous_bull <= 0 and current_bull > 0:
        strength = min(1.0, abs(current_bull) / (abs(current_bull) + 1.0))
        return [("buy", strength, "elder_ray_bull_cross")]
    if previous_bear >= 0 and current_bear < 0:
        strength = min(1.0, abs(current_bear) / (abs(current_bear) + 1.0))
        return [("sell", strength, "elder_ray_bear_cross")]
    return []


def _diff_klinger(
    df: pd.DataFrame, fast_period: int, slow_period: int
) -> list[tuple[str, float, str]]:
    """Reference Klinger Oscillator zero-cross signal from the volume force."""
    if len(df) < slow_period + 2:
        return []
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    volume = df["volume"].to_numpy()
    typical_price = (high + low + close) / 3.0
    previous_typical = np.empty_like(typical_price)
    previous_typical[0] = np.nan
    previous_typical[1:] = typical_price[:-1]
    direction = np.where(
        typical_price > previous_typical,
        1.0,
        np.where(typical_price < previous_typical, -1.0, 0.0),
    )
    volume_force = volume * direction * np.abs(typical_price - previous_typical) * 100.0
    ko = _diff_ema_reference(volume_force, fast_period) - _diff_ema_reference(
        volume_force, slow_period
    )
    previous_ko, current_ko = ko[-2], ko[-1]
    if not all(math.isfinite(value) for value in (previous_ko, current_ko)):
        return []
    if previous_ko <= 0 and current_ko > 0:
        strength = min(1.0, abs(current_ko) / (abs(current_ko) + 1.0))
        return [("buy", strength, "klinger_bullish_crossover")]
    if previous_ko >= 0 and current_ko < 0:
        strength = min(1.0, abs(current_ko) / (abs(current_ko) + 1.0))
        return [("sell", strength, "klinger_bearish_crossover")]
    return []


def _diff_sma_reference(values: np.ndarray, window: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(len(values)):
        if i >= window - 1:
            out[i] = values[i - window + 1 : i + 1].mean()
    return out


def _diff_awesome_oscillator(
    df: pd.DataFrame, short_period: int, long_period: int
) -> list[tuple[str, float, str]]:
    """Reference Awesome Oscillator zero-cross signal (median-price SMAs)."""
    if len(df) < long_period + 2:
        return []
    median_price = (df["high"] + df["low"]) / 2.0
    short_sma = _diff_sma_reference(median_price.to_numpy(), short_period)
    long_sma = _diff_sma_reference(median_price.to_numpy(), long_period)
    ao = short_sma - long_sma
    previous_ao, current_ao = ao[-2], ao[-1]
    if not all(math.isfinite(value) for value in (previous_ao, current_ao)):
        return []
    if previous_ao <= 0 and current_ao > 0:
        strength = min(1.0, abs(current_ao) / (abs(current_ao) + 1.0))
        return [("buy", strength, "ao_cross_above_zero")]
    if previous_ao >= 0 and current_ao < 0:
        strength = min(1.0, abs(current_ao) / (abs(current_ao) + 1.0))
        return [("sell", strength, "ao_cross_below_zero")]
    return []


def _diff_kst(df: pd.DataFrame, signal_period: int) -> list[tuple[str, float, str]]:
    """Reference Know Sure Thing line/signal-line crossover signal."""
    if len(df) < 30 + 15 + signal_period:
        return []
    close = df["close"].to_numpy()

    def roc(period: int) -> np.ndarray:
        values = np.full(len(close), np.nan)
        for i in range(len(close)):
            if i >= period:
                values[i] = (close[i] / close[i - period] - 1.0) * 100.0
        return values

    roc_10 = _diff_sma_reference(roc(10), 10)
    roc_15 = _diff_sma_reference(roc(15), 10)
    roc_20 = _diff_sma_reference(roc(20), 10)
    roc_30 = _diff_sma_reference(roc(30), 15)
    kst = roc_10 + 2.0 * roc_15 + 3.0 * roc_20 + 4.0 * roc_30
    signal_line = _diff_sma_reference(kst, signal_period)
    previous_kst, current_kst = kst[-2], kst[-1]
    previous_signal, current_signal = signal_line[-2], signal_line[-1]
    if not all(
        math.isfinite(value)
        for value in (previous_kst, current_kst, previous_signal, current_signal)
    ):
        return []
    strength = min(1.0, abs(current_kst - current_signal) / 10.0 + 0.5)
    if previous_kst <= previous_signal and current_kst > current_signal:
        return [("buy", strength, "bullish_cross")]
    if previous_kst >= previous_signal and current_kst < current_signal:
        return [("sell", strength, "bearish_cross")]
    return []


def _diff_wma_reference(values: np.ndarray, period: int) -> np.ndarray:
    """Reference weighted moving average with partial initial windows."""
    out = np.full(len(values), np.nan)
    for i in range(len(values)):
        window = values[max(0, i - period + 1) : i + 1]
        weights = np.arange(period - len(window) + 1, period + 1, dtype=float)
        out[i] = (weights * window).sum() / weights.sum()
    return out


def _diff_coppock_curve(
    df: pd.DataFrame, long_period: int, short_period: int, wma_period: int
) -> list[tuple[str, float, str]]:
    """Reference Coppock Curve zero-cross signal (ROC sum smoothed by WMA)."""
    if len(df) < long_period + wma_period + 2:
        return []
    close = df["close"].to_numpy()

    def rate_of_change(period: int) -> np.ndarray:
        values = np.full(len(close), np.nan)
        for i in range(len(close)):
            if i >= period and close[i - period] != 0:
                values[i] = (close[i] - close[i - period]) / close[i - period] * 100.0
        return values

    combined = rate_of_change(long_period) + rate_of_change(short_period)
    curve = _diff_wma_reference(combined, wma_period)
    previous, current = curve[-2], curve[-1]
    if not all(math.isfinite(value) for value in (previous, current)):
        return []
    strength = min(1.0, abs(current) / (abs(current) + 100.0))
    if previous <= 0 and current > 0:
        return [("buy", strength, "coppock_cross_above_zero")]
    if previous >= 0 and current < 0:
        return [("sell", strength, "coppock_cross_below_zero")]
    return []


def _diff_ema_aligned(values: np.ndarray, period: int) -> np.ndarray:
    """Recursive EMA aligned with ``values`` that skips NaNs like pandas."""
    alpha = 2.0 / (period + 1.0)
    out = np.full(len(values), np.nan)
    state: float | None = None
    for i, value in enumerate(values):
        if math.isnan(value):
            continue
        if state is None:
            state = float(value)
        else:
            state = (1.0 - alpha) * state + alpha * float(value)
        out[i] = state
    return out


def _diff_obv(
    close: np.ndarray, volume: np.ndarray, signal_period: int
) -> list[tuple[str, float, str]]:
    """Reference OBV signal-line crossover signal."""
    if len(close) < signal_period + 1:
        return []
    obv = np.zeros(len(close))
    for i in range(1, len(close)):
        delta = close[i] - close[i - 1]
        if delta > 0:
            obv[i] = obv[i - 1] + volume[i]
        elif delta < 0:
            obv[i] = obv[i - 1] - volume[i]
    signal = np.full(len(close), np.nan)
    for i in range(signal_period - 1, len(close)):
        signal[i] = obv[i - signal_period + 1 : i + 1].mean()
    previous_obv, current_obv = obv[-2], obv[-1]
    previous_signal, current_signal = signal[-2], signal[-1]
    if not all(
        math.isfinite(value)
        for value in (previous_obv, current_obv, previous_signal, current_signal)
    ):
        return []
    if previous_obv <= previous_signal and current_obv > current_signal:
        if current_signal != 0:
            strength = min(1.0, abs(current_obv - current_signal) / abs(current_signal) + 0.5)
        else:
            strength = 0.5
        return [("buy", strength, "obv_cross_above")]
    if previous_obv >= previous_signal and current_obv < current_signal:
        if current_signal != 0:
            strength = min(1.0, abs(current_signal - current_obv) / abs(current_signal) + 0.5)
        else:
            strength = 0.5
        return [("sell", strength, "obv_cross_below")]
    return []


def _diff_cmf(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Chaikin Money Flow zero-cross signal."""
    if len(df) < period + 1:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    rng = high - low
    multiplier = np.full(len(close), np.nan)
    nonzero = rng != 0
    multiplier[nonzero] = (
        (close[nonzero] - low[nonzero]) - (high[nonzero] - close[nonzero])
    ) / rng[nonzero]
    money_flow = multiplier * volume
    total = np.full(len(close), np.nan)
    volume_total = np.full(len(close), np.nan)
    for i in range(period - 1, len(close)):
        total[i] = money_flow[i - period + 1 : i + 1].sum()
        volume_total[i] = volume[i - period + 1 : i + 1].sum()
    cmf = np.full(len(close), np.nan)
    valid = volume_total != 0
    cmf[valid] = total[valid] / volume_total[valid]
    previous, current = cmf[-2], cmf[-1]
    if not (math.isfinite(previous) and math.isfinite(current)):
        return []
    if previous <= 0 and current > 0:
        return [("buy", min(1.0, abs(current) + 0.5), "cmf_cross_above_zero")]
    if previous >= 0 and current < 0:
        return [("sell", min(1.0, abs(current) + 0.5), "cmf_cross_below_zero")]
    return []


def _diff_force_index(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Force Index EMA zero-cross signal."""
    if len(df) < period + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    raw = np.empty(len(close))
    raw[0] = np.nan
    raw[1:] = (close[1:] - close[:-1]) * volume[1:]
    force_index = _diff_ema_aligned(raw, period)
    previous, current = force_index[-2], force_index[-1]
    if not (math.isfinite(previous) and math.isfinite(current)):
        return []
    if previous <= 0 and current > 0:
        return [
            (
                "buy",
                min(1.0, abs(current) / (abs(current) + 1.0)),
                "force_index_cross_above_zero",
            )
        ]
    if previous >= 0 and current < 0:
        return [
            (
                "sell",
                min(1.0, abs(current) / (abs(current) + 1.0)),
                "force_index_cross_below_zero",
            )
        ]
    return []


def _diff_mfi(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Money Flow Index 50-line crossover signal."""
    if len(df) < period + 1:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    typical_price = (high + low + close) / 3.0
    rng = high - low
    multiplier = np.full(len(close), np.nan)
    nonzero = rng != 0
    multiplier[nonzero] = (
        (close[nonzero] - low[nonzero]) - (high[nonzero] - close[nonzero])
    ) / rng[nonzero]
    money_flow = typical_price * multiplier * volume
    previous_close = np.empty(len(close))
    previous_close[0] = np.nan
    previous_close[1:] = close[:-1]
    up = close > previous_close
    down = close < previous_close
    positive = np.where(up, money_flow, 0.0)
    negative = np.where(down, money_flow, 0.0)
    positive_sum = np.full(len(close), np.nan)
    negative_sum = np.full(len(close), np.nan)
    for i in range(period - 1, len(close)):
        positive_sum[i] = positive[i - period + 1 : i + 1].sum()
        negative_sum[i] = negative[i - period + 1 : i + 1].sum()
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = positive_sum / negative_sum
        mfi = 100.0 - 100.0 / (1.0 + ratio)
    previous, current = mfi[-2], mfi[-1]
    if not (math.isfinite(previous) and math.isfinite(current)):
        return []
    if previous <= 50 and current > 50:
        return [("buy", min(1.0, abs(current - 50.0) / 50.0), "mfi_cross_above_50")]
    if previous >= 50 and current < 50:
        return [("sell", min(1.0, abs(current - 50.0) / 50.0), "mfi_cross_below_50")]
    return []


def _diff_chaikin_oscillator(
    df: pd.DataFrame, fast_period: int, slow_period: int
) -> list[tuple[str, float, str]]:
    """Reference Chaikin Oscillator zero-cross signal (ADL dual EMA)."""
    if len(df) < slow_period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    rng = high - low
    money_flow_volume = np.zeros(len(close))
    nonzero = rng != 0
    money_flow_volume[nonzero] = (
        ((close[nonzero] - low[nonzero]) - (high[nonzero] - close[nonzero]))
        / rng[nonzero]
        * volume[nonzero]
    )
    adl = np.cumsum(money_flow_volume)
    cho = _diff_ema_aligned(adl, fast_period) - _diff_ema_aligned(adl, slow_period)
    previous, current = cho[-2], cho[-1]
    if not (math.isfinite(previous) and math.isfinite(current)):
        return []
    if previous <= 0 and current > 0:
        return [
            (
                "buy",
                min(1.0, abs(current) / (abs(current) + 1.0)),
                "cho_cross_above_zero",
            )
        ]
    if previous >= 0 and current < 0:
        return [
            (
                "sell",
                min(1.0, abs(current) / (abs(current) + 1.0)),
                "cho_cross_below_zero",
            )
        ]
    return []


def _diff_eom(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Ease of Movement EMA zero-cross signal."""
    if len(df) < period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    midpoint = (high + low) / 2.0
    distance = np.empty(len(high))
    distance[0] = np.nan
    distance[1:] = midpoint[1:] - midpoint[:-1]
    emv = distance * (high - low) / volume
    emv[~np.isfinite(emv)] = np.nan
    eom = _diff_ema_aligned(emv, period)
    previous, current = eom[-2], eom[-1]
    if not (math.isfinite(previous) and math.isfinite(current)):
        return []
    if previous <= 0 and current > 0:
        return [
            (
                "buy",
                min(1.0, abs(current) / (abs(current) + 100.0)),
                "eom_cross_above_zero",
            )
        ]
    if previous >= 0 and current < 0:
        return [
            (
                "sell",
                min(1.0, abs(current) / (abs(current) + 100.0)),
                "eom_cross_below_zero",
            )
        ]
    return []


def _diff_ultimate(
    df: pd.DataFrame, short_period: int, medium_period: int, long_period: int
) -> list[tuple[str, float, str]]:
    """Reference Ultimate Oscillator oversold-rising/overbought-falling signal."""
    if len(df) < long_period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    previous_close = np.empty(len(close))
    previous_close[0] = np.nan
    previous_close[1:] = close[:-1]
    buying_pressure = close - np.minimum(low, previous_close)
    true_range = np.maximum.reduce(
        [
            high - low,
            np.abs(high - previous_close),
            np.abs(low - previous_close),
        ]
    )
    # pandas rolling reductions skip the leading NaN in previous_close.
    buying_pressure[0] = close[0] - low[0]
    true_range[0] = high[0] - low[0]

    def average_ratio(window: int) -> np.ndarray:
        numerator = np.full(len(close), np.nan)
        denominator = np.full(len(close), np.nan)
        for i in range(window - 1, len(close)):
            numerator[i] = buying_pressure[i - window + 1 : i + 1].sum()
            denominator[i] = true_range[i - window + 1 : i + 1].sum()
        with np.errstate(divide="ignore", invalid="ignore"):
            return numerator / denominator  # type: ignore[no-any-return]

    avg_short = average_ratio(short_period)
    avg_medium = average_ratio(medium_period)
    avg_long = average_ratio(long_period)
    ultimate = 100.0 * (4.0 * avg_short + 2.0 * avg_medium + avg_long) / 7.0
    previous, current = ultimate[-2], ultimate[-1]
    if not (math.isfinite(previous) and math.isfinite(current)):
        return []
    if current < 30 and previous < 30 and current > previous:
        return [("buy", min(1.0, (30.0 - current) / 30.0), "ultimate_oversold_rising")]
    if current > 70 and previous > 70 and current < previous:
        return [("sell", min(1.0, (current - 70.0) / 30.0), "ultimate_overbought_falling")]
    return []


def _diff_rsi(close: np.ndarray, period: int) -> np.ndarray:
    """Reference Wilder RSI (alpha = 1/period) with production NaN filling."""
    delta = np.empty(len(close))
    delta[0] = np.nan
    delta[1:] = close[1:] - close[:-1]
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    alpha = 1.0 / period
    avg_gain = np.full(len(close), np.nan)
    avg_loss = np.full(len(close), np.nan)
    gain_state = 0.0
    loss_state = 0.0
    for i in range(len(close)):
        gain_state = (1.0 - alpha) * gain_state + alpha * gain[i]
        loss_state = (1.0 - alpha) * loss_state + alpha * loss[i]
        if i >= period - 1:
            avg_gain[i] = gain_state
            avg_loss[i] = loss_state
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = np.where(avg_loss != 0, avg_gain / avg_loss, np.nan)
        rsi = 100.0 - 100.0 / (1.0 + rs)
    return np.where(np.isnan(rsi), 100.0, rsi)  # type: ignore[no-any-return]


def _diff_stoch_rsi(
    close: np.ndarray,
    rsi_period: int,
    stoch_period: int,
    k_period: int,
    d_period: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Reference Stochastic RSI %K/%D series."""
    rsi = _diff_rsi(close, rsi_period)
    rsi_min = np.full(len(close), np.nan)
    rsi_max = np.full(len(close), np.nan)
    for i in range(stoch_period - 1, len(close)):
        window = rsi[i - stoch_period + 1 : i + 1]
        rsi_min[i] = window.min()
        rsi_max[i] = window.max()
    denominator = rsi_max - rsi_min
    stoch_rsi = np.full(len(close), np.nan)
    valid = denominator != 0
    stoch_rsi[valid] = 100.0 * (rsi[valid] - rsi_min[valid]) / denominator[valid]

    def rolling_mean(values: np.ndarray, window: int) -> np.ndarray:
        out = np.full(len(values), np.nan)
        for i in range(window - 1, len(values)):
            if not np.any(np.isnan(values[i - window + 1 : i + 1])):
                out[i] = values[i - window + 1 : i + 1].mean()
        return out

    k = rolling_mean(stoch_rsi, k_period)
    d = rolling_mean(k, d_period)
    return k, d


def _diff_stoch_rsi_strategy(
    df: pd.DataFrame,
    rsi_period: int,
    stoch_period: int,
    k_period: int,
    d_period: int,
    oversold: float,
    overbought: float,
    use_midline: bool,
) -> list[tuple[str, float, str]]:
    """Reference StochRSI oversold/overbought/midline crossover signal."""
    if len(df) < rsi_period + stoch_period + k_period + d_period + 5:
        return []
    close = df["close"].to_numpy(dtype=float)
    if not np.isfinite(close[-1]) or close[-1] <= 0:
        return []
    k_percent, d_percent = _diff_stoch_rsi(close, rsi_period, stoch_period, k_period, d_period)
    previous_k, current_k = k_percent[-2], k_percent[-1]
    previous_d, current_d = d_percent[-2], d_percent[-1]
    if not all(math.isfinite(value) for value in (previous_k, current_k, previous_d, current_d)):
        return []
    if previous_k <= previous_d and current_k > current_d and current_k < oversold:
        strength = min(1.0, (oversold - current_k) / oversold + 0.5)
        return [("buy", strength, "oversold_crossover")]
    if previous_k >= previous_d and current_k < current_d and current_k > overbought:
        strength = min(1.0, (current_k - overbought) / (100.0 - overbought) + 0.5)
        return [("sell", strength, "overbought_crossover")]
    if use_midline:
        if previous_k <= 50 and current_k > 50:
            strength = min(1.0, abs(current_k - 50.0) / 50.0 * 0.5 + 0.3)
            return [("buy", strength, "midline_cross_up")]
        if previous_k >= 50 and current_k < 50:
            strength = min(1.0, abs(50.0 - current_k) / 50.0 * 0.5 + 0.3)
            return [("sell", strength, "midline_cross_down")]
    return []


def _diff_choppiness(
    df: pd.DataFrame,
    period: int,
    low_threshold: float,
    high_threshold: float,
) -> list[tuple[str, float, str]]:
    """Reference Choppiness Index threshold-cross signal."""
    if len(df) < period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    previous_close = np.empty(len(close))
    previous_close[0] = np.nan
    previous_close[1:] = close[:-1]
    tr = np.nanmax(
        np.stack(
            [
                high - low,
                np.abs(high - previous_close),
                np.abs(low - previous_close),
            ]
        ),
        axis=0,
    )
    atr_sum = np.full(len(close), np.nan)
    highest = np.full(len(close), np.nan)
    lowest = np.full(len(close), np.nan)
    for i in range(period - 1, len(close)):
        atr_sum[i] = tr[i - period + 1 : i + 1].sum()
        highest[i] = high[i - period + 1 : i + 1].max()
        lowest[i] = low[i - period + 1 : i + 1].min()
    range_high_low = highest - lowest
    range_high_low = np.where(range_high_low == 0, np.nan, range_high_low)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = atr_sum / range_high_low
    ratio = np.where(np.isinf(ratio), np.nan, ratio)
    with np.errstate(divide="ignore"):
        chop = 100.0 * np.log10(ratio) / np.log10(period)
    chop = np.where(np.isinf(chop), np.nan, chop)
    previous, current = chop[-2], chop[-1]
    if not (math.isfinite(previous) and math.isfinite(current)):
        return []
    if previous >= low_threshold and current < low_threshold:
        if low_threshold == 0:
            strength = 0.5
        else:
            strength = min(1.0, (low_threshold - current) / low_threshold + 0.5)
        return [("buy", strength, "cross_below_low_threshold")]
    if previous <= high_threshold and current > high_threshold:
        if high_threshold >= 100:
            strength = 0.5
        else:
            strength = min(
                1.0,
                (current - high_threshold) / (100.0 - high_threshold) + 0.5,
            )
        return [("sell", strength, "cross_above_high_threshold")]
    return []


def _diff_aroon(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Aroon crossover signal using last-occurrence windows."""
    if len(df) < period + 1:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    n = len(df)

    def periods_since(values: np.ndarray, use_min: bool) -> np.ndarray:
        out = np.full(n, np.nan)
        for i in range(period - 1, n):
            window = values[i - period + 1 : i + 1]
            if np.isnan(window).any():
                continue
            target = window.min() if use_min else window.max()
            for offset in range(period - 1, -1, -1):
                if window[offset] == target:
                    out[i] = period - 1 - offset
                    break
        return out

    aroon_up = ((period - periods_since(high, False)) / period) * 100.0
    aroon_down = ((period - periods_since(low, True)) / period) * 100.0
    previous_up, current_up = aroon_up[-2], aroon_up[-1]
    previous_down, current_down = aroon_down[-2], aroon_down[-1]
    if not all(
        math.isfinite(value)
        for value in (
            previous_up,
            current_up,
            previous_down,
            current_down,
            close[-1],
        )
    ):
        return []
    if previous_up <= previous_down and current_up > current_down:
        strength = min(1.0, (current_up - current_down) / 100.0 * 2.0 + 0.5)
        return [("buy", strength, "bullish")]
    if previous_down <= previous_up and current_down > current_up:
        strength = min(1.0, (current_down - current_up) / 100.0 * 2.0 + 0.5)
        return [("sell", strength, "bearish")]
    return []


def _diff_stochastic(
    df: pd.DataFrame,
    k_period: int,
    d_period: int,
    oversold: float,
    overbought: float,
    use_midline: bool,
) -> list[tuple[str, float, str]]:
    """Reference Stochastic %K/%D crossover signal (loop-based windows)."""
    if len(df) < k_period + d_period + 1:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    n = len(close)
    k_percent = np.full(n, np.nan)
    for i in range(k_period - 1, n):
        window_high = high[i - k_period + 1 : i + 1]
        window_low = low[i - k_period + 1 : i + 1]
        highest = window_high.max()
        lowest = window_low.min()
        denominator = highest - lowest
        if denominator != 0:
            k_percent[i] = 100.0 * (close[i] - lowest) / denominator
    d_percent = np.full(n, np.nan)
    for i in range(k_period + d_period - 2, n):
        d_percent[i] = k_percent[i - d_period + 1 : i + 1].mean()
    current_k, current_d = k_percent[-1], d_percent[-1]
    previous_k, previous_d = k_percent[-2], d_percent[-2]
    if not all(math.isfinite(value) for value in (current_k, current_d, previous_k, previous_d)):
        return []
    if previous_k <= previous_d and current_k > current_d and current_k < oversold:
        strength = min(1.0, (oversold - current_k) / oversold + 0.5)
        return [("buy", strength, "oversold_crossover")]
    if previous_k >= previous_d and current_k < current_d and current_k > overbought:
        strength = min(
            1.0,
            (current_k - overbought) / (100.0 - overbought) + 0.5,
        )
        return [("sell", strength, "overbought_crossover")]
    if use_midline:
        if previous_k <= 50 and current_k > 50:
            strength = min(1.0, abs(current_k - 50.0) / 50.0 * 0.5 + 0.3)
            return [("buy", strength, "midline_cross_up")]
        if previous_k >= 50 and current_k < 50:
            strength = min(1.0, abs(50.0 - current_k) / 50.0 * 0.5 + 0.3)
            return [("sell", strength, "midline_cross_down")]
    return []


def _diff_williams_r(
    df: pd.DataFrame,
    period: int,
    overbought: float,
    oversold: float,
) -> list[tuple[str, float, str]]:
    """Reference Williams %R level signal (loop-based highest/lowest)."""
    if len(df) < period:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    n = len(close)
    williams_r = np.full(n, np.nan)
    for i in range(period - 1, n):
        window_high = high[i - period + 1 : i + 1]
        window_low = low[i - period + 1 : i + 1]
        highest = window_high.max()
        lowest = window_low.min()
        denominator = highest - lowest
        if denominator != 0:
            williams_r[i] = (highest - close[i]) / denominator * -100.0
    current = williams_r[-1]
    price = close[-1]
    if not (math.isfinite(current) and math.isfinite(price)):
        return []
    if current < oversold:
        strength = max(0.0, min(1.0, (oversold - current) / 100.0))
        return [("buy", strength, "oversold")]
    if current > overbought:
        strength = max(0.0, min(1.0, (current - overbought) / 100.0))
        return [("sell", strength, "overbought")]
    return []


def _diff_trix(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference TRIX zero-cross signal (recursive triple EMA)."""
    if len(df) < period * 3 + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    ema1 = _diff_ema_reference(close, period)
    ema2 = _diff_ema_reference(ema1, period)
    ema3 = _diff_ema_reference(ema2, period)
    trix = np.full(len(close), np.nan)
    for i in range(1, len(close)):
        if ema3[i - 1] != 0:
            trix[i] = (ema3[i] / ema3[i - 1] - 1.0) * 100.0
    previous, current = trix[-2], trix[-1]
    price = close[-1]
    if not all(math.isfinite(value) for value in (previous, current, price)):
        return []
    if previous <= 0 and current > 0:
        strength = min(1.0, abs(current) / (abs(current) + 1.0))
        return [("buy", strength, "trix_cross_above_zero")]
    if previous >= 0 and current < 0:
        strength = min(1.0, abs(current) / (abs(current) + 1.0))
        return [("sell", strength, "trix_cross_below_zero")]
    return []


def _diff_vortex(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Vortex line crossover signal (loop-based rolling sums)."""
    if len(df) < period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    n = len(close)
    vm_plus = np.full(n, np.nan)
    vm_minus = np.full(n, np.nan)
    true_range = np.full(n, np.nan)
    for i in range(1, n):
        vm_plus[i] = abs(high[i] - low[i - 1])
        vm_minus[i] = abs(low[i] - high[i - 1])
        true_range[i] = max(
            high[i] - low[i],
            abs(high[i] - close[i - 1]),
            abs(low[i] - close[i - 1]),
        )
    vip_plus = np.full(n, np.nan)
    vip_minus = np.full(n, np.nan)
    for i in range(period - 1, n):
        plus_sum = vm_plus[i - period + 1 : i + 1].sum()
        minus_sum = vm_minus[i - period + 1 : i + 1].sum()
        range_sum = true_range[i - period + 1 : i + 1].sum()
        if range_sum != 0:
            vip_plus[i] = float(plus_sum) / float(range_sum)
            vip_minus[i] = float(minus_sum) / float(range_sum)
    current_plus, current_minus = vip_plus[-1], vip_minus[-1]
    previous_plus, previous_minus = vip_plus[-2], vip_minus[-2]
    price = close[-1]
    if not all(
        math.isfinite(value)
        for value in (
            current_plus,
            current_minus,
            previous_plus,
            previous_minus,
            price,
        )
    ):
        return []
    if previous_plus <= previous_minus and current_plus > current_minus:
        strength = min(1.0, (current_plus - current_minus) + 0.5)
        return [("buy", strength, "vortex_up_cross_above_down")]
    if previous_minus <= previous_plus and current_minus > current_plus:
        strength = min(1.0, (current_minus - current_plus) + 0.5)
        return [("sell", strength, "vortex_down_cross_above_up")]
    return []


def _diff_fisher_transform(df: pd.DataFrame, period: int) -> list[tuple[str, float, str]]:
    """Reference Fisher Transform crossover signal (loop-based Ehlers)."""
    if len(df) < period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    n = len(close)
    median = (high + low) / 2.0
    lowest = np.full(n, np.nan)
    highest = np.full(n, np.nan)
    for i in range(period - 1, n):
        window = median[i - period + 1 : i + 1]
        lowest[i] = window.min()
        highest[i] = window.max()
    span = highest - lowest
    normalized = np.full(n, np.nan)
    for i in range(n):
        if span[i] == 0 or not math.isfinite(span[i]):
            continue
        normalized[i] = (2.0 * (median[i] - lowest[i]) / span[i] - 1.0).clip(-0.999, 0.999)
    fisher_values = np.full(n, np.nan)
    previous_value = 0.0
    previous_fisher = 0.0
    for i, value in enumerate(normalized):
        if not math.isfinite(value):
            continue
        previous_value = min(0.999, max(-0.999, 0.33 * 2.0 * value + 0.67 * previous_value))
        previous_fisher = (
            0.5 * math.log((1.0 + previous_value) / (1.0 - previous_value)) + 0.5 * previous_fisher
        )
        fisher_values[i] = previous_fisher
    signal_line = np.full(n, np.nan)
    signal_line[1:] = fisher_values[:-1]
    current_fisher = fisher_values[-1]
    previous_fisher_value = fisher_values[-2]
    current_signal = signal_line[-1]
    previous_signal = signal_line[-2]
    if not all(
        math.isfinite(value)
        for value in (
            current_fisher,
            previous_fisher_value,
            current_signal,
            previous_signal,
        )
    ):
        return []
    if not (math.isfinite(close[-1]) and close[-1] != 0):
        return []
    strength = min(1.0, abs(current_fisher - current_signal) / 2.0 + 0.5)
    if previous_fisher_value <= previous_signal and current_fisher > current_signal:
        return [("buy", strength, "bullish_cross")]
    if previous_fisher_value >= previous_signal and current_fisher < current_signal:
        return [("sell", strength, "bearish_cross")]
    return []


def _linear_regression_at(
    values: np.ndarray,
    end: int,
    period: int,
    num_std: float,
) -> tuple[float, float, float]:
    """OLS channel values for the window ending at ``end``."""
    window = values[end - period + 1 : end + 1]
    x = np.arange(period, dtype=float)
    x_mean = x.mean()
    x_centered = x - x_mean
    x_var = (x_centered * x_centered).sum()
    mean = window.mean()
    slope = (x_centered * (window - mean)).sum() / x_var
    intercept = mean - slope * x_mean
    residuals = window - (intercept + slope * x)
    residuals -= residuals.mean()
    sse = (residuals * residuals).sum()
    residual_std = math.sqrt(max(sse, 0.0) / (period - 1))
    middle = intercept + slope * (period - 1)
    return middle, middle + num_std * residual_std, middle - num_std * residual_std


def _diff_linear_regression_channel(
    df: pd.DataFrame, period: int, num_std: float
) -> list[tuple[str, float, str]]:
    """Reference Linear Regression Channel pullback/rally signal."""
    if len(df) < period + 1 or period == 1:
        return []
    values = df["close"].to_numpy(dtype=float)
    middle, upper, lower = _linear_regression_at(values, len(values) - 1, period, num_std)
    if not all(math.isfinite(value) for value in (middle, upper, lower)):
        return []
    previous_middle, _, _ = _linear_regression_at(values, len(values) - 2, period, num_std)
    slope = middle - previous_middle
    if not math.isfinite(slope):
        return []
    previous_price = values[-2]
    current_price = values[-1]
    if slope > 0 and previous_price >= lower and current_price < lower:
        width = upper - lower
        strength = min(1.0, (lower - current_price) / width + 0.5) if width > 0 else 0.5
        return [("buy", strength, "uptrend_pullback")]
    if slope < 0 and previous_price <= upper and current_price > upper:
        width = upper - lower
        strength = min(1.0, (current_price - upper) / width + 0.5) if width > 0 else 0.5
        return [("sell", strength, "downtrend_rally")]
    return []


def _diff_kama(
    df: pd.DataFrame,
    period: int,
    fast_period: int,
    slow_period: int,
) -> list[tuple[str, float, str]]:
    """Reference KAMA price-cross signal (loop-based efficiency ratio)."""
    if len(df) < period + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    n = len(close)
    fastest = 2.0 / (fast_period + 1.0)
    slowest = 2.0 / (slow_period + 1.0)
    kama = np.full(n, np.nan)
    kama[period] = close[period]
    for i in range(period + 1, n):
        direction = abs(close[i] - close[i - period])
        volatility = sum(abs(close[j] - close[j - 1]) for j in range(i - period + 1, i + 1))
        efficiency = direction / volatility if volatility != 0 else np.nan
        if not math.isfinite(efficiency):
            kama[i] = np.nan
            continue
        smoothing = (efficiency * (fastest - slowest) + slowest) ** 2
        kama[i] = kama[i - 1] + smoothing * (close[i] - kama[i - 1])
    previous_price, current_price = close[-2], close[-1]
    previous_kama, current_kama = kama[-2], kama[-1]
    if not all(
        math.isfinite(value)
        for value in (
            previous_price,
            current_price,
            previous_kama,
            current_kama,
        )
    ):
        return []
    if previous_price <= previous_kama and current_price > current_kama:
        strength = (
            min(1.0, abs(current_price - current_kama) / current_price * 10.0 + 0.5)
            if current_price
            else 0.5
        )
        return [("buy", strength, "cross_above_kama")]
    if previous_price >= previous_kama and current_price < current_kama:
        strength = (
            min(1.0, abs(current_price - current_kama) / current_price * 10.0 + 0.5)
            if current_price
            else 0.5
        )
        return [("sell", strength, "cross_below_kama")]
    return []


def _diff_rsi_loop(values: np.ndarray, period: int) -> np.ndarray:
    """Reference simple moving-average RSI (not Wilder)."""
    n = len(values)
    out = np.full(n, np.nan)
    gains = np.zeros(n)
    losses = np.zeros(n)
    for i in range(1, n):
        delta = values[i] - values[i - 1]
        if delta > 0:
            gains[i] = delta
        elif delta < 0:
            losses[i] = -delta
    for i in range(period, n):
        gain = gains[i - period + 1 : i + 1].mean()
        loss = losses[i - period + 1 : i + 1].mean()
        if loss == 0:
            out[i] = 100.0 if gain > 0 else np.nan
        else:
            out[i] = 100.0 - 100.0 / (1.0 + gain / loss)
    return out


def _diff_streak_loop(close: np.ndarray) -> np.ndarray:
    """Reference consecutive up/down streak lengths (signed)."""
    n = len(close)
    streak = np.zeros(n)
    previous_sign = 0
    run = 0
    for i in range(1, n):
        delta = close[i] - close[i - 1]
        if delta > 0:
            sign = 1
        elif delta < 0:
            sign = -1
        else:
            sign = 0
        if sign == 0:
            run = 0
        else:
            if sign == previous_sign:
                run += 1
            else:
                run = 1
            previous_sign = sign
        streak[i] = sign * run if sign != 0 else 0.0
    return streak


def _diff_percent_rank_loop(close: np.ndarray, period: int) -> np.ndarray:
    """Reference percent rank of the current return within a rolling window."""
    n = len(close)
    returns = np.full(n, np.nan)
    for i in range(1, n):
        if close[i - 1] != 0:
            returns[i] = close[i] / close[i - 1] - 1.0
    out = np.full(n, np.nan)
    for i in range(period, n):
        window = returns[i - period : i]
        valid = window[~np.isnan(window)]
        current = returns[i]
        if math.isnan(current) or len(valid) == 0:
            out[i] = 50.0
        else:
            out[i] = np.count_nonzero(window <= current) / len(valid) * 100.0
    return out


def _diff_connors_rsi(
    df: pd.DataFrame,
    rsi_period: int,
    streak_period: int,
    rank_period: int,
    oversold: float,
    overbought: float,
) -> list[tuple[str, float, str]]:
    """Reference Connors RSI threshold-cross signal."""
    if len(df) < max(rsi_period, streak_period, rank_period) + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    rsi_price = _diff_rsi_loop(close, rsi_period)
    streak = _diff_streak_loop(close)
    rsi_streak = _diff_rsi_loop(streak, streak_period)
    percent_rank = _diff_percent_rank_loop(close, rank_period)
    crsi = (rsi_price + rsi_streak + percent_rank) / 3.0
    current, previous = float(crsi[-1]), float(crsi[-2])
    if not (math.isfinite(current) and math.isfinite(previous)):
        return []
    price = close[-1]
    if not (math.isfinite(price) and price != 0):
        return []
    strength = min(1.0, abs(current - 50.0) / 50.0)
    if previous >= oversold and current < oversold:
        return [("buy", strength, "crsi_oversold_bounce")]
    if previous <= overbought and current > overbought:
        return [("sell", strength, "crsi_overbought_rejection")]
    return []


def _diff_chande_kroll_stop(
    df: pd.DataFrame,
    period: int,
    smooth_period: int,
    atr_period: int,
    multiplier: float,
) -> list[tuple[str, float, str]]:
    """Reference Chande Kroll Stop breakout/breakdown signal."""
    if len(df) < max(period, atr_period) + smooth_period + 1:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    n = len(close)
    true_range = np.full(n, np.nan)
    for i in range(n):
        candidates = [high[i] - low[i]]
        if i > 0:
            candidates.extend([abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1])])
        true_range[i] = max(candidates)
    atr = np.full(n, np.nan)
    for i in range(atr_period - 1, n):
        atr[i] = true_range[i - atr_period + 1 : i + 1].mean()
    first_high_stop = np.full(n, np.nan)
    first_low_stop = np.full(n, np.nan)
    for i in range(period - 1, n):
        highest = high[i - period + 1 : i + 1].max()
        lowest = low[i - period + 1 : i + 1].min()
        first_high_stop[i] = highest - multiplier * atr[i]
        first_low_stop[i] = lowest + multiplier * atr[i]
    long_stop = np.full(n, np.nan)
    short_stop = np.full(n, np.nan)
    for i in range(smooth_period - 1, n):
        window_high = first_high_stop[i - smooth_period + 1 : i + 1]
        window_low = first_low_stop[i - smooth_period + 1 : i + 1]
        if not (np.isnan(window_high).any() or np.isnan(window_low).any()):
            long_stop[i] = window_high.max()
            short_stop[i] = window_low.min()
    previous_price, current_price = close[-2], close[-1]
    current_long, previous_long = long_stop[-1], long_stop[-2]
    current_short, previous_short = short_stop[-1], short_stop[-2]
    if not all(
        math.isfinite(value)
        for value in (
            previous_price,
            current_price,
            current_long,
            previous_long,
            current_short,
            previous_short,
        )
    ):
        return []
    if previous_price <= previous_short and current_price > current_short:
        strength = min(1.0, abs(current_price - current_short) / current_short)
        return [("buy", strength, "short_stop_breakout")]
    if previous_price >= previous_long and current_price < current_long:
        strength = min(1.0, abs(current_price - current_long) / current_long)
        return [("sell", strength, "long_stop_breakdown")]
    return []


def _diff_kaufman_efficiency_ratio(
    df: pd.DataFrame,
    period: int,
    entry_threshold: float,
    exit_threshold: float,
) -> list[tuple[str, float, str]]:
    """Reference Kaufman Efficiency Ratio hysteresis-band signal."""
    if len(df) < period + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    n = len(close)
    ker = np.full(n, np.nan)
    for i in range(period, n):
        net = abs(close[i] - close[i - period])
        path = sum(abs(close[j] - close[j - 1]) for j in range(i - period + 1, i + 1))
        if path == 0:
            ker[i] = 0.0
        elif math.isfinite(path):
            ker[i] = net / path
    current, previous = ker[-1], ker[-2]
    if not (math.isfinite(current) and math.isfinite(previous)):
        return []
    if previous <= entry_threshold and current > entry_threshold:
        strength = min(
            1.0,
            (current - entry_threshold) / entry_threshold + 0.5,
        )
        return [("buy", strength, "ker_cross_above_entry")]
    if previous >= exit_threshold and current < exit_threshold:
        strength = min(
            1.0,
            (exit_threshold - current) / exit_threshold + 0.5,
        )
        return [("sell", strength, "ker_cross_below_exit")]
    return []


def _diff_wma(values: np.ndarray, period: int) -> np.ndarray:
    """Weighted moving average, using partial windows at the start of the series."""
    out = np.full(len(values), np.nan)
    for i in range(len(values)):
        window = values[max(0, i - period + 1) : i + 1]
        weights = np.arange(period - len(window) + 1, period + 1, dtype=float)
        out[i] = np.dot(weights, window) / weights.sum()
    return out


def _diff_ema(values: np.ndarray, span: int) -> np.ndarray:
    """EMA with adjust=False, starting at the first value."""
    out = np.full(len(values), np.nan)
    if len(values) == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def _diff_ema_series_with_nan(values: pd.Series, span: int) -> np.ndarray:
    """Recursive EMA that starts at the first non-NaN value (pandas ewm semantics)."""
    out = np.full(len(values), np.nan)
    alpha = 2.0 / (span + 1.0)
    state: float | None = None
    for i, value in enumerate(values.to_numpy(dtype=float)):
        if not np.isfinite(value):
            continue
        if state is None:
            state = float(value)
        else:
            state = alpha * float(value) + (1.0 - alpha) * state
        out[i] = state
    return out


def _diff_hull_moving_average(close: pd.Series, period: int) -> np.ndarray:
    close_values = close.to_numpy(dtype=float)
    half_period = max(1, period // 2)
    sqrt_period = max(1, round(period**0.5))
    raw = 2.0 * _diff_wma(close_values, half_period) - _diff_wma(close_values, period)
    return _diff_wma(raw, sqrt_period)


def _diff_hull_signals(
    close: np.ndarray,
    period: int,
) -> list[tuple[str, float, str | None]]:
    if len(close) < period + 2:
        return []
    hma = _diff_hull_moving_average(pd.Series(close), period)
    prev_close, curr_close = close[-2], close[-1]
    prev_hma, curr_hma = hma[-2], hma[-1]
    if not all(np.isfinite(x) for x in (prev_close, curr_close, prev_hma, curr_hma)):
        return []
    if prev_close <= prev_hma and curr_close > curr_hma:
        strength = min(1.0, abs(curr_close - curr_hma) / (abs(curr_close) + abs(curr_hma)))
        return [("buy", strength, "hma_bullish_crossover")]
    if prev_close >= prev_hma and curr_close < curr_hma:
        strength = min(1.0, abs(curr_hma - curr_close) / (abs(curr_close) + abs(curr_hma)))
        return [("sell", strength, "hma_bearish_crossover")]
    return []


def _diff_momentum_signals(
    close: np.ndarray,
    period: int,
    threshold: float,
) -> list[tuple[str, float, str | None]]:
    if len(close) < period + 1:
        return []
    prev = close[-1 - period]
    curr = close[-1]
    if not (np.isfinite(prev) and np.isfinite(curr)) or prev == 0:
        return []
    momentum = curr / prev - 1.0
    if momentum > threshold:
        strength = min(1.0, abs(momentum) / threshold) if threshold > 0 else 1.0
        return [("buy", strength, "positive_momentum")]
    if momentum < -threshold:
        strength = min(1.0, abs(momentum) / threshold) if threshold > 0 else 1.0
        return [("sell", strength, "negative_momentum")]
    return []


def _diff_roc_signals(
    close: np.ndarray,
    period: int,
) -> list[tuple[str, float, str | None]]:
    if len(close) < period + 2:
        return []
    prev = close[-1 - period]
    curr = close[-1]
    if not (np.isfinite(prev) and np.isfinite(curr)) or prev == 0:
        return []
    prev_roc = (
        (close[-2] - close[-2 - period]) / close[-2 - period] * 100.0
        if close[-2 - period] != 0
        else np.nan
    )
    curr_roc = (curr - prev) / prev * 100.0
    if not (np.isfinite(prev_roc) and np.isfinite(curr_roc)):
        return []
    strength = min(1.0, abs(curr_roc) / (abs(curr_roc) + 100.0))
    if prev_roc <= 0 and curr_roc > 0:
        return [("buy", strength, "roc_cross_above_zero")]
    if prev_roc >= 0 and curr_roc < 0:
        return [("sell", strength, "roc_cross_below_zero")]
    return []


def _diff_adl_signals(
    df: pd.DataFrame,
    signal_period: int,
) -> list[tuple[str, float, str | None]]:
    if len(df) < signal_period + 1:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    mfm = np.zeros(len(df))
    for i in range(len(df)):
        rng = high[i] - low[i]
        if rng == 0:
            mfm[i] = 0.0
        else:
            mfm[i] = ((close[i] - low[i]) - (high[i] - close[i])) / rng
    mfv = mfm * volume
    adl = np.cumsum(mfv)
    signal = np.full(len(df), np.nan)
    for i in range(signal_period - 1, len(df)):
        signal[i] = adl[i - signal_period + 1 : i + 1].mean()
    prev_adl, curr_adl = adl[-2], adl[-1]
    prev_signal, curr_signal = signal[-2], signal[-1]
    if not all(np.isfinite(x) for x in (prev_adl, curr_adl, prev_signal, curr_signal)):
        return []
    if prev_adl <= prev_signal and curr_adl > curr_signal:
        strength = (
            0.5
            if curr_signal == 0
            else min(1.0, abs(curr_adl - curr_signal) / abs(curr_signal) + 0.5)
        )
        return [("buy", strength, "adl_cross_above")]
    if prev_adl >= prev_signal and curr_adl < curr_signal:
        strength = (
            0.5
            if curr_signal == 0
            else min(1.0, abs(curr_signal - curr_adl) / abs(curr_signal) + 0.5)
        )
        return [("sell", strength, "adl_cross_below")]
    return []


def _diff_ppo_signals(
    close: np.ndarray,
    fast_period: int,
    slow_period: int,
    signal_period: int,
    use_zero_line: bool,
) -> list[tuple[str, float, str | None]]:
    if len(close) < slow_period + signal_period + 1:
        return []
    ema_fast = _diff_ema(close, fast_period)
    ema_slow = _diff_ema(close, slow_period)
    ppo = np.full(len(close), np.nan)
    for i in range(len(close)):
        if np.isfinite(ema_slow[i]) and ema_slow[i] != 0:
            ppo[i] = (ema_fast[i] - ema_slow[i]) / ema_slow[i] * 100.0
    signal_line = _diff_ema_series_with_nan(pd.Series(ppo), signal_period)
    histogram = ppo - signal_line
    prev_ppo, curr_ppo = ppo[-2], ppo[-1]
    prev_signal, curr_signal = signal_line[-2], signal_line[-1]
    if not all(np.isfinite(x) for x in (prev_ppo, curr_ppo, prev_signal, curr_signal)):
        return []
    strength = min(1.0, abs(histogram[-1]) / 2.0 + 0.5)
    if prev_ppo <= prev_signal and curr_ppo > curr_signal:
        return [("buy", strength, "ppo_signal_cross_above")]
    if prev_ppo >= prev_signal and curr_ppo < curr_signal:
        return [("sell", strength, "ppo_signal_cross_below")]
    if use_zero_line:
        if prev_ppo <= 0 and curr_ppo > 0:
            return [("buy", min(1.0, abs(curr_ppo) / 5.0), "ppo_zero_cross_above")]
        if prev_ppo >= 0 and curr_ppo < 0:
            return [("sell", min(1.0, abs(curr_ppo) / 5.0), "ppo_zero_cross_below")]
    return []


def _diff_ma_envelope_signals(
    close: np.ndarray,
    period: int,
    percentage: float,
) -> list[tuple[str, float, str | None]]:
    if len(close) < period + 1:
        return []
    sma = _diff_sma_reference(close, period)
    band = percentage / 100.0
    prev_close, curr_close = close[-2], close[-1]
    prev_sma, curr_sma = sma[-2], sma[-1]
    if not all(np.isfinite(x) for x in (prev_close, curr_close, prev_sma, curr_sma)):
        return []
    prev_upper, curr_upper = prev_sma * (1.0 + band), curr_sma * (1.0 + band)
    prev_lower, curr_lower = prev_sma * (1.0 - band), curr_sma * (1.0 - band)
    if prev_close >= prev_lower and curr_close < curr_lower:
        strength = (
            0.5 if prev_lower == 0 else min(1.0, (prev_lower - curr_close) / prev_lower + 0.5)
        )
        return [("buy", strength, "lower_envelope_cross")]
    if prev_close <= prev_upper and curr_close > curr_upper:
        strength = (
            0.5 if prev_upper == 0 else min(1.0, (curr_close - prev_upper) / prev_upper + 0.5)
        )
        return [("sell", strength, "upper_envelope_cross")]
    return []


def _diff_vwap_signals(
    df: pd.DataFrame,
) -> list[tuple[str, float, str | None]]:
    """Reference cumulative VWAP price-crossover signal."""
    if len(df) < 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    typical_price = (high + low + close) / 3.0
    vwap = np.cumsum(typical_price * volume) / np.cumsum(volume)
    prev_price, current_price = close[-2], close[-1]
    prev_vwap, current_vwap = vwap[-2], vwap[-1]
    if (
        not all(
            math.isfinite(value) for value in (prev_price, current_price, prev_vwap, current_vwap)
        )
        or current_vwap == 0
    ):
        return []
    if prev_price <= prev_vwap and current_price > current_vwap:
        return [
            (
                "buy",
                min(1.0, (current_price - current_vwap) / current_vwap * 10.0),
                "price_above_vwap",
            )
        ]
    if prev_price >= prev_vwap and current_price < current_vwap:
        return [
            (
                "sell",
                min(1.0, (current_vwap - current_price) / current_vwap * 10.0),
                "price_below_vwap",
            )
        ]
    return []


def _diff_anchored_vwap_signals(
    df: pd.DataFrame,
    anchor_date: str | None = None,
) -> list[tuple[str, float, str | None]]:
    """Reference anchored VWAP crossover signal (None anchors the full history)."""
    if len(df) < 2:
        return []
    data = df if anchor_date is None else df[df.index >= anchor_date]
    if len(data) < 2:
        return []
    high = data["high"].to_numpy(dtype=float)
    low = data["low"].to_numpy(dtype=float)
    close = data["close"].to_numpy(dtype=float)
    volume = data["volume"].to_numpy(dtype=float)
    typical_price = (high + low + close) / 3.0
    vwap = np.cumsum(typical_price * volume) / np.cumsum(volume)
    prev_price, current_price = df["close"].iloc[-2], df["close"].iloc[-1]
    prev_vwap, current_vwap = vwap[-2], vwap[-1]
    if (
        not all(
            math.isfinite(value) for value in (prev_price, current_price, prev_vwap, current_vwap)
        )
        or current_vwap == 0
        or prev_vwap == 0
    ):
        return []
    if prev_price <= prev_vwap and current_price > current_vwap:
        return [
            (
                "buy",
                min(1.0, (current_price - current_vwap) / current_vwap * 10.0),
                "price_above_anchored_vwap",
            )
        ]
    if prev_price >= prev_vwap and current_price < current_vwap:
        return [
            (
                "sell",
                min(1.0, (current_vwap - current_price) / current_vwap * 10.0),
                "price_below_anchored_vwap",
            )
        ]
    return []


def _diff_vwap_bands_signals(
    df: pd.DataFrame,
    period: int,
    std_dev: float,
) -> list[tuple[str, float, str | None]]:
    """Reference VWAP band crossover signal."""
    if len(df) < period + 1:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    typical_price = (high + low + close) / 3.0
    vwap = np.cumsum(typical_price * volume) / np.cumsum(volume)
    std = np.full(len(df), np.nan)
    for index in range(period - 1, len(df)):
        window = typical_price[index - period + 1 : index + 1]
        std[index] = np.std(window, ddof=1)
    upper_band = vwap + std * std_dev
    lower_band = vwap - std * std_dev
    prev_price, current_price = close[-2], close[-1]
    prev_upper, current_upper = upper_band[-2], upper_band[-1]
    prev_lower, current_lower = lower_band[-2], lower_band[-1]
    current_vwap = vwap[-1]
    if not all(
        math.isfinite(value)
        for value in (
            prev_price,
            current_price,
            prev_upper,
            current_upper,
            prev_lower,
            current_lower,
            current_vwap,
        )
    ):
        return []
    if prev_price >= prev_lower and current_price < current_lower:
        strength = (
            0.5 if prev_lower == 0 else min(1.0, (prev_lower - current_price) / prev_lower + 0.5)
        )
        return [("buy", strength, "lower_band_cross")]
    if prev_price <= prev_upper and current_price > current_upper:
        strength = (
            0.5 if prev_upper == 0 else min(1.0, (current_price - prev_upper) / prev_upper + 0.5)
        )
        return [("sell", strength, "upper_band_cross")]
    return []


def _diff_vroc_signals(
    df: pd.DataFrame,
    period: int,
) -> list[tuple[str, float, str | None]]:
    """Reference Volume Rate of Change zero-cross signal."""
    if len(df) < period + 2:
        return []
    volume = df["volume"].to_numpy(dtype=float)
    prior_volume = np.full(len(volume), np.nan)
    prior_volume[period:] = volume[:-period]
    with np.errstate(divide="ignore", invalid="ignore"):
        vroc = np.where(prior_volume != 0, (volume - prior_volume) / prior_volume * 100.0, np.nan)
    prev_vroc, current_vroc = vroc[-2], vroc[-1]
    if not (math.isfinite(prev_vroc) and math.isfinite(current_vroc)):
        return []
    strength = min(1.0, abs(current_vroc) / (abs(current_vroc) + 100.0))
    if prev_vroc <= 0 and current_vroc > 0:
        return [("buy", strength, "vroc_cross_above_zero")]
    if prev_vroc >= 0 and current_vroc < 0:
        return [("sell", strength, "vroc_cross_below_zero")]
    return []


def _diff_pvo_signals(
    df: pd.DataFrame,
    fast_period: int,
    slow_period: int,
    signal_period: int,
    use_zero_line: bool,
) -> list[tuple[str, float, str | None]]:
    """Reference Percentage Volume Oscillator crossover signal."""
    if len(df) < slow_period + signal_period + 1:
        return []
    volume = df["volume"].to_numpy(dtype=float)
    fast_ema = _diff_ema(volume, fast_period)
    slow_ema = _diff_ema(volume, slow_period)
    pvo_line = np.full(len(df), np.nan)
    for index in range(len(df)):
        if np.isfinite(slow_ema[index]) and slow_ema[index] != 0:
            pvo_line[index] = (fast_ema[index] - slow_ema[index]) / slow_ema[index] * 100.0
    signal_line = _diff_ema_series_with_nan(pd.Series(pvo_line), signal_period)
    histogram = pvo_line - signal_line
    prev_pvo, current_pvo = pvo_line[-2], pvo_line[-1]
    prev_signal, current_signal = signal_line[-2], signal_line[-1]
    if not all(
        math.isfinite(value) for value in (prev_pvo, current_pvo, prev_signal, current_signal)
    ):
        return []
    strength = min(1.0, abs(histogram[-1]) / 2.0 + 0.5)
    if prev_pvo <= prev_signal and current_pvo > current_signal:
        return [("buy", strength, "pvo_signal_cross_above")]
    if prev_pvo >= prev_signal and current_pvo < current_signal:
        return [("sell", strength, "pvo_signal_cross_below")]
    if use_zero_line:
        if prev_pvo <= 0 and current_pvo > 0:
            return [("buy", min(1.0, abs(current_pvo) / 5.0), "pvo_zero_cross_above")]
        if prev_pvo >= 0 and current_pvo < 0:
            return [("sell", min(1.0, abs(current_pvo) / 5.0), "pvo_zero_cross_below")]
    return []


def _diff_volume_index_signals(
    df: pd.DataFrame,
    period: int,
    positive: bool,
) -> list[tuple[str, float, None]]:
    """Reference NVI/PVI crossover signal against an EMA of the volume index."""
    if len(df) < period + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    index = np.full(len(df), 1000.0)
    for bar in range(1, len(df)):
        changed = volume[bar] > volume[bar - 1] if positive else volume[bar] < volume[bar - 1]
        if changed and close[bar - 1] != 0:
            index[bar] = index[bar - 1] * (1.0 + (close[bar] - close[bar - 1]) / close[bar - 1])
        else:
            index[bar] = index[bar - 1]
    ema = _diff_ema(index, period)
    prev_index, current_index = index[-2], index[-1]
    prev_ema, current_ema = ema[-2], ema[-1]
    if not all(
        math.isfinite(value) for value in (prev_index, current_index, prev_ema, current_ema)
    ):
        return []
    strength = min(
        1.0,
        abs(current_index - current_ema) / (abs(current_index) + abs(current_ema) + 1e-12),
    )
    if prev_index <= prev_ema and current_index > current_ema:
        return [("buy", strength, None)]
    if prev_index >= prev_ema and current_index < current_ema:
        return [("sell", strength, None)]
    return []


def _diff_rsi_signals(close: pd.Series, period: int, oversold: float, overbought: float):
    n = len(close)
    if n < period + 1:
        return []
    delta = close.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    cur = rsi.iloc[-1]
    prev = rsi.iloc[-2]
    if pd.isna(cur) or pd.isna(prev):
        return []
    out: list[tuple[str, float, str]] = []
    if prev <= oversold and cur > oversold:
        strength = min(1.0, (oversold - prev) / oversold + 0.5)
        out.append(("buy", strength, "oversold_bounce"))
    elif prev >= overbought and cur < overbought:
        strength = min(1.0, (prev - overbought) / (100 - overbought) + 0.5)
        out.append(("sell", strength, "overbought_rejection"))
    return out


def _diff_window_mean_std(values: np.ndarray, period: int) -> tuple[np.ndarray, np.ndarray]:
    """Plain rolling mean and sample standard deviation (ddof=1) via loops."""
    n = len(values)
    mean = np.full(n, np.nan, dtype=float)
    std = np.full(n, np.nan, dtype=float)
    if period < 1:
        return mean, std
    for i in range(period - 1, n):
        window = values[i - period + 1 : i + 1]
        mean[i] = float(np.mean(window))
        if period > 1:
            std[i] = float(np.std(window, ddof=1))
    return mean, std


def _diff_ema_loop(values: np.ndarray, span: int) -> np.ndarray:
    """Recursive EMA with adjust=False (alpha = 2 / (span + 1))."""
    n = len(values)
    out = np.empty(n, dtype=float)
    if n == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    out[0] = values[0]
    for i in range(1, n):
        out[i] = (1.0 - alpha) * out[i - 1] + alpha * values[i]
    return out


def _diff_ema_loop_nan(values: np.ndarray, span: int) -> np.ndarray:
    """EMA with adjust=False, skipping NaN observations and carrying state."""
    n = len(values)
    out = np.full(n, np.nan, dtype=float)
    alpha = 2.0 / (span + 1.0)
    state: float | None = None
    for i in range(n):
        value = values[i]
        if np.isnan(value):
            out[i] = np.nan
            continue
        if state is None:
            state = float(value)
        else:
            state = (1.0 - alpha) * state + alpha * float(value)
        out[i] = state
    return out


def _diff_atr_signals(df: pd.DataFrame, period: int, multiplier: float):
    """ATR channel breakout: ATR is an EMA of the true range."""
    if len(df) < period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    tr = np.empty(len(df), dtype=float)
    tr[0] = high[0] - low[0]
    for i in range(1, len(df)):
        tr[i] = max(
            high[i] - low[i],
            abs(high[i] - close[i - 1]),
            abs(low[i] - close[i - 1]),
        )
    atr = _diff_ema_loop(tr, period)
    prev_close = close[-2]
    current_price = close[-1]
    # The band at bar i is anchored on close[i - 1] but uses ATR[i].
    prev_upper = close[-3] + multiplier * atr[-2]
    prev_lower = close[-3] - multiplier * atr[-2]
    current_upper = close[-2] + multiplier * atr[-1]
    current_lower = close[-2] - multiplier * atr[-1]
    if (
        pd.isna(prev_upper)
        or pd.isna(prev_lower)
        or pd.isna(current_upper)
        or pd.isna(current_lower)
    ):
        return []
    out: list[tuple[str, float, str]] = []
    if prev_close <= prev_upper and current_price > current_upper:
        if current_price != 0 or current_upper != 0:
            strength = min(
                1.0,
                abs(current_price - current_upper) / (abs(current_price) + abs(current_upper)),
            )
        else:
            strength = 0.5
        out.append(("buy", strength, "atr_bullish_breakout"))
    elif prev_close >= prev_lower and current_price < current_lower:
        if current_price != 0 or current_lower != 0:
            strength = min(
                1.0,
                abs(current_lower - current_price) / (abs(current_price) + abs(current_lower)),
            )
        else:
            strength = 0.5
        out.append(("sell", strength, "atr_bearish_breakout"))
    return out


def _diff_adx_signals(df: pd.DataFrame, period: int, threshold: float):
    """ADX with Wilder smoothing, plus/minus DI, and the ADX recursion."""
    if len(df) < 2 * period:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    up_move = np.empty(len(df), dtype=float)
    down_move = np.empty(len(df), dtype=float)
    up_move[0] = np.nan
    down_move[0] = np.nan
    for i in range(1, len(df)):
        up_move[i] = high[i] - high[i - 1]
        down_move[i] = low[i - 1] - low[i]
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    tr = np.empty(len(df), dtype=float)
    tr[0] = high[0] - low[0]
    for i in range(1, len(df)):
        tr[i] = max(
            high[i] - low[i],
            abs(high[i] - close[i - 1]),
            abs(low[i] - close[i - 1]),
        )

    def wilder(values: np.ndarray) -> np.ndarray:
        smoothed = np.full(len(values), np.nan, dtype=float)
        if len(values) >= period:
            smoothed[period - 1] = np.nansum(values[:period])
            for i in range(period, len(values)):
                smoothed[i] = smoothed[i - 1] - smoothed[i - 1] / period + values[i]
        return smoothed

    smoothed_tr = wilder(tr)
    smoothed_plus = wilder(plus_dm)
    smoothed_minus = wilder(minus_dm)
    with np.errstate(divide="ignore", invalid="ignore"):
        plus_di = 100.0 * smoothed_plus / smoothed_tr
        minus_di = 100.0 * smoothed_minus / smoothed_tr
        dx = 100.0 * np.abs(plus_di - minus_di) / (plus_di + minus_di)
    plus_di = np.where(np.isnan(plus_di), 0.0, plus_di)
    minus_di = np.where(np.isnan(minus_di), 0.0, minus_di)
    dx = np.where(np.isnan(dx), 0.0, dx)

    adx = dx.copy()
    first_adx = 2 * period - 1
    if len(adx) > first_adx:
        adx[:first_adx] = np.nan
        adx[first_adx] = dx[period - 1 : 2 * period - 1].mean()
        for i in range(first_adx + 1, len(adx)):
            adx[i] = (adx[i - 1] * (period - 1) + dx[i]) / period

    current_adx = adx[-1]
    if pd.isna(current_adx) or current_adx <= threshold:
        return []
    current_plus = plus_di[-1]
    current_minus = minus_di[-1]
    strength = min(1.0, max(0.0, (current_adx - threshold) / (100.0 - threshold)))
    if current_plus > current_minus:
        return [("buy", strength, "bullish_trend")]
    if current_minus > current_plus:
        return [("sell", strength, "bearish_trend")]
    return []


def _diff_bollinger_bands_signals(df: pd.DataFrame, period: int, std_dev: float):
    if len(df) < period:
        return []
    close = df["close"].to_numpy(dtype=float)
    mean, std = _diff_window_mean_std(close, period)
    if period < 2 or pd.isna(mean[-1]) or pd.isna(std[-1]):
        return []
    upper = mean[-1] + std[-1] * std_dev
    lower = mean[-1] - std[-1] * std_dev
    current_price = close[-1]
    if pd.isna(upper) or pd.isna(lower) or lower == 0 or upper == 0:
        return []
    if current_price <= lower * 1.005:
        strength = min(1.0, (lower - current_price) / lower + 0.5)
        return [("buy", strength, "lower_band_touch")]
    if current_price >= upper * 0.995:
        strength = min(1.0, (current_price - upper) / upper + 0.5)
        return [("sell", strength, "upper_band_touch")]
    return []


def _diff_bollinger_band_width_signals(
    df: pd.DataFrame, period: int, std_dev: float, low_threshold: float, high_threshold: float
):
    if len(df) < period + 2:
        return []
    # Use pandas' stable rolling primitives for the window statistics (same
    # documented definition), while the BBW formula and threshold logic below
    # are independent of the production implementation.
    close_series = pd.Series(df["close"].to_numpy(dtype=float), index=df.index)
    middle = close_series.rolling(period).mean()
    rolling_std = close_series.rolling(period).std()
    upper = middle + std_dev * rolling_std
    lower = middle - std_dev * rolling_std
    bbw = (upper - lower) / middle
    prev, current = bbw.iloc[-2], bbw.iloc[-1]
    if pd.isna(prev) or pd.isna(current):
        return []
    if prev >= low_threshold and current < low_threshold:
        denom = abs(prev) + abs(current)
        strength = min(1.0, abs(current) / denom + 0.5) if denom > 0 else 0.5
        return [("buy", strength, "bbw_below_low_threshold")]
    if prev <= high_threshold and current > high_threshold:
        denom = abs(prev) + abs(current)
        strength = min(1.0, abs(current) / denom + 0.5) if denom > 0 else 0.5
        return [("sell", strength, "bbw_above_high_threshold")]
    return []


def _diff_bollinger_percent_b_signals(
    df: pd.DataFrame,
    period: int,
    std_dev: float,
    oversold: float,
    overbought: float,
):
    if len(df) < period + 1:
        return []
    # The rolling window values use pandas' stable rolling primitives so the
    # final strength comparison is not dominated by last-bit rounding; the
    # %B formula, thresholds, and crossover logic below are independent.
    close_series = pd.Series(df["close"].to_numpy(dtype=float), index=df.index)
    mean = close_series.rolling(period).mean()
    std = close_series.rolling(period).std()
    upper = mean + std_dev * std
    lower = mean - std_dev * std
    width = upper - lower
    with np.errstate(divide="ignore", invalid="ignore"):
        pct_b = (close_series - lower) / width.replace(0, np.nan)
    prev, current = pct_b.iloc[-2], pct_b.iloc[-1]
    if pd.isna(prev) or pd.isna(current):
        return []
    if prev >= oversold and current < oversold:
        strength = min(1.0, (oversold - current) / oversold) if oversold > 0 else 1.0
        return [("buy", strength, "percent_b_oversold")]
    if prev <= overbought and current > overbought:
        strength = (
            min(1.0, (current - overbought) / (1.0 - overbought)) if overbought < 1.0 else 1.0
        )
        return [("sell", strength, "percent_b_overbought")]
    return []


def _diff_chaikin_volatility_signals(df: pd.DataFrame, period: int, change_period: int):
    if len(df) < period + change_period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    hl_range = high - low
    smooth = _diff_ema_loop(hl_range, period)
    prev_smooth = np.full(len(smooth), np.nan, dtype=float)
    if len(smooth) > change_period:
        prev_smooth[change_period:] = smooth[:-change_period]
    with np.errstate(divide="ignore", invalid="ignore"):
        cvi = (smooth - prev_smooth) / prev_smooth * 100.0
    current = float(cvi[-1])
    previous = float(cvi[-2])
    if not np.isfinite(current) or not np.isfinite(previous):
        return []
    strength = min(1.0, abs(current) / (abs(current) + 1.0))
    if previous <= 0 and current > 0:
        return [("buy", strength, "cvi_cross_above_zero")]
    if previous >= 0 and current < 0:
        return [("sell", strength, "cvi_cross_below_zero")]
    return []


def _diff_dpo_signals(df: pd.DataFrame, period: int):
    shift = period // 2 + 1
    if len(df) < period + shift + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    sma = np.full(len(close), np.nan, dtype=float)
    for i in range(period - 1, len(close)):
        sma[i] = float(np.mean(close[i - period + 1 : i + 1]))
    dpo = close - np.concatenate([np.full(shift, np.nan), sma[:-shift]])
    current = float(dpo[-1])
    previous = float(dpo[-2])
    if pd.isna(current) or pd.isna(previous):
        return []
    if previous <= 0 and current > 0:
        strength = min(1.0, abs(current) / (abs(current) + 5.0))
        return [("buy", strength, "dpo_cross_above_zero")]
    if previous >= 0 and current < 0:
        strength = min(1.0, abs(current) / (abs(current) + 5.0))
        return [("sell", strength, "dpo_cross_below_zero")]
    return []


def _diff_smi_signals(df: pd.DataFrame, k_period: int, signal_period: int):
    if len(df) < k_period + signal_period + 2:
        return []
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    close = df["close"].to_numpy(dtype=float)
    lowest_low = np.full(len(close), np.nan, dtype=float)
    highest_high = np.full(len(close), np.nan, dtype=float)
    for i in range(k_period - 1, len(close)):
        lowest_low[i] = np.min(low[i - k_period + 1 : i + 1])
        highest_high[i] = np.max(high[i - k_period + 1 : i + 1])
    span = highest_high - lowest_low
    k_percent = np.where(span != 0, 100.0 * (close - lowest_low) / span, np.nan)
    first_valid = k_period - 1
    d_percent = np.full(len(close), np.nan, dtype=float)
    d_percent[first_valid:] = _diff_ema_loop_nan(k_percent[first_valid:], signal_period)
    with np.errstate(divide="ignore", invalid="ignore"):
        smi = (k_percent - d_percent) / d_percent * 100.0
    current = float(smi[-1])
    previous = float(smi[-2])
    if pd.isna(current) or pd.isna(previous):
        return []
    strength = min(1.0, abs(current) / (abs(current) + 100.0))
    if previous <= 0 and current > 0:
        return [("buy", strength, "smi_cross_above_zero")]
    if previous >= 0 and current < 0:
        return [("sell", strength, "smi_cross_below_zero")]
    return []


def _diff_vwma_envelope_signals(df: pd.DataFrame, period: int, percentage: float):
    if len(df) < period + 1:
        return []
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    band = percentage / 100.0

    def vwma(index: int) -> float:
        start = index - period + 1
        volume_sum = float(np.sum(volume[start : index + 1]))
        if volume_sum == 0:
            return float("nan")
        return float(np.sum(close[start : index + 1] * volume[start : index + 1]) / volume_sum)

    current_vwma = vwma(len(df) - 1)
    prev_vwma = vwma(len(df) - 2)
    if pd.isna(current_vwma) or pd.isna(prev_vwma):
        return []
    current_price = close[-1]
    prev_price = close[-2]
    current_upper = current_vwma * (1.0 + band)
    current_lower = current_vwma * (1.0 - band)
    prev_upper = prev_vwma * (1.0 + band)
    prev_lower = prev_vwma * (1.0 - band)
    if prev_price >= prev_lower and current_price < current_lower:
        strength = min(1.0, (prev_lower - current_price) / prev_lower + 0.5) if prev_lower else 0.5
        return [("buy", strength, "lower_envelope_cross")]
    if prev_price <= prev_upper and current_price > current_upper:
        strength = min(1.0, (current_price - prev_upper) / prev_upper + 0.5) if prev_upper else 0.5
        return [("sell", strength, "upper_envelope_cross")]
    return []


def _diff_volume_oscillator_signals(df: pd.DataFrame, fast_period: int, slow_period: int):
    if len(df) < slow_period + 2:
        return []
    volume = df["volume"].to_numpy(dtype=float)
    fast = _diff_ema_loop(volume, fast_period)
    slow = _diff_ema_loop(volume, slow_period)
    with np.errstate(divide="ignore", invalid="ignore"):
        vol = (fast - slow) / slow * 100.0
    current = float(vol[-1])
    previous = float(vol[-2])
    if pd.isna(current) or pd.isna(previous):
        return []
    strength = min(1.0, abs(current) / (abs(current) + 100.0))
    if previous <= 0 and current > 0:
        return [("buy", strength, "vol_cross_above_zero")]
    if previous >= 0 and current < 0:
        return [("sell", strength, "vol_cross_below_zero")]
    return []


def _diff_volume_price_trend_signals(df: pd.DataFrame, fast_period: int, slow_period: int):
    if len(df) < slow_period + 2:
        return []
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    increment = np.zeros(len(close), dtype=float)
    for i in range(1, len(close)):
        previous_close = close[i - 1]
        if previous_close != 0:
            increment[i] = volume[i] * (close[i] - previous_close) / previous_close
    vpt = np.cumsum(increment)
    fast = _diff_ema_loop(vpt, fast_period)
    slow = _diff_ema_loop(vpt, slow_period)
    fast_current = float(fast[-1])
    fast_previous = float(fast[-2])
    slow_current = float(slow[-1])
    slow_previous = float(slow[-2])
    if (
        pd.isna(fast_current)
        or pd.isna(fast_previous)
        or pd.isna(slow_current)
        or pd.isna(slow_previous)
    ):
        return []
    if fast_previous <= slow_previous and fast_current > slow_current:
        if fast_current != 0 or slow_current != 0:
            strength = min(
                1.0,
                abs(fast_current - slow_current) / (abs(fast_current) + abs(slow_current)),
            )
        else:
            strength = 0.5
        return [("buy", strength, "vpt_bullish_crossover")]
    if fast_previous >= slow_previous and fast_current < slow_current:
        if fast_current != 0 or slow_current != 0:
            strength = min(
                1.0,
                abs(slow_current - fast_current) / (abs(fast_current) + abs(slow_current)),
            )
        else:
            strength = 0.5
        return [("sell", strength, "vpt_bearish_crossover")]
    return []


def _diff_window_mean(values: np.ndarray, window: int, end: int) -> float:
    start = end - window + 1
    if start < 0:
        return float("nan")
    return float(np.mean(values[start : end + 1]))


def _diff_crossover_strength(fast: float, slow: float, denominator: float) -> float:
    if denominator == 0:
        return 0.5
    return min(1.0, abs(fast - slow) / abs(denominator) * 10.0)


def _diff_ma_crossover_signals(
    df: pd.DataFrame, fast_period: int, slow_period: int
) -> list[tuple[str, float, str | None]]:
    close = df["close"].to_numpy(dtype=float)
    if len(close) < slow_period:
        return []
    fast = np.array(
        [_diff_window_mean(close, fast_period, i) for i in range(len(close))], dtype=float
    )
    slow = np.array(
        [_diff_window_mean(close, slow_period, i) for i in range(len(close))], dtype=float
    )
    prev_fast, curr_fast = fast[-2], fast[-1]
    prev_slow, curr_slow = slow[-2], slow[-1]
    if not all(np.isfinite(x) for x in (prev_fast, curr_fast, prev_slow, curr_slow)):
        return []
    if prev_fast <= prev_slow and curr_fast > curr_slow:
        return [("buy", _diff_crossover_strength(curr_fast, curr_slow, curr_slow), "golden_cross")]
    if prev_fast >= prev_slow and curr_fast < curr_slow:
        return [("sell", _diff_crossover_strength(curr_fast, curr_slow, curr_slow), "death_cross")]
    return []


def _diff_ema_adjust_true(values: np.ndarray, span: int) -> np.ndarray:
    """EMA with pandas adjust=True semantics, masked to min_periods=span."""
    out = np.full(len(values), np.nan)
    if len(values) == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    num = 0.0
    den = 0.0
    for i, value in enumerate(values):
        if i == 0:
            num = float(value)
            den = 1.0
        else:
            num = float(value) + (1.0 - alpha) * num
            den = 1.0 + (1.0 - alpha) * den
        out[i] = num / den
    for i in range(min(span - 1, len(out))):
        out[i] = np.nan
    return out


def _diff_ema_crossover_signals(
    df: pd.DataFrame, fast_period: int, slow_period: int
) -> list[tuple[str, float, str | None]]:
    close = df["close"].to_numpy(dtype=float)
    if len(close) < slow_period:
        return []
    fast = _diff_ema_adjust_true(close, fast_period)
    slow = _diff_ema_adjust_true(close, slow_period)
    prev_fast, curr_fast = fast[-2], fast[-1]
    prev_slow, curr_slow = slow[-2], slow[-1]
    price = close[-1]
    if (
        not all(np.isfinite(x) for x in (prev_fast, curr_fast, prev_slow, curr_slow, price))
        or price <= 0
    ):
        return []
    if prev_fast <= prev_slow and curr_fast > curr_slow:
        strength = min(1.0, (curr_fast - curr_slow) / price * 10.0 + 0.5)
        return [("buy", strength, "ema_crossover_bullish")]
    if prev_fast >= prev_slow and curr_fast < curr_slow:
        strength = min(1.0, (curr_slow - curr_fast) / price * 10.0 + 0.5)
        return [("sell", strength, "ema_crossover_bearish")]
    return []


def _diff_vwma(values: np.ndarray, volumes: np.ndarray, window: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    for i in range(window - 1, len(values)):
        numerator = float(np.sum(values[i - window + 1 : i + 1] * volumes[i - window + 1 : i + 1]))
        denominator = float(np.sum(volumes[i - window + 1 : i + 1]))
        if denominator != 0:
            out[i] = numerator / denominator
    return out


def _diff_vwma_crossover_signals(
    df: pd.DataFrame, fast_period: int, slow_period: int
) -> list[tuple[str, float, str | None]]:
    close = df["close"].to_numpy(dtype=float)
    volume = df["volume"].to_numpy(dtype=float)
    if len(close) < slow_period + 1:
        return []
    fast = _diff_vwma(close, volume, fast_period)
    slow = _diff_vwma(close, volume, slow_period)
    prev_fast, curr_fast = fast[-2], fast[-1]
    prev_slow, curr_slow = slow[-2], slow[-1]
    if not all(np.isfinite(x) for x in (prev_fast, curr_fast, prev_slow, curr_slow)):
        return []
    if prev_fast <= prev_slow and curr_fast > curr_slow:
        return [("buy", _diff_crossover_strength(curr_fast, curr_slow, curr_slow), "golden_cross")]
    if prev_fast >= prev_slow and curr_fast < curr_slow:
        return [("sell", _diff_crossover_strength(curr_fast, curr_slow, curr_slow), "death_cross")]
    return []


_DIFF_CASES = [
    pytest.param(
        lambda: IchimokuCloudStrategy(),
        lambda df: _diff_ichimoku(df, 9, 26, 52),
        id="ichimoku-default",
    ),
    pytest.param(
        lambda: IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7),
        lambda df: _diff_ichimoku(df, 3, 5, 7),
        id="ichimoku-small",
    ),
    pytest.param(
        lambda: DonchianChannelStrategy(period=20),
        lambda df: _diff_donchian(df, 20),
        id="donchian",
    ),
    pytest.param(
        lambda: DonchianChannelStrategy(period=20, exit_period=10),
        lambda df: _diff_donchian(df, 20, 10),
        id="donchian-exit",
    ),
    pytest.param(
        lambda: KeltnerChannelStrategy(ema_period=20, atr_period=10, multiplier=2.0),
        lambda df: _diff_keltner(df, 20, 10, 2.0, False),
        id="keltner",
    ),
    pytest.param(
        lambda: KeltnerChannelStrategy(
            ema_period=20, atr_period=10, multiplier=2.0, use_middle_cross=True
        ),
        lambda df: _diff_keltner(df, 20, 10, 2.0, True),
        id="keltner-middle",
    ),
    pytest.param(
        lambda: ParabolicSARStrategy(step=0.02, max_step=0.2),
        lambda df: _diff_parabolic_sar(df, 0.02, 0.2),
        id="parabolic-sar",
    ),
    pytest.param(
        lambda: ChandeMomentumOscillatorStrategy(period=14),
        lambda df: _diff_cmo(df, 14),
        id="chande-momentum",
    ),
    pytest.param(
        lambda: TrueStrengthIndexStrategy(short_period=3, long_period=10, signal_period=5),
        lambda df: _diff_true_strength_index(df, 3, 10, 5),
        id="true-strength",
    ),
    pytest.param(
        lambda: RelativeVigorIndexStrategy(period=4),
        lambda df: _diff_relative_vigor_index(df, 4),
        id="relative-vigor",
    ),
    pytest.param(
        lambda: MACDStrategy(fast_period=12, slow_period=26, signal_period=9),
        lambda df: _diff_macd(df, 12, 26, 9, False),
        id="macd",
    ),
    pytest.param(
        lambda: MACDStrategy(fast_period=12, slow_period=26, signal_period=9, use_zero_line=True),
        lambda df: _diff_macd(df, 12, 26, 9, True),
        id="macd-zero-line",
    ),
    pytest.param(
        lambda: MACDHistogramStrategy(fast_period=12, slow_period=26, signal_period=9),
        lambda df: _diff_macd_histogram(df, 12, 26, 9),
        id="macd-histogram",
    ),
    pytest.param(
        lambda: ElderRayStrategy(period=13),
        lambda df: _diff_eld_ray(df, 13),
        id="elder-ray",
    ),
    pytest.param(
        lambda: ElderRayStrategy(period=5),
        lambda df: _diff_eld_ray(df, 5),
        id="elder-ray-small",
    ),
    pytest.param(
        lambda: KlingerOscillatorStrategy(fast_period=5, slow_period=20),
        lambda df: _diff_klinger(df, 5, 20),
        id="klinger",
    ),
    pytest.param(
        lambda: KlingerOscillatorStrategy(fast_period=3, slow_period=10),
        lambda df: _diff_klinger(df, 3, 10),
        id="klinger-small",
    ),
    pytest.param(
        lambda: AwesomeOscillatorStrategy(short_period=5, long_period=34),
        lambda df: _diff_awesome_oscillator(df, 5, 34),
        id="awesome-oscillator",
    ),
    pytest.param(
        lambda: KSTStrategy(signal_period=9),
        lambda df: _diff_kst(df, 9),
        id="kst",
    ),
    pytest.param(
        lambda: KSTStrategy(signal_period=3),
        lambda df: _diff_kst(df, 3),
        id="kst-small",
    ),
    pytest.param(
        lambda: CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10),
        lambda df: _diff_coppock_curve(df, 14, 11, 10),
        id="coppock",
    ),
    pytest.param(
        lambda: CoppockCurveStrategy(long_period=6, short_period=3, wma_period=4),
        lambda df: _diff_coppock_curve(df, 6, 3, 4),
        id="coppock-small",
    ),
    pytest.param(
        lambda: OBVStrategy(signal_period=20),
        lambda df: _diff_obv(
            df["close"].to_numpy(dtype=float),
            df["volume"].to_numpy(dtype=float),
            20,
        ),
        id="obv",
    ),
    pytest.param(
        lambda: OBVStrategy(signal_period=5),
        lambda df: _diff_obv(
            df["close"].to_numpy(dtype=float),
            df["volume"].to_numpy(dtype=float),
            5,
        ),
        id="obv-small",
    ),
    pytest.param(
        lambda: ChaikinMoneyFlowStrategy(period=20),
        lambda df: _diff_cmf(df, 20),
        id="cmf",
    ),
    pytest.param(
        lambda: ChaikinMoneyFlowStrategy(period=5),
        lambda df: _diff_cmf(df, 5),
        id="cmf-small",
    ),
    pytest.param(
        lambda: ForceIndexStrategy(period=13),
        lambda df: _diff_force_index(df, 13),
        id="force-index",
    ),
    pytest.param(
        lambda: ForceIndexStrategy(period=5),
        lambda df: _diff_force_index(df, 5),
        id="force-index-small",
    ),
    pytest.param(
        lambda: MoneyFlowIndexStrategy(period=14),
        lambda df: _diff_mfi(df, 14),
        id="mfi",
    ),
    pytest.param(
        lambda: MoneyFlowIndexStrategy(period=5),
        lambda df: _diff_mfi(df, 5),
        id="mfi-small",
    ),
    pytest.param(
        lambda: ChaikinOscillatorStrategy(fast_period=3, slow_period=10),
        lambda df: _diff_chaikin_oscillator(df, 3, 10),
        id="chaikin-oscillator",
    ),
    pytest.param(
        lambda: ChaikinOscillatorStrategy(fast_period=5, slow_period=14),
        lambda df: _diff_chaikin_oscillator(df, 5, 14),
        id="chaikin-oscillator-small",
    ),
    pytest.param(
        lambda: EaseOfMovementStrategy(period=14),
        lambda df: _diff_eom(df, 14),
        id="ease-of-movement",
    ),
    pytest.param(
        lambda: EaseOfMovementStrategy(period=5),
        lambda df: _diff_eom(df, 5),
        id="ease-of-movement-small",
    ),
    pytest.param(
        lambda: UltimateOscillatorStrategy(short_period=7, medium_period=14, long_period=28),
        lambda df: _diff_ultimate(df, 7, 14, 28),
        id="ultimate-oscillator",
    ),
    pytest.param(
        lambda: UltimateOscillatorStrategy(short_period=5, medium_period=10, long_period=15),
        lambda df: _diff_ultimate(df, 5, 10, 15),
        id="ultimate-oscillator-small",
    ),
    pytest.param(
        lambda: StochRSIStrategy(rsi_period=14, stoch_period=14, k_period=3, d_period=3),
        lambda df: _diff_stoch_rsi_strategy(df, 14, 14, 3, 3, 20.0, 80.0, False),
        id="stochrsi",
    ),
    pytest.param(
        lambda: StochRSIStrategy(rsi_period=7, stoch_period=7, k_period=3, d_period=3),
        lambda df: _diff_stoch_rsi_strategy(df, 7, 7, 3, 3, 20.0, 80.0, False),
        id="stochrsi-small",
    ),
    pytest.param(
        lambda: StochRSIStrategy(
            rsi_period=14,
            stoch_period=14,
            k_period=3,
            d_period=3,
            use_midline=True,
        ),
        lambda df: _diff_stoch_rsi_strategy(df, 14, 14, 3, 3, 20.0, 80.0, True),
        id="stochrsi-midline",
    ),
    pytest.param(
        lambda: ChoppinessIndexStrategy(period=14),
        lambda df: _diff_choppiness(df, 14, 38.2, 61.8),
        id="choppiness",
    ),
    pytest.param(
        lambda: ChoppinessIndexStrategy(period=7),
        lambda df: _diff_choppiness(df, 7, 38.2, 61.8),
        id="choppiness-small",
    ),
    pytest.param(
        lambda: AroonStrategy(period=14),
        lambda df: _diff_aroon(df, 14),
        id="aroon",
    ),
    pytest.param(
        lambda: AroonStrategy(period=25),
        lambda df: _diff_aroon(df, 25),
        id="aroon-25",
    ),
    pytest.param(
        lambda: StochasticOscillatorStrategy(),
        lambda df: _diff_stochastic(df, 14, 3, 20, 80, False),
        id="stochastic",
    ),
    pytest.param(
        lambda: StochasticOscillatorStrategy(use_midline=True),
        lambda df: _diff_stochastic(df, 14, 3, 20, 80, True),
        id="stochastic-midline",
    ),
    pytest.param(
        lambda: StochasticOscillatorStrategy(k_period=5, d_period=3),
        lambda df: _diff_stochastic(df, 5, 3, 20, 80, False),
        id="stochastic-small",
    ),
    pytest.param(
        lambda: WilliamsRStrategy(),
        lambda df: _diff_williams_r(df, 14, -20, -80),
        id="williams-r",
    ),
    pytest.param(
        lambda: WilliamsRStrategy(period=7),
        lambda df: _diff_williams_r(df, 7, -20, -80),
        id="williams-r-small",
    ),
    pytest.param(
        lambda: TrixStrategy(period=14),
        lambda df: _diff_trix(df, 14),
        id="trix",
    ),
    pytest.param(
        lambda: TrixStrategy(period=5),
        lambda df: _diff_trix(df, 5),
        id="trix-small",
    ),
    pytest.param(
        lambda: VortexStrategy(period=14),
        lambda df: _diff_vortex(df, 14),
        id="vortex",
    ),
    pytest.param(
        lambda: VortexStrategy(period=5),
        lambda df: _diff_vortex(df, 5),
        id="vortex-small",
    ),
    pytest.param(
        lambda: FisherTransformStrategy(period=9),
        lambda df: _diff_fisher_transform(df, 9),
        id="fisher-transform",
    ),
    pytest.param(
        lambda: FisherTransformStrategy(period=5),
        lambda df: _diff_fisher_transform(df, 5),
        id="fisher-transform-small",
    ),
    pytest.param(
        lambda: LinearRegressionChannelStrategy(period=20, num_std=2.0),
        lambda df: _diff_linear_regression_channel(df, 20, 2.0),
        id="linear-regression-channel",
    ),
    pytest.param(
        lambda: LinearRegressionChannelStrategy(period=8, num_std=1.5),
        lambda df: _diff_linear_regression_channel(df, 8, 1.5),
        id="linear-regression-channel-small",
    ),
    pytest.param(
        lambda: KAMA(period=10, fast_period=2, slow_period=30),
        lambda df: _diff_kama(df, 10, 2, 30),
        id="kama",
    ),
    pytest.param(
        lambda: KAMA(period=5, fast_period=2, slow_period=15),
        lambda df: _diff_kama(df, 5, 2, 15),
        id="kama-small",
    ),
    pytest.param(
        lambda: ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=60),
        lambda df: _diff_connors_rsi(df, 3, 2, 60, 20, 80),
        id="connors-rsi",
    ),
    pytest.param(
        lambda: ConnorsRSIStrategy(rsi_period=5, streak_period=3, rank_period=40),
        lambda df: _diff_connors_rsi(df, 5, 3, 40, 20, 80),
        id="connors-rsi-small",
    ),
    pytest.param(
        lambda: ChandeKrollStopStrategy(period=10, smooth_period=9, atr_period=9, multiplier=1.0),
        lambda df: _diff_chande_kroll_stop(df, 10, 9, 9, 1.0),
        id="chande-kroll-stop",
    ),
    pytest.param(
        lambda: ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.5),
        lambda df: _diff_chande_kroll_stop(df, 5, 3, 5, 1.5),
        id="chande-kroll-stop-small",
    ),
    pytest.param(
        lambda: KaufmanEfficiencyRatioStrategy(period=20),
        lambda df: _diff_kaufman_efficiency_ratio(df, 20, 0.30, 0.15),
        id="kaufman-efficiency-ratio",
    ),
    pytest.param(
        lambda: KaufmanEfficiencyRatioStrategy(period=10, entry_threshold=0.5, exit_threshold=0.25),
        lambda df: _diff_kaufman_efficiency_ratio(df, 10, 0.5, 0.25),
        id="kaufman-efficiency-ratio-small",
    ),
    pytest.param(
        lambda: HullMovingAverageStrategy(period=16),
        lambda df: _diff_hull_signals(
            df["close"].to_numpy(dtype=float),
            16,
        ),
        id="hull-moving-average",
    ),
    pytest.param(
        lambda: HullMovingAverageStrategy(period=10),
        lambda df: _diff_hull_signals(
            df["close"].to_numpy(dtype=float),
            10,
        ),
        id="hull-moving-average-small",
    ),
    pytest.param(
        lambda: MomentumStrategy(period=10, threshold=0.01),
        lambda df: _diff_momentum_signals(
            df["close"].to_numpy(dtype=float),
            10,
            0.01,
        ),
        id="momentum",
    ),
    pytest.param(
        lambda: MomentumStrategy(period=5, threshold=0.02),
        lambda df: _diff_momentum_signals(
            df["close"].to_numpy(dtype=float),
            5,
            0.02,
        ),
        id="momentum-small",
    ),
    pytest.param(
        lambda: RateOfChangeStrategy(period=12),
        lambda df: _diff_roc_signals(
            df["close"].to_numpy(dtype=float),
            12,
        ),
        id="rate-of-change",
    ),
    pytest.param(
        lambda: RateOfChangeStrategy(period=6),
        lambda df: _diff_roc_signals(
            df["close"].to_numpy(dtype=float),
            6,
        ),
        id="rate-of-change-small",
    ),
    pytest.param(
        lambda: AccumulationDistributionStrategy(signal_period=21),
        lambda df: _diff_adl_signals(df, 21),
        id="accumulation-distribution",
    ),
    pytest.param(
        lambda: AccumulationDistributionStrategy(signal_period=10),
        lambda df: _diff_adl_signals(df, 10),
        id="accumulation-distribution-small",
    ),
    pytest.param(
        lambda: PercentagePriceOscillatorStrategy(fast_period=12, slow_period=26, signal_period=9),
        lambda df: _diff_ppo_signals(
            df["close"].to_numpy(dtype=float),
            12,
            26,
            9,
            False,
        ),
        id="ppo",
    ),
    pytest.param(
        lambda: PercentagePriceOscillatorStrategy(fast_period=8, slow_period=16, signal_period=5),
        lambda df: _diff_ppo_signals(
            df["close"].to_numpy(dtype=float),
            8,
            16,
            5,
            False,
        ),
        id="ppo-small",
    ),
    pytest.param(
        lambda: PercentagePriceOscillatorStrategy(
            fast_period=12,
            slow_period=26,
            signal_period=9,
            use_zero_line=True,
        ),
        lambda df: _diff_ppo_signals(
            df["close"].to_numpy(dtype=float),
            12,
            26,
            9,
            True,
        ),
        id="ppo-zero-line",
    ),
    pytest.param(
        lambda: MovingAverageEnvelopeStrategy(period=20, percentage=2.5),
        lambda df: _diff_ma_envelope_signals(
            df["close"].to_numpy(dtype=float),
            20,
            2.5,
        ),
        id="moving-average-envelope",
    ),
    pytest.param(
        lambda: MovingAverageEnvelopeStrategy(period=10, percentage=5.0),
        lambda df: _diff_ma_envelope_signals(
            df["close"].to_numpy(dtype=float),
            10,
            5.0,
        ),
        id="moving-average-envelope-small",
    ),
    pytest.param(
        lambda: VWAPStrategy(),
        lambda df: _diff_vwap_signals(df),
        id="vwap",
    ),
    pytest.param(
        lambda: AnchoredVWAPStrategy(),
        lambda df: _diff_anchored_vwap_signals(df),
        id="anchored-vwap-full",
    ),
    pytest.param(
        lambda: RSIStrategy(period=14, oversold=30, overbought=70),
        lambda df: _diff_rsi_signals(df["close"], 14, 30, 70),
        id="rsi",
    ),
    pytest.param(
        lambda: RSIStrategy(period=5, oversold=20, overbought=80),
        lambda df: _diff_rsi_signals(df["close"], 5, 20, 80),
        id="rsi-small",
    ),
    pytest.param(
        lambda: VWAPBandsStrategy(period=20, std_dev=2.0),
        lambda df: _diff_vwap_bands_signals(df, 20, 2.0),
        id="vwap-bands",
    ),
    pytest.param(
        lambda: VWAPBandsStrategy(period=5, std_dev=1.0),
        lambda df: _diff_vwap_bands_signals(df, 5, 1.0),
        id="vwap-bands-small",
    ),
    pytest.param(
        lambda: VolumeRateOfChangeStrategy(period=14),
        lambda df: _diff_vroc_signals(df, 14),
        id="volume-rate-of-change",
    ),
    pytest.param(
        lambda: VolumeRateOfChangeStrategy(period=5),
        lambda df: _diff_vroc_signals(df, 5),
        id="volume-rate-of-change-small",
    ),
    pytest.param(
        lambda: PercentageVolumeOscillatorStrategy(fast_period=12, slow_period=26, signal_period=9),
        lambda df: _diff_pvo_signals(df, 12, 26, 9, False),
        id="pvo",
    ),
    pytest.param(
        lambda: PercentageVolumeOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, use_zero_line=True
        ),
        lambda df: _diff_pvo_signals(df, 12, 26, 9, True),
        id="pvo-zero-line",
    ),
    pytest.param(
        lambda: PercentageVolumeOscillatorStrategy(fast_period=5, slow_period=13, signal_period=3),
        lambda df: _diff_pvo_signals(df, 5, 13, 3, False),
        id="pvo-small",
    ),
    pytest.param(
        lambda: PositiveVolumeIndexStrategy(period=20),
        lambda df: _diff_volume_index_signals(df, 20, True),
        id="positive-volume-index",
    ),
    pytest.param(
        lambda: NegativeVolumeIndexStrategy(period=20),
        lambda df: _diff_volume_index_signals(df, 20, False),
        id="negative-volume-index",
    ),
    pytest.param(
        lambda: ADXStrategy(period=14, threshold=25.0),
        lambda df: _diff_adx_signals(df, 14, 25.0),
        id="adx",
    ),
    pytest.param(
        lambda: ADXStrategy(period=5, threshold=20.0),
        lambda df: _diff_adx_signals(df, 5, 20.0),
        id="adx-small",
    ),
    pytest.param(
        lambda: AverageTrueRangeStrategy(period=14, atr_multiplier=2.0),
        lambda df: _diff_atr_signals(df, 14, 2.0),
        id="atr",
    ),
    pytest.param(
        lambda: AverageTrueRangeStrategy(period=5, atr_multiplier=1.5),
        lambda df: _diff_atr_signals(df, 5, 1.5),
        id="atr-small",
    ),
    pytest.param(
        lambda: BollingerBandsStrategy(period=20, std_dev=2.0),
        lambda df: _diff_bollinger_bands_signals(df, 20, 2.0),
        id="bbands",
    ),
    pytest.param(
        lambda: BollingerBandsStrategy(period=5, std_dev=1.5),
        lambda df: _diff_bollinger_bands_signals(df, 5, 1.5),
        id="bbands-small",
    ),
    pytest.param(
        lambda: BollingerBandWidthStrategy(
            period=20,
            std_dev=2.0,
            low_threshold=0.05,
            high_threshold=0.15,
        ),
        lambda df: _diff_bollinger_band_width_signals(df, 20, 2.0, 0.05, 0.15),
        id="bbw",
    ),
    pytest.param(
        lambda: BollingerBandWidthStrategy(
            period=5,
            std_dev=1.0,
            low_threshold=0.02,
            high_threshold=0.08,
        ),
        lambda df: _diff_bollinger_band_width_signals(df, 5, 1.0, 0.02, 0.08),
        id="bbw-small",
    ),
    pytest.param(
        lambda: BollingerPercentBStrategy(
            period=20,
            std_dev=2.0,
            oversold=0.2,
            overbought=0.8,
        ),
        lambda df: _diff_bollinger_percent_b_signals(df, 20, 2.0, 0.2, 0.8),
        id="bbp",
    ),
    pytest.param(
        lambda: BollingerPercentBStrategy(
            period=5,
            std_dev=1.5,
            oversold=0.3,
            overbought=0.7,
        ),
        lambda df: _diff_bollinger_percent_b_signals(df, 5, 1.5, 0.3, 0.7),
        id="bbp-small",
    ),
    pytest.param(
        lambda: ChaikinVolatilityStrategy(period=10, change_period=10),
        lambda df: _diff_chaikin_volatility_signals(df, 10, 10),
        id="cvi",
    ),
    pytest.param(
        lambda: ChaikinVolatilityStrategy(period=5, change_period=5),
        lambda df: _diff_chaikin_volatility_signals(df, 5, 5),
        id="cvi-small",
    ),
    pytest.param(
        lambda: DetrendedPriceOscillatorStrategy(period=20),
        lambda df: _diff_dpo_signals(df, 20),
        id="dpo",
    ),
    pytest.param(
        lambda: DetrendedPriceOscillatorStrategy(period=10),
        lambda df: _diff_dpo_signals(df, 10),
        id="dpo-small",
    ),
    pytest.param(
        lambda: StochasticMomentumIndexStrategy(k_period=5, signal_period=3),
        lambda df: _diff_smi_signals(df, 5, 3),
        id="smi",
    ),
    pytest.param(
        lambda: StochasticMomentumIndexStrategy(k_period=7, signal_period=4),
        lambda df: _diff_smi_signals(df, 7, 4),
        id="smi-small",
    ),
    pytest.param(
        lambda: VWMAEnvelopeStrategy(period=20, percentage=2.5),
        lambda df: _diff_vwma_envelope_signals(df, 20, 2.5),
        id="vwma-envelope",
    ),
    pytest.param(
        lambda: VWMAEnvelopeStrategy(period=10, percentage=5.0),
        lambda df: _diff_vwma_envelope_signals(df, 10, 5.0),
        id="vwma-envelope-small",
    ),
    pytest.param(
        lambda: VolumeOscillatorStrategy(fast_period=5, slow_period=20),
        lambda df: _diff_volume_oscillator_signals(df, 5, 20),
        id="volume-oscillator",
    ),
    pytest.param(
        lambda: VolumeOscillatorStrategy(fast_period=3, slow_period=10),
        lambda df: _diff_volume_oscillator_signals(df, 3, 10),
        id="volume-oscillator-small",
    ),
    pytest.param(
        lambda: VolumePriceTrendStrategy(fast_period=5, slow_period=13),
        lambda df: _diff_volume_price_trend_signals(df, 5, 13),
        id="volume-price-trend",
    ),
    pytest.param(
        lambda: VolumePriceTrendStrategy(fast_period=3, slow_period=8),
        lambda df: _diff_volume_price_trend_signals(df, 3, 8),
        id="volume-price-trend-small",
    ),
    pytest.param(
        lambda: MovingAverageCrossover(fast_period=10, slow_period=30),
        lambda df: _diff_ma_crossover_signals(df, 10, 30),
        id="ma-crossover",
    ),
    pytest.param(
        lambda: MovingAverageCrossover(fast_period=3, slow_period=5),
        lambda df: _diff_ma_crossover_signals(df, 3, 5),
        id="ma-crossover-small",
    ),
    pytest.param(
        lambda: EMACrossover(fast_period=12, slow_period=26),
        lambda df: _diff_ema_crossover_signals(df, 12, 26),
        id="ema-crossover",
    ),
    pytest.param(
        lambda: EMACrossover(fast_period=5, slow_period=10),
        lambda df: _diff_ema_crossover_signals(df, 5, 10),
        id="ema-crossover-small",
    ),
    pytest.param(
        lambda: VolumeWeightedMovingAverageCrossover(fast_period=10, slow_period=30),
        lambda df: _diff_vwma_crossover_signals(df, 10, 30),
        id="vwma-crossover",
    ),
    pytest.param(
        lambda: VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=20),
        lambda df: _diff_vwma_crossover_signals(df, 5, 20),
        id="vwma-crossover-small",
    ),
]


@pytest.mark.parametrize("make,reference", _DIFF_CASES)
def test_last_bar_matches_independent_reference(
    make: Callable[[], Strategy],
    reference: Callable[[pd.DataFrame], list[tuple[str, float, str]]],
) -> None:
    """Compare last-bar signals against independent references on seeded data."""
    rng = np.random.default_rng(20270101)
    failures: list[tuple[int, list[tuple], list[tuple]]] = []
    for _ in range(150):
        n = int(rng.integers(60, 140))
        df = _diff_make_ohlcv(n, rng)
        got = _diff_signal_rows(make().generate_signals({"AAA": df}))
        expected = reference(df)
        if not _diff_rows_equal(got, expected):
            failures.append((n, got, expected))
    assert not failures, "signal mismatches:\n" + "\n".join(
        f"n={n}\n  got={got}\n  expected={expected}" for n, got, expected in failures
    )


@pytest.mark.parametrize("make,reference", _DIFF_CASES)
def test_warmup_boundaries_match_independent_reference(
    make: Callable[[], Strategy],
    reference: Callable[[pd.DataFrame], list[tuple[str, float, str]]],
) -> None:
    """Compare every length up to the warm-up boundary against the reference."""
    rng = np.random.default_rng(7)
    failures: list[tuple[int, list[tuple], list[tuple]]] = []
    for n in range(90):
        df = _diff_make_ohlcv(n, rng)
        got = _diff_signal_rows(make().generate_signals({"AAA": df}))
        expected = reference(df)
        if not _diff_rows_equal(got, expected):
            failures.append((n, got, expected))
    assert not failures, "warm-up mismatches:\n" + "\n".join(
        f"n={n}\n  got={got}\n  expected={expected}" for n, got, expected in failures
    )


@pytest.mark.parametrize("make,reference", _DIFF_CASES)
def test_degenerate_series_match_independent_reference(
    make: Callable[[], Strategy],
    reference: Callable[[pd.DataFrame], list[tuple[str, float, str]]],
) -> None:
    """Compare constant, linear, and zigzag series against the references."""
    rng = np.random.default_rng(99)
    series = [
        np.full(60, 100.0),
        np.linspace(100.0, 200.0, 60),
        np.concatenate([np.linspace(100.0, 150.0, 30), np.linspace(150.0, 100.0, 30)]),
        rng.normal(100.0, 1.0, 60),
    ]
    failures: list[tuple[str, list[tuple], list[tuple]]] = []
    for label, closes in zip(("flat", "linear", "zigzag", "noisy"), series):
        frame = pd.DataFrame(
            {
                "open": closes,
                "high": np.maximum(closes, closes * 1.001),
                "low": np.minimum(closes, closes * 0.999),
                "close": closes,
                "volume": np.full(len(closes), 1000.0),
            }
        )
        got = _diff_signal_rows(make().generate_signals({"AAA": frame}))
        expected = reference(frame)
        if not _diff_rows_equal(got, expected):
            failures.append((label, got, expected))
    assert not failures, "degenerate-series mismatches:\n" + "\n".join(
        f"{label}\n  got={got}\n  expected={expected}" for label, got, expected in failures
    )


@pytest.mark.parametrize("anchor_date", [None, "2020-01-10"])
def test_anchored_vwap_anchor_matches_reference(anchor_date: str | None) -> None:
    """Compare anchored VWAP across lengths and degenerate series with a date index."""
    rng = np.random.default_rng(271828)
    failures: list[tuple[object, list[tuple], list[tuple]]] = []
    for n in range(130):
        df = _diff_make_ohlcv(n, rng)
        got = _diff_signal_rows(
            AnchoredVWAPStrategy(anchor_date=anchor_date).generate_signals({"AAA": df})
        )
        expected = _diff_anchored_vwap_signals(df, anchor_date)
        if not _diff_rows_equal(got, expected):
            failures.append((n, got, expected))

    series = [
        np.full(60, 100.0),
        np.linspace(100.0, 200.0, 60),
        np.concatenate([np.linspace(100.0, 150.0, 30), np.linspace(150.0, 100.0, 30)]),
        rng.normal(100.0, 1.0, 60),
    ]
    for label, closes in zip(("flat", "linear", "zigzag", "noisy"), series):
        frame = pd.DataFrame(
            {
                "open": closes,
                "high": np.maximum(closes, closes * 1.001),
                "low": np.minimum(closes, closes * 0.999),
                "close": closes,
                "volume": np.full(len(closes), 1000.0),
            },
            index=pd.date_range("2020-01-01", periods=len(closes), freq="D"),
        )
        got = _diff_signal_rows(
            AnchoredVWAPStrategy(anchor_date=anchor_date).generate_signals({"AAA": frame})
        )
        expected = _diff_anchored_vwap_signals(frame, anchor_date)
        if not _diff_rows_equal(got, expected):
            failures.append((label, got, expected))

    assert not failures, "anchored VWAP mismatches:\n" + "\n".join(
        f"{case}\n  got={got}\n  expected={expected}" for case, got, expected in failures
    )


def _diff_adversarial_frames() -> list[tuple[str, pd.DataFrame]]:
    """Return malformed or degenerate OHLCV frames for defensive-behavior checks."""
    rng = np.random.default_rng(20270102)
    base = _diff_make_ohlcv(80, rng)
    price_cols = ["open", "high", "low", "close"]

    def nan_rows(rows: slice) -> pd.DataFrame:
        frame = base.copy()
        frame.loc[frame.index[rows], price_cols] = np.nan
        result: pd.DataFrame = frame
        return result

    negative_prices = pd.DataFrame(
        {
            "open": -base["open"],
            "high": -base["low"],
            "low": -base["high"],
            "close": -base["close"],
            "volume": base["volume"],
        },
        index=base.index,
    )

    inf_last = base.copy()
    inf_last.loc[inf_last.index[-1], price_cols] = np.inf

    return [
        ("single_row", base.iloc[:1]),
        ("two_rows", base.iloc[:2]),
        ("nan_middle", nan_rows(slice(40, 41))),
        ("nan_leading", nan_rows(slice(0, 10))),
        ("nan_trailing", nan_rows(slice(70, 80))),
        ("all_nan_ohlc", base.assign(**{column: np.nan for column in price_cols})),
        ("inf_last", inf_last),
        ("zero_volume", base.assign(volume=0.0)),
        ("negative_volume", base.assign(volume=-base["volume"])),
        ("zero_prices", base.assign(**{column: 0.0 for column in price_cols})),
        ("negative_prices", negative_prices),
        (
            "tiny_prices",
            base.assign(
                **{column: base[column] * 1e-100 for column in price_cols},
                volume=base["volume"],
            ),
        ),
        (
            "large_prices",
            base.assign(
                **{column: base[column] * 1e100 for column in price_cols},
                volume=base["volume"],
            ),
        ),
        ("duplicate_timestamps", pd.concat([base, base.iloc[[-1]]]).sort_index()),
        ("unsorted_index", base.sample(frac=1.0, random_state=0)),
    ]


_CLEAN_ADVERSARIAL_LABELS = frozenset(
    {
        "single_row",
        "two_rows",
        "zero_volume",
        "negative_volume",
        "tiny_prices",
        "large_prices",
        "duplicate_timestamps",
        "unsorted_index",
    }
)


@pytest.mark.parametrize("make,reference", _DIFF_CASES)
def test_adversarial_inputs_do_not_crash_and_emit_well_formed_signals(
    make: Callable[[], Strategy],
    reference: Callable[[pd.DataFrame], list[tuple[str, float, str]]],
) -> None:
    """Strategies must not crash on malformed inputs and must emit valid signals.

    Malformed input (NaN/inf prices, zero or negative volume, zero or negative
    prices, one or two rows, duplicate or unsorted timestamps) is outside the
    normal data contract, but it must not raise or leak a non-finite strength.
    Clean frames must also keep every emitted strength finite.
    """
    failures: list[str] = []
    for label, frame in _diff_adversarial_frames():
        try:
            rows = _diff_signal_rows(make().generate_signals({"AAA": frame}))
        except Exception as exc:  # noqa: BLE001 - any raise from a strategy is a failure
            failures.append(f"{label}: raised {type(exc).__name__}: {exc}")
            continue
        for action, strength, signal_type in rows:
            if action not in ("buy", "sell", "hold"):
                failures.append(f"{label}: invalid action {action!r}")
            if not (math.isfinite(strength) or math.isnan(strength)):
                failures.append(f"{label}: non-finite strength {strength!r}")
            if label in _CLEAN_ADVERSARIAL_LABELS and not math.isfinite(strength):
                failures.append(f"{label}: non-finite strength {strength!r} on clean input")
            if signal_type is not None and not isinstance(signal_type, str):
                failures.append(f"{label}: invalid signal_type {signal_type!r}")
    assert not failures, "adversarial input failures:\n" + "\n".join(failures)


_EXEMPT_DIFFERENTIAL_ORACLES = frozenset(
    {
        # Gated for vectorization; test-only oracles are intentionally not added.
        examples_module.SuperTrendStrategy,
        examples_module.CCIStrategy,
    }
)


def test_every_example_strategy_has_differential_oracle_or_explicit_exception() -> None:
    """Fail when an example strategy lacks an independent differential oracle.

    New example strategies must be added to ``_DIFF_CASES`` with a reference
    written from the indicator definition. ``SuperTrendStrategy`` and
    ``CCIStrategy`` are the only current exemptions; both are gated for
    vectorization, so they are listed explicitly rather than silently ignored.
    """
    covered = {type(cast(Callable[[], object], case.values[0])()) for case in _DIFF_CASES}
    example_classes = {
        obj
        for obj in vars(examples_module).values()
        if inspect.isclass(obj)
        and obj.__module__ == examples_module.__name__
        and issubclass(obj, Strategy)
        and obj is not Strategy
    }
    missing = sorted(
        example_classes - covered - _EXEMPT_DIFFERENTIAL_ORACLES,
        key=lambda cls: cls.__name__,
    )
    assert not missing, "example strategies without a differential oracle: " + ", ".join(
        cls.__name__ for cls in missing
    )
