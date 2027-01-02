"""Regression tests for the strategy signal price/strength invariant.

Built-in strategies must never emit a signal with a non-positive or
non-finite limit price, or a strength outside ``[0, 1]``, even on degenerate
input such as a zero/negative last close, an all-zero series, or a NaN last
close. Guards that only tested ``pd.isna``/``== 0`` missed negative and zero
prices, so strategies previously emitted invalid signals that the backtest
engine then rejected or misinterpreted.
"""

import math

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import _invalid_price
from quant_trading.strategies.factory import create_strategy, get_registry


def _ohlc(close: np.ndarray) -> pd.DataFrame:
    close = np.asarray(close, dtype=float)
    index = pd.date_range("2020-01-01", periods=len(close), freq="D")
    high = np.maximum(close + np.abs(close) * 0.01 + 1.0, close)
    low = np.minimum(close - np.abs(close) * 0.01 - 1.0, close)
    df: pd.DataFrame = pd.DataFrame(
        {
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": np.full(len(close), 1000.0),
        },
        index=index,
    )
    return df


def _assert_valid_signal(signal) -> None:
    assert signal.price is None or (math.isfinite(signal.price) and signal.price > 0.0)
    assert math.isfinite(signal.strength)
    assert 0.0 <= signal.strength <= 1.0
    for key, value in (signal.metadata or {}).items():
        if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
            assert math.isfinite(float(value)), f"metadata[{key!r}] is not finite: {value!r}"


def _assert_valid_signals(signals) -> None:
    for signal in signals:
        _assert_valid_signal(signal)


class TestInvalidPriceHelper:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (100.0, False),
            (np.float64(100.0), False),
            (np.int64(100), False),
            (0.0, True),
            (-1.0, True),
            (float("nan"), True),
            (float("inf"), True),
            (float("-inf"), True),
            (None, True),
            ("not a number", True),
            (object(), True),
            (10**400, True),
        ],
    )
    def test_invalid_price(self, value, expected):
        assert _invalid_price(value) is expected


class TestSignalPriceInvariant:
    @pytest.mark.parametrize("last_close", [0.0, -1.0, -100.0, float("nan")])
    def test_all_strategies_valid_on_non_positive_last_close(self, last_close):
        registry = get_registry()
        close = np.abs(np.linspace(100.0, 50.0, 160)) + 1.0
        close[-1] = last_close
        data = {"AAPL": _ohlc(close)}
        for key in registry.primary_keys():
            signals = create_strategy(key).generate_signals(data)
            _assert_valid_signals(signals)

    def test_all_strategies_valid_on_all_zero_series(self):
        registry = get_registry()
        data = {"AAPL": _ohlc(np.zeros(160))}
        for key in registry.primary_keys():
            _assert_valid_signals(create_strategy(key).generate_signals(data))

    def test_all_strategies_valid_on_all_negative_series(self):
        registry = get_registry()
        close = -np.abs(np.linspace(100.0, 50.0, 160)) - 1.0
        data = {"AAPL": _ohlc(close)}
        for key in registry.primary_keys():
            _assert_valid_signals(create_strategy(key).generate_signals(data))

    def test_cci_does_not_emit_zero_price_signal(self):
        close = np.linspace(100.0, 50.0, 120)
        close[-1] = 0.0
        signals = create_strategy("cci").generate_signals({"AAPL": _ohlc(close)})
        assert all(signal.price is None or signal.price > 0.0 for signal in signals)

    def test_chande_kroll_and_ichimoku_do_not_emit_invalid_strength(self):
        for key in ("chande_kroll", "ichimoku"):
            for close in (np.zeros(160), -np.abs(np.linspace(100.0, 50.0, 160)) - 1.0):
                signals = create_strategy(key).generate_signals({"AAPL": _ohlc(close)})
                _assert_valid_signals(signals)
