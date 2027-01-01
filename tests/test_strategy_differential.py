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

import math
from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.base import Signal, Strategy
from quant_trading.strategies.examples import (
    AwesomeOscillatorStrategy,
    ChandeMomentumOscillatorStrategy,
    CoppockCurveStrategy,
    DonchianChannelStrategy,
    ElderRayStrategy,
    IchimokuCloudStrategy,
    KeltnerChannelStrategy,
    KlingerOscillatorStrategy,
    KSTStrategy,
    MACDHistogramStrategy,
    MACDStrategy,
    ParabolicSARStrategy,
    RelativeVigorIndexStrategy,
    TrueStrengthIndexStrategy,
)


def _diff_make_ohlcv(n: int, rng: np.random.Generator) -> pd.DataFrame:
    """Build a deterministic random OHLCV frame with strictly positive prices."""
    if n == 0:
        return pd.DataFrame(
            {"open": [], "high": [], "low": [], "close": [], "volume": []},
            index=pd.DatetimeIndex([]),
        )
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
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=index,
    )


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
    """Compare signal rows, allowing tiny floating-point differences in strength."""
    if len(got) != len(expected):
        return False
    for (got_action, got_strength, got_type), (
        exp_action,
        exp_strength,
        exp_type,
    ) in zip(got, expected):
        if got_action != exp_action or got_type != exp_type:
            return False
        if not math.isclose(got_strength, exp_strength, rel_tol=1e-12, abs_tol=1e-15):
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
