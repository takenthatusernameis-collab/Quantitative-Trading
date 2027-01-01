"""Regression tests for the backtest engine on degenerate prices and volumes.

These cases were found by fuzzing the engine with zero/negative prices and
volumes. Depending on the strategy and the field, the engine may skip a symbol,
trade normally, or treat the input as unusable; the invariant pinned here is
that none of these inputs can produce non-finite accounting, a non-positive
trade price/quantity, or a poisoned equity curve.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.backtest.engine import BacktestResult, run_backtest
from quant_trading.config.settings import (
    BacktestConfig,
    Config,
    PortfolioConfig,
    RiskConfig,
)
from quant_trading.data.providers import DataManager, DataProvider, FetchResult, MarketData
from quant_trading.strategies.base import Strategy
from quant_trading.strategies.examples import (
    MoneyFlowIndexStrategy,
    MovingAverageCrossover,
    NegativeVolumeIndexStrategy,
    OBVStrategy,
    PositiveVolumeIndexStrategy,
    VolumeRateOfChangeStrategy,
)

START = datetime(2019, 12, 1)
END = datetime(2020, 12, 31)
SYMBOL = "AAA"
CASES = (
    "normal",
    "zero_close",
    "zero_some_close",
    "negative_close",
    "zero_high",
    "zero_low",
    "zero_volume",
    "zero_some_volume",
    "negative_volume",
)


class _DictDataProvider(DataProvider):
    """Serve a fixed in-memory OHLCV frame for every requested symbol."""

    def __init__(self, data: dict[str, pd.DataFrame]) -> None:
        self._data = data

    @property
    def name(self) -> str:
        return "edge-case-provider"

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        result = FetchResult()
        for symbol in symbols:
            if symbol in self._data:
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=self._data[symbol],
                    source=self.name,
                    fetched_at=datetime.now(),
                )
            else:
                result.missing.append(symbol)
        return result

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        return self.fetch(symbols)


def _frame(case: str, n: int = 120) -> pd.DataFrame:
    """Build a deterministic OHLCV frame with the selected degenerate field."""
    rng = np.random.default_rng(0)
    close = np.abs(100.0 + np.cumsum(rng.normal(0.0, 1.0, n))) + 10.0
    high = np.maximum(close, close * 1.01)
    low = np.minimum(close, close * 0.99)
    open_ = np.roll(close, 1)
    open_[0] = close[0]
    volume = np.full(n, 100_000.0)

    if case == "zero_close":
        close[:] = 0.0
    elif case == "zero_some_close":
        close[::10] = 0.0
    elif case == "negative_close":
        close = -close
    elif case == "zero_high":
        high[:] = 0.0
    elif case == "zero_low":
        low[:] = 0.0
    elif case == "zero_volume":
        volume[:] = 0.0
    elif case == "zero_some_volume":
        volume[::10] = 0.0
    elif case == "negative_volume":
        volume = -volume

    return pd.DataFrame(
        {
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        },
        index=pd.date_range("2020-01-01", periods=n, freq="D"),
    )


def _config() -> Config:
    return Config(
        backtest=BacktestConfig(
            initial_capital=100_000.0,
            commission=0.001,
            slippage=0.0005,
            enable_stop_exits=True,
        ),
        risk=RiskConfig(
            max_position_size=0.1,
            max_portfolio_risk=0.02,
            stop_loss_pct=0.05,
            take_profit_pct=0.15,
            max_drawdown=0.2,
        ),
        portfolio=PortfolioConfig(max_positions=5, min_position_size=0.001),
    )


_STRATEGIES: tuple[tuple[str, Callable[[], Strategy]], ...] = (
    ("ma", lambda: MovingAverageCrossover(fast_period=2, slow_period=5)),
    ("obv", lambda: OBVStrategy(signal_period=2)),
    ("mfi", lambda: MoneyFlowIndexStrategy(period=2)),
    ("pvi", lambda: PositiveVolumeIndexStrategy(period=5)),
    ("nvi", lambda: NegativeVolumeIndexStrategy(period=5)),
    ("vroc", lambda: VolumeRateOfChangeStrategy(period=2)),
)


@pytest.mark.parametrize(
    "strategy_name,make_strategy",
    _STRATEGIES,
    ids=[name for name, _ in _STRATEGIES],
)
@pytest.mark.parametrize("case", CASES)
def test_degenerate_prices_and_volumes_keep_accounting_finite(
    strategy_name: str,
    make_strategy: Callable[[], Strategy],
    case: str,
) -> None:
    """Degenerate inputs must not produce non-finite or invalid trades/equity."""
    strategy = make_strategy()
    result = run_backtest(
        strategy,
        [SYMBOL],
        START,
        END,
        config=_config(),
        data_manager=DataManager([_DictDataProvider({SYMBOL: _frame(case)})]),
    )
    assert isinstance(result, BacktestResult)
    assert math.isfinite(result.final_value)
    assert result.final_value >= 0.0
    assert len(result.equity_curve) > 0
    assert np.all(np.isfinite(result.equity_curve.to_numpy(dtype=float)))
    assert math.isclose(
        float(result.equity_curve.iloc[-1]),
        result.final_value,
        rel_tol=1e-9,
        abs_tol=1e-6,
    )

    for _, trade in result.trades.iterrows():
        assert math.isfinite(float(trade.price))
        assert trade.price > 0.0
        assert math.isfinite(float(trade.quantity))
        assert trade.quantity > 0.0
        assert math.isfinite(float(trade.commission))
        assert trade.commission >= 0.0
        assert math.isfinite(float(trade.slippage))
        assert trade.slippage >= 0.0
