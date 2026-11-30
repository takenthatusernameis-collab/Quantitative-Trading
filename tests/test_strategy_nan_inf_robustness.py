"""Regression tests: strategy generate_signals with NaN/inf frames never crashes."""

import math

import pandas as pd
import pytest

from quant_trading.strategies.factory import create_strategy, strategy_keys


def _df(prices: list[float]) -> pd.DataFrame:
    dates = pd.date_range(end=pd.Timestamp("2024-01-01"), periods=len(prices), freq="D")
    data: dict[str, list[float | int]] = {
        "open": prices,
        "high": prices,
        "low": prices,
        "close": prices,
        "volume": [1000000] * len(prices),
    }
    return pd.DataFrame(data=data, index=dates)  # type: ignore[no-any-return]


_NON_FINITE_FRAMES = [
    [1.0, 2.0, 3.0, float("nan"), 5.0],
    [1.0, 2.0, 3.0, float("inf"), 5.0],
    [1.0, 2.0, 3.0, float("-inf"), 5.0],
    [float("nan")] * 5,
    [float("inf")] * 5,
]

# A flat (constant) finite price series is a realistic "no movement" market.
# It differs from the NaN/inf frames above: every value is finite, but
# range- and dispersion-based indicators divide by a zero window range or a
# zero standard deviation, a common source of inf/NaN signals.
_FLAT_FRAMES = [
    [5.0] * 5,
    [5.0] * 20,
    [5.0] * 60,
]

# A very short history (cold start / newly listed symbol) must not crash a
# strategy that reads the previous bar (``iloc[-2]``) or needs a full window.
_SHORT_FRAMES = [
    [100.0],
    [100.0, 101.0],
    [100.0, 101.0, 99.0],
]


def _assert_only_finite_signal_fields(sigs: list) -> None:
    """Assert every emitted signal carries only finite strength/price."""
    assert isinstance(sigs, list)
    for sig in sigs:
        if getattr(sig, "strength", None) is not None:
            assert math.isfinite(sig.strength)
        if getattr(sig, "price", None) is not None:
            assert math.isfinite(sig.price)


@pytest.mark.parametrize("key", strategy_keys())
@pytest.mark.parametrize("prices", _NON_FINITE_FRAMES)
def test_generate_signals_tolerates_non_finite_prices(key, prices):
    strategy = create_strategy(key)
    _assert_only_finite_signal_fields(strategy.generate_signals({"AAPL": _df(prices)}))


@pytest.mark.parametrize("key", strategy_keys())
@pytest.mark.parametrize("prices", _FLAT_FRAMES)
def test_generate_signals_tolerates_flat_prices(key, prices):
    """A constant-price series (flat market) yields only finite signals."""
    strategy = create_strategy(key)
    _assert_only_finite_signal_fields(strategy.generate_signals({"AAPL": _df(prices)}))


@pytest.mark.parametrize("key", strategy_keys())
@pytest.mark.parametrize("prices", _SHORT_FRAMES)
def test_generate_signals_tolerates_short_history(key, prices):
    """A 1-3 bar history must not raise (cold start / insufficient data)."""
    strategy = create_strategy(key)
    sigs = strategy.generate_signals({"AAPL": _df(prices)})
    assert isinstance(sigs, list)
