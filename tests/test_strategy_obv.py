"""Tests for OBVStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import OBVStrategy


def create_obv_data(symbol: str, closes: list[float], volume: float = 1_000_000) -> pd.DataFrame:
    dates = pd.date_range(end=datetime.now(), periods=len(closes), freq="D")
    return pd.DataFrame(
        {
            "close": np.asarray(closes, dtype=float),
            "volume": np.full(len(closes), volume),
        },
        index=dates,
    )


def test_initialization():
    s = OBVStrategy(signal_period=10)
    assert s.signal_period == 10


def test_defaults():
    s = OBVStrategy()
    assert s.signal_period == 20


def test_validate_parameters():
    with pytest.raises(ValueError):
        OBVStrategy(signal_period=0)
    with pytest.raises(ValueError):
        OBVStrategy(signal_period=-5)


def test_generate_signals_insufficient_data():
    data = {"A": create_obv_data("A", [100.0] * 5)}
    assert OBVStrategy(signal_period=20).generate_signals(data) == []


def test_calculate_obv_rising():
    closes = [100.0, 101.0, 102.0]
    vol = 1_000_000.0
    df = create_obv_data("A", closes, vol)
    s = OBVStrategy(signal_period=2)
    obv = s._calculate_obv(df["close"], df["volume"])
    assert obv.iloc[0] == 0.0
    assert obv.iloc[1] == vol
    assert obv.iloc[2] == 2 * vol


def test_calculate_obv_falling():
    closes = [100.0, 99.0, 98.0]
    vol = 1_000_000.0
    df = create_obv_data("A", closes, vol)
    s = OBVStrategy(signal_period=2)
    obv = s._calculate_obv(df["close"], df["volume"])
    assert obv.iloc[1] == -vol
    assert obv.iloc[2] == -2 * vol


def test_generate_signals_skips_nan_close():
    closes = [100.0] * 20 + [float("nan")]
    data = {"A": create_obv_data("A", closes)}
    assert OBVStrategy(signal_period=5).generate_signals(data) == []


def test_generate_signals_multiple_symbols():
    rises = list(range(100, 100 + 25))
    falls = list(range(125, 100, -1))
    data = {
        "A": create_obv_data("A", rises),
        "B": create_obv_data("B", falls),
    }
    sigs = OBVStrategy(signal_period=5).generate_signals(data)
    assert isinstance(sigs, list)
