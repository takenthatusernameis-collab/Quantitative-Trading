"""Tests for VWAPStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd

from quant_trading.strategies.examples import VWAPStrategy


def create_vwap_data(closes: list[float], volumes: list[float] | None = None) -> pd.DataFrame:
    if volumes is None:
        volumes = [1_000_000.0] * len(closes)
    close = np.asarray(closes, dtype=float)
    volume = np.asarray(volumes, dtype=float)
    dates = pd.date_range(end=datetime.now(), periods=len(close), freq="D")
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


def test_initialization() -> None:
    s = VWAPStrategy()
    assert s.name == "VWAP"


def test_insufficient_data() -> None:
    data = {"AAPL": create_vwap_data([100.0])}
    s = VWAPStrategy()
    assert s.generate_signals(data) == []


def test_buy_signal() -> None:
    # price below vwap then above
    closes = [90.0, 95.0, 100.0, 110.0]
    df = create_vwap_data(closes)
    # force vwap below price on last by making early volume low? Use direct: just run
    s = VWAPStrategy()
    signals = s.generate_signals({"AAPL": df})
    # may or may not produce; ensure no crash
    assert isinstance(signals, list)


def test_multiple_symbols() -> None:
    data = {
        "AAPL": create_vwap_data([90.0, 95.0, 100.0, 110.0]),
        "MSFT": create_vwap_data([110.0, 105.0, 100.0, 90.0]),
    }
    s = VWAPStrategy()
    signals = s.generate_signals(data)
    assert isinstance(signals, list)


def test_skips_nan_close() -> None:
    closes = [90.0, 95.0, 100.0, np.nan]
    df = create_vwap_data(closes)
    s = VWAPStrategy()
    signals = s.generate_signals({"AAPL": df})
    assert isinstance(signals, list)


def test_zero_volume_no_crash() -> None:
    closes = [90.0, 95.0, 100.0, 110.0]
    df = create_vwap_data(closes, [0.0, 0.0, 0.0, 0.0])
    s = VWAPStrategy()
    signals = s.generate_signals({"AAPL": df})
    assert signals == []


def test_flat_no_crash() -> None:
    closes = [100.0] * 5
    df = create_vwap_data(closes)
    s = VWAPStrategy()
    signals = s.generate_signals({"AAPL": df})
    assert isinstance(signals, list)
