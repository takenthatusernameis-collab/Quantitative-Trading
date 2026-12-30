"""Cross-strategy robustness: generate_signals never crashes on bad frames."""

import math

import pandas as pd
import pytest

from quant_trading.strategies.factory import create_strategy, strategy_keys


def _df(prices: list[float]) -> pd.DataFrame:
    """Create a deterministic OHLCV DataFrame for testing."""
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

_FLAT_FRAMES = [
    [5.0] * 5,
    [5.0] * 20,
    [5.0] * 60,
]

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


class TestStrategyNaNInfRobustness:
    """Cross-strategy robustness: generate_signals never crashes on bad frames."""

    @pytest.mark.parametrize("key", strategy_keys())
    @pytest.mark.parametrize("prices", _NON_FINITE_FRAMES)
    def test_generate_signals_tolerates_non_finite_prices(
        self, key: str, prices: list[float]
    ) -> None:
        """Non-finite prices (NaN, ±inf) must not crash; any signals must have finite fields."""
        strategy = create_strategy(key)
        _assert_only_finite_signal_fields(strategy.generate_signals({"AAPL": _df(prices)}))

    @pytest.mark.parametrize("key", strategy_keys())
    @pytest.mark.parametrize("prices", _FLAT_FRAMES)
    def test_generate_signals_tolerates_flat_prices(self, key: str, prices: list[float]) -> None:
        """A constant-price series (flat market) yields only finite signals."""
        strategy = create_strategy(key)
        _assert_only_finite_signal_fields(strategy.generate_signals({"AAPL": _df(prices)}))

    @pytest.mark.parametrize("key", strategy_keys())
    @pytest.mark.parametrize("prices", _SHORT_FRAMES)
    def test_generate_signals_tolerates_short_history(self, key: str, prices: list[float]) -> None:
        """A 1-3 bar history must not raise (cold start / insufficient data)."""
        strategy = create_strategy(key)
        sigs = strategy.generate_signals({"AAPL": _df(prices)})
        assert isinstance(sigs, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
