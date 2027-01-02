"""Tests for the backtest engine."""

import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from quant_trading.backtest.engine import (
    BacktestEngine,
    BacktestResult,
    Trade,
    _iso,
    _prepare_market_data,
    _restrict_frames_to_range,
    run_backtest,
)
from quant_trading.backtest.metrics import calculate_backtest_metrics
from quant_trading.backtest.trade_analysis import analyze_trades
from quant_trading.config.settings import (
    BacktestConfig,
    Config,
    DataConfig,
    PortfolioConfig,
    RiskConfig,
)
from quant_trading.data.providers import DataManager, DataProvider, FetchResult, MarketData
from quant_trading.data.synthetic import create_synthetic_data, create_synthetic_provider
from quant_trading.portfolio.portfolio import Holding
from quant_trading.risk.manager import RiskManager
from quant_trading.risk.metrics import (
    calculate_alpha,
    calculate_beta,
    calculate_calmar_ratio,
    calculate_information_ratio,
    calculate_max_drawdown,
    calculate_returns,
    calculate_treynor_ratio,
    calculate_ulcer_index,
)
from quant_trading.strategies.base import Signal, Strategy
from quant_trading.strategies.examples import MovingAverageCrossover


class MockDataProvider(DataProvider):
    """Mock data provider for testing."""

    def __init__(self, data: dict, errors: dict | None = None) -> None:
        self._data = data
        self._errors = errors or {}
        self._name = "mock"

    @property
    def name(self) -> str:
        return self._name

    def fetch(
        self,
        symbols: list,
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
            elif symbol in self._errors:
                result.errors[symbol] = self._errors[symbol]
            else:
                result.missing.append(symbol)
        return result

    def fetch_latest(self, symbols: list) -> FetchResult:
        return self.fetch(symbols)


class FirstDayBuyStrategy(Strategy):
    """Buys once on the first simulated date, then holds."""

    def __init__(self) -> None:
        super().__init__(name="FirstDayBuy")
        self._bought = False

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        if self._bought:
            return []
        self._bought = True
        symbol, df = next(iter(data.items()))
        return [
            Signal(
                symbol=symbol,
                action="buy",
                strength=1.0,
                price=float(df["close"].iloc[-1]),
            )
        ]


class BuyThenSellStrategy(Strategy):
    """Buys the full position on the first date, sells it all on the second."""

    def __init__(self) -> None:
        super().__init__(name="BuyThenSell")
        self._phase = 0

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        if self._phase == 2:
            return []
        symbol, df = next(iter(data.items()))
        price = float(df["close"].iloc[-1])
        if self._phase == 0:
            self._phase = 1
            return [Signal(symbol=symbol, action="buy", strength=1.0, price=price)]
        self._phase = 2
        return [Signal(symbol=symbol, action="sell", strength=1.0, price=price)]


class NoTradeStrategy(Strategy):
    """Never emits a signal."""

    def __init__(self) -> None:
        super().__init__(name="NoTrade")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class BuyAllSymbolsStrategy(Strategy):
    """Buys every symbol on the first simulated date, all in the same bar."""

    def __init__(self) -> None:
        super().__init__(name="BuyAllSymbols")
        self._bought = False

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        if self._bought:
            return []
        self._bought = True
        return [
            Signal(
                symbol=symbol,
                action="buy",
                strength=1.0,
                price=float(df["close"].iloc[-1]),
            )
            for symbol, df in data.items()
        ]


class BuyThenSellSameBarStrategy(Strategy):
    """Buys and then sells the same symbol inside a single bar."""

    def __init__(self) -> None:
        super().__init__(name="BuyThenSellSameBar")
        self._done = False

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        if self._done:
            return []
        self._done = True
        symbol, df = next(iter(data.items()))
        price = float(df["close"].iloc[-1])
        return [
            Signal(symbol=symbol, action="buy", strength=1.0, price=price),
            Signal(symbol=symbol, action="sell", strength=1.0, price=price),
        ]


def test_trade_cost_calculation() -> None:
    """Test Trade cost calculation with commission and slippage."""
    trade = Trade(
        symbol="AAPL",
        action="buy",
        quantity=100,
        price=150.0,
        timestamp=datetime.now(),
        commission=0.001,
        slippage=0.0005,
    )
    expected_cost = 100 * 150.0 * (1 + 0.001 + 0.0005)
    assert abs(trade.cost - expected_cost) < 0.01

    trade_sell = Trade(
        symbol="AAPL",
        action="sell",
        quantity=100,
        price=155.0,
        timestamp=datetime.now(),
        commission=0.001,
        slippage=0.0005,
    )
    expected_cost_sell = 100 * 155.0 * (1 - 0.001 - 0.0005)
    assert abs(trade_sell.cost - expected_cost_sell) < 0.01


def test_trade_fee_property() -> None:
    """Trade.fee is the commission plus slippage charged on the gross value."""
    buy = Trade(
        symbol="AAPL",
        action="buy",
        quantity=100,
        price=150.0,
        timestamp=datetime.now(),
        commission=0.001,
        slippage=0.0005,
    )
    assert buy.fee == pytest.approx(100 * 150.0 * 0.0015)

    sell = Trade(
        symbol="AAPL",
        action="sell",
        quantity=100,
        price=150.0,
        timestamp=datetime.now(),
        commission=0.001,
        slippage=0.0005,
    )
    assert sell.fee == pytest.approx(100 * 150.0 * 0.0015)


class TestTradeCostFeePnlCoercion:
    """``Trade.cost``/``Trade.fee``/``Trade.pnl`` sanitize mutated operands.

    Each property reads its operands (``quantity``, ``price``,
    ``commission``, ``slippage``; ``realized_pnl`` for ``pnl``) through the
    module's strict ``_coerce_finite_float``: a finite non-bool ``Real``
    becomes a plain ``float`` equal to the stored value (finite negatives
    preserved); bool/``np.bool_``, ``Decimal``, ``str`` (numeric strings are
    never parsed), ``None``, list, non-finite and oversized values become
    plain ``0.0``. The stored object is never mutated.
    """

    BAD: ClassVar[list[object]] = [
        "x",
        "1.5",
        [1],
        None,
        True,
        False,
        np.bool_(True),
        np.bool_(False),
        Decimal(5),
        float("nan"),
        float("inf"),
        float("-inf"),
        10**400,
    ]

    @pytest.mark.parametrize("bad", BAD)
    def test_cost_bad_operand_returns_zero(self, bad: object) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1),
        )
        for attr in ("quantity", "price", "commission", "slippage"):
            setattr(trade, attr, bad)
            got = trade.cost
            assert got == 0.0
            assert type(got) is float
            assert getattr(trade, attr) is bad

    @pytest.mark.parametrize("bad", BAD)
    def test_fee_bad_operand_returns_zero(self, bad: object) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1),
            commission=0.001,
            slippage=0.0005,
        )
        for attr in ("quantity", "price", "commission", "slippage"):
            setattr(trade, attr, bad)
            got = trade.fee
            assert got == 0.0
            assert type(got) is float
            assert getattr(trade, attr) is bad

    @pytest.mark.parametrize("bad", BAD)
    def test_pnl_bad_realized_pnl_returns_zero(self, bad: object) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1),
        )
        trade.realized_pnl = bad  # type: ignore[assignment]
        got = trade.pnl
        assert got == 0.0
        assert type(got) is float
        assert trade.realized_pnl is bad

    @pytest.mark.parametrize(
        "value,expected",
        [
            (100, 15000.0),
            (150.0, 22500.0),
            (-100, -15000.0),
            (np.float64(2.5), 375.0),
            (np.int64(7), 1050.0),
            (Fraction(5, 2), 375.0),
            (0, 0.0),
            (-25.0, -3750.0),
        ],
    )
    def test_cost_finite_operand_passes_through(self, value: object, expected: float) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1),
        )
        trade.quantity = value  # type: ignore[assignment]
        got = trade.cost
        assert got == expected
        assert type(got) is float
        assert trade.quantity is value

    @pytest.mark.parametrize(
        "value,expected",
        [
            (100, 22.5),
            (250.0, 56.25),
            (-25.0, -5.625),
            (0, 0.0),
            (np.float64(2.5), 0.5625),
            (Fraction(5, 2), 0.5625),
        ],
    )
    def test_fee_finite_operand_passes_through(self, value: object, expected: float) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1),
            commission=0.001,
            slippage=0.0005,
        )
        trade.quantity = value  # type: ignore[assignment]
        got = trade.fee
        assert got == expected
        assert type(got) is float
        assert trade.quantity is value

    @pytest.mark.parametrize(
        "value,expected",
        [
            (250.0, 250.0),
            (-25.0, -25.0),
            (0, 0.0),
            (100, 100.0),
            (np.float64(2.5), 2.5),
            (np.int64(7), 7.0),
            (Fraction(5, 2), 2.5),
        ],
    )
    def test_pnl_finite_realized_pnl_passes_through(self, value: object, expected: float) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1),
        )
        trade.realized_pnl = value  # type: ignore[assignment]
        got = trade.pnl
        assert got == expected
        assert type(got) is float
        assert trade.realized_pnl is value


def test_backtest_engine_initialization() -> None:
    """Test BacktestEngine initialization."""
    config = BacktestConfig(initial_capital=50000.0)
    engine = BacktestEngine(config=config)

    assert engine.config.initial_capital == 50000.0
    assert engine.portfolio.cash == 50000.0
    assert engine.portfolio.initial_capital == 50000.0
    assert len(engine.strategies) == 0


def test_add_remove_strategy() -> None:
    """Test adding and removing strategies."""
    engine = BacktestEngine()
    strategy = MovingAverageCrossover(name="Test_MA")

    engine.add_strategy(strategy)
    assert "Test_MA" in engine.strategies
    assert engine.strategies["Test_MA"] is strategy

    engine.remove_strategy("Test_MA")
    assert "Test_MA" not in engine.strategies


def test_backtest_result_dataclass() -> None:
    """Test BacktestResult dataclass creation."""
    equity_curve = pd.Series([100000, 101000, 102000])
    trades = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10,
                "price": 150.0,
                "timestamp": datetime.now(),
                "commission": 0.001,
                "slippage": 0.0005,
            }
        ]
    )

    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics()

    result = BacktestResult(
        equity_curve=equity_curve,
        trades=trades,
        positions={},
        metrics=metrics,
        start_date=datetime.now() - timedelta(days=10),
        end_date=datetime.now(),
        initial_capital=100000.0,
        final_value=102000.0,
        total_return=2000.0,
        total_return_pct=2.0,
    )

    assert result.initial_capital == 100000.0
    assert result.final_value == 102000.0
    assert result.total_return == 2000.0
    assert result.total_return_pct == 2.0
    # total_costs defaults to 0.0 so existing constructions keep working.
    assert result.total_costs == 0.0


def test_backtest_result_to_dataframe_includes_total_pnl() -> None:
    """to_dataframe() exposes total_pnl alongside the other headline totals."""
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics(total_pnl=1250.0, unrealized_pnl=250.0)
    result = BacktestResult(
        equity_curve=pd.Series([100000.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 10),
        initial_capital=100000.0,
        final_value=101500.0,
        total_return=1500.0,
        total_return_pct=1.5,
    )

    frame = result.to_dataframe()
    assert list(frame.columns).count("total_pnl") == 1
    assert frame["total_pnl"].iloc[0] == 1250.0
    assert frame["unrealized_pnl"].iloc[0] == 250.0


def test_backtest_result_to_json_returns_object_not_list() -> None:
    """to_json() serializes a JSON object, not a list of records."""
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics(total_pnl=1250.0, unrealized_pnl=250.0, num_trades=3)
    result = BacktestResult(
        equity_curve=pd.Series([100000.0, 101500.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 10),
        initial_capital=100000.0,
        final_value=101500.0,
        total_return=1500.0,
        total_return_pct=1.5,
        total_costs=12.5,
    )

    payload = json.loads(result.to_json())
    assert isinstance(payload, dict), "to_json() must emit an object, not a list"
    assert payload["total_pnl"] == 1250.0
    assert payload["unrealized_pnl"] == 250.0
    assert payload["total_costs"] == 12.5
    assert payload["total_return"] == 1500.0
    assert payload["total_trades"] == 3
    assert payload["portfolio_violations"] == []


def test_backtest_result_to_json_includes_attached_analyses() -> None:
    """to_json() conditionally includes regime/monte-carlo/trade analysis."""
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics(total_pnl=1250.0)
    result = BacktestResult(
        equity_curve=pd.Series([100000.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 10),
        initial_capital=100000.0,
        final_value=101250.0,
        total_return=1250.0,
        total_return_pct=1.25,
    )

    class FakeAnalysis:
        def to_dict(self) -> dict:
            return {"current_regime": "bull"}

    result.regime_analysis = cast(Any, FakeAnalysis())
    result.monte_carlo = cast(Any, {"summary": "mocked"})
    result.trade_analysis = None

    payload = json.loads(result.to_json())
    assert payload["regime_analysis"] == {"current_regime": "bull"}
    assert payload["monte_carlo"] == {"summary": "mocked"}
    assert "trade_analysis" not in payload


def test_backtest_result_to_csv_writes_file(tmp_path: Path) -> None:
    """to_csv() returns a CSV string and optionally writes it to a file."""
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics(total_pnl=1250.0)
    result = BacktestResult(
        equity_curve=pd.Series([100000.0, 101500.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 10),
        initial_capital=100000.0,
        final_value=101500.0,
        total_return=1500.0,
        total_return_pct=1.5,
        total_costs=12.5,
    )

    csv_text = result.to_csv()
    assert "total_pnl" in csv_text
    assert "1250.0" in csv_text

    out_path = tmp_path / "result.csv"
    returned = result.to_csv(path=str(out_path))
    assert returned == csv_text
    assert out_path.read_text(encoding="utf-8") == csv_text


def test_backtest_result_to_csv_writes_to_current_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """to_csv() writes to files in current directory (no parent mkdir)."""
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics(total_pnl=100.0)
    result = BacktestResult(
        equity_curve=pd.Series([100000.0, 100100.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 2),
        initial_capital=100000.0,
        final_value=100100.0,
        total_return=100.0,
        total_return_pct=0.1,
    )

    monkeypatch.chdir(tmp_path)
    out_path = tmp_path / "out.csv"
    returned = result.to_csv(path="out.csv")
    assert out_path.exists()
    assert returned == result.to_csv()


def test_backtest_result_to_json_writes_to_current_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """to_json() writes to files in current directory (no parent mkdir)."""
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics(total_pnl=100.0)
    result = BacktestResult(
        equity_curve=pd.Series([100000.0, 100100.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 2),
        initial_capital=100000.0,
        final_value=100100.0,
        total_return=100.0,
        total_return_pct=0.1,
    )

    monkeypatch.chdir(tmp_path)
    returned = result.to_json(path="out.json")
    assert (tmp_path / "out.json").exists()
    assert isinstance(json.loads(returned), dict)


def test_backtest_result_total_pnl_when_metrics_none() -> None:
    """total_pnl returns 0.0 when metrics is None."""
    result = BacktestResult(
        equity_curve=pd.Series([100000.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=cast(Any, None),
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 1),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )
    assert result.total_pnl == 0.0


def test_backtest_result_metric_properties_fallbacks_with_falsey_metrics() -> None:
    """Metric properties return zeros when metrics values are falsy."""

    class Dummy:
        unrealized_pnl = 0
        num_trades = 0
        win_rate = 0.0
        sharpe_ratio = 0.0
        sortino_ratio = 0.0
        calmar_ratio = 0.0
        profit_factor = 0.0
        max_drawdown_pct = 0.0
        max_drawdown = 0.0
        total_pnl = 0

    result = BacktestResult(
        equity_curve=pd.Series([100000.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=cast(Any, Dummy()),
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 1),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )
    assert result.unrealized_pnl == 0.0
    assert result.num_trades == 0
    assert result.trade_count == 0
    assert result.win_rate == 0.0
    assert result.sharpe_ratio == 0.0
    assert result.sortino_ratio == 0.0
    assert result.calmar_ratio == 0.0
    assert result.profit_factor == 0.0
    assert result.max_drawdown_pct == 0.0
    assert result.max_drawdown == 0.0
    assert result.total_pnl == 0.0


class TestBacktestResultUnrealizedPnlCoercion:
    """The ``unrealized_pnl`` property sanitizes mutated metrics instead of leaking."""

    @pytest.mark.parametrize(
        "value",
        [
            "x",
            [1],
            None,
            True,
            False,
            np.bool_(True),
            Decimal(5),
            "1.5",
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
        ],
    )
    def test_mutated_non_finite_or_non_real_metric_returns_zero(self, value: object) -> None:
        result = BacktestResult.from_dict({})
        result.metrics.unrealized_pnl = value  # type: ignore[assignment]
        assert result.unrealized_pnl == 0.0
        assert type(result.unrealized_pnl) is float
        # Stored value is never mutated or coerced in place.
        assert result.metrics.unrealized_pnl is value

    @pytest.mark.parametrize(
        "value,expected",
        [
            (250.0, 250.0),
            (-25.0, -25.0),
            (0, 0.0),
            (100, 100.0),
            (np.float64(2.5), 2.5),
            (np.int64(7), 7.0),
            (Fraction(5, 2), 2.5),
        ],
    )
    def test_finite_metrics_pass_through_as_plain_float(
        self, value: object, expected: float
    ) -> None:
        result = BacktestResult.from_dict({})
        result.metrics.unrealized_pnl = value  # type: ignore[assignment]
        assert result.unrealized_pnl == expected
        assert type(result.unrealized_pnl) is float

    def test_missing_metrics_attribute_returns_zero(self) -> None:
        result = BacktestResult.from_dict({})
        del result.metrics
        assert result.unrealized_pnl == 0.0


class TestBacktestResultMetricPropertiesCoercion:
    """The remaining ``BacktestResult`` metric properties sanitize mutated metrics.

    ``win_rate``/``sharpe_ratio``/``sortino_ratio``/``calmar_ratio``/
    ``profit_factor``/``max_drawdown_pct``/``max_drawdown``/``total_pnl``
    read the metric via ``getattr`` on ``getattr(self, "metrics", None)``
    and coerce through the module's strict ``_coerce_finite_float``:
    a finite non-bool ``Real`` becomes a plain ``float`` equal to the
    stored value (finite negatives and finite out-of-range values
    preserved exactly); bool/``np.bool_``, ``Decimal``, ``str`` (numeric
    strings are never parsed), ``None``, list, non-finite, and oversized
    values become plain ``0.0``. ``num_trades``/``trade_count`` mirror
    ``to_dict``'s ``_plain_int``: a finite non-bool integral becomes a
    plain ``int`` equal to the stored value (negative counts preserved);
    bool/``Decimal``/``str``/non-integral/non-finite/oversized become
    plain ``0`` (the former silent ``int(5.5) == 5`` truncation is gone).
    Stored metrics are never mutated.
    """

    @pytest.mark.parametrize(
        "field",
        [
            "win_rate",
            "sharpe_ratio",
            "sortino_ratio",
            "calmar_ratio",
            "profit_factor",
            "max_drawdown_pct",
            "max_drawdown",
            "total_pnl",
        ],
    )
    @pytest.mark.parametrize(
        "value",
        [
            "x",
            [1],
            None,
            True,
            False,
            np.bool_(True),
            Decimal(5),
            "1.5",
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
        ],
    )
    def test_mutated_float_metric_returns_zero(self, field: str, value: object) -> None:
        result = BacktestResult.from_dict({})
        setattr(result.metrics, field, value)
        got = getattr(result, field)
        assert got == 0.0
        assert type(got) is float
        # Stored value is never mutated or coerced in place.
        assert getattr(result.metrics, field) is value

    @pytest.mark.parametrize(
        "field",
        [
            "win_rate",
            "sharpe_ratio",
            "sortino_ratio",
            "calmar_ratio",
            "profit_factor",
            "max_drawdown_pct",
            "max_drawdown",
            "total_pnl",
        ],
    )
    @pytest.mark.parametrize(
        "value,expected",
        [
            (250.0, 250.0),
            (-25.0, -25.0),
            (0, 0.0),
            (100, 100.0),
            (np.float64(2.5), 2.5),
            (np.int64(7), 7.0),
            (Fraction(5, 2), 2.5),
        ],
    )
    def test_finite_float_metric_passes_through_as_plain_float(
        self, field: str, value: object, expected: float
    ) -> None:
        result = BacktestResult.from_dict({})
        setattr(result.metrics, field, value)
        got = getattr(result, field)
        assert got == expected
        assert type(got) is float

    def test_finite_out_of_range_float_metric_preserved(self) -> None:
        result = BacktestResult.from_dict({})
        result.metrics.win_rate = 1.5
        result.metrics.profit_factor = -1.0
        assert result.win_rate == 1.5
        assert type(result.win_rate) is float
        assert result.profit_factor == -1.0
        assert type(result.profit_factor) is float

    @pytest.mark.parametrize(
        "value",
        [
            "x",
            "5",
            [1],
            None,
            True,
            False,
            np.bool_(True),
            Decimal(5),
            5.5,
            Fraction(5, 2),
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
            Fraction(10**400, 1),
        ],
    )
    def test_mutated_num_trades_returns_zero(self, value: object) -> None:
        result = BacktestResult.from_dict({"num_trades": 4})
        result.metrics.num_trades = value  # type: ignore[assignment]
        assert result.num_trades == 0
        assert type(result.num_trades) is int
        assert result.trade_count == 0
        assert type(result.trade_count) is int
        assert result.metrics.num_trades is value

    @pytest.mark.parametrize(
        "value,expected",
        [
            (5, 5),
            (0, 0),
            (-3, -3),
            (np.int64(7), 7),
            (np.int32(3), 3),
            (np.uint64(9), 9),
            (5.0, 5),
            (np.float64(5.0), 5),
            (Fraction(5, 1), 5),
        ],
    )
    def test_integral_num_trades_passes_through_as_plain_int(
        self, value: object, expected: int
    ) -> None:
        result = BacktestResult.from_dict({"num_trades": 4})
        result.metrics.num_trades = value  # type: ignore[assignment]
        assert result.num_trades == expected
        assert type(result.num_trades) is int
        assert result.trade_count == expected
        assert type(result.trade_count) is int

    @pytest.mark.parametrize(
        "field",
        [
            "win_rate",
            "sharpe_ratio",
            "sortino_ratio",
            "calmar_ratio",
            "profit_factor",
            "max_drawdown_pct",
            "max_drawdown",
            "total_pnl",
            "num_trades",
            "trade_count",
        ],
    )
    def test_missing_metrics_attribute_returns_zero(self, field: str) -> None:
        result = BacktestResult.from_dict({})
        del result.metrics
        got = getattr(result, field)
        assert got == 0.0 or got == 0
        assert type(got) in (float, int)

    @pytest.mark.parametrize("field", ["win_rate", "sharpe_ratio", "total_pnl", "num_trades"])
    def test_deleted_metric_field_returns_zero(self, field: str) -> None:
        result = BacktestResult.from_dict({})
        delattr(result.metrics, field)
        got = getattr(result, field)
        assert got == 0.0 or got == 0
        assert type(got) in (float, int)

    @pytest.mark.parametrize("field", ["win_rate", "total_pnl", "num_trades"])
    def test_none_metrics_returns_zero(self, field: str) -> None:
        result = BacktestResult.from_dict({})
        result.metrics = None  # type: ignore[assignment]
        got = getattr(result, field)
        assert got == 0.0 or got == 0
        assert type(got) in (float, int)


def test_backtest_result_to_json_writes_file(tmp_path: Path) -> None:
    """to_json() writes the serialized object to ``path`` and returns the same text."""
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics(total_pnl=1250.0, unrealized_pnl=250.0, num_trades=3)
    result = BacktestResult(
        equity_curve=pd.Series([100000.0, 101500.0]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2023, 1, 1),
        end_date=datetime(2023, 1, 10),
        initial_capital=100000.0,
        final_value=101500.0,
        total_return=1500.0,
        total_return_pct=1.5,
        total_costs=12.5,
    )

    out_path = tmp_path / "result.json"
    returned = result.to_json(path=str(out_path))
    assert returned == out_path.read_text(encoding="utf-8")
    payload = json.loads(returned)
    assert isinstance(payload, dict)
    assert payload["total_pnl"] == 1250.0
    assert payload["total_costs"] == 12.5


def test_mock_backtest_run() -> None:
    """Test a full backtest run with mock data."""
    symbols = ["AAPL", "MSFT"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config, data_manager=data_manager)

    strategy = MovingAverageCrossover(fast_period=5, slow_period=15, name="Test_MA")
    engine.add_strategy(strategy)

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert result.initial_capital == 100000.0
    assert result.final_value > 0
    assert len(result.equity_curve) > 0
    assert result.metrics is not None


def test_backtest_result_headline_numbers_are_builtin_floats() -> None:
    """NumPy-backed portfolio values must not leak into the public result contract."""
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60)
    provider = MockDataProvider(mock_data)
    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config, data_manager=DataManager([provider]))
    engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=15, name="Test_MA"))

    result = engine.run(symbols, datetime(2023, 11, 1), datetime(2023, 12, 31), "1d")

    assert type(result.final_value) is float
    assert type(result.total_return) is float
    assert type(result.total_return_pct) is float
    assert type(result.total_costs) is float


def test_engine_applies_config_periods_per_year() -> None:
    """The engine must annualize metrics with the configured periods per year."""
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    def _run(periods_per_year: int) -> BacktestResult:
        config = BacktestConfig(initial_capital=100000.0, periods_per_year=periods_per_year)
        engine = BacktestEngine(config=config, data_manager=data_manager)
        engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=15, name="Test_MA"))
        return engine.run(symbols, start_date, end_date, "1d")

    daily = _run(252)
    monthly = _run(12)

    assert daily.metrics.volatility != pytest.approx(monthly.metrics.volatility)
    assert daily.metrics.sharpe_ratio != pytest.approx(monthly.metrics.sharpe_ratio)

    returns = daily.equity_curve.pct_change().dropna()
    assert daily.metrics.volatility == pytest.approx(returns.std() * (252**0.5))
    assert monthly.metrics.volatility == pytest.approx(returns.std() * (12**0.5))
    assert monthly.metrics.annual_return == pytest.approx(returns.mean() * 12)


def test_run_backtest_periods_per_year_argument() -> None:
    """The run_backtest convenience function must expose periods_per_year."""
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    strategy = MovingAverageCrossover(fast_period=5, slow_period=15, name="Test_MA")

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = run_backtest(
        strategy=strategy,
        symbols=symbols,
        start=start_date,
        end=end_date,
        data_manager=data_manager,
        periods_per_year=12,
    )

    returns = result.equity_curve.pct_change().dropna()
    assert result.metrics.annual_return == pytest.approx(returns.mean() * 12)
    assert result.metrics.volatility == pytest.approx(returns.std() * (12**0.5))


def test_run_backtest_convenience_function() -> None:
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    strategy = MovingAverageCrossover(fast_period=5, slow_period=15, name="Test_MA")

    # Create engine with mock data manager
    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config, data_manager=data_manager)
    engine.add_strategy(strategy)

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert result.initial_capital == 100000.0
    assert result.final_value > 0


def test_trade_realized_pnl_property() -> None:
    """Test that Trade.pnl returns realized PnL (0 for opens, set on closes)."""
    trade = Trade(
        symbol="AAPL",
        action="sell",
        quantity=50,
        price=160.0,
        timestamp=datetime.now(),
        commission=0.001,
        slippage=0.0005,
        realized_pnl=750.0,
    )
    assert trade.pnl == 750.0

    buy = Trade(symbol="AAPL", action="buy", quantity=10, price=150.0, timestamp=datetime.now())
    assert buy.pnl == 0.0


def test_backtest_traces_realized_pnl() -> None:
    """Test that realized PnL is recorded per trade and feeds the metrics."""
    symbols = ["AAPL", "MSFT"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config, data_manager=data_manager)

    strategy = MovingAverageCrossover(fast_period=5, slow_period=15, name="Test_MA")
    engine.add_strategy(strategy)

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert "pnl" in result.trades.columns
    sells = result.trades[result.trades["action"] == "sell"]
    buys = result.trades[result.trades["action"] == "buy"]

    if len(sells) > 0:
        assert (sells["pnl"].abs() >= 0).all()
    if len(buys) > 0:
        assert (buys["pnl"] == 0).all()
    # Metrics count only closing (non-zero PnL) trades, matching TradeAnalysis.
    assert result.metrics.num_trades == len(sells)


def test_portfolio_violations_collected_without_halt() -> None:
    """Portfolio violations are recorded but the backtest runs to completion.

    The violation is forced with a ``max_drawdown`` that the fee paid on the
    first bar breaches: the portfolio marks below its initial capital on the
    bar the position is opened, so the drawdown limit is exceeded. The
    position-size limit is breached too, because the fee shrinks the portfolio
    value just below the size of the position. ``max_positions`` is left at
    its default so the signal gate does not reject the entry.
    """
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(
        config=config,
        data_manager=data_manager,
        risk_manager=RiskManager(initial_capital=100000.0, max_drawdown=0.0001),
    )
    engine.add_strategy(FirstDayBuyStrategy())

    start_date = datetime.now() - timedelta(days=59)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert len(result.portfolio_violations) > 0
    # Full run: one entry per simulated date.
    assert len(result.equity_curve) == len(mock_data["AAPL"])
    assert isinstance(result.equity_curve, pd.Series)
    assert result.equity_curve.index[0] == start_date


def test_risk_attribution_fallback_returns_none_on_error() -> None:
    """When calculate_risk_attribution raises, risk_attribution is None.

    positions is non-empty (FirstDayBuyStrategy buys and holds), so the
    `if positions:` branch is taken and calculate_risk_attribution is called.
    A ValueError from the risk manager must be caught and leave
    risk_attribution as None instead of failing the run.
    """
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config, data_manager=data_manager)
    engine.add_strategy(FirstDayBuyStrategy())

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    with patch.object(
        engine.risk_manager,
        "calculate_risk_attribution",
        side_effect=ValueError("insufficient return history"),
    ):
        result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert result.risk_attribution is None


def test_halt_on_portfolio_violation_stops_backtest() -> None:
    """halt_on_portfolio_violation=True stops the backtest on the first violation.

    The violation is forced with a ``max_drawdown`` that the fee paid on the
    first bar breaches: the portfolio marks below its initial capital on the
    bar the position is opened, so the drawdown limit is exceeded. The
    position-size limit is breached too, because the fee shrinks the portfolio
    value just below the size of the position. ``max_positions`` is left at
    its default so the signal gate does not reject the entry.
    """
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = BacktestConfig(
        initial_capital=100000.0,
        halt_on_portfolio_violation=True,
    )
    engine = BacktestEngine(
        config=config,
        data_manager=data_manager,
        risk_manager=RiskManager(initial_capital=100000.0, max_drawdown=0.0001),
    )
    engine.add_strategy(FirstDayBuyStrategy())

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert len(result.portfolio_violations) > 0
    # Halted after the first simulated date: initial value plus one update.
    assert len(result.equity_curve) == 2
    assert len(result.equity_curve) < len(mock_data["AAPL"]) + 1
    assert isinstance(result.equity_curve, pd.Series)
    assert len(result.equity_curve.index) == len(result.equity_curve)


def test_config_driven_max_drawdown_halts_backtest() -> None:
    """A config-driven ``max_drawdown`` halts a multi-symbol backtest.

    The violation is forced with a ``max_drawdown`` that the fee paid on the
    first bar breaches: the portfolio marks below its initial capital on the
    bar the position is opened, so the drawdown limit is exceeded. The
    position-size limit is breached too, because the fee shrinks the portfolio
    value just below the size of the position. ``max_positions`` is left at
    its default so the signal gate does not reject the entry.
    """
    symbols = ["AAPL", "MSFT"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = Config(
        backtest=BacktestConfig(
            initial_capital=100000.0,
            halt_on_portfolio_violation=True,
        ),
        risk=RiskConfig(max_drawdown=0.0001),
    )
    engine = BacktestEngine(config=config, data_manager=data_manager)
    engine.add_strategy(FirstDayBuyStrategy())

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert len(result.portfolio_violations) > 0
    assert len(result.equity_curve) < len(mock_data["AAPL"]) + 1


def test_portfolio_at_its_position_limit_does_not_open_a_new_position() -> None:
    """A portfolio at ``max_positions`` does not open a new position.

    With ``max_positions=1`` the first bar opens AAPL and the MSFT buy is
    rejected by the signal gate, so the backtest ends with one position and
    one trade instead of two.
    """
    symbols = ["AAPL", "MSFT"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = Config(
        backtest=BacktestConfig(initial_capital=100000.0),
        portfolio=PortfolioConfig(max_positions=1),
    )
    engine = BacktestEngine(config=config, data_manager=data_manager)
    engine.add_strategy(BuyAllSymbolsStrategy())

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert len(result.trades) == 1
    assert set(result.positions) == {"AAPL"}


def test_same_bar_buys_are_measured_against_the_exposure_they_add() -> None:
    """A second buy in the same bar is rejected when it breaks the leverage limit."""
    symbols = ["AAPL", "MSFT"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    config = Config(
        backtest=BacktestConfig(initial_capital=100000.0),
        risk=RiskConfig(
            max_position_size=0.5,
            max_portfolio_risk=1.0,
            max_leverage=0.5,
        ),
    )
    engine = BacktestEngine(config=config, data_manager=data_manager)
    engine.add_strategy(BuyAllSymbolsStrategy())

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    # The first buy uses the whole leverage budget, so the second one is rejected.
    assert len(result.trades) == 1
    assert list(result.positions) == ["AAPL"]
    gross = sum(abs(p.market_value) for p in result.positions.values())
    assert gross / result.final_value <= 0.5


def test_position_opened_in_the_same_bar_can_be_sold_again() -> None:
    """A sell in the same bar as its buy is executed instead of being rejected."""
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60, end_date=datetime.now())

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    engine = BacktestEngine(
        config=BacktestConfig(initial_capital=100000.0),
        data_manager=data_manager,
    )
    engine.add_strategy(BuyThenSellSameBarStrategy())

    start_date = datetime.now() - timedelta(days=50)
    end_date = datetime.now()

    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert list(result.trades["action"]) == ["buy", "sell"]
    # The round trip closed the position again.
    assert result.positions == {}


def test_run_without_data_manager_raises() -> None:
    """run() raises ValueError when no data_manager is configured."""
    engine = BacktestEngine()
    with pytest.raises(ValueError, match="No data_manager configured"):
        engine.run(["AAPL"], datetime.now(), datetime.now())


def test_run_raises_on_fetch_errors() -> None:
    """run() raises RuntimeError when the data manager reports fetch errors."""
    manager = MagicMock()
    manager.fetch.return_value = FetchResult(
        errors={"AAPL": RuntimeError("network down")},
    )
    engine = BacktestEngine(data_manager=manager)
    with pytest.raises(RuntimeError, match="Data fetch errors"):
        engine.run(["AAPL"], datetime.now(), datetime.now())


def test_run_raises_on_no_data() -> None:
    """run() raises ValueError when the data manager returns no data."""
    manager = MagicMock()
    manager.fetch.return_value = FetchResult()
    engine = BacktestEngine(data_manager=manager)
    with pytest.raises(ValueError, match="No market data retrieved"):
        engine.run(["AAPL"], datetime.now(), datetime.now())


def test_run_handles_nat_index_entries() -> None:
    """NaT index entries are dropped before the loop; the run still completes.

    ``_restrict_frames_to_range`` removes NaT rows, so this test does not reach
    the loop's defensive ``if not current_data: continue``. It pins the actual
    behavior: malformed NaT timestamps do not crash a run.
    """
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=10, end_date=datetime.now())
    df = mock_data["AAPL"].copy()
    idx = list(df.index)
    idx[2] = pd.NaT
    df.index = pd.DatetimeIndex(idx)
    mock_data["AAPL"] = df

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config, data_manager=data_manager)
    engine.add_strategy(FirstDayBuyStrategy())

    start_date = datetime.now() - timedelta(days=10)
    end_date = datetime.now()
    result = engine.run(symbols, start_date, end_date, "1d")

    assert isinstance(result, BacktestResult)
    assert len(result.equity_curve) > 0
    # NaT timestamps are dropped by range restriction, not handed to the loop.
    restricted = _restrict_frames_to_range(mock_data, start_date, end_date)
    assert pd.NaT not in restricted["AAPL"].index


def test_default_data_manager_creation_and_reset() -> None:
    """get_default_data_manager lazily builds (and caches) a DataManager and
    reset_default_data_manager clears it."""
    from quant_trading.backtest import engine as engine_module

    engine_module.reset_default_data_manager()
    assert engine_module._default_data_manager is None

    fake_provider = MockDataProvider(create_synthetic_data(["AAPL"], days=10))
    with patch(
        "quant_trading.data.yfinance_provider.YFinanceProvider",
        return_value=fake_provider,
    ):
        dm = engine_module.get_default_data_manager()
        assert isinstance(dm, DataManager)
        # Second call returns the cached instance.
        dm_cached = engine_module.get_default_data_manager()
        assert dm is dm_cached

    engine_module.reset_default_data_manager()
    assert engine_module._default_data_manager is None


def test_process_signal_skipped_when_price_missing() -> None:
    """A buy signal whose resolved price is None/<=0 is skipped."""
    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config)
    signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=0.0)
    trades: list[Trade] = []
    engine._process_signal(signal, trades, datetime.now())
    assert trades == []


def test_process_signal_buy_partial_fill_when_cost_exceeds_cash() -> None:
    """When cost exceeds cash, quantity is trimmed to fit available cash."""
    config = BacktestConfig(initial_capital=1000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config)
    # All-in on MSFT leaves $100 cash and $1000 total value.
    engine.portfolio.add_holding("MSFT", 100.0, 9.0)
    buy = Signal(symbol="AAPL", action="buy", strength=1.0, price=10.0)
    trades: list[Trade] = []
    engine._process_signal(buy, trades, datetime.now())
    assert len(trades) == 1
    assert trades[0].action == "buy"
    # Trimmed to fit cash after costs.
    assert trades[0].quantity < 10.0


def test_process_signal_buy_aborted_when_no_cash_for_partial_fill() -> None:
    """When cash is exhausted, the partial fill quantity is <=0 and returns."""
    config = BacktestConfig(initial_capital=1000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config)
    # All capital deployed in MSFT leaves zero cash.
    engine.portfolio.add_holding("MSFT", 1000.0, 1.0)
    buy = Signal(symbol="AAPL", action="buy", strength=1.0, price=10.0)
    trades: list[Trade] = []
    engine._process_signal(buy, trades, datetime.now())
    assert trades == []


def test_process_signal_sell_without_holding() -> None:
    """A sell signal for a symbol with no holding is a no-op."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    sell = Signal(symbol="AAPL", action="sell", strength=1.0, price=150.0)
    trades: list[Trade] = []
    engine._process_signal(sell, trades, datetime.now())
    assert trades == []


def test_process_signal_sell_with_zero_strength() -> None:
    """A sell signal whose strength yields zero quantity is a no-op."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    engine.portfolio.add_holding("AAPL", 100.0, 150.0)
    sell = Signal(symbol="AAPL", action="sell", strength=0.0, price=150.0)
    trades: list[Trade] = []
    engine._process_signal(sell, trades, datetime.now())
    assert trades == []


def test_process_signal_sell_executes() -> None:
    """A sell signal with a positive strength and an existing holding executes
    the `elif signal.action == "sell"` branch (295->exit)."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    engine.portfolio.add_holding("AAPL", 100.0, 150.0)
    sell = Signal(symbol="AAPL", action="sell", strength=1.0, price=160.0)
    trades: list[Trade] = []
    engine._process_signal(sell, trades, datetime.now())
    assert len(trades) == 1
    assert trades[0].action == "sell"
    assert trades[0].pnl > 0


def test_process_signal_hold_action_skips_branches() -> None:
    """A signal whose action is neither 'buy' nor 'sell' (e.g. 'hold') falls
    through both the `if` and `elif` arms, hitting the 295->exit branch."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    engine.portfolio.add_holding("AAPL", 100.0, 150.0)
    hold = Signal(symbol="AAPL", action="hold", strength=1.0, price=150.0)
    trades: list[Trade] = []
    engine._process_signal(hold, trades, datetime.now())
    assert trades == []


_POST_MUTATION_BAD_VALUES = [
    10**400,
    Fraction(10**400, 1),
    True,
    np.bool_(True),
    Decimal("1.5"),
    "0.5",
    None,
    [1],
    float("nan"),
    float("inf"),
]


@pytest.mark.parametrize("action", ["buy", "short"])
@pytest.mark.parametrize("bad", _POST_MUTATION_BAD_VALUES)
def test_process_signal_post_mutation_bad_strength_no_trade(action: str, bad: object) -> None:
    """A post-mutation unusable strength never trades and never leaks.

    With risk enabled ``check_signal`` rejects it; the stored field is left
    untouched either way.
    """
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    signal = Signal(symbol="AAPL", action=action, strength=0.5, price=150.0)
    signal.strength = bad  # type: ignore[assignment]
    trades: list[Trade] = []
    engine._process_signal(signal, trades, datetime.now())
    assert trades == []
    assert signal.strength is bad


@pytest.mark.parametrize("bad", _POST_MUTATION_BAD_VALUES)
def test_process_signal_post_mutation_bad_strength_no_trade_risk_disabled(bad: object) -> None:
    """With risk disabled the engine itself coerces strength to 0.0: no trade."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    signal = Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0)
    signal.strength = bad  # type: ignore[assignment]
    trades: list[Trade] = []
    engine._process_signal(signal, trades, datetime.now())
    assert trades == []


@pytest.mark.parametrize("action", ["buy", "short"])
@pytest.mark.parametrize("bad", _POST_MUTATION_BAD_VALUES)
def test_process_signal_post_mutation_bad_price_no_trade(action: str, bad: object) -> None:
    """A post-mutation unusable price with no holding to fall back on: no trade."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    signal = Signal(symbol="AAPL", action=action, strength=0.5, price=150.0)
    signal.price = bad  # type: ignore[assignment]
    trades: list[Trade] = []
    engine._process_signal(signal, trades, datetime.now())
    assert trades == []
    assert signal.price is bad


@pytest.mark.parametrize("bad", _POST_MUTATION_BAD_VALUES)
def test_process_signal_sell_post_mutation_bad_strength_no_trade(bad: object) -> None:
    """A sell sized by an unusable strength sells nothing (risk disabled)."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    engine.portfolio.add_holding("AAPL", 100.0, 150.0)
    sell = Signal(symbol="AAPL", action="sell", strength=0.5, price=150.0)
    sell.strength = bad  # type: ignore[assignment]
    trades: list[Trade] = []
    engine._process_signal(sell, trades, datetime.now())
    assert trades == []
    assert engine.portfolio.holdings["AAPL"].quantity == 100.0


@pytest.mark.parametrize("bad", _POST_MUTATION_BAD_VALUES)
def test_process_signal_sell_post_mutation_bad_price_falls_back_to_holding(bad: object) -> None:
    """An unusable sell price falls back to the holding's price, as 0.0/None did."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    engine.portfolio.add_holding("AAPL", 100.0, 150.0)
    sell = Signal(symbol="AAPL", action="sell", strength=0.5, price=150.0)
    sell.price = bad  # type: ignore[assignment]
    trades: list[Trade] = []
    engine._process_signal(sell, trades, datetime.now())
    assert len(trades) == 1
    assert trades[0].action == "sell"
    assert trades[0].price == 150.0
    assert trades[0].quantity == 50.0


def test_process_signal_skips_when_holding_price_unusable() -> None:
    """A mutated-unusable holding price cannot be a fallback price: no trade."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    engine.portfolio.add_holding("AAPL", 100.0, 150.0)
    engine.portfolio.holdings["AAPL"].current_price = "150"  # type: ignore[assignment]
    sell = Signal(symbol="AAPL", action="sell", strength=0.5, price=None)
    trades: list[Trade] = []
    engine._process_signal(sell, trades, datetime.now())
    assert trades == []


def test_process_signal_buy_covers_short_post_mutation_bad_strength_no_trade() -> None:
    """A cover buy with an unusable strength covers nothing and never leaks.

    ``check_signal`` returns early for a cover (no strength check), so this
    pins the engine-side coercion in ``_cover_short``.
    """
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.portfolio.add_holding("AAPL", -100.0, 150.0)
    engine.risk_manager.sync_position("AAPL", engine.portfolio.get_position("AAPL"))
    buy = Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0)
    buy.strength = "0.5"  # type: ignore[assignment]
    trades: list[Trade] = []
    engine._process_signal(buy, trades, datetime.now())
    assert trades == []
    assert engine.portfolio.holdings["AAPL"].quantity == -100.0


def test_process_signal_post_mutation_finite_numpy_trades_like_plain() -> None:
    """Finite numpy strength/price mutations trade with the plain economics."""
    config = BacktestConfig(initial_capital=100000.0, commission=0.0, slippage=0.0)
    plain_engine = BacktestEngine(config=config)
    plain_trades: list[Trade] = []
    plain_engine._process_signal(
        Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0),
        plain_trades,
        datetime.now(),
    )
    mutated_engine = BacktestEngine(config=config)
    mutated = Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0)
    mutated.strength = cast(float, np.float32(0.5))
    mutated.price = cast(float, np.int64(150))
    mutated_trades: list[Trade] = []
    mutated_engine._process_signal(mutated, mutated_trades, datetime.now())
    assert len(mutated_trades) == 1
    assert mutated_trades[0].quantity == plain_trades[0].quantity
    assert type(mutated_trades[0].quantity) is float
    assert type(mutated_trades[0].price) is float


def test_run_backtest_uses_default_data_manager() -> None:
    """run_backtest with no data_manager/config falls back to the default DM."""
    from quant_trading.backtest import engine as engine_module

    engine_module.reset_default_data_manager()
    fake_provider = MockDataProvider(
        create_synthetic_data(["AAPL"], days=60, end_date=datetime.now())
    )
    fake_dm = DataManager([fake_provider])
    with patch(
        "quant_trading.backtest.engine.get_default_data_manager",
        return_value=fake_dm,
    ):
        result = run_backtest(
            strategy=MovingAverageCrossover(fast_period=5, slow_period=15, name="Test_MA"),
            symbols=["AAPL"],
            start=datetime.now() - timedelta(days=50),
            end=datetime.now(),
            data_manager=None,
            config=None,
        )
    assert isinstance(result, BacktestResult)
    engine_module.reset_default_data_manager()


def _engine_run(
    strategy: Strategy, data: dict[str, pd.DataFrame], commission: float, slippage: float
) -> BacktestResult:
    """Run one backtest over deterministic mock data with the given costs."""
    symbols = list(data.keys())
    provider = MockDataProvider(data)
    config = BacktestConfig(initial_capital=10000.0, commission=commission, slippage=slippage)
    engine = BacktestEngine(config=config, data_manager=DataManager([provider]))
    engine.add_strategy(strategy)
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 1) + timedelta(days=len(next(iter(data.values()))) - 1)
    return engine.run(symbols, start, end, "1d")


def test_costed_equity_below_zero_cost_run() -> None:
    """Commission and slippage must push the equity curve below a zero-cost run.

    Covers invariant 1: a costed run's equity is weakly below the zero-cost
    equity at every bar and strictly below once costs have been charged.
    """
    idx = pd.date_range("2024-01-01", periods=6, freq="D")
    data = {
        "TEST": pd.DataFrame(
            {
                "open": [100.0, 110.0, 120.0, 130.0, 125.0, 120.0],
                "high": [105.0, 115.0, 125.0, 135.0, 130.0, 125.0],
                "low": [95.0, 105.0, 115.0, 125.0, 120.0, 115.0],
                "close": [100.0, 110.0, 120.0, 130.0, 125.0, 120.0],
                "volume": 1000.0,
            },
            index=idx,
        )
    }

    zero = _engine_run(FirstDayBuyStrategy(), data, 0.0, 0.0)
    costed = _engine_run(FirstDayBuyStrategy(), data, 0.01, 0.005)

    assert costed.final_value < zero.final_value
    for zero_px, costed_px in zip(zero.equity_curve, costed.equity_curve):
        assert costed_px <= zero_px
    assert costed.equity_curve.iloc[-1] < zero.equity_curve.iloc[-1]


def test_signed_trade_cost_reconciles_with_final_value() -> None:
    """For a fully liquidated round trip, signed trade cost equals PnL.

    Covers invariant 3: ``final_value - initial_capital`` equals the sum of
    signed ``Trade.cost`` (buys reduce cash, sells increase it) once costs are
    charged to cash. Entry fees are capitalized into the position's cost basis,
    so realized PnL is net of both buy-side and sell-side fees and, for this
    fully liquidated round trip, equals the cash change.
    """
    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    data = {
        "TEST": pd.DataFrame(
            {
                "open": [100.0, 110.0, 120.0, 130.0],
                "high": [105.0, 115.0, 125.0, 135.0],
                "low": [95.0, 105.0, 115.0, 125.0],
                "close": [100.0, 110.0, 120.0, 130.0],
                "volume": 1000.0,
            },
            index=idx,
        )
    }

    zero = _engine_run(BuyThenSellStrategy(), data, 0.0, 0.0)
    costed = _engine_run(BuyThenSellStrategy(), data, 0.01, 0.005)

    # Invariant 1: costs reduce the final value.
    assert costed.final_value < zero.final_value

    # Invariant 3: signed cost reconciles with cash change (fully liquidated).
    signed_cost = 0.0
    for _, trade in costed.trades.iterrows():
        signed_cost += trade["cost"] if trade["action"] == "sell" else -trade["cost"]
    assert costed.final_value - costed.initial_capital == pytest.approx(signed_cost)

    # Entry fees are capitalized into the cost basis, so realized PnL now
    # reconciles with the cash change for a fully liquidated round trip.
    assert costed.trades["pnl"].sum() == pytest.approx(costed.final_value - costed.initial_capital)


def _round_trip_data() -> dict[str, pd.DataFrame]:
    """Four-bar price series used by the cost-accounting tests."""
    idx = pd.date_range("2024-01-01", periods=4, freq="D")
    return {
        "TEST": pd.DataFrame(
            {
                "open": [100.0, 110.0, 120.0, 130.0],
                "high": [105.0, 115.0, 125.0, 135.0],
                "low": [95.0, 105.0, 115.0, 125.0],
                "close": [100.0, 110.0, 120.0, 130.0],
                "volume": 1000.0,
            },
            index=idx,
        )
    }


def test_total_costs_equals_sum_of_per_trade_fees() -> None:
    """total_costs is the commission + slippage paid on every executed trade."""
    data = _round_trip_data()
    costed = _engine_run(BuyThenSellStrategy(), data, 0.01, 0.005)

    expected = 0.0
    for _, trade in costed.trades.iterrows():
        base = trade["quantity"] * trade["price"]
        expected += base * (trade["commission"] + trade["slippage"])

    assert costed.total_costs == pytest.approx(expected)
    assert costed.total_costs == pytest.approx(costed.trades["fee"].sum())
    assert costed.total_costs > 0

    # A run without costs pays nothing.
    zero = _engine_run(BuyThenSellStrategy(), data, 0.0, 0.0)
    assert zero.total_costs == pytest.approx(0.0)


def test_total_costs_is_zero_when_no_trades_execute() -> None:
    """A run that never trades pays no costs."""
    data = _round_trip_data()
    result = _engine_run(NoTradeStrategy(), data, 0.01, 0.005)

    assert result.trades.empty
    assert result.total_costs == 0.0


def test_total_costs_reconciles_with_pnl_and_final_value() -> None:
    """The headline numbers reconcile against the trade log.

    - ``total_costs`` splits into the buy-side and sell-side fees.
    - ``final_value - initial_capital`` equals the sum of the signed trade
      costs (buys reduce cash, sells increase it).
    - Entry fees are capitalized into the cost basis, so realized PnL is net
      of both buy-side and sell-side fees; for this fully liquidated round
      trip ``sum(Trade.pnl)`` equals the cash change.
    - For a fully liquidated round trip the costed final value is exactly the
      zero-cost final value minus ``total_costs``.
    """
    data = _round_trip_data()
    zero = _engine_run(BuyThenSellStrategy(), data, 0.0, 0.0)
    costed = _engine_run(BuyThenSellStrategy(), data, 0.01, 0.005)
    trades = costed.trades

    buy_fees = trades[trades["action"] == "buy"]["fee"].sum()
    sell_fees = trades[trades["action"] == "sell"]["fee"].sum()
    assert costed.total_costs == pytest.approx(buy_fees + sell_fees)
    assert buy_fees > 0
    assert sell_fees > 0

    cash_change = costed.final_value - costed.initial_capital
    signed_cost = 0.0
    for _, trade in trades.iterrows():
        signed_cost += trade["cost"] if trade["action"] == "sell" else -trade["cost"]
    assert cash_change == pytest.approx(signed_cost)

    # Realized PnL is net of both buy-side and sell-side fees because entry
    # fees are capitalized into the cost basis, so it equals the cash change
    # for a fully liquidated round trip.
    assert cash_change == pytest.approx(trades["pnl"].sum())
    assert trades["pnl"].sum() == pytest.approx(cash_change)

    # Both runs are fully liquidated, so all fees land in the final value.
    assert zero.final_value - costed.final_value == pytest.approx(costed.total_costs)

    # Fully liquidated: no remaining holdings.
    assert len(costed.positions) == 0


def test_buy_signal_with_existing_position_at_target_does_not_trade() -> None:
    """available_value <= 0 branch: no trade when position already at target."""
    data = create_synthetic_data(["AAPL"], days=5)
    provider = MockDataProvider(data)
    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config, data_manager=DataManager([provider]))
    engine.add_strategy(NoTradeStrategy())
    # Pre-load a holding at full position limit so a subsequent buy has no room.
    engine.portfolio.add_holding("AAPL", 1000.0, float(data["AAPL"]["close"].iloc[0]))
    initial_cash = engine.portfolio.cash
    trades: list[Trade] = []
    engine._process_signal(
        Signal(
            symbol="AAPL", action="buy", strength=0.1, price=float(data["AAPL"]["close"].iloc[0])
        ),
        trades,
        datetime.now(),
    )
    assert trades == []
    assert engine.portfolio.cash == initial_cash


def test_run_backtest_with_config_creates_data_manager() -> None:
    """config is not None branch: create_data_manager_from_config path runs."""
    from quant_trading.config.settings import Config

    config = Config()
    config.data.offline = True
    config.data.provider = "synthetic"
    result = run_backtest(
        strategy=MovingAverageCrossover(fast_period=5, slow_period=20),
        symbols=["AAPL"],
        start=datetime.now() - timedelta(days=50),
        end=datetime.now(),
        initial_capital=100000.0,
        commission=0.001,
        slippage=0.0005,
        data_manager=None,
        config=config,
    )
    assert isinstance(result, BacktestResult)
    assert result.initial_capital == 100000.0
    assert result.metrics is not None


def test_buy_returns_when_available_value_non_positive() -> None:
    """Test buy returns early when available_value <= 0."""
    end = datetime(2023, 12, 31)
    start = end - timedelta(days=30)
    d = create_synthetic_data(["AAPL"], days=30, seed=42)
    provider = MockDataProvider(d)
    dm = DataManager([provider])
    engine = BacktestEngine(config=BacktestConfig(initial_capital=100000.0), data_manager=dm)

    class LargeBuyStrategy(Strategy):
        def __init__(self) -> None:
            super().__init__(name="LargeBuyStrategy")

        def generate_signals(self, data: dict) -> list[Signal]:
            symbol = next(iter(data.keys()))
            df = data[symbol]
            return [
                Signal(symbol=symbol, action="buy", strength=1.0, price=float(df["close"].iloc[-1]))
            ]

    engine.add_strategy(LargeBuyStrategy())
    engine.portfolio.add_holding("AAPL", 600, 150.0)
    result = engine.run(["AAPL"], start, end)
    assert result is not None


def test_run_backtest_with_config_and_no_data_manager() -> None:
    """Test run_backtest creates data_manager from config when None."""
    from quant_trading.config.settings import Config, DataConfig

    end = datetime(2023, 12, 31)
    start = end - timedelta(days=10)
    config = Config(data=DataConfig(provider="synthetic", offline=True))
    strategy = NoTradeStrategy()
    result = run_backtest(
        strategy=strategy,
        symbols=["AAPL"],
        start=start,
        end=end,
        config=config,
        data_manager=None,
    )
    assert result is not None


def test_trade_to_dict_serializes_all_fields() -> None:
    """Trade.to_dict() returns a JSON-safe dict with all fields."""
    ts = datetime(2024, 1, 1, 12, 0, 0)
    trade = Trade(
        symbol="AAPL",
        action="buy",
        quantity=100,
        price=150.0,
        timestamp=ts,
        commission=0.001,
        slippage=0.0005,
        realized_pnl=250.0,
    )
    d = trade.to_dict()
    assert d == {
        "symbol": "AAPL",
        "action": "buy",
        "quantity": 100,
        "price": 150.0,
        "timestamp": "2024-01-01T12:00:00",
        "commission": 0.001,
        "slippage": 0.0005,
        "realized_pnl": 250.0,
    }


def test_trade_from_dict_deserializes_all_fields() -> None:
    """Trade.from_dict() rebuilds a Trade from a dictionary."""
    trade = Trade.from_dict(
        {
            "symbol": "MSFT",
            "action": "sell",
            "quantity": 50,
            "price": 250.0,
            "timestamp": "2024-06-15T09:30:00",
            "commission": 0.002,
            "slippage": 0.001,
            "realized_pnl": -100.0,
        }
    )
    assert trade.symbol == "MSFT"
    assert trade.action == "sell"
    assert trade.quantity == 50
    assert trade.price == 250.0
    assert trade.timestamp.isoformat() == "2024-06-15T09:30:00"
    assert trade.commission == 0.002
    assert trade.slippage == 0.001
    assert trade.realized_pnl == -100.0


def test_trade_from_dict_defaults_missing_optional_keys() -> None:
    """Trade.from_dict() falls back to defaults for missing optional keys."""
    trade = Trade.from_dict(
        {
            "symbol": "GOOGL",
            "action": "buy",
            "quantity": 10,
            "price": 100.0,
            "timestamp": "2024-03-01T10:00:00",
        }
    )
    assert trade.commission == 0.0
    assert trade.slippage == 0.0
    assert trade.realized_pnl == 0.0


def test_trade_to_dict_from_dict_round_trip() -> None:
    """Trade.from_dict(trade.to_dict()) reproduces the original trade."""
    ts = datetime(2024, 2, 28, 14, 30, 0)
    original = Trade(
        symbol="TSLA",
        action="cover",
        quantity=75,
        price=200.5,
        timestamp=ts,
        commission=0.0015,
        slippage=0.0008,
        realized_pnl=125.0,
    )
    restored = Trade.from_dict(original.to_dict())
    assert restored.symbol == original.symbol
    assert restored.action == original.action
    assert restored.quantity == original.quantity
    assert restored.price == original.price
    assert restored.timestamp == original.timestamp
    assert restored.commission == original.commission
    assert restored.slippage == original.slippage
    assert restored.realized_pnl == original.realized_pnl


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_run_with_zero_initial_capital_is_rejected() -> None:
    """A zero initial capital is rejected at construction instead of producing a degenerate run.

    The percentage return is undefined without a starting capital, so the risk
    manager refuses to construct with ``initial_capital <= 0``.
    """
    symbols = ["AAPL"]
    mock_data = create_synthetic_data(symbols, days=60)

    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    with pytest.raises(ValueError, match="invalid initial_capital"):
        config = BacktestConfig(initial_capital=0.0)
        BacktestEngine(config=config, data_manager=data_manager)


# ---------------------------------------------------------------------------
# Short selling
# ---------------------------------------------------------------------------


class ScriptedSignalStrategy(Strategy):
    """Emits a scripted sequence of ``(action, strength)`` signals, one per bar."""

    def __init__(self, script: list[tuple[str, float]], symbols: list[str]) -> None:
        super().__init__(name="Scripted")
        self._script = list(script)
        self._symbols = list(symbols)
        self._index = 0

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        if self._index >= len(self._script):
            return []
        action, strength = self._script[self._index]
        symbol = self._symbols[self._index % len(self._symbols)]
        self._index += 1
        price = float(data[symbol]["close"].iloc[-1])
        return [Signal(symbol=symbol, action=action, strength=strength, price=price)]


class SameBarSignalStrategy(Strategy):
    """Emits every scripted signal inside the first bar it is called for."""

    def __init__(self, script: list[tuple[str, float]], symbols: list[str]) -> None:
        super().__init__(name="SameBar")
        self._script = list(script)
        self._symbols = list(symbols)
        self._done = False

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        if self._done:
            return []
        self._done = True
        signals = []
        for offset, (action, strength) in enumerate(self._script):
            symbol = self._symbols[offset % len(self._symbols)]
            price = float(data[symbol]["close"].iloc[-1])
            signals.append(Signal(symbol=symbol, action=action, strength=strength, price=price))
        return signals


def _price_frame(prices: list[float], start: str = "2024-01-01") -> pd.DataFrame:
    """Build an OHLC frame with the given close prices."""
    index = pd.date_range(start, periods=len(prices), freq="D")
    frame: pd.DataFrame = pd.DataFrame(
        {
            "open": prices,
            "high": [price * 1.01 for price in prices],
            "low": [price * 0.99 for price in prices],
            "close": prices,
            "volume": 1000.0,
        },
        index=index,
    )
    return frame


def _run_script(
    script: list[tuple[str, float]],
    data: dict[str, pd.DataFrame],
    config: Config | None = None,
    same_bar: bool = False,
    risk_manager: RiskManager | None = None,
    benchmark: str | None = None,
) -> tuple[BacktestResult, BacktestEngine]:
    """Run a scripted backtest and return its result and the engine."""
    symbols = list(data.keys())
    provider = MockDataProvider(data)
    engine = BacktestEngine(
        config=config,
        data_manager=DataManager([provider]),
        risk_manager=risk_manager,
    )
    strategy = (
        SameBarSignalStrategy(script, symbols)
        if same_bar
        else ScriptedSignalStrategy(script, symbols)
    )
    engine.add_strategy(strategy)
    index = next(iter(data.values())).index
    result = engine.run(
        symbols,
        index[0].to_pydatetime(),
        index[-1].to_pydatetime(),
        "1d",
        benchmark=benchmark,
    )
    return result, engine


def _short_config(**risk: float) -> Config:
    """Build a config whose risk limits are given as keyword arguments."""
    return Config(
        backtest=BacktestConfig(initial_capital=100000.0),
        risk=RiskConfig(**risk),
    )


def test_short_signal_opens_a_short_sized_by_the_position_limit() -> None:
    """A short signal opens a short of the size the position limit allows."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, _ = _run_script([("short", 1.0)], data, config)

    assert len(result.trades) == 1
    trade = result.trades.iloc[0]
    assert trade["action"] == "short"
    # 10% of 100000 at 50.00 a unit.
    assert trade["quantity"] == pytest.approx(200.0)
    assert trade["price"] == pytest.approx(50.0)
    # The position is short and the sale credited its proceeds to cash.
    assert result.positions["TEST"].quantity == pytest.approx(-200.0)
    assert result.positions["TEST"].avg_price == pytest.approx(50.0)


def test_short_entry_books_the_fee_it_pays() -> None:
    """The entry fee of a short is charged to cash and booked as realized PnL."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, engine = _run_script([("short", 1.0)], data, config)

    trade = result.trades.iloc[0]
    expected_fee = (
        trade["quantity"] * trade["price"] * (config.backtest.commission + config.backtest.slippage)
    )
    assert trade["fee"] == pytest.approx(expected_fee)
    # A short keeps the raw execution price as its basis, so the entry fee is
    # booked as realized PnL on the trade that paid it.
    assert trade["pnl"] == pytest.approx(-expected_fee)
    # The fee left the cash balance.
    assert engine.portfolio.cash == pytest.approx(
        result.initial_capital + trade["quantity"] * trade["price"] - expected_fee
    )


def test_short_round_trip_reconciles_cash_pnl_and_equity() -> None:
    """A short that is covered again books the PnL, the cash and the equity."""
    data = {"TEST": _price_frame([50.0, 50.0, 40.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, engine = _run_script([("short", 1.0), ("hold", 0.0), ("buy", 1.0)], data, config)

    assert len(result.trades) == 2
    short = result.trades.iloc[0]
    cover = result.trades.iloc[1]
    assert short["action"] == "short"
    assert cover["action"] == "cover"
    assert cover["price"] == pytest.approx(40.0)

    # The position is flat again.
    assert result.positions == {}

    # The round trip paid the price move minus the fee of both legs.
    fees = short["fee"] + cover["fee"]
    expected_pnl = short["quantity"] * (50.0 - 40.0) - fees
    assert result.trades["pnl"].sum() == pytest.approx(expected_pnl)

    # The cash moved by exactly the signed trade costs.
    signed_cost = short["cost"] - cover["cost"]
    assert engine.portfolio.cash - result.initial_capital == pytest.approx(signed_cost)
    assert result.final_value == pytest.approx(result.initial_capital + signed_cost)
    assert result.equity_curve.iloc[-1] == pytest.approx(result.final_value)


def test_buy_signal_covers_an_open_short() -> None:
    """A buy signal against an open short buys it back."""
    data = {"TEST": _price_frame([50.0, 50.0, 45.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, engine = _run_script([("short", 1.0), ("hold", 0.0), ("buy", 1.0)], data, config)

    cover = result.trades.iloc[1]
    assert cover["action"] == "cover"
    # The whole short was covered, so the position is flat again.
    assert cover["quantity"] == pytest.approx(result.trades.iloc[0]["quantity"])
    assert result.positions == {}
    assert engine.portfolio.holdings == {}


def test_cover_can_be_smaller_than_the_open_short() -> None:
    """A cover with a strength below one closes only that part of the short."""
    data = {"TEST": _price_frame([50.0, 50.0, 45.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, _ = _run_script([("short", 1.0), ("hold", 0.0), ("buy", 0.5)], data, config)

    short = result.trades.iloc[0]
    cover = result.trades.iloc[1]
    assert cover["quantity"] == pytest.approx(short["quantity"] / 2)
    # The rest of the short is still open.
    assert result.positions["TEST"].quantity == pytest.approx(-short["quantity"] / 2)


def test_cover_short_with_zero_cash_records_no_trade() -> None:
    """A cover that cannot afford even a fractional share returns without trading.

    Exercises the ``if quantity <= 0: return`` guard at engine.py:1030: when
    cash is zero, the affordable cover quantity is 0, so the short is left
    open and no trade is recorded.
    """
    engine = BacktestEngine(config=BacktestConfig(initial_capital=100000.0))
    engine.portfolio.cash = 0.0
    holding = Holding(symbol="TEST", quantity=-200.0, avg_cost=50.0, current_price=50.0)
    engine.portfolio.holdings["TEST"] = holding
    trades_list: list[Trade] = []
    timestamp = datetime(2024, 1, 2)
    signal = Signal(symbol="TEST", action="buy", strength=1.0, price=50.0)
    engine._cover_short("TEST", signal, trades_list, timestamp, 50.0, holding)
    assert trades_list == []
    # The short is still open: nothing was removed and cash was not touched.
    assert engine.portfolio.holdings["TEST"] is holding
    assert engine.portfolio.cash == 0.0


def test_oversized_short_is_rejected_by_the_signal_gate() -> None:
    """A short that would breach the position limit is not traded."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, engine = _run_script([("short", 2.0)], data, config)

    assert result.trades.empty
    assert engine.portfolio.holdings == {}


def test_short_that_would_breach_the_leverage_limit_is_rejected() -> None:
    """A short is measured on gross exposure, so it cannot hide behind a long."""
    data = {
        "AAA": _price_frame([50.0, 50.0]),
        "BBB": _price_frame([50.0, 50.0]),
    }
    config = _short_config(max_position_size=0.5, max_leverage=0.75, max_portfolio_risk=1.0)

    result, _ = _run_script([("buy", 1.0), ("short", 1.0)], data, config, same_bar=True)

    # The long filled 0.5x of the portfolio; the short would add another
    # 0.5x of gross exposure, which is above the 0.75x limit.
    assert len(result.trades) == 1
    assert result.trades.iloc[0]["action"] == "buy"
    assert result.positions["AAA"].quantity > 0
    assert "BBB" not in result.positions


def test_long_and_short_pair_is_measured_on_gross_exposure() -> None:
    """An equally sized long and short do not cancel each other out."""
    data = {
        "AAA": _price_frame([50.0, 50.0]),
        "BBB": _price_frame([50.0, 50.0]),
    }
    config = _short_config(max_position_size=0.5, max_leverage=0.75, max_portfolio_risk=1.0)

    result, _ = _run_script([("short", 1.0), ("buy", 1.0)], data, config, same_bar=True)

    # Net exposure would be zero, gross exposure is 1.0x, so the second
    # trade is rejected by the leverage limit.
    assert len(result.trades) == 1
    assert result.trades.iloc[0]["action"] == "short"
    assert result.positions["AAA"].quantity < 0
    assert "BBB" not in result.positions


def test_second_short_in_the_same_bar_is_measured_against_the_first() -> None:
    """A second short in the same bar is measured against the exposure it adds."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(max_position_size=0.25, max_leverage=1.0, max_portfolio_risk=1.0)

    result, _ = _run_script([("short", 1.0), ("short", 1.0)], data, config, same_bar=True)

    # The first short filled the position limit, so the second one has no
    # room left and is not traded.
    assert len(result.trades) == 1
    assert result.positions["TEST"].quantity == pytest.approx(-500.0)


def test_sell_signal_does_not_add_to_an_open_short() -> None:
    """A sell signal is not a way to short: an open short is left alone."""
    data = {"TEST": _price_frame([50.0, 50.0, 45.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, _ = _run_script([("short", 1.0), ("hold", 0.0), ("sell", 1.0)], data, config)

    assert len(result.trades) == 1
    assert result.positions["TEST"].quantity < 0


def test_short_signal_is_rejected_while_a_long_position_is_open() -> None:
    """A short signal does not flip an open long position."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, _ = _run_script([("buy", 1.0), ("short", 1.0)], data, config, same_bar=True)

    assert len(result.trades) == 1
    assert result.trades.iloc[0]["action"] == "buy"
    assert result.positions["TEST"].quantity > 0


def test_engine_short_gets_mirrored_stop_loss_and_take_profit() -> None:
    """The risk manager's thresholds follow the direction of a short."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(
        max_position_size=0.1,
        max_leverage=1.0,
        max_portfolio_risk=1.0,
        stop_loss_pct=0.10,
        take_profit_pct=0.20,
    )

    result, engine = _run_script([("short", 1.0)], data, config)

    position = result.positions["TEST"]
    assert position.quantity < 0
    avg_price = position.avg_price
    rm = engine.risk_manager
    # The manager's own view of the position agrees with the result.
    assert rm.positions["TEST"].quantity < 0
    # A short's stop is above its entry price and its target below it.
    assert rm.get_position_stop_loss("TEST") == pytest.approx(avg_price * 1.10)
    assert rm.get_position_take_profit("TEST") == pytest.approx(avg_price * 0.80)
    assert rm.should_stop_loss("TEST", avg_price * 1.10) is True
    assert rm.should_take_profit("TEST", avg_price * 1.10) is False
    assert rm.should_take_profit("TEST", avg_price * 0.80) is True
    assert rm.should_stop_loss("TEST", avg_price * 0.80) is False


def test_trailing_stop_config_reaches_the_risk_manager() -> None:
    """The trailing stop settings of the risk config are forwarded to the manager."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(
        max_position_size=0.1,
        max_leverage=1.0,
        max_portfolio_risk=1.0,
        trailing_stop_pct=0.05,
        trailing_stop_activation_pct=0.02,
    )

    _, engine = _run_script([("buy", 1.0)], data, config)

    rm = engine.risk_manager
    assert rm.trailing_stop_pct == 0.05
    assert rm.trailing_stop_activation_pct == 0.02


def test_engine_tracks_a_trailing_stop_while_the_price_rises() -> None:
    """The trailing stop of a long follows the price the engine observes."""
    data = {"TEST": _price_frame([50.0, 60.0, 70.0])}
    config = _short_config(
        max_position_size=0.1,
        max_leverage=1.0,
        max_portfolio_risk=1.0,
        stop_loss_pct=0.20,
        trailing_stop_pct=0.10,
    )

    result, engine = _run_script([("buy", 1.0)], data, config)

    rm = engine.risk_manager
    position = result.positions["TEST"]
    assert position.quantity > 0
    # The stop follows the highest price the position reached (70.0).
    assert rm.get_trailing_stop("TEST") == pytest.approx(63.0)
    assert rm.get_position_stop_loss("TEST") == pytest.approx(63.0)
    assert rm.should_stop_loss("TEST", 63.0) is True
    assert rm.should_stop_loss("TEST", 64.0) is False


def test_short_and_cover_in_the_same_bar_end_flat() -> None:
    """A short that is covered inside the same bar leaves no position behind."""
    data = {"TEST": _price_frame([50.0, 50.0])}
    config = _short_config(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0)

    result, _engine = _run_script([("short", 1.0), ("buy", 1.0)], data, config, same_bar=True)

    assert len(result.trades) == 2
    assert result.trades.iloc[0]["action"] == "short"
    assert result.trades.iloc[1]["action"] == "cover"
    assert result.positions == {}
    # Only the fees were paid, the price did not move.
    assert result.final_value == pytest.approx(result.initial_capital - result.total_costs)


def test_process_signal_short_executes_a_trade() -> None:
    """A short signal is executed directly against the engine."""
    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    short = Signal(symbol="AAPL", action="short", strength=1.0, price=150.0)
    trades: list[Trade] = []

    engine._process_signal(short, trades, datetime.now())

    assert len(trades) == 1
    assert trades[0].action == "short"
    assert trades[0].quantity > 0
    position = engine.portfolio.get_position("AAPL")
    assert position is not None
    assert position.quantity == pytest.approx(-trades[0].quantity)


def test_process_signal_short_without_price_is_skipped() -> None:
    """A short signal without a usable price is skipped."""
    config = BacktestConfig(initial_capital=100000.0)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    short = Signal(symbol="AAPL", action="short", strength=1.0, price=0.0)
    trades: list[Trade] = []

    engine._process_signal(short, trades, datetime.now())

    assert trades == []


def test_process_signal_buy_covers_an_open_short() -> None:
    """A buy signal against an open short covers it instead of flipping it."""
    config = BacktestConfig(initial_capital=100000.0, commission=0.001, slippage=0.0005)
    engine = BacktestEngine(config=config)
    engine.risk_manager.disable()
    engine.portfolio.add_holding("AAPL", -100.0, 150.0)
    buy = Signal(symbol="AAPL", action="buy", strength=1.0, price=140.0)
    trades: list[Trade] = []

    engine._process_signal(buy, trades, datetime.now())

    assert len(trades) == 1
    assert trades[0].action == "cover"
    # The short was covered, not flipped into a long.
    assert trades[0].quantity == pytest.approx(100.0)
    assert engine.portfolio.get_position("AAPL") is None


def _top_up_config() -> Config:
    """Build a config with fee-free fills and a 10% position limit."""
    return Config(
        backtest=BacktestConfig(initial_capital=100000.0, commission=0.0, slippage=0.0),
        risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
    )


def test_buy_signal_tops_up_a_position_below_its_target() -> None:
    """A position that is part of the way to its target is topped up.

    The signal gate measures the exposure the position carries after the
    trade, so a position that is below its target does not block the signal
    that would bring it up to the target.
    """
    data = {"TEST": _price_frame([50.0, 50.0, 50.0])}

    result, _engine = _run_script([("buy", 0.5), ("buy", 1.0)], data, _top_up_config())

    # The first buy fills half of the position limit, the second tops the
    # position up to the full limit.
    assert len(result.trades) == 2
    assert result.trades.iloc[1]["quantity"] == pytest.approx(100.0)
    assert result.positions["TEST"].quantity == pytest.approx(200.0)


def test_short_signal_tops_up_a_short_below_its_target() -> None:
    """A short that is part of the way to its target is topped up."""
    data = {"TEST": _price_frame([50.0, 50.0, 50.0])}

    result, _engine = _run_script([("short", 0.5), ("short", 1.0)], data, _top_up_config())

    assert len(result.trades) == 2
    assert result.trades.iloc[1]["quantity"] == pytest.approx(100.0)
    assert result.positions["TEST"].quantity == pytest.approx(-200.0)


# ---------------------------------------------------------------------------
# Stop exits
# ---------------------------------------------------------------------------


def _stop_exit_config(
    commission: float = 0.0,
    slippage: float = 0.0,
    **risk: float,
) -> Config:
    """Build a config whose stop exits are enabled."""
    limits: dict[str, float] = {
        "max_position_size": 0.1,
        "max_leverage": 1.0,
        "max_portfolio_risk": 1.0,
    }
    limits.update(risk)
    return Config(
        backtest=BacktestConfig(
            initial_capital=100000.0,
            commission=commission,
            slippage=slippage,
            enable_stop_exits=True,
        ),
        risk=RiskConfig(**limits),
    )


def test_stop_loss_closes_a_long_at_the_bar_close() -> None:
    """A long whose close falls to its stop loss is closed at that close."""
    data = {"TEST": _price_frame([50.0, 50.0, 45.0])}
    config = _stop_exit_config(stop_loss_pct=0.05, take_profit_pct=0.15)

    result, _engine = _run_script([("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data, config)

    assert len(result.trades) == 2
    entry = result.trades.iloc[0]
    exit_trade = result.trades.iloc[1]
    assert entry["action"] == "buy"
    assert exit_trade["action"] == "sell"
    # The stop is 5% below the entry price of 50.00, so the close of 45.00
    # is below it and the position is closed there.
    assert exit_trade["price"] == pytest.approx(45.0)
    assert exit_trade["quantity"] == pytest.approx(entry["quantity"])
    # The position is flat afterwards.
    assert result.positions == {}


def test_take_profit_closes_a_long_at_the_bar_close() -> None:
    """A long whose close rises to its take profit is closed at that close."""
    data = {"TEST": _price_frame([50.0, 50.0, 60.0])}
    config = _stop_exit_config(stop_loss_pct=0.05, take_profit_pct=0.15)

    result, _engine = _run_script([("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data, config)

    assert len(result.trades) == 2
    exit_trade = result.trades.iloc[1]
    assert exit_trade["action"] == "sell"
    # The target is 15% above the entry price of 50.00.
    assert exit_trade["price"] == pytest.approx(60.0)
    assert result.positions == {}


def test_stop_loss_covers_a_short_at_the_bar_close() -> None:
    """A short whose close rises to its stop loss is covered at that close."""
    data = {"TEST": _price_frame([50.0, 50.0, 55.0])}
    config = _stop_exit_config(stop_loss_pct=0.05, take_profit_pct=0.15)

    result, _engine = _run_script([("short", 1.0), ("hold", 0.0), ("hold", 0.0)], data, config)

    assert len(result.trades) == 2
    entry = result.trades.iloc[0]
    exit_trade = result.trades.iloc[1]
    assert entry["action"] == "short"
    assert exit_trade["action"] == "cover"
    # The stop of a short is 5% above its entry price of 50.00.
    assert exit_trade["price"] == pytest.approx(55.0)
    assert exit_trade["quantity"] == pytest.approx(entry["quantity"])
    assert result.positions == {}


def test_take_profit_covers_a_short_at_the_bar_close() -> None:
    """A short whose close falls to its take profit is covered at that close."""
    data = {"TEST": _price_frame([50.0, 50.0, 40.0])}
    config = _stop_exit_config(stop_loss_pct=0.05, take_profit_pct=0.15)

    result, _engine = _run_script([("short", 1.0), ("hold", 0.0), ("hold", 0.0)], data, config)

    assert len(result.trades) == 2
    exit_trade = result.trades.iloc[1]
    assert exit_trade["action"] == "cover"
    # The target of a short is 15% below its entry price of 50.00.
    assert exit_trade["price"] == pytest.approx(40.0)
    assert result.positions == {}


def test_trailing_stop_closes_a_long_on_a_later_bar() -> None:
    """A trailing stop closes a long on a bar after the one that ratcheted it."""
    data = {"TEST": _price_frame([50.0, 60.0, 55.0])}
    config = _stop_exit_config(
        stop_loss_pct=0.5,
        take_profit_pct=1.0,
        trailing_stop_pct=0.05,
    )

    result, _engine = _run_script([("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data, config)

    assert len(result.trades) == 2
    exit_trade = result.trades.iloc[1]
    assert exit_trade["action"] == "sell"
    # The stop trailed the high of 60.00 down to 57.00, so the close of
    # 55.00 on the next bar is below it.
    assert exit_trade["price"] == pytest.approx(55.0)
    assert exit_trade["timestamp"] == data["TEST"].index[2].to_pydatetime()
    assert result.positions == {}


def test_stop_exit_keeps_the_accounting_invariant() -> None:
    """A run that is closed by a stop still reconciles cash, PnL and equity."""
    data = {"TEST": _price_frame([50.0, 50.0, 45.0])}
    config = _stop_exit_config(commission=0.001, slippage=0.0005)

    result, engine = _run_script([("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data, config)

    assert len(result.trades) == 2
    assert result.positions == {}
    assert result.final_value - result.initial_capital == pytest.approx(result.trades["pnl"].sum())
    assert engine.portfolio.cash - result.initial_capital == pytest.approx(
        result.trades["cost"].iloc[1] - result.trades["cost"].iloc[0]
    )
    assert result.equity_curve.iloc[-1] == pytest.approx(result.final_value)


def test_stop_exits_are_off_by_default() -> None:
    """Without the flag the stop levels stay advisory and the position stays open."""
    data = {"TEST": _price_frame([50.0, 50.0, 45.0])}
    config = Config(
        backtest=BacktestConfig(initial_capital=100000.0),
        risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
    )

    result, _engine = _run_script([("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data, config)

    # Only the entry was traded, the position was not stopped out.
    assert len(result.trades) == 1
    assert result.trades.iloc[0]["action"] == "buy"
    assert result.positions["TEST"].quantity == pytest.approx(200.0)


def test_negative_take_profit_pct_is_rejected() -> None:
    """A negative take profit is rejected at construction."""
    with pytest.raises(ValueError, match="invalid take_profit_pct"):
        RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_leverage=1.0,
            max_portfolio_risk=1.0,
            stop_loss_pct=0.05,
            take_profit_pct=-0.15,
        )


class TestRunBacktestAppliesConfig:
    """``run_backtest()`` applies the sections of the configuration it is given.

    A full ``Config`` carries the backtest settings, the risk limits and the
    position limit of a run. ``run_backtest()`` used to read the data section
    of it only, so the ``risk`` and the ``portfolio`` sections were silently
    dropped: a configuration that allowed a single position was ignored and
    the run opened as many positions as it could.

    The precedence is the same everywhere: a value that is passed explicitly
    wins over the configured one, and the configured one wins over the
    built-in default.
    """

    @staticmethod
    def _run(
        config: Config | DataConfig,
        script: list[tuple[str, float]],
        data: dict[str, pd.DataFrame],
        same_bar: bool = False,
        **kwargs: Any,
    ) -> BacktestResult:
        """Run a scripted backtest through ``run_backtest()``."""
        symbols = list(data.keys())
        index = next(iter(data.values())).index
        strategy = (
            SameBarSignalStrategy(script, symbols)
            if same_bar
            else ScriptedSignalStrategy(script, symbols)
        )
        return run_backtest(
            strategy=strategy,
            symbols=symbols,
            start=index[0].to_pydatetime(),
            end=index[-1].to_pydatetime(),
            config=config,
            data_manager=DataManager([MockDataProvider(data)]),
            **kwargs,
        )

    def test_the_risk_section_of_the_config_sizes_the_positions(self) -> None:
        """The configured position limit sizes the positions of the run."""
        data = {"TEST": _price_frame([50.0, 50.0, 50.0])}
        config = Config(
            backtest=BacktestConfig(initial_capital=100000.0),
            risk=RiskConfig(max_position_size=0.01, max_leverage=1.0, max_portfolio_risk=1.0),
        )

        result = self._run(config, [("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data)

        assert len(result.trades) == 1
        trade = result.trades.iloc[0]
        # 1% of a portfolio of 100000.00, at a price of 50.00 a unit.
        assert trade["quantity"] * trade["price"] == pytest.approx(1000.0)

    def test_the_portfolio_section_of_the_config_limits_the_number_of_positions(self) -> None:
        """The configured position limit caps the number of open positions."""
        data = {
            "A": _price_frame([50.0, 50.0, 50.0]),
            "B": _price_frame([50.0, 50.0, 50.0]),
        }
        script = [("buy", 1.0), ("buy", 1.0)]
        config = Config(
            backtest=BacktestConfig(initial_capital=100000.0),
            risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
            portfolio=PortfolioConfig(max_positions=1),
        )

        result = self._run(config, script, data, same_bar=True)

        # The second buy is rejected by the signal gate, so only the first
        # symbol is held.
        assert len(result.trades) == 1
        assert set(result.positions) == {"A"}

    def test_the_portfolio_section_allows_the_positions_it_permits(self) -> None:
        """The same run opens both positions when the limit allows them."""
        data = {
            "A": _price_frame([50.0, 50.0, 50.0]),
            "B": _price_frame([50.0, 50.0, 50.0]),
        }
        script = [("buy", 1.0), ("buy", 1.0)]
        config = Config(
            backtest=BacktestConfig(initial_capital=100000.0),
            risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
            portfolio=PortfolioConfig(max_positions=2),
        )

        result = self._run(config, script, data, same_bar=True)

        assert len(result.trades) == 2
        assert set(result.positions) == {"A", "B"}

    def test_the_backtest_section_of_the_config_switches_the_stop_exits_on(self) -> None:
        """The configured switch closes the position whose stop was hit."""
        data = {"TEST": _price_frame([50.0, 50.0, 45.0])}
        config = Config(
            backtest=BacktestConfig(initial_capital=100000.0, enable_stop_exits=True),
            risk=RiskConfig(
                max_position_size=0.1,
                max_leverage=1.0,
                max_portfolio_risk=1.0,
                stop_loss_pct=0.05,
                take_profit_pct=0.15,
            ),
        )

        result = self._run(config, [("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data)

        assert len(result.trades) == 2
        exit_trade = result.trades.iloc[1]
        assert exit_trade["action"] == "sell"
        assert exit_trade["price"] == pytest.approx(45.0)
        assert result.positions == {}

    def test_the_configured_initial_capital_is_used(self) -> None:
        """The configured starting capital is the one the run is driven by."""
        data = {"TEST": _price_frame([50.0, 50.0, 50.0])}
        config = Config(
            backtest=BacktestConfig(initial_capital=50000.0),
            risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
        )

        result = self._run(config, [("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data)

        assert result.initial_capital == 50000.0
        trade = result.trades.iloc[0]
        # 10% of a portfolio of 50000.00, at a price of 50.00 a unit.
        assert trade["quantity"] * trade["price"] == pytest.approx(5000.0)

    def test_an_explicit_value_wins_over_the_configured_one(self) -> None:
        """A value that is passed explicitly wins over the configured one."""
        data = {"TEST": _price_frame([50.0, 50.0, 50.0])}
        config = Config(
            backtest=BacktestConfig(initial_capital=50000.0, commission=0.01, slippage=0.01),
            risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
        )

        result = self._run(
            config,
            [("buy", 1.0), ("hold", 0.0), ("hold", 0.0)],
            data,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
        )

        assert result.initial_capital == 100000.0
        trade = result.trades.iloc[0]
        # 10% of a portfolio of 100000.00, at a price of 50.00 a unit.
        assert trade["quantity"] * trade["price"] == pytest.approx(10000.0)
        assert trade["fee"] == pytest.approx(200.0 * 50.0 * 0.0015)

    def test_the_configured_periods_per_year_is_used(self) -> None:
        """The configured annualization period reaches the metrics."""
        data = {"TEST": _price_frame([50.0, 51.0, 52.0])}
        config = Config(
            backtest=BacktestConfig(initial_capital=100000.0, periods_per_year=12),
            risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
        )

        result = self._run(config, [("buy", 1.0), ("hold", 0.0), ("hold", 0.0)], data)

        returns = result.equity_curve.pct_change().dropna()
        assert result.metrics.annual_return == pytest.approx(returns.mean() * 12)
        assert result.metrics.volatility == pytest.approx(returns.std() * (12**0.5))

    def test_the_config_is_not_modified_by_the_run(self) -> None:
        """The configuration of the caller is left untouched by the run."""
        data = {"TEST": _price_frame([50.0, 50.0, 50.0])}
        config = Config(
            backtest=BacktestConfig(initial_capital=100000.0, periods_per_year=252),
            risk=RiskConfig(max_position_size=0.1, max_leverage=1.0, max_portfolio_risk=1.0),
        )

        self._run(
            config,
            [("buy", 1.0), ("hold", 0.0), ("hold", 0.0)],
            data,
            initial_capital=250000.0,
            periods_per_year=12,
        )

        assert config.backtest.initial_capital == 100000.0
        assert config.backtest.periods_per_year == 252

    def test_a_data_config_leaves_the_backtest_settings_at_their_defaults(self) -> None:
        """A data configuration does not change the backtest settings."""
        data = {"TEST": _price_frame([50.0, 50.0, 50.0])}
        data_config = DataConfig(provider="synthetic", offline=True)

        result = self._run(
            data_config,
            [("buy", 1.0), ("hold", 0.0), ("hold", 0.0)],
            data,
        )

        assert result.initial_capital == 100000.0
        trade = result.trades.iloc[0]
        # 10% of the default portfolio of 100000.00.
        assert trade["quantity"] * trade["price"] == pytest.approx(10000.0)


class TestDrawdownGateEndToEnd:
    """A backtest in a drawdown breach stops opening new positions.

    The signal gate refuses a signal that adds exposure while the portfolio is
    in a breach of its drawdown limit. A run that falls into such a breach
    therefore keeps the positions it already holds and opens no new one, while
    the positions that are already open are still closed by their own exit
    signals.

    The run below buys ``A`` on the first bar and ``B`` on the second one.
    ``A`` then loses 60% of its value, which puts the portfolio 24% below its
    peak, so the third bar is not allowed to open ``C``. The fourth bar sells
    ``A``, which reduces the exposure and is therefore still allowed.
    """

    def _data(self) -> dict[str, pd.DataFrame]:
        return {
            "A": _price_frame([50.0, 20.0, 20.0, 20.0, 20.0]),
            "B": _price_frame([50.0, 50.0, 50.0, 50.0, 50.0]),
            "C": _price_frame([50.0, 50.0, 50.0, 50.0, 50.0]),
        }

    def _config(self, max_drawdown: float) -> Config:
        return Config(
            backtest=BacktestConfig(initial_capital=100000.0, commission=0.0, slippage=0.0),
            risk=RiskConfig(
                max_position_size=0.4,
                max_portfolio_risk=0.5,
                max_leverage=5.0,
                max_drawdown=max_drawdown,
            ),
        )

    def test_a_run_in_a_drawdown_breach_opens_no_new_position(self) -> None:
        script = [("buy", 1.0), ("buy", 1.0), ("buy", 1.0), ("sell", 1.0)]

        result, _ = _run_script(script, self._data(), self._config(0.20))

        # The third bar would have bought "C", but the portfolio is 24% below
        # its peak, so the gate rejected that signal.
        assert list(result.trades["symbol"]) == ["A", "B", "A"]
        assert list(result.trades["action"]) == ["buy", "buy", "sell"]
        assert "C" not in set(result.trades["symbol"])
        # The position that was open is still closed by its own exit signal.
        assert "A" not in result.positions
        assert result.positions["B"].quantity > 0

    def test_the_drawdown_breach_is_reported_by_the_portfolio_check(self) -> None:
        script = [("buy", 1.0), ("buy", 1.0), ("buy", 1.0), ("sell", 1.0)]

        result, _ = _run_script(script, self._data(), self._config(0.20))

        assert any("Drawdown" in violation for violation in result.portfolio_violations)

    def test_a_run_without_a_drawdown_limit_opens_the_position(self) -> None:
        """The control: the same run opens "C" when the limit is disabled."""
        script = [("buy", 1.0), ("buy", 1.0), ("buy", 1.0), ("sell", 1.0)]

        result, _ = _run_script(script, self._data(), self._config(0.0))

        assert list(result.trades["symbol"]) == ["A", "B", "C", "A"]
        assert list(result.trades["action"]) == ["buy", "buy", "buy", "sell"]


class RecordingMockDataProvider(DataProvider):
    """Mock data provider that records the intervals it was fetched with."""

    def __init__(self, data: dict) -> None:
        self._data = data
        self._name = "mock"
        self.fetched_intervals: list[str] = []

    @property
    def name(self) -> str:
        return self._name

    def fetch(
        self,
        symbols: list,
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        self.fetched_intervals.append(interval)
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

    def fetch_latest(self, symbols: list) -> FetchResult:
        return self.fetch(symbols)


class TestDataIntervalConfig:
    """``run_backtest()`` fetches with the interval the configuration carries.

    ``default_interval`` of the data section was defined, documented and
    exported, but nothing read it: the interval a run actually used came from
    a hard-coded default, so a configuration that asked for weekly bars was
    silently ignored. The precedence is the same everywhere: a value that is
    passed explicitly wins over the configured one, and the configured one
    wins over the built-in default.
    """

    @staticmethod
    def _run(config: Config | DataConfig | None, interval: str | None = None) -> list[str]:
        data = {"TEST": _price_frame([50.0, 50.0, 50.0])}
        provider = RecordingMockDataProvider(data)
        manager = DataManager([provider])
        strategy = FirstDayBuyStrategy()
        index = next(iter(data.values())).index
        run_backtest(
            strategy=strategy,
            symbols=["TEST"],
            start=index[0].to_pydatetime(),
            end=index[-1].to_pydatetime(),
            config=config,
            data_manager=manager,
            interval=interval,
        )
        return provider.fetched_intervals

    def test_the_configured_default_interval_is_used(self) -> None:
        """The configured interval is the one the run fetches with."""
        config = Config(data=DataConfig(default_interval="1wk"))
        assert self._run(config) == ["1wk"]

    def test_an_explicit_interval_wins_over_the_configured_one(self) -> None:
        """An explicit interval overrides the configured one."""
        config = Config(data=DataConfig(default_interval="1wk"))
        assert self._run(config, interval="1d") == ["1d"]

    def test_a_data_config_configures_the_interval(self) -> None:
        """A DataConfig alone carries the interval for the run."""
        config = DataConfig(default_interval="1h")
        assert self._run(config) == ["1h"]

    def test_the_built_in_default_is_used_when_nothing_is_configured(self) -> None:
        """No configuration falls back to the built-in default of "1d"."""
        assert self._run(None) == ["1d"]

    def test_the_configuration_of_the_caller_is_not_modified(self) -> None:
        """The resolved interval does not touch the caller's configuration."""
        config = Config(data=DataConfig(default_interval="1wk"))
        self._run(config, interval="1d")
        assert config.data.default_interval == "1wk"


class TestStopExitAndShortCoveringEdges:
    """Tests for the defensive branches of the engine's exit and sizing logic.

    These branches are guards that only trigger in unusual states (a held
    symbol with no price on the bar, a zero-quantity holding, a short sized
    against an exhausted budget, a cover with zero size, or a cover trimmed to
    zero by an empty cash balance). They are exercised by driving the engine's
    private methods directly with a hand-built portfolio so no network or
    full backtest run is required.
    """

    def _engine(self) -> BacktestEngine:
        return BacktestEngine(config=BacktestConfig(initial_capital=100_000.0))

    def _timestamp(self) -> datetime:
        return datetime(2024, 1, 1)

    def test_process_stop_exits_skips_symbol_without_price(self) -> None:
        """A held symbol missing from the bar's prices is skipped (line 647)."""
        engine = self._engine()
        engine.portfolio.holdings["AAPL"] = Holding(
            symbol="AAPL", quantity=100, avg_cost=100.0, current_price=100.0
        )
        trades: list[Trade] = []
        engine._process_stop_exits(
            prices={"MSFT": 100.0}, trades_list=trades, timestamp=self._timestamp()
        )
        assert trades == []
        assert "AAPL" in engine.portfolio.holdings

    def test_process_stop_exits_skips_zero_quantity_holding(self) -> None:
        """A holding with zero quantity is skipped (line 651)."""
        engine = self._engine()
        engine.portfolio.holdings["AAPL"] = Holding(
            symbol="AAPL", quantity=0, avg_cost=100.0, current_price=100.0
        )
        trades: list[Trade] = []
        engine._process_stop_exits(
            prices={"AAPL": 100.0}, trades_list=trades, timestamp=self._timestamp()
        )
        assert trades == []
        assert engine.portfolio.holdings["AAPL"].quantity == 0

    def test_open_short_returns_when_no_available_value(self) -> None:
        """A short with no available position value is not opened (line 845)."""
        engine = self._engine()
        signal = Signal(symbol="AAPL", action="sell", strength=0.0, price=100.0)
        trades: list[Trade] = []
        engine._open_short(
            symbol="AAPL",
            signal=signal,
            trades_list=trades,
            timestamp=self._timestamp(),
            price=100.0,
        )
        assert trades == []
        assert "AAPL" not in engine.portfolio.holdings

    def test_cover_short_returns_when_zero_quantity(self) -> None:
        """A cover signal with zero strength covers nothing (line 906)."""
        engine = self._engine()
        engine.portfolio.holdings["AAPL"] = Holding(
            symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=100.0
        )
        holding = engine.portfolio.holdings["AAPL"]
        signal = Signal(symbol="AAPL", action="buy", strength=0.0, price=100.0)
        trades: list[Trade] = []
        engine._cover_short(
            symbol="AAPL",
            signal=signal,
            trades_list=trades,
            timestamp=self._timestamp(),
            price=100.0,
            holding=holding,
        )
        assert trades == []
        assert engine.portfolio.holdings["AAPL"].quantity == -100

    def test_cover_short_returns_when_cash_constrained_to_zero(self) -> None:
        """A cover trimmed to zero cash is not executed (lines 910-914)."""
        engine = self._engine()
        engine.portfolio.cash = 0.0
        engine.portfolio.holdings["AAPL"] = Holding(
            symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=100.0
        )
        holding = engine.portfolio.holdings["AAPL"]
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        trades: list[Trade] = []
        engine._cover_short(
            symbol="AAPL",
            signal=signal,
            trades_list=trades,
            timestamp=self._timestamp(),
            price=100.0,
            holding=holding,
        )
        assert trades == []
        assert engine.portfolio.holdings["AAPL"].quantity == -100

    def test_cover_short_trims_to_positive_quantity_when_partially_funded(self) -> None:
        """A cover trimmed by cash but still positive executes (line 1030 false branch)."""
        engine = self._engine()
        engine.portfolio.cash = 50.0
        engine.portfolio.holdings["AAPL"] = Holding(
            symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=100.0
        )
        holding = engine.portfolio.holdings["AAPL"]
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        trades: list[Trade] = []
        engine._cover_short(
            symbol="AAPL",
            signal=signal,
            trades_list=trades,
            timestamp=self._timestamp(),
            price=100.0,
            holding=holding,
        )
        assert len(trades) == 1
        assert engine.portfolio.holdings["AAPL"].quantity > -100


class TestMetricsAndAnalysisReconciliationOnEngineResults:
    """The public APIs must agree on engine-generated results."""

    def test_metrics_analysis_and_booked_pnl_agree_for_fully_liquidated_run(self) -> None:
        """A fully liquidated run reconciles on all sides."""
        data = {"AAPL": _price_frame([100.0, 110.0, 108.0])}
        config = _short_config(max_position_size=1.0, max_leverage=1.0, max_portfolio_risk=1.0)
        result, _ = _run_script([("short", 1.0), ("hold", 0.0), ("buy", 1.0)], data, config)
        metrics = calculate_backtest_metrics(result.equity_curve, result.trades)
        analysis = analyze_trades(result)
        booked = float(result.trades["pnl"].sum())
        assert metrics.total_pnl == pytest.approx(analysis.total_pnl)
        assert metrics.total_pnl == pytest.approx(booked)
        assert metrics.total_pnl == pytest.approx(metrics.total_return)

    def test_metrics_analysis_and_booked_pnl_agree_for_open_short(self) -> None:
        """A run that ends with an open short still reconciles."""
        data = {"AAPL": _price_frame([100.0, 100.0])}
        config = _short_config(max_position_size=1.0, max_leverage=1.0, max_portfolio_risk=1.0)
        result, _ = _run_script([("short", 1.0)], data, config)
        metrics = calculate_backtest_metrics(result.equity_curve, result.trades)
        analysis = analyze_trades(result)
        booked = float(result.trades["pnl"].sum())
        assert metrics.total_pnl == pytest.approx(analysis.total_pnl)
        assert metrics.total_pnl == pytest.approx(booked)

    def test_metrics_analysis_and_booked_pnl_agree_with_partially_covered_short(self) -> None:
        """Partial covering leaves an open position but the APIs still agree."""
        data = {"AAPL": _price_frame([100.0, 90.0])}
        config = _short_config(max_position_size=1.0, max_leverage=1.0, max_portfolio_risk=1.0)
        result, _ = _run_script([("short", 1.0), ("buy", 0.5)], data, config)
        metrics = calculate_backtest_metrics(result.equity_curve, result.trades)
        analysis = analyze_trades(result)
        booked = float(result.trades["pnl"].sum())
        assert metrics.total_pnl == pytest.approx(analysis.total_pnl)
        assert metrics.total_pnl == pytest.approx(booked)


class TestDrawdownIncludesFirstEquityBar:
    """The drawdown metrics must include the bar that seeds the first return.

    A run that opens a position immediately and then loses money has its
    maximum equity on the very first bar. If drawdown were computed over
    ``equity_curve.iloc[1:]`` the first bar (the peak) would be dropped and
    both ``max_drawdown`` and the Calmar denominator would be understated.
    """

    @staticmethod
    def _run_declining(data: dict[str, pd.DataFrame]) -> BacktestResult:
        """Buy on the first bar and hold while prices fall, from a prior-day start."""
        config = Config(
            backtest=BacktestConfig(initial_capital=100000.0),
            risk=RiskConfig(max_position_size=1.0, max_leverage=1.0, max_portfolio_risk=1.0),
        )
        engine = BacktestEngine(
            config=config,
            data_manager=DataManager([MockDataProvider(data)]),
        )
        engine.add_strategy(ScriptedSignalStrategy([("buy", 1.0)], list(data)))
        index = next(iter(data.values())).index
        # Start one day before the data so the initial-capital bar has its own
        # unique index entry instead of duplicating the first data bar.
        start = index[0] - pd.Timedelta(days=1)
        return engine.run(
            list(data),
            start.to_pydatetime(),
            index[-1].to_pydatetime(),
            "1d",
        )

    def test_first_bar_peak_counts_in_max_drawdown_and_calmar(self) -> None:
        """The first (peak) equity bar is used as the drawdown denominator."""
        data = {"TEST": _price_frame([100.0, 90.0, 80.0, 70.0])}
        result = self._run_declining(data)
        equity = result.equity_curve

        # The premise: the first bar is strictly the highest value, so dropping
        # it changes the drawdown.
        assert equity.iloc[0] == equity.max()
        full_drawdown = calculate_max_drawdown(equity)
        dropped_drawdown = calculate_max_drawdown(equity.iloc[1:])
        assert full_drawdown < dropped_drawdown

        assert result.metrics.max_drawdown == pytest.approx(full_drawdown)
        assert result.max_drawdown == pytest.approx(full_drawdown)

        annual_return = calculate_returns(equity).mean() * 252
        assert result.metrics.calmar_ratio == pytest.approx(annual_return / abs(full_drawdown))
        # Guard against the Calmar denominator silently reverting to the
        # first-bar-dropped drawdown.
        assert result.metrics.calmar_ratio != pytest.approx(annual_return / abs(dropped_drawdown))

    def test_duplicate_first_bar_does_not_double_count_return(self) -> None:
        """A run that starts on the first data date must not duplicate the return.

        When a backtest begins on the first data bar, ``equity_curve`` carries
        two rows at that timestamp (initial capital, then the post-trade mark),
        so the returns series has a duplicate index label. ``_align_series``
        must fall back to positional alignment in that case rather than
        producing a cartesian 2x1 match that inflates the numerator over a
        duplicated return (quant_trading/risk/metrics.py:_align_series).
        """
        data = {"TEST": _price_frame([100.0, 90.0, 80.0, 70.0])}
        result, _ = _run_script([("buy", 1.0)], data)
        equity = result.equity_curve

        assert equity.index.duplicated().any()
        returns = calculate_returns(equity)
        expected = calculate_calmar_ratio(returns, equity)
        assert result.metrics.calmar_ratio == pytest.approx(expected)
        assert result.metrics.calmar_ratio == pytest.approx(
            calculate_returns(equity).mean() * 252 / abs(calculate_max_drawdown(equity))
        )

    def test_duplicate_first_bar_market_relative_metrics_use_align_series(
        self,
    ) -> None:
        """On a duplicate-first-bar run, beta/alpha/treynor/information_ratio
        must match the values computed by _align_series.

        The engine aligns benchmark returns to unique equity dates (see
        _benchmark_returns). The portfolio returns come from the equity curve.
        _align_series aligns these two series (index alignment in this case,
        since neither has duplicate indices). The engine's market-relative
        metrics must equal the metrics computed from that _align_series frame.
        """
        from quant_trading.risk.metrics import _align_series

        data = {
            "TEST": _price_frame([100.0, 90.0, 80.0, 70.0]),
            "BENCH": _price_frame([100.0, 95.0, 90.0, 85.0]),
        }
        result, _ = _run_script([("buy", 1.0)], data, benchmark="BENCH")
        equity = result.equity_curve

        assert equity.index.duplicated().any()

        # Equity returns from the equity curve (with duplicate timestamp).
        equity_returns = calculate_returns(equity)

        # Benchmark returns aligned to unique equity dates (replicates
        # _benchmark_returns logic).
        unique_equity_dates = equity.index.drop_duplicates()
        bench_close_aligned = data["BENCH"]["close"].reindex(unique_equity_dates, method="ffill")
        bench_returns = bench_close_aligned.pct_change().dropna()

        # _align_series aligns the two series. In this case it uses index
        # alignment because neither series has duplicate indices.
        aligned = _align_series(equity_returns, bench_returns)

        # Compute expected metrics from the _align_series frame.
        exp_beta = calculate_beta(aligned.iloc[:, 0], aligned.iloc[:, 1])
        exp_alpha = calculate_alpha(aligned.iloc[:, 0], aligned.iloc[:, 1])
        exp_treynor = calculate_treynor_ratio(aligned.iloc[:, 0], aligned.iloc[:, 1])
        exp_info = calculate_information_ratio(aligned.iloc[:, 0], aligned.iloc[:, 1])

        # Engine metrics must match the _align_series-based values.
        assert result.metrics.beta == pytest.approx(exp_beta)
        assert result.metrics.alpha == pytest.approx(exp_alpha)
        assert result.metrics.treynor_ratio == pytest.approx(exp_treynor)
        assert result.metrics.information_ratio == pytest.approx(exp_info)


class TestMaxDrawdownNonPositivePeak:
    """``calculate_max_drawdown`` must stay finite for non-positive peaks.

    The engine feeds its equity curve to ``calculate_max_drawdown`` through
    ``calculate_backtest_metrics`` (quant_trading/backtest/engine.py:929).
    When the running peak is never strictly positive (an all-zero or
    all-negative equity curve) the drawdown ratio is undefined, so the
    function must report neutral 0.0 instead of NaN/inf, and the engine's
    reported ``max_drawdown`` must match a direct call to
    quant_trading/risk/metrics.py:calculate_max_drawdown.
    """

    @staticmethod
    def _metrics(equity_curve: pd.Series):
        return calculate_backtest_metrics(equity_curve)

    def test_zero_peak_reports_finite_drawdown_matching_direct_call(self) -> None:
        """An equity curve whose running peak is zero stays finite."""
        equity_curve = pd.Series([0.0, -5.0, -10.0, -7.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_max_drawdown(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected == 0.0
        assert metrics.max_drawdown == pytest.approx(expected)
        assert metrics.max_drawdown_pct == pytest.approx(expected * 100)

    def test_negative_peak_reports_finite_drawdown_matching_direct_call(self) -> None:
        """An equity curve whose running peak is negative stays finite."""
        equity_curve = pd.Series([-5.0, -10.0, -3.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_max_drawdown(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected == 0.0
        assert metrics.max_drawdown == pytest.approx(expected)
        assert metrics.max_drawdown_pct == pytest.approx(expected * 100)

    def test_zero_start_then_recovery_reports_finite_drawdown_matching_direct_call(
        self,
    ) -> None:
        """An equity curve starting at zero and recovering stays finite."""
        equity_curve = pd.Series([0.0, -5.0, 10.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_max_drawdown(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert metrics.max_drawdown == pytest.approx(expected)
        assert metrics.max_drawdown_pct == pytest.approx(expected * 100)


class TestMaxDrawdownPositivePeak:
    """``calculate_max_drawdown`` must report a defined non-zero value for a
    normal positive-peak equity curve.

    The engine feeds its equity curve to ``calculate_max_drawdown`` through
    ``calculate_backtest_metrics`` (quant_trading/backtest/engine.py:929).
    When the running peak is strictly positive, drawdowns are defined and the
    max drawdown is finite, non-NaN, strictly negative (< 0, because the curve
    dips below its peak), and equals a direct call to
    quant_trading/risk/metrics.py:calculate_max_drawdown.
    """

    @staticmethod
    def _metrics(equity_curve: pd.Series):
        return calculate_backtest_metrics(equity_curve)

    def test_positive_peak_reports_finite_negative_max_drawdown_matching_direct_call(
        self,
    ) -> None:
        """A normal equity curve with a positive peak reports Max Drawdown < 0."""
        equity_curve = pd.Series([100.0, 110.0, 105.0, 90.0, 95.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_max_drawdown(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected < 0.0
        assert metrics.max_drawdown == pytest.approx(expected)
        assert metrics.max_drawdown < 0.0
        assert metrics.max_drawdown_pct == pytest.approx(expected * 100)


class TestUlcerIndexNonPositivePeak:
    """``calculate_ulcer_index`` must stay finite for non-positive peaks.

    The engine feeds its equity curve to ``calculate_ulcer_index`` through
    ``calculate_backtest_metrics`` (quant_trading/backtest/engine.py:929).
    When the running peak is never strictly positive (an all-zero or
    all-negative equity curve) the drawdown ratio is undefined, so the
    function must report neutral 0.0 instead of NaN/inf, and the engine's
    reported ``ulcer_index`` must match a direct call to
    quant_trading/risk/metrics.py:calculate_ulcer_index.
    """

    @staticmethod
    def _metrics(equity_curve: pd.Series):
        return calculate_backtest_metrics(equity_curve)

    def test_zero_peak_reports_finite_ulcer_index_matching_direct_call(self) -> None:
        """An equity curve whose running peak is zero stays finite."""
        equity_curve = pd.Series([0.0, -5.0, -10.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_ulcer_index(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected == 0.0
        assert metrics.ulcer_index == pytest.approx(expected)

    def test_negative_peak_reports_finite_ulcer_index_matching_direct_call(
        self,
    ) -> None:
        """An equity curve whose running peak is negative stays finite."""
        equity_curve = pd.Series([-5.0, -10.0, -3.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_ulcer_index(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected == 0.0
        assert metrics.ulcer_index == pytest.approx(expected)

    def test_zero_start_then_recovery_reports_finite_ulcer_index_matching_direct_call(
        self,
    ) -> None:
        """An equity curve starting at zero and recovering stays finite."""
        equity_curve = pd.Series([0.0, -5.0, 10.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_ulcer_index(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert metrics.ulcer_index == pytest.approx(expected)


class TestUlcerIndexPositivePeak:
    """``calculate_ulcer_index`` must report a defined non-zero value for a
    normal positive-peak equity curve.

    The engine feeds its equity curve to ``calculate_ulcer_index`` through
    ``calculate_backtest_metrics`` (quant_trading/backtest/engine.py:929).
    When the running peak is strictly positive, drawdowns are defined and the
    Ulcer Index is finite, non-NaN, strictly positive (because the curve dips
    below its peak), and equals a direct call to
    quant_trading/risk/metrics.py:calculate_ulcer_index.
    """

    @staticmethod
    def _metrics(equity_curve: pd.Series):
        return calculate_backtest_metrics(equity_curve)

    def test_positive_peak_reports_finite_positive_ulcer_index_matching_direct_call(
        self,
    ) -> None:
        """A normal equity curve with a positive peak reports Ulcer Index > 0."""
        equity_curve = pd.Series([100.0, 110.0, 105.0, 90.0, 95.0])
        metrics = self._metrics(equity_curve)
        expected = calculate_ulcer_index(equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected > 0.0
        assert metrics.ulcer_index == pytest.approx(expected)
        assert metrics.ulcer_index > 0.0


class TestCalmarRatioPositivePeak:
    """``calculate_calmar_ratio`` must report a defined non-zero value for a
    normal positive-peak equity curve with positive net return.

    The engine feeds its equity curve and returns to ``calculate_calmar_ratio``
    through ``calculate_backtest_metrics`` (quant_trading/backtest/engine.py:929),
    which derives ``returns`` from the equity curve via
    ``calculate_returns`` (quant_trading/backtest/metrics.py:329). When the
    running peak is strictly positive and the net return is positive, the
    Calmar ratio is finite, non-NaN, strictly positive (> 0, because the
    annualized return is positive and the max drawdown is negative), and equals
    a direct call to quant_trading/risk/metrics.py:calculate_calmar_ratio with
    the same returns and equity curve.
    """

    @staticmethod
    def _metrics(equity_curve: pd.Series):
        return calculate_backtest_metrics(equity_curve)

    def test_positive_peak_positive_return_reports_finite_positive_calmar_matching_direct_call(
        self,
    ) -> None:
        """A normal equity curve with a positive peak and positive net return
        reports Calmar Ratio > 0."""
        equity_curve = pd.Series([100.0, 90.0, 110.0, 105.0, 120.0])
        metrics = self._metrics(equity_curve)
        returns = calculate_returns(equity_curve)
        expected = calculate_calmar_ratio(returns, equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected > 0.0
        assert metrics.calmar_ratio == pytest.approx(expected)
        assert metrics.calmar_ratio > 0.0


class TestCalmarRatioNonPositivePeak:
    """``calculate_calmar_ratio`` must stay finite for non-positive peaks.

    The engine feeds its equity curve and returns to
    ``calculate_calmar_ratio`` through ``calculate_backtest_metrics``
    (quant_trading/backtest/engine.py:929), which derives ``returns`` via
    ``calculate_returns`` (quant_trading/backtest/metrics.py:329). When the
    running peak is never strictly positive (an all-zero or all-negative equity
    curve) the max drawdown is 0, so the Calmar ratio is reported as 0.0
    instead of NaN/inf, and the engine's reported ``calmar_ratio`` must match a
    direct call to quant_trading/risk/metrics.py:calculate_calmar_ratio.
    """

    @staticmethod
    def _metrics(equity_curve: pd.Series):
        return calculate_backtest_metrics(equity_curve)

    def test_zero_peak_reports_finite_calmar_matching_direct_call(self) -> None:
        """An equity curve whose running peak is zero stays finite."""
        equity_curve = pd.Series([0.0, -5.0, -10.0])
        metrics = self._metrics(equity_curve)
        returns = calculate_returns(equity_curve)
        expected = calculate_calmar_ratio(returns, equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected == 0.0
        assert metrics.calmar_ratio == pytest.approx(expected)

    def test_negative_peak_reports_finite_calmar_matching_direct_call(self) -> None:
        """An equity curve whose running peak is negative stays finite."""
        equity_curve = pd.Series([-5.0, -10.0, -3.0])
        metrics = self._metrics(equity_curve)
        returns = calculate_returns(equity_curve)
        expected = calculate_calmar_ratio(returns, equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected == 0.0
        assert metrics.calmar_ratio == pytest.approx(expected)

    def test_zero_start_then_recovery_reports_finite_calmar_matching_direct_call(
        self,
    ) -> None:
        """An equity curve starting at zero and recovering stays finite."""
        equity_curve = pd.Series([0.0, -5.0, 10.0])
        metrics = self._metrics(equity_curve)
        returns = calculate_returns(equity_curve)
        expected = calculate_calmar_ratio(returns, equity_curve)
        assert np.isfinite(expected)
        assert not np.isnan(expected)
        assert expected == 0.0
        assert metrics.calmar_ratio == pytest.approx(expected)


class _WindowFilteringProvider(DataProvider):
    """Serve fixed frames while honoring the requested window."""

    def __init__(self, frames: dict[str, pd.DataFrame]) -> None:
        self._frames = frames

    @property
    def name(self) -> str:
        return "filtered-frame"

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        data: dict[str, MarketData] = {}
        for symbol in symbols:
            frame = self._frames[symbol]
            mask = pd.Series(True, index=frame.index)
            if start is not None:
                mask &= frame.index >= start
            if end is not None:
                mask &= frame.index <= end
            data[symbol] = MarketData(
                symbol=symbol,
                data=frame.loc[mask],
                source="filtered-frame",
                fetched_at=datetime.now(),
            )
        return FetchResult(data=data)

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        return self.fetch(symbols)


class TestBenchmarkRelativeMetrics:
    """The engine wires a benchmark's returns into the market-relative metrics.

    ``calculate_backtest_metrics`` has always accepted ``market_returns`` and
    populated beta/alpha/Treynor/information ratio, but the engine never passed
    them, so a real backtest reported ``0.0`` for every market-relative metric.
    The optional ``benchmark`` argument fetches the benchmark, aligns it to the
    equity curve and feeds it to the metrics.
    """

    @staticmethod
    def _run(
        data: dict[str, pd.DataFrame],
        traded: list[str],
        benchmark: str | None,
        script: list[tuple[str, float]],
        errors: dict | None = None,
    ) -> BacktestResult:
        """Run a scripted backtest over ``traded`` with an optional benchmark."""
        provider = MockDataProvider(data, errors=errors)
        engine = BacktestEngine(
            config=BacktestConfig(initial_capital=100000.0),
            data_manager=DataManager([provider]),
        )
        engine.add_strategy(ScriptedSignalStrategy(script, traded))
        index = data[traded[0]].index
        # Start one day before the data so the equity curve's first return is
        # measured against the benchmark's first bar, not a duplicated index.
        start = index[0] - pd.Timedelta(days=1)
        return engine.run(
            traded,
            start.to_pydatetime(),
            index[-1].to_pydatetime(),
            "1d",
            benchmark=benchmark,
        )

    def test_benchmark_populates_the_market_relative_metrics(self) -> None:
        """A benchmark's returns populate beta/alpha/Treynor/information ratio."""
        # TEST and BENCH both rise 10% a day, so the equity curve (fully
        # invested in TEST) tracks the benchmark and beta is non-zero.
        data = {
            "TEST": _price_frame([50.0, 55.0, 60.5, 66.55]),
            "BENCH": _price_frame([100.0, 110.0, 121.0, 133.1]),
        }
        result = self._run(data, ["TEST"], "BENCH", [("buy", 1.0)])

        metrics = result.metrics
        assert metrics.beta != 0.0
        assert metrics.alpha == metrics.alpha  # not NaN
        assert metrics.treynor_ratio == metrics.treynor_ratio
        assert metrics.information_ratio == metrics.information_ratio

    def test_flat_benchmark_keeps_a_nonzero_information_ratio(self) -> None:
        """A zero beta from a flat benchmark must not drop the information ratio.

        A benchmark whose price never moves has constant returns, so
        ``calculate_beta`` reports ``0.0``. Alpha and the Treynor ratio divide
        by beta and correctly stay at their defaults, but the information ratio
        is active return divided by tracking error and remains defined, so the
        engine must still report it (matching
        ``quant_trading.risk.metrics.calculate_all_metrics``).
        """
        data = {
            "TEST": _price_frame([50.0, 55.0, 60.5, 66.55]),
            "BENCH": _price_frame([100.0, 100.0, 100.0, 100.0]),
        }
        result = self._run(data, ["TEST"], "BENCH", [("buy", 1.0)])

        metrics = result.metrics
        assert metrics.beta == 0.0
        assert metrics.information_ratio != 0.0

    def test_no_benchmark_leaves_the_market_relative_metrics_at_zero(self) -> None:
        """Without a benchmark the market-relative metrics stay at their defaults."""
        data = {"TEST": _price_frame([50.0, 55.0, 60.5, 66.55])}
        result = self._run(data, ["TEST"], None, [("buy", 1.0)])

        metrics = result.metrics
        assert metrics.beta == 0.0
        assert metrics.alpha == 0.0
        assert metrics.treynor_ratio == 0.0
        assert metrics.information_ratio == 0.0

    def test_missing_benchmark_symbol_is_ignored(self) -> None:
        """A benchmark that cannot be fetched leaves the metrics at zero and does not fail."""
        data = {"TEST": _price_frame([50.0, 55.0, 60.5, 66.55])}
        result = self._run(data, ["TEST"], "NOPE", [("buy", 1.0)])

        assert result.metrics.beta == 0.0
        assert result.metrics.alpha == 0.0

    def test_benchmark_without_close_column_is_ignored(self) -> None:
        """A benchmark series without a close column leaves the metrics at zero."""
        index = pd.date_range("2024-01-01", periods=4, freq="D")
        without_close = pd.DataFrame({"open": [100.0, 110.0, 121.0, 133.1]}, index=index)
        data = {
            "TEST": _price_frame([50.0, 55.0, 60.5, 66.55]),
            "BENCH": without_close,
        }
        result = self._run(data, ["TEST"], "BENCH", [("buy", 1.0)])

        assert result.metrics.beta == 0.0
        assert result.metrics.alpha == 0.0

    def test_benchmark_with_non_datetime_index_is_ignored(self) -> None:
        """A benchmark whose index cannot be aligned to the equity curve is ignored."""
        data = {
            "TEST": _price_frame([50.0, 55.0, 60.5, 66.55]),
            "BENCH": pd.DataFrame({"close": [100.0, 110.0]}, index=[0, 1]),
        }
        result = self._run(data, ["TEST"], "BENCH", [("buy", 1.0)])

        assert result.metrics.beta == 0.0
        assert result.metrics.alpha == 0.0

    def test_benchmark_with_fetch_errors_is_ignored(self) -> None:
        """A benchmark whose fetch reports hard errors leaves the metrics at zero."""
        data = {"TEST": _price_frame([50.0, 55.0, 60.5, 66.55])}
        result = self._run(
            data,
            ["TEST"],
            "BENCH",
            [("buy", 1.0)],
            errors={"BENCH": RuntimeError("network down")},
        )

        assert result.metrics.beta == 0.0
        assert result.metrics.alpha == 0.0
        assert result.metrics.treynor_ratio == 0.0
        assert result.metrics.information_ratio == 0.0

    def test_benchmark_metrics_are_correct_when_run_starts_on_first_data_bar(self) -> None:
        """A run starting on the first data bar must not fabricate a benchmark return.

        When a backtest begins on the first data bar, ``equity_curve`` carries
        two rows at that timestamp (initial capital, then the post-trade mark),
        so the equity returns have a duplicate index label. ``_benchmark_returns``
        forward-fills the benchmark close onto that duplicated index, which
        produces a duplicate row and a spurious zero benchmark return at the
        duplicated label. The market-relative metrics are then computed over an
        extra observation instead of over the real benchmark returns.

        The metrics must match the ground truth computed from the benchmark's
        own returns paired positionally with the equity returns that fall on
        real trading dates (quant_trading/backtest/engine.py:_benchmark_returns).
        """
        data = {
            "TEST": _price_frame([100.0, 90.0, 80.0, 70.0]),
            "BENCH": _price_frame([100.0, 90.0, 80.0, 70.0]),
        }
        # Default _run_script path: starts on the first data bar, so the
        # equity curve has a duplicated first timestamp.
        result, _ = _run_script([("buy", 1.0)], data, benchmark="BENCH")

        equity = result.equity_curve
        assert equity.index.duplicated().any()

        returns = calculate_returns(equity)
        # The equity return at the duplicated first bar is the mark-to-market
        # of the first trade; the real benchmark comparison starts at the
        # second bar. Slice both series to the real trading dates.
        real_dates = equity.index.drop_duplicates()
        aligned_returns = returns.reindex(real_dates).dropna()
        benchmark_returns = calculate_returns(data["BENCH"]["close"])

        assert result.metrics.beta == pytest.approx(
            calculate_beta(aligned_returns, benchmark_returns)
        )
        assert result.metrics.alpha == pytest.approx(
            calculate_alpha(aligned_returns, benchmark_returns)
        )
        assert result.metrics.treynor_ratio == pytest.approx(
            calculate_treynor_ratio(aligned_returns, benchmark_returns)
        )
        assert result.metrics.information_ratio == pytest.approx(
            calculate_information_ratio(aligned_returns, benchmark_returns)
        )

    def test_reversed_window_populates_benchmark_metrics_with_filtering_provider(self) -> None:
        """Reversed bounds are normalized before the main *and* benchmark fetches.

        A provider that honors the window drops bars outside it. If the engine
        did not swap the bounds before fetching, both fetches would return empty
        frames and the run would fail; if only the main fetch were normalized,
        the benchmark fetch would return nothing and the market-relative metrics
        would stay zero. The reversed run must match the forward run.
        """
        data = {
            "TEST": _price_frame([50.0 * 1.10**i for i in range(30)]),
            "BENCH": _price_frame([100.0 * 1.105**i for i in range(30)]),
        }
        index = data["TEST"].index
        start = index[0].to_pydatetime() - timedelta(days=1)
        end = index[-1].to_pydatetime()

        def run(reverse: bool) -> BacktestResult:
            engine = BacktestEngine(
                config=BacktestConfig(initial_capital=100000.0),
                data_manager=DataManager([_WindowFilteringProvider(data)]),
            )
            engine.add_strategy(ScriptedSignalStrategy([("buy", 1.0)], ["TEST"]))
            if reverse:
                return engine.run(["TEST"], end, start, "1d", benchmark="BENCH")
            return engine.run(["TEST"], start, end, "1d", benchmark="BENCH")

        forward = run(False)
        reversed_result = run(True)

        assert forward.metrics.beta != 0.0
        assert reversed_result.final_value == pytest.approx(forward.final_value)
        assert reversed_result.metrics.beta == pytest.approx(forward.metrics.beta)
        assert len(reversed_result.trades) == len(forward.trades)
        assert len(reversed_result.equity_curve) == len(forward.equity_curve)


class TestBacktestResultSerialization:
    """Tests for BacktestResult.to_dict/from_dict."""

    def _make_result(self) -> BacktestResult:
        dates = pd.date_range("2024-01-01", periods=5, freq="D")
        equity = pd.Series([100000.0, 101000.0, 100500.0, 102000.0, 103000.0], index=dates)
        metrics = calculate_backtest_metrics(equity)
        return BacktestResult(
            equity_curve=equity,
            trades=pd.DataFrame({"symbol": ["AAPL"], "pnl": [100.0]}),
            positions={"AAPL": {"quantity": 10}},
            metrics=metrics,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 1, 5),
            initial_capital=100000.0,
            final_value=103000.0,
            total_return=3000.0,
            total_return_pct=3.0,
            portfolio_violations=["warn"],
            total_costs=12.5,
        )

    def test_from_dict_round_trips_summary(self) -> None:
        result = self._make_result()
        data = result.to_dict()
        reconstructed = BacktestResult.from_dict(data)

        assert reconstructed.start_date == result.start_date
        assert reconstructed.end_date == result.end_date
        assert reconstructed.initial_capital == result.initial_capital
        assert reconstructed.final_value == result.final_value
        assert reconstructed.total_return == result.total_return
        assert reconstructed.total_return_pct == result.total_return_pct
        assert reconstructed.total_costs == result.total_costs
        assert reconstructed.portfolio_violations == result.portfolio_violations
        assert reconstructed.metrics.sharpe_ratio == pytest.approx(result.metrics.sharpe_ratio)
        assert reconstructed.metrics.total_return == pytest.approx(result.metrics.total_return)

    def test_from_dict_defaults_missing_keys(self) -> None:
        result = BacktestResult.from_dict({})
        assert result.initial_capital == 0.0
        assert result.final_value == 0.0
        assert result.total_return == 0.0
        assert result.total_costs == 0.0
        assert result.portfolio_violations == []
        assert result.equity_curve.empty
        assert result.trades.empty
        assert result.positions == {}

    def test_from_dict_ignores_extra_keys(self) -> None:
        data = self._make_result().to_dict()
        data["unknown"] = 123
        result = BacktestResult.from_dict(data)
        assert result.initial_capital == 100000.0

    def test_from_dict_json_round_trip(self) -> None:
        result = self._make_result()
        payload = result.to_json()
        decoded = json.loads(payload)
        reconstructed = BacktestResult.from_dict(decoded)
        assert reconstructed.final_value == 103000.0
        assert reconstructed.start_date.year == 2024

    def test_from_dict_reconstructs_nested_trade_analysis(self) -> None:
        result = self._make_result()
        result.trades = pd.DataFrame(
            {
                "symbol": ["AAPL", "AAPL"],
                "action": ["buy", "sell"],
                "quantity": [10, 10],
                "price": [100.0, 110.0],
                "timestamp": pd.date_range("2024-01-01", periods=2),
                "pnl": [0.0, 100.0],
            }
        )
        result.trade_analysis = analyze_trades(result)
        data = result.to_dict()
        reconstructed = BacktestResult.from_dict(data)
        assert hasattr(reconstructed, "trade_analysis")
        assert reconstructed.trade_analysis is not None
        assert result.trade_analysis is not None
        assert reconstructed.trade_analysis.total_trades == result.trade_analysis.total_trades

    def test_to_dict_serializes_risk_attribution(self) -> None:
        """BacktestResult.to_dict/from_dict should round-trip risk attribution."""
        result = self._make_result()
        from quant_trading.risk.manager import RiskAttribution

        attr = RiskAttribution(
            confidence=0.95,
            positions_value=50000.0,
            portfolio_value=100000.0,
            portfolio_var=0.03,
            portfolio_volatility=0.2,
            weights=pd.Series([0.6, 0.4], index=["AAPL", "MSFT"]),
            marginal_var=pd.Series([0.02, 0.01], index=["AAPL", "MSFT"]),
            component_var=pd.Series([0.012, 0.008], index=["AAPL", "MSFT"]),
            volatility_contributions=pd.Series([0.12, 0.08], index=["AAPL", "MSFT"]),
        )
        result.risk_attribution = attr

        data = result.to_dict()
        assert "risk_attribution" in data
        assert data["risk_attribution"]["portfolio_var"] == 0.03
        assert data["risk_attribution"]["weights"] == {"AAPL": 0.6, "MSFT": 0.4}

        reconstructed = BacktestResult.from_dict(data)
        assert reconstructed.risk_attribution is not None
        assert reconstructed.risk_attribution.portfolio_var == 0.03
        assert reconstructed.risk_attribution.weights.to_dict() == {"AAPL": 0.6, "MSFT": 0.4}
        assert reconstructed.risk_attribution.component_var.to_dict() == {
            "AAPL": 0.012,
            "MSFT": 0.008,
        }

    def test_from_dict_reconstructs_nested_regime_analysis(self) -> None:
        """BacktestResult.from_dict rebuilds regime_analysis from a dict (engine.py:648-652).

        The sibling branches for ``trade_analysis``, ``risk_attribution``, and
        ``monte_carlo`` are each covered by their own tests below; the
        ``regime_analysis`` branch had no test, so a regression in its
        reconstruction (wrong key, dropped segments) would go unnoticed.
        """
        from quant_trading.backtest.analysis import analyze_regimes

        result = self._make_result()
        result.regime_analysis = analyze_regimes(result, window=10)
        data = result.to_dict()
        assert "regime_analysis" in data

        reconstructed = BacktestResult.from_dict(data)
        assert hasattr(reconstructed, "regime_analysis")
        assert reconstructed.regime_analysis is not None
        assert result.regime_analysis is not None
        assert reconstructed.regime_analysis.current_regime == result.regime_analysis.current_regime
        assert reconstructed.regime_analysis.n_segments == result.regime_analysis.n_segments
        assert reconstructed.regime_analysis.window == result.regime_analysis.window
        # The serialized form must round-trip stably (equity_curve is not exported).
        assert reconstructed.regime_analysis.to_dict() == result.regime_analysis.to_dict()

    def test_from_dict_reconstructs_nested_monte_carlo(self) -> None:
        """BacktestResult.from_dict rebuilds monte_carlo from a dict (engine.py:654-658).

        The ``monte_carlo`` branch had no dedicated test, so a regression in its
        reconstruction (wrong key, dropped simulations, coerced timestamps) would
        go unnoticed. This round-trips a populated :class:`MonteCarloResult`
        through ``to_dict``/``from_dict`` and checks the nested state survives.
        """
        from quant_trading.backtest.metrics import BacktestMetrics
        from quant_trading.monte_carlo.simulator import MonteCarloResult

        result = self._make_result()
        metrics = BacktestMetrics(total_return=5.0, total_return_pct=5.0, num_trades=3)
        result.monte_carlo = MonteCarloResult(
            simulations=[metrics],
            original_metrics=metrics,
            n_simulations=1,
            confidence_level=0.9,
            start_time=datetime(2024, 1, 1),
            end_time=datetime(2024, 1, 2),
        )
        data = result.to_dict()
        assert "monte_carlo" in data

        reconstructed = BacktestResult.from_dict(data)
        assert reconstructed.monte_carlo is not None
        assert result.monte_carlo is not None
        assert reconstructed.monte_carlo.n_simulations == result.monte_carlo.n_simulations
        assert reconstructed.monte_carlo.confidence_level == result.monte_carlo.confidence_level
        assert reconstructed.monte_carlo.start_time == result.monte_carlo.start_time
        assert reconstructed.monte_carlo.end_time == result.monte_carlo.end_time
        # The serialized form must round-trip stably.
        assert reconstructed.monte_carlo.to_dict() == result.monte_carlo.to_dict()


class TestNonFiniteDeserialization:
    """Non-finite inputs to the dict/deserialization boundary are sanitized.

    A serialized result or trade can carry NaN/inf when it is hand-built,
    produced by a JSON round-trip that preserved non-finite floats, or fed
    from an upstream that did not validate. The deserialization boundary
    must sanitize those to 0.0 so a reconstructed object never carries
    NaN/inf into downstream aggregation, mirroring the live-input
    sanitization in :class:`~quant_trading.risk.manager.RiskManager` and
    :class:`~quant_trading.portfolio.portfolio.Portfolio`.
    """

    def test_trade_from_dict_sanitizes_non_finite_quantity(self) -> None:
        trade = Trade.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": float("nan"),
                "price": 150.0,
                "timestamp": "2024-01-01T00:00:00",
            }
        )
        assert trade.quantity == 0.0

    def test_trade_from_dict_sanitizes_non_finite_price(self) -> None:
        trade = Trade.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 100,
                "price": float("inf"),
                "timestamp": "2024-01-01T00:00:00",
            }
        )
        assert trade.price == 0.0

    def test_trade_from_dict_sanitizes_non_finite_cost_fields(self) -> None:
        trade = Trade.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 100,
                "price": 150.0,
                "timestamp": "2024-01-01T00:00:00",
                "commission": float("nan"),
                "slippage": float("-inf"),
                "realized_pnl": float("nan"),
            }
        )
        assert trade.commission == 0.0
        assert trade.slippage == 0.0
        assert trade.realized_pnl == 0.0

    def test_trade_from_dict_preserves_finite_int_quantity(self) -> None:
        """A finite int quantity must round-trip as an int, not be coerced."""
        trade = Trade.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 100,
                "price": 150.0,
                "timestamp": "2024-01-01T00:00:00",
            }
        )
        assert trade.quantity == 100
        assert isinstance(trade.quantity, int)

    def test_trade_from_dict_sanitizes_unconvertible_quantity(self) -> None:
        """A value that raises on float() conversion is sanitized to 0.0."""
        trade = Trade.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": [],
                "price": 150.0,
                "timestamp": "2024-01-01T00:00:00",
            }
        )
        assert trade.quantity == 0.0

    def test_trade_from_dict_sanitizes_unconvertible_price(self) -> None:
        """A value that raises on float() conversion is sanitized to 0.0."""
        trade = Trade.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 100,
                "price": {},
                "timestamp": "2024-01-01T00:00:00",
            }
        )
        assert trade.price == 0.0

    def test_trade_cost_returns_zero_for_non_finite_quantity(self) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=float("nan"),
            price=150.0,
            timestamp=datetime(2024, 1, 1),
        )
        assert trade.cost == 0.0

    def test_trade_cost_returns_zero_for_non_finite_price(self) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=float("inf"),
            timestamp=datetime(2024, 1, 1),
        )
        assert trade.cost == 0.0

    def test_trade_fee_returns_zero_for_non_finite_inputs(self) -> None:
        trade = Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1),
            commission=float("nan"),
        )
        assert trade.fee == 0.0

    def test_backtest_result_from_dict_sanitizes_non_finite_summary(self) -> None:
        result = BacktestResult.from_dict(
            {
                "initial_capital": float("nan"),
                "final_value": float("inf"),
                "total_return": float("-inf"),
                "total_return_pct": float("nan"),
                "total_costs": float("nan"),
            }
        )
        assert result.initial_capital == 0.0
        assert result.final_value == 0.0
        assert result.total_return == 0.0
        assert result.total_return_pct == 0.0
        assert result.total_costs == 0.0

    def test_backtest_result_from_dict_sanitizes_non_finite_metrics(self) -> None:
        result = BacktestResult.from_dict(
            {
                "initial_capital": 100000.0,
                "final_value": 103000.0,
                "sharpe_ratio": float("nan"),
                "sortino_ratio": float("inf"),
                "volatility": float("-inf"),
                "max_drawdown": float("nan"),
                "win_rate": float("nan"),
                "profit_factor": float("inf"),
            }
        )
        assert result.metrics.sharpe_ratio == 0.0
        assert result.metrics.sortino_ratio == 0.0
        assert result.metrics.volatility == 0.0
        assert result.metrics.max_drawdown == 0.0
        assert result.metrics.win_rate == 0.0
        assert result.metrics.profit_factor == 0.0

    def test_backtest_result_from_dict_round_trip_still_works(self) -> None:
        """A normal round-trip is unaffected by the non-finite sanitization."""
        dates = pd.date_range("2024-01-01", periods=5, freq="D")
        equity = pd.Series([100000.0, 101000.0, 100500.0, 102000.0, 103000.0], index=dates)
        metrics = calculate_backtest_metrics(equity)
        original = BacktestResult(
            equity_curve=equity,
            trades=pd.DataFrame({"symbol": ["AAPL"], "pnl": [100.0]}),
            positions={},
            metrics=metrics,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 1, 5),
            initial_capital=100000.0,
            final_value=103000.0,
            total_return=3000.0,
            total_return_pct=3.0,
            total_costs=12.5,
        )
        reconstructed = BacktestResult.from_dict(original.to_dict())
        assert reconstructed.initial_capital == 100000.0
        assert reconstructed.final_value == 103000.0

    def test_backtest_result_from_dict_sanitizes_unconvertible_summary(self) -> None:
        """A value that raises on float() conversion is sanitized to 0.0."""
        result = BacktestResult.from_dict(
            {
                "initial_capital": [],
                "final_value": {},
                "total_return": object(),
                "total_return_pct": set(),
                "total_costs": lambda x: x,
            }
        )
        assert result.initial_capital == 0.0
        assert result.final_value == 0.0
        assert result.total_return == 0.0
        assert result.total_return_pct == 0.0
        assert result.total_costs == 0.0

    def test_backtest_result_from_dict_sanitizes_unconvertible_metrics(self) -> None:
        """A value that raises on float() conversion is sanitized to 0.0."""
        result = BacktestResult.from_dict(
            {
                "initial_capital": 100000.0,
                "final_value": 103000.0,
                "sharpe_ratio": [],
                "sortino_ratio": {},
                "volatility": object(),
                "max_drawdown": set(),
                "win_rate": lambda x: x,
                "profit_factor": complex(1, 2),
            }
        )
        assert result.metrics.sharpe_ratio == 0.0
        assert result.metrics.sortino_ratio == 0.0
        assert result.metrics.volatility == 0.0
        assert result.metrics.max_drawdown == 0.0
        assert result.metrics.win_rate == 0.0
        assert result.metrics.profit_factor == 0.0


class TestTradeStringPostMutationCoercion:
    """Post-construction mutation of string fields is sanitized.

    ``Trade.to_dict`` passes a ``str`` ``symbol``/``action`` through unchanged
    (no enum validation on ``action``) and serializes every other value as
    the ``from_dict`` default (``""``/``"hold"``). Stored fields are never
    mutated. Numeric fields are out of scope and pass through unchanged.
    """

    BAD_VALUES = (
        123,
        None,
        True,
        False,
        3.14,
        [1],
        {"a": 1},
        Decimal(5),
        b"AAPL",
        np.int64(123),
    )

    @staticmethod
    def _make() -> Trade:
        return Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
            commission=0.001,
            slippage=0.0005,
            realized_pnl=250.0,
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_symbol_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str symbol, without leaking."""
        trade = self._make()
        trade.symbol = bad  # type: ignore[assignment]
        data = trade.to_dict()
        assert data["symbol"] == ""
        assert type(data["symbol"]) is str
        assert data["action"] == "buy"
        assert data["quantity"] == 100
        assert data["price"] == 150.0
        assert data["timestamp"] == "2024-01-01T12:00:00"
        assert data["commission"] == 0.001
        assert data["slippage"] == 0.0005
        assert data["realized_pnl"] == 250.0
        json.dumps(data)
        assert trade.symbol is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_action_serializes_hold(self, bad: object) -> None:
        """To_dict emits "hold" for a non-str action, without leaking."""
        trade = self._make()
        trade.action = bad  # type: ignore[assignment]
        data = trade.to_dict()
        assert data["action"] == "hold"
        assert type(data["action"]) is str
        assert data["symbol"] == "AAPL"
        assert data["quantity"] == 100
        assert data["price"] == 150.0
        assert data["timestamp"] == "2024-01-01T12:00:00"
        json.dumps(data)
        assert trade.action is bad

    def test_to_dict_both_string_fields_unusable_serialize_defaults(self) -> None:
        """Both fields bad at once serialize as ""/"hold", stored untouched."""
        trade = self._make()
        trade.symbol = 123  # type: ignore[assignment]
        trade.action = Decimal(5)  # type: ignore[assignment]
        data = trade.to_dict()
        assert data["symbol"] == ""
        assert data["action"] == "hold"
        assert data["quantity"] == 100
        json.dumps(data)
        assert trade.symbol == 123
        assert isinstance(trade.action, Decimal)

    @pytest.mark.parametrize(
        "mutated_symbol,mutated_action",
        [
            ("MSFT", "sell"),
            ("", "hold"),
            ("AAPL", "bogus"),
            ("AAPL", ""),
            (np.str_("MSFT"), np.str_("sell")),
        ],
    )
    def test_to_dict_string_fields_pass_through(
        self, mutated_symbol: object, mutated_action: object
    ) -> None:
        """Any str symbol/action passes through unchanged (no enum check)."""
        trade = self._make()
        trade.symbol = mutated_symbol  # type: ignore[assignment]
        trade.action = mutated_action  # type: ignore[assignment]
        data = trade.to_dict()
        assert data["symbol"] == mutated_symbol
        assert data["action"] == mutated_action
        assert isinstance(data["symbol"], str)
        assert isinstance(data["action"], str)
        json.dumps(data)
        assert trade.symbol is mutated_symbol
        assert trade.action is mutated_action

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed trade serializes exactly as before."""
        trade = self._make()
        data = trade.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 100,
            "price": 150.0,
            "timestamp": "2024-01-01T12:00:00",
            "commission": 0.001,
            "slippage": 0.0005,
            "realized_pnl": 250.0,
        }
        json.dumps(data)
        restored = Trade.from_dict(trade.to_dict())
        assert restored == trade

    def test_round_trip_after_bad_string_mutation(self) -> None:
        """Bad-mutated string fields round-trip as ""/"hold"."""
        trade = self._make()
        trade.symbol = Decimal(5)  # type: ignore[assignment]
        trade.action = [1]  # type: ignore[assignment]
        restored = Trade.from_dict(json.loads(json.dumps(trade.to_dict())))
        assert restored.symbol == ""
        assert restored.action == "hold"
        assert restored.quantity == 100
        assert restored.price == 150.0
        assert restored.timestamp == datetime(2024, 1, 1, 12, 0, 0)


class TestTradeTimestampPostMutationCoercion:
    """Post-construction mutation of ``timestamp`` is sanitized at ``to_dict``.

    ``_iso`` (used by ``Trade.to_dict``) serializes a ``datetime`` (including
    ``pd.Timestamp``, a ``datetime`` subclass) with a working ``isoformat``
    as its ISO string and ``None`` as ``None``, as before; every other value
    serializes as ``None`` — including a ``str`` (strings are never parsed
    at serialization time, even though ``from_dict`` parses them), a plain
    ``date``/``time``, and a non-``datetime`` object that merely has an
    ``isoformat`` method. Stored fields are never mutated, and ``from_dict``
    maps the ``None`` back to the epoch ``datetime(1970, 1, 1)``.
    """

    BAD_VALUES = (
        "2024-01-01T12:00:00",
        Decimal(5),
        123,
        1.5,
        True,
        False,
        np.int64(123),
        [1],
        {"iso": "2024-01-01T12:00:00"},
        date(2024, 1, 1),
        time(12, 0, 0),
    )

    GOOD_VALUES = (
        (datetime(2024, 1, 1, 12, 0, 0), "2024-01-01T12:00:00"),
        (pd.Timestamp("2024-01-01 12:00:00"), "2024-01-01T12:00:00"),
        (
            datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
            "2024-01-01T12:00:00+00:00",
        ),
    )

    @staticmethod
    def _make() -> Trade:
        return Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
            commission=0.001,
            slippage=0.0005,
            realized_pnl=250.0,
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_iso_unusable_value_serializes_none(self, bad: object) -> None:
        """_iso emits None for a non-datetime value, without leaking."""
        assert _iso(bad) is None  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_timestamp_serializes_none(self, bad: object) -> None:
        """To_dict emits None for a non-datetime timestamp, no leak."""
        trade = self._make()
        trade.timestamp = bad  # type: ignore[assignment]
        data = trade.to_dict()
        assert data["timestamp"] is None
        assert data["symbol"] == "AAPL"
        assert data["action"] == "buy"
        assert data["quantity"] == 100
        assert data["price"] == 150.0
        assert data["commission"] == 0.001
        assert data["slippage"] == 0.0005
        assert data["realized_pnl"] == 250.0
        json.dumps(data)
        assert trade.timestamp is bad
        assert Trade.from_dict(data).timestamp == datetime(1970, 1, 1)

    @pytest.mark.parametrize("mutated,expected", GOOD_VALUES)
    def test_iso_good_datetime_serializes_iso(self, mutated: object, expected: str) -> None:
        """_iso emits the ISO string for a real datetime, as before."""
        assert _iso(mutated) == expected  # type: ignore[arg-type]

    @pytest.mark.parametrize("mutated,expected", GOOD_VALUES)
    def test_to_dict_good_timestamp_serializes_iso(self, mutated: object, expected: str) -> None:
        """A mutated real datetime timestamp serializes as ISO, as before."""
        trade = self._make()
        trade.timestamp = mutated  # type: ignore[assignment]
        assert trade.to_dict()["timestamp"] == expected
        json.dumps(trade.to_dict())
        assert trade.timestamp is mutated

    def test_iso_none_stays_none(self) -> None:
        """_iso(None) is None, as before."""
        assert _iso(None) is None

    def test_to_dict_none_timestamp_stays_none(self) -> None:
        """A mutated-to-None timestamp serializes as None, no leak."""
        trade = self._make()
        trade.timestamp = None  # type: ignore[assignment]
        data = trade.to_dict()
        assert data["timestamp"] is None
        json.dumps(data)
        assert trade.timestamp is None
        assert Trade.from_dict(data).timestamp == datetime(1970, 1, 1)

    def test_to_dict_mutated_string_is_not_parsed(self) -> None:
        """A mutated str serializes as None even though from_dict parses strs."""
        mutated = "2024-01-01T12:00:00"
        trade = self._make()
        trade.timestamp = mutated  # type: ignore[assignment]
        assert trade.to_dict()["timestamp"] is None
        assert trade.timestamp is mutated
        # from_dict's string parsing is unchanged.
        assert Trade.from_dict({"timestamp": mutated}).timestamp == datetime(2024, 1, 1, 12, 0, 0)

    def test_to_dict_non_datetime_with_isoformat_serializes_none(self) -> None:
        """A duck-typed isoformat() on a non-datetime does not serialize."""

        class FakeDatetime:
            def isoformat(self) -> str:
                return "2024-01-01T12:00:00"

        mutated = FakeDatetime()
        assert _iso(mutated) is None  # type: ignore[arg-type]
        trade = self._make()
        trade.timestamp = mutated  # type: ignore[assignment]
        assert trade.to_dict()["timestamp"] is None
        json.dumps(trade.to_dict())
        assert trade.timestamp is mutated

    def test_to_dict_broken_isoformat_serializes_none(self) -> None:
        """A datetime whose isoformat() fails serializes as None, no leak."""

        class BrokenTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> str:
                raise RuntimeError("boom")

        mutated = BrokenTimestamp(2024, 1, 1, 12, 0, 0)
        assert _iso(mutated) is None
        trade = self._make()
        trade.timestamp = mutated
        assert trade.to_dict()["timestamp"] is None
        json.dumps(trade.to_dict())
        assert trade.timestamp is mutated

    @pytest.mark.parametrize("returned", [123, Decimal(5), None, b"2024-01-01"])
    def test_to_dict_non_str_isoformat_result_serializes_none(self, returned: object) -> None:
        """A datetime whose isoformat() returns a non-str serializes as None."""

        class WeirdTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> object:  # type: ignore[override]
                return returned

        mutated = WeirdTimestamp(2024, 1, 1, 12, 0, 0)
        assert _iso(mutated) is None
        trade = self._make()
        trade.timestamp = mutated
        assert trade.to_dict()["timestamp"] is None
        json.dumps(trade.to_dict())
        assert trade.timestamp is mutated

    def test_constructed_state_serializes_unchanged(self) -> None:
        """Plain constructed state produces exactly the pre-fix dict."""
        trade = self._make()
        assert trade.to_dict() == {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 100,
            "price": 150.0,
            "timestamp": "2024-01-01T12:00:00",
            "commission": 0.001,
            "slippage": 0.0005,
            "realized_pnl": 250.0,
        }
        json.dumps(trade.to_dict())

    def test_constructed_round_trip_unchanged(self) -> None:
        """from_dict(to_dict()) restores the constructed trade."""
        trade = self._make()
        restored = Trade.from_dict(trade.to_dict())
        assert restored == trade
        assert restored.timestamp == datetime(2024, 1, 1, 12, 0, 0)


class TestTradeNumericPostMutationCoercion:
    """Post-construction mutation of numeric fields is sanitized at ``to_dict``.

    ``Trade.to_dict`` serializes ``quantity``/``price``/``commission``/
    ``slippage``/``realized_pnl`` through ``_coerce_finite_float``: a finite
    non-bool ``Real`` (incl. int/``np.float64``/``np.int64``/``Fraction``)
    becomes a plain ``float`` equal to the mutated value (finite negatives
    preserved exactly; no ``>= 0`` gate on any field), while an unusable
    value (bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list,
    non-finite, oversized) serializes as plain ``0.0`` — the
    ``Trade.from_dict`` ``_finite`` default. Stored fields are never
    mutated and ``json.dumps`` always works. Constructed values serialize
    as before by equality (constructed ``quantity=100`` int becomes plain
    ``100.0``). String/timestamp gating is out of scope here and unchanged.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "100",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    NUMERIC_FIELDS = ("quantity", "price", "commission", "slippage", "realized_pnl")
    FINITE_VALUES = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
    )

    @staticmethod
    def _make() -> Trade:
        return Trade(
            symbol="AAPL",
            action="buy",
            quantity=100,
            price=150.0,
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
            commission=0.001,
            slippage=0.0005,
            realized_pnl=250.0,
        )

    @staticmethod
    def _expected(field: str) -> dict[str, object]:
        expected: dict[str, object] = {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 100.0,
            "price": 150.0,
            "timestamp": "2024-01-01T12:00:00",
            "commission": 0.001,
            "slippage": 0.0005,
            "realized_pnl": 250.0,
        }
        expected[field] = 0.0
        return expected

    @pytest.mark.parametrize("field", NUMERIC_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_numeric_serializes_zero(self, field: str, bad: object) -> None:
        """To_dict emits plain 0.0 for an unusable mutated numeric field."""
        trade = self._make()
        setattr(trade, field, bad)
        data = trade.to_dict()
        assert getattr(trade, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        for numeric_field in self.NUMERIC_FIELDS:
            assert type(data[numeric_field]) is float
        assert data == self._expected(field)
        json.dumps(data)

    @pytest.mark.parametrize("field", NUMERIC_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_to_dict_finite_numeric_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated numeric serializes as a plain float of equal value."""
        trade = self._make()
        setattr(trade, field, mutated)
        data = trade.to_dict()
        assert getattr(trade, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        json.dumps(data)

    def test_to_dict_negative_realized_pnl_preserved(self) -> None:
        """A finite negative realized_pnl passes through exactly (no >= 0 gate)."""
        trade = self._make()
        trade.realized_pnl = -100.0
        data = trade.to_dict()
        assert data["realized_pnl"] == -100.0
        assert type(data["realized_pnl"]) is float
        json.dumps(data)
        assert Trade.from_dict(data).realized_pnl == -100.0

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed trade serializes exactly as before by equality."""
        trade = self._make()
        data = trade.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 100,
            "price": 150.0,
            "timestamp": "2024-01-01T12:00:00",
            "commission": 0.001,
            "slippage": 0.0005,
            "realized_pnl": 250.0,
        }
        assert type(data["quantity"]) is float
        json.dumps(data)
        restored = Trade.from_dict(trade.to_dict())
        assert restored == trade

    def test_round_trip_after_bad_numeric_mutation(self) -> None:
        """Bad-mutated numeric fields round-trip as 0.0, strings/timestamp intact."""
        trade = self._make()
        for field in self.NUMERIC_FIELDS:
            setattr(trade, field, Decimal(5))
        data = trade.to_dict()
        for numeric_field in self.NUMERIC_FIELDS:
            assert data[numeric_field] == 0.0
            assert type(data[numeric_field]) is float
        json.dumps(data)
        restored = Trade.from_dict(json.loads(json.dumps(data)))
        assert restored.symbol == "AAPL"
        assert restored.action == "buy"
        assert restored.timestamp == datetime(2024, 1, 1, 12, 0, 0)
        for numeric_field in self.NUMERIC_FIELDS:
            assert getattr(restored, numeric_field) == 0.0


class TestBacktestResultToDictPostMutationCoercion:
    """Post-construction mutation of ``BacktestResult`` fields is sanitized.

    ``BacktestResult.to_dict`` gates every field it reads (the optional
    ``regime_analysis``/``monte_carlo``/``trade_analysis``/
    ``risk_attribution`` loop is out of scope here): ``start_date``/
    ``end_date`` serialize through ``_iso`` (``from_dict`` maps the
    resulting ``None`` back to the epoch ``datetime(1970, 1, 1)``, so bad
    dates stabilize on the epoch after one round-trip while good dates
    round-trip exactly); the direct numerics and the metrics-derived
    floats serialize through ``_coerce_finite_float`` (finite non-bool
    ``Real`` -> plain ``float`` equal value, finite negatives/out-of-range
    preserved exactly; unusable -> plain ``0.0``, the ``from_dict``
    ``_finite`` default); ``total_trades`` (from ``metrics.num_trades``)
    uses a plain-``int`` preserving gate (finite non-bool integral incl.
    integral floats/``Fraction``/``np.int64`` -> plain ``int`` equal value;
    unusable/non-integral/oversized -> plain ``0``); ``unrealized_pnl`` is
    read from ``metrics`` directly through the float gate rather than via
    the ``unrealized_pnl`` property; ``portfolio_violations`` keeps only
    the ``str`` items of a ``list`` (every non-``list`` -> ``[]``). A
    missing attribute now reads as the ``0.0``/``0`` fallback instead of
    ``None`` (constructed metrics carry every field, so constructed output
    is unchanged). Stored fields are never mutated and ``json.dumps``
    always works.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "100",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    DIRECT_FIELDS = (
        "initial_capital",
        "final_value",
        "total_return",
        "total_return_pct",
        "total_costs",
    )
    METRIC_FIELDS = (
        "total_pnl",
        "unrealized_pnl",
        "win_rate",
        "profit_factor",
        "sharpe_ratio",
        "sortino_ratio",
        "calmar_ratio",
        "max_drawdown",
        "max_drawdown_pct",
        "volatility",
        "annual_return",
    )
    FINITE_VALUES = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
    )
    BAD_INT_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "5",
        None,
        [1],
        5.5,
        -2.5,
        Fraction(11, 2),
        np.float64(5.5),
        float("nan"),
        float("inf"),
    )
    GOOD_INT_VALUES = (
        (5, 5),
        (0, 0),
        (np.int64(7), 7),
        (np.int32(3), 3),
        (np.uint64(9), 9),
        (5.0, 5),
        (np.float64(5.0), 5),
        (Fraction(5, 1), 5),
        (-3, -3),
    )
    BAD_DATE_VALUES = (
        "2024-01-01T12:00:00",
        Decimal(5),
        123,
        1.5,
        True,
        False,
        np.int64(123),
        [1],
        {"iso": "2024-01-01T12:00:00"},
        date(2024, 1, 1),
        time(12, 0, 0),
        None,
    )
    GOOD_DATE_VALUES = (
        (datetime(2024, 1, 1, 12, 0, 0), "2024-01-01T12:00:00"),
        (pd.Timestamp("2024-01-01 12:00:00"), "2024-01-01T12:00:00"),
        (
            datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
            "2024-01-01T12:00:00+00:00",
        ),
    )
    EXPECTED: ClassVar[dict[str, object]] = {
        "start_date": "1970-01-01T00:00:00",
        "end_date": "1970-01-01T00:00:00",
        "initial_capital": 0.0,
        "final_value": 0.0,
        "total_return": 0.0,
        "total_return_pct": 0.0,
        "total_costs": 0.0,
        "total_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "total_trades": 0,
        "win_rate": 0.0,
        "profit_factor": 0.0,
        "sharpe_ratio": 0.0,
        "sortino_ratio": 0.0,
        "calmar_ratio": 0.0,
        "max_drawdown": 0.0,
        "max_drawdown_pct": 0.0,
        "volatility": 0.0,
        "annual_return": 0.0,
        "portfolio_violations": [],
    }

    @staticmethod
    def _make() -> BacktestResult:
        return BacktestResult.from_dict({})

    def _expected(self) -> dict[str, object]:
        expected = dict(self.EXPECTED)
        expected["portfolio_violations"] = []
        return expected

    @pytest.mark.parametrize("field", DIRECT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_direct_numeric_unusable_serializes_zero(self, field: str, bad: object) -> None:
        """To_dict emits plain 0.0 for an unusable mutated direct numeric."""
        result = self._make()
        setattr(result, field, bad)
        data = result.to_dict()
        assert getattr(result, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        assert data == self._expected()
        json.dumps(data)

    @pytest.mark.parametrize("field", METRIC_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_metrics_numeric_unusable_serializes_zero(self, field: str, bad: object) -> None:
        """To_dict emits plain 0.0 for an unusable mutated metrics float."""
        result = self._make()
        setattr(result.metrics, field, bad)
        data = result.to_dict()
        assert getattr(result.metrics, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        for numeric_field in (*self.DIRECT_FIELDS, *self.METRIC_FIELDS):
            assert type(data[numeric_field]) is float
        assert type(data["total_trades"]) is int
        assert data == self._expected()
        json.dumps(data)

    @pytest.mark.parametrize("field", DIRECT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_direct_numeric_finite_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated direct numeric serializes as a plain float."""
        result = self._make()
        setattr(result, field, mutated)
        data = result.to_dict()
        assert getattr(result, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        json.dumps(data)

    @pytest.mark.parametrize("field", METRIC_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_metrics_numeric_finite_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated metrics numeric serializes as a plain float."""
        result = self._make()
        setattr(result.metrics, field, mutated)
        data = result.to_dict()
        assert getattr(result.metrics, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        json.dumps(data)

    def test_negative_finite_values_preserved(self) -> None:
        """Finite negatives pass through exactly (no >= 0/range gate here)."""
        result = self._make()
        result.total_return = -100.0
        result.metrics.total_pnl = -100.0
        result.metrics.profit_factor = -1.0
        data = result.to_dict()
        assert data["total_return"] == -100.0
        assert data["total_pnl"] == -100.0
        assert data["profit_factor"] == -1.0
        for field in ("total_return", "total_pnl", "profit_factor"):
            assert type(data[field]) is float
        json.dumps(data)
        restored = BacktestResult.from_dict(
            {k: v for k, v in data.items() if k not in ("profit_factor",)}
        )
        assert restored.total_return == -100.0
        assert restored.metrics.total_pnl == -100.0

    @pytest.mark.parametrize("bad", BAD_INT_VALUES)
    def test_total_trades_unusable_serializes_zero_int(self, bad: object) -> None:
        """To_dict emits plain int 0 for an unusable/non-integral count."""
        result = self._make()
        result.metrics.num_trades = bad  # type: ignore[assignment]
        data = result.to_dict()
        assert result.metrics.num_trades is bad
        assert data["total_trades"] == 0
        assert type(data["total_trades"]) is int
        assert data == self._expected()
        json.dumps(data)

    @pytest.mark.parametrize("mutated,expected_value", GOOD_INT_VALUES)
    def test_total_trades_integral_serializes_plain_int(
        self, mutated: object, expected_value: int
    ) -> None:
        """A finite integral count serializes as a plain int of equal value."""
        result = self._make()
        result.metrics.num_trades = mutated  # type: ignore[assignment]
        data = result.to_dict()
        assert result.metrics.num_trades is mutated
        assert data["total_trades"] == expected_value
        assert type(data["total_trades"]) is int
        json.dumps(data)

    @pytest.mark.parametrize("field", ("start_date", "end_date"))
    @pytest.mark.parametrize("bad", BAD_DATE_VALUES)
    def test_date_unusable_serializes_none(self, field: str, bad: object) -> None:
        """To_dict emits None for a non-datetime date, strings never parsed."""
        result = self._make()
        setattr(result, field, bad)
        data = result.to_dict()
        assert getattr(result, field) is bad
        assert data[field] is None
        other = "end_date" if field == "start_date" else "start_date"
        assert data[other] == "1970-01-01T00:00:00"
        json.dumps(data)
        restored = BacktestResult.from_dict(data)
        assert getattr(restored, field) == datetime(1970, 1, 1)
        assert restored.to_dict()[field] == "1970-01-01T00:00:00"

    @pytest.mark.parametrize("field", ("start_date", "end_date"))
    @pytest.mark.parametrize("mutated,expected", GOOD_DATE_VALUES)
    def test_date_good_datetime_serializes_iso(
        self, field: str, mutated: object, expected: str
    ) -> None:
        """A real datetime (incl. pd.Timestamp/tz-aware) serializes as ISO."""
        result = self._make()
        setattr(result, field, mutated)
        data = result.to_dict()
        assert data[field] == expected
        assert getattr(result, field) is mutated
        json.dumps(data)
        restored = BacktestResult.from_dict(data)
        assert restored.to_dict() == data

    @pytest.mark.parametrize(
        "bad",
        [
            123,
            None,
            True,
            float("nan"),
            Decimal(5),
            "x",
            ("a", "b"),
            {"a": 1},
        ],
    )
    def test_portfolio_violations_non_list_serializes_empty(self, bad: object) -> None:
        """A non-list violations container (incl. tuple/str) serializes as []."""
        result = self._make()
        result.portfolio_violations = bad  # type: ignore[assignment]
        data = result.to_dict()
        assert result.portfolio_violations is bad
        assert data["portfolio_violations"] == []
        assert data == self._expected()
        json.dumps(data)

    def test_portfolio_violations_mixed_list_keeps_only_strings(self) -> None:
        """A list keeps only its str items; the stored list is not mutated."""
        result = self._make()
        stored: list[object] = ["a", 123, None, np.str_("b"), Decimal(5), b"x"]
        result.portfolio_violations = stored  # type: ignore[assignment]
        data = result.to_dict()
        assert data["portfolio_violations"] == ["a", "b"]
        assert result.portfolio_violations is stored
        assert stored == ["a", 123, None, np.str_("b"), Decimal(5), b"x"]
        assert data["portfolio_violations"] is not stored
        json.dumps(data)

    def test_metrics_none_serializes_zero_fields(self) -> None:
        """Mutated ``metrics=None`` reads every metrics field as 0.0/0."""
        result = self._make()
        result.metrics = None  # type: ignore[assignment]
        data = result.to_dict()
        assert result.metrics is None
        assert data == self._expected()
        for field in self.METRIC_FIELDS:
            assert type(data[field]) is float
        assert type(data["total_trades"]) is int
        json.dumps(data)
        assert BacktestResult.from_dict(data).to_dict() == data

    def test_metrics_missing_attributes_serialize_zero(self) -> None:
        """A metrics object lacking fields reads missing ones as 0.0/0."""
        result = self._make()
        result.metrics = SimpleNamespace(total_pnl=1.5, num_trades=4)  # type: ignore[assignment]
        data = result.to_dict()
        assert data["total_pnl"] == 1.5
        assert data["total_trades"] == 4
        assert type(data["total_trades"]) is int
        for field in self.METRIC_FIELDS:
            if field != "total_pnl":
                assert data[field] == 0.0
                assert type(data[field]) is float
        json.dumps(data)
        assert BacktestResult.from_dict(data).to_dict() == data

    def test_unrealized_pnl_read_directly_not_via_property(self) -> None:
        """``unrealized_pnl`` is gated from ``metrics`` directly (no leak)."""
        result = self._make()
        result.metrics.unrealized_pnl = "100"  # type: ignore[assignment]
        data = result.to_dict()
        assert data["unrealized_pnl"] == 0.0
        assert type(data["unrealized_pnl"]) is float
        assert result.metrics.unrealized_pnl == "100"
        json.dumps(data)
        result.metrics.unrealized_pnl = 250.0
        assert result.to_dict()["unrealized_pnl"] == 250.0
        assert result.unrealized_pnl == 250.0

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly built result serializes exactly as before, by equality."""
        result = self._make()
        result.start_date = datetime(2024, 1, 1, 9, 30, 0)
        result.end_date = datetime(2024, 12, 31, 16, 0, 0)
        result.initial_capital = 100000.0
        result.final_value = 110000.0
        result.total_return = 10000.0
        result.total_return_pct = 10.0
        result.total_costs = 123.5
        result.portfolio_violations = ["margin warning"]
        result.metrics.total_pnl = 10000.0
        result.metrics.unrealized_pnl = 250.0
        result.metrics.num_trades = 12
        result.metrics.win_rate = 0.6
        result.metrics.profit_factor = 1.5
        result.metrics.sharpe_ratio = 1.2
        result.metrics.sortino_ratio = 1.8
        result.metrics.calmar_ratio = 0.9
        result.metrics.max_drawdown = -500.0
        result.metrics.max_drawdown_pct = -5.0
        result.metrics.volatility = 15.0
        result.metrics.annual_return = 10.0
        data = result.to_dict()
        assert data == {
            "start_date": "2024-01-01T09:30:00",
            "end_date": "2024-12-31T16:00:00",
            "initial_capital": 100000.0,
            "final_value": 110000.0,
            "total_return": 10000.0,
            "total_return_pct": 10.0,
            "total_costs": 123.5,
            "total_pnl": 10000.0,
            "unrealized_pnl": 250.0,
            "total_trades": 12,
            "win_rate": 0.6,
            "profit_factor": 1.5,
            "sharpe_ratio": 1.2,
            "sortino_ratio": 1.8,
            "calmar_ratio": 0.9,
            "max_drawdown": -500.0,
            "max_drawdown_pct": -5.0,
            "volatility": 15.0,
            "annual_return": 10.0,
            "portfolio_violations": ["margin warning"],
        }
        assert type(data["total_trades"]) is int
        for field in (*self.DIRECT_FIELDS, *self.METRIC_FIELDS):
            assert type(data[field]) is float
        json.dumps(data)
        assert BacktestResult.from_dict(data).to_dict() == data

    def test_default_constructed_state_unchanged(self) -> None:
        """``from_dict({})`` output is byte-identical except pinned types."""
        result = self._make()
        data = result.to_dict()
        assert data == self._expected()
        assert type(data["total_trades"]) is int
        for field in (*self.DIRECT_FIELDS, *self.METRIC_FIELDS):
            assert type(data[field]) is float
        json.dumps(data)
        assert BacktestResult.from_dict(data).to_dict() == data

    def test_round_trip_after_all_bad_mutation(self) -> None:
        """Bad-mutated fields round-trip to defaults, stabilizing on cycle 2."""
        result = self._make()
        for field in self.DIRECT_FIELDS:
            setattr(result, field, Decimal(5))
        for field in self.METRIC_FIELDS:
            setattr(result.metrics, field, Decimal(5))
        result.metrics.num_trades = Decimal(5)  # type: ignore[assignment]
        result.start_date = "2024-01-01T12:00:00"  # type: ignore[assignment]
        result.end_date = 123  # type: ignore[assignment]
        result.portfolio_violations = 123  # type: ignore[assignment]
        data = result.to_dict()
        expected = self._expected()
        expected["start_date"] = None
        expected["end_date"] = None
        assert data == expected
        json.dumps(data)
        restored = BacktestResult.from_dict(data)
        assert restored.start_date == datetime(1970, 1, 1)
        assert restored.end_date == datetime(1970, 1, 1)
        assert restored.to_dict() == self._expected()
        assert BacktestResult.from_dict(restored.to_dict()).to_dict() == restored.to_dict()


class TestBacktestResultOptionalAnalysisCoercion:
    """The optional-analysis loop in ``BacktestResult.to_dict`` is gated.

    ``regime_analysis``/``monte_carlo``/``trade_analysis``/
    ``risk_attribution`` are present in the output only when the stored
    value (or its callable ``to_dict()`` result) is a mapping, sanitized
    by a generic recursive sanitizer that preserves ``None``/``str``/
    plain ``int``/plain ``bool``/finite plain ``float`` exactly (nested
    analysis dicts carry counts such as ``window``/``total_trades``, so
    ints stay ints here, unlike the rebalancer history sanitizer),
    recurses into mappings (non-``str`` keys via ``str(k)``) and
    lists/tuples, maps unusable numerics (non-finite/oversized) to
    ``0.0``, everything else (``Decimal``/bytes/sets/datetimes/objects)
    to ``None``, and cycles to ``None`` at the revisit. A ``to_dict``
    that raises, a non-callable ``to_dict``, a non-mapping result, and
    any non-mapping raw value omit the field entirely (the ``None``
    default), which round-trips idempotently. Stored fields are never
    mutated and ``json.dumps`` always works. Raw/fake mappings stabilize
    on the second cycle (``from_dict`` rebuilds real objects), as before.
    """

    OPTIONAL_FIELDS = (
        "regime_analysis",
        "monte_carlo",
        "trade_analysis",
        "risk_attribution",
    )
    NON_MAPPING_VALUES = (
        Decimal(5),
        123,
        1.5,
        "x",
        True,
        float("nan"),
        b"x",
        {1},
        [{"a": 1}],
        ({"a": 1},),
    )

    @staticmethod
    def _make() -> BacktestResult:
        return BacktestResult.from_dict({})

    @staticmethod
    def _base() -> dict[str, Any]:
        return BacktestResult.from_dict({}).to_dict()

    @pytest.mark.parametrize("field", OPTIONAL_FIELDS)
    @pytest.mark.parametrize("bad", NON_MAPPING_VALUES)
    def test_non_mapping_raw_value_omitted(self, field: str, bad: object) -> None:
        """A mutated non-mapping optional value serializes as absent."""
        result = self._make()
        setattr(result, field, bad)
        data = result.to_dict()
        assert getattr(result, field) is bad
        assert field not in data
        assert data == self._base()
        json.dumps(data)

    def test_bare_object_raw_value_omitted(self) -> None:
        """A bare ``object()`` optional value is omitted, not raw."""
        sentinel = object()
        result = self._make()
        result.regime_analysis = sentinel  # type: ignore[assignment]
        data = result.to_dict()
        assert result.regime_analysis is sentinel
        assert "regime_analysis" not in data
        assert data == self._base()
        json.dumps(data)

    @pytest.mark.parametrize("field", OPTIONAL_FIELDS)
    def test_raising_to_dict_omitted(self, field: str) -> None:
        """A ``to_dict()`` that raises omits the field instead of leaking."""

        class BadAnalysis:
            def to_dict(self) -> dict[str, Any]:
                raise RuntimeError("boom")

        bad = BadAnalysis()
        result = self._make()
        setattr(result, field, bad)
        data = result.to_dict()
        assert getattr(result, field) is bad
        assert field not in data
        assert data == self._base()
        json.dumps(data)

    @pytest.mark.parametrize("field", OPTIONAL_FIELDS)
    def test_non_callable_to_dict_omitted(self, field: str) -> None:
        """A non-callable ``to_dict`` attribute omits the field."""

        class NonCallableAnalysis:
            to_dict = 123

        bad = NonCallableAnalysis()
        result = self._make()
        setattr(result, field, bad)
        data = result.to_dict()
        assert getattr(result, field) is bad
        assert field not in data
        json.dumps(data)

    @pytest.mark.parametrize("field", OPTIONAL_FIELDS)
    @pytest.mark.parametrize(
        "returned",
        (Decimal(5), [{"a": 1}], "x", 123, None, True),
    )
    def test_non_mapping_to_dict_result_omitted(self, field: str, returned: object) -> None:
        """A ``to_dict()`` returning a non-mapping omits the field."""

        class WeirdAnalysis:
            def to_dict(self) -> object:
                return returned

        result = self._make()
        setattr(result, field, WeirdAnalysis())
        data = result.to_dict()
        assert field not in data
        assert data == self._base()
        json.dumps(data)

    @pytest.mark.parametrize("field", OPTIONAL_FIELDS)
    def test_mapping_with_bad_leaves_sanitized(self, field: str) -> None:
        """A mapping result is recursively sanitized, ints preserved."""

        class MixedAnalysis:
            def to_dict(self) -> dict[str, Any]:
                return {
                    "bad_decimal": Decimal(5),
                    "bad_object": object(),
                    "bad_bytes": b"x",
                    "bad_set": {1},
                    "bad_datetime": datetime(2024, 1, 1),
                    "non_finite": float("nan"),
                    "oversized_fraction": Fraction(10**400, 1),
                    "count": 5,
                    "np_count": np.int64(7),
                    "ratio": Fraction(3, 2),
                    "flag": True,
                    "np_flag": np.bool_(True),
                    "nothing": None,
                    "label": "bull",
                    "pair": (1, "a"),
                    "nested": {"amount": Decimal(5), "n": 2},
                }

        result = self._make()
        analysis = MixedAnalysis()
        setattr(result, field, analysis)
        data = result.to_dict()
        assert getattr(result, field) is analysis
        assert data[field] == {
            "bad_decimal": None,
            "bad_object": None,
            "bad_bytes": None,
            "bad_set": None,
            "bad_datetime": None,
            "non_finite": 0.0,
            "oversized_fraction": 0.0,
            "count": 5,
            "np_count": 7,
            "ratio": 1.5,
            "flag": True,
            "np_flag": True,
            "nothing": None,
            "label": "bull",
            "pair": [1, "a"],
            "nested": {"amount": None, "n": 2},
        }
        assert type(data[field]["count"]) is int
        assert type(data[field]["np_count"]) is int
        assert type(data[field]["ratio"]) is float
        assert type(data[field]["flag"]) is bool
        json.dumps(data)

    @pytest.mark.parametrize("field", OPTIONAL_FIELDS)
    def test_raw_mapping_sanitized_stored_unchanged(self, field: str) -> None:
        """A raw mapping value is sanitized into a copy; stored is intact."""
        raw = {"summary": "mocked", "bad": Decimal(5), "n": 2}
        result = self._make()
        setattr(result, field, raw)
        data = result.to_dict()
        assert getattr(result, field) is raw
        assert raw == {"summary": "mocked", "bad": Decimal(5), "n": 2}
        assert data[field] == {"summary": "mocked", "bad": None, "n": 2}
        assert data[field] is not raw
        assert type(data[field]["n"]) is int
        json.dumps(data)

    def test_non_str_keys_and_collision(self) -> None:
        """Non-``str`` mapping keys serialize via ``str(k)``, last-wins."""
        result = self._make()
        result.monte_carlo = {123: 0.5, "123": 0.6, True: 1}  # type: ignore[assignment]
        data = result.to_dict()
        assert data["monte_carlo"] == {"123": 0.6, "True": 1}
        json.dumps(data)

    def test_cycle_sanitized_to_none_at_revisit(self) -> None:
        """A self-referential raw mapping breaks the cycle with ``None``."""
        raw: dict[str, Any] = {"name": "loop"}
        raw["self"] = raw
        result = self._make()
        result.regime_analysis = raw  # type: ignore[assignment]
        data = result.to_dict()
        assert data["regime_analysis"] == {"name": "loop", "self": None}
        json.dumps(data)

    def test_shared_submapping_serializes_fully_twice(self) -> None:
        """Shared (non-cyclic) submappings are not mistaken for cycles."""
        shared = {"n": 1}
        result = self._make()
        result.trade_analysis = {"a": shared, "b": shared}  # type: ignore[assignment]
        data = result.to_dict()
        assert data["trade_analysis"] == {"a": {"n": 1}, "b": {"n": 1}}
        json.dumps(data)

    def test_none_and_deleted_attribute_omitted(self) -> None:
        """``None`` and a deleted optional attribute stay absent."""
        result = self._make()
        result.regime_analysis = None
        del result.monte_carlo
        data = result.to_dict()
        assert "regime_analysis" not in data
        assert "monte_carlo" not in data
        assert data == self._base()
        json.dumps(data)

    def test_real_analysis_objects_unchanged_and_round_trip(self) -> None:
        """Constructed analysis objects serialize exactly and round-trip."""
        from quant_trading.backtest.analysis import BacktestRegimeAnalysis
        from quant_trading.backtest.trade_analysis import TradeAnalysis
        from quant_trading.monte_carlo.simulator import MonteCarloResult
        from quant_trading.risk.manager import RiskAttribution

        result = self._make()
        result.regime_analysis = BacktestRegimeAnalysis.from_dict({})
        result.monte_carlo = MonteCarloResult.from_dict({})
        result.trade_analysis = TradeAnalysis.from_dict({})
        result.risk_attribution = RiskAttribution.from_dict({})
        data = result.to_dict()
        assert data["regime_analysis"] == result.regime_analysis.to_dict()
        assert data["monte_carlo"] == result.monte_carlo.to_dict()
        assert data["trade_analysis"] == result.trade_analysis.to_dict()
        assert data["risk_attribution"] == result.risk_attribution.to_dict()
        assert type(data["regime_analysis"]["window"]) is int
        assert type(data["trade_analysis"]["total_trades"]) is int
        json.dumps(data)
        assert BacktestResult.from_dict(data).to_dict() == data

    def test_mutated_real_objects_sanitized_or_omitted(self) -> None:
        """Mutated real analyses sanitize at their own ``to_dict`` boundary.

        The nested classes gate their own fields (94th-session series), so a
        mutated real object no longer raises inside ``to_dict``: a bad
        ``regime.result``/``monte_carlo.simulations`` serializes as the
        defaults and the field is emitted (not omitted), and bad leaves in
        trade/attribution serialize as ``0``/``0.0`` rather than ``None``
        (the generic ``_safe`` mapping used for raw mappings still maps
        bad leaves to ``None`` --- see the raw-mapping test below).
        """
        from quant_trading.backtest.analysis import BacktestRegimeAnalysis
        from quant_trading.backtest.trade_analysis import TradeAnalysis
        from quant_trading.monte_carlo.simulator import MonteCarloResult
        from quant_trading.risk.manager import RiskAttribution

        result = self._make()
        regime = BacktestRegimeAnalysis.from_dict({})
        regime.result = Decimal(5)  # type: ignore[assignment]
        monte_carlo = MonteCarloResult.from_dict({})
        monte_carlo.simulations = Decimal(5)  # type: ignore[assignment]
        trade = TradeAnalysis.from_dict({})
        trade.total_trades = Decimal(5)  # type: ignore[assignment]
        attribution = RiskAttribution.from_dict({})
        attribution.confidence = Decimal(5)  # type: ignore[assignment]
        result.regime_analysis = regime
        result.monte_carlo = monte_carlo
        result.trade_analysis = trade
        result.risk_attribution = attribution
        data = result.to_dict()
        assert data["regime_analysis"] == {
            "window": 20,
            "vol_threshold": 0.0,
            "return_threshold": 0.0,
            "periods_per_year": 252,
            "current_regime": "unknown",
            "total_volatility": 0.0,
            "total_return_pct": 0.0,
            "segments": [],
        }
        assert data["monte_carlo"]["simulations"] == []
        assert data["monte_carlo"]["n_simulations"] == 0
        assert data["monte_carlo"]["confidence_level"] == 0.95
        assert data["trade_analysis"]["total_trades"] == 0
        assert type(data["trade_analysis"]["total_trades"]) is int
        assert data["risk_attribution"]["confidence"] == 0.0
        assert type(data["risk_attribution"]["confidence"]) is float
        assert trade.total_trades == Decimal(5)
        assert attribution.confidence == Decimal(5)
        json.dumps(data)

    def test_omitted_fields_round_trip_idempotently(self) -> None:
        """Omitted optional fields stay omitted after ``from_dict``."""
        result = self._make()
        result.regime_analysis = Decimal(5)  # type: ignore[assignment]
        result.monte_carlo = "x"  # type: ignore[assignment]
        data = result.to_dict()
        assert BacktestResult.from_dict(data).to_dict() == data

    def test_raw_mapping_round_trip_stabilizes_second_cycle(self) -> None:
        """Raw mappings rebuild real objects, then serialize stably."""
        result = self._make()
        result.monte_carlo = {"summary": "mocked", "bad": Decimal(5)}  # type: ignore[assignment]
        data = result.to_dict()
        assert data["monte_carlo"] == {"summary": "mocked", "bad": None}
        restored = BacktestResult.from_dict(data)
        second = restored.to_dict()
        assert BacktestResult.from_dict(second).to_dict() == second
        json.dumps(second)


class _FrameDataProvider(DataProvider):
    """Serve a fixed frame per symbol from a test backtest."""

    def __init__(self, frames: dict[str, pd.DataFrame]) -> None:
        self._frames = frames

    @property
    def name(self) -> str:
        return "frame"

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        return FetchResult(
            data={
                symbol: MarketData(
                    symbol=symbol,
                    data=self._frames[symbol],
                    source="frame",
                    fetched_at=datetime.now(),
                )
                for symbol in symbols
            }
        )

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        return self.fetch(symbols)


def _run_normalized_frame(frame: pd.DataFrame) -> BacktestResult:
    engine = BacktestEngine(
        config=BacktestConfig(initial_capital=100000.0),
        data_manager=DataManager([_FrameDataProvider({"AAPL": frame})]),
    )
    engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
    return engine.run(["AAPL"], frame.index.min(), frame.index.max(), "1d")


class TestBacktestWindowTrimming:
    """Trimming and reversed-date-window handling in the backtest engine."""

    @staticmethod
    def _frame() -> pd.DataFrame:
        index = pd.date_range("2024-01-01", periods=10, freq="D")
        closes = 100.0 + np.arange(10, dtype=float)
        df: pd.DataFrame = pd.DataFrame(
            {
                "open": closes,
                "high": closes + 1.0,
                "low": closes - 1.0,
                "close": closes,
                "volume": 1000.0,
            },
            index=index,
        )
        return df

    def test_restrict_frames_trims_tz_aware_bounds_against_tz_aware_index(self) -> None:
        index = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
        frame = pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0, 5.0]}, index=index)
        trimmed = _restrict_frames_to_range(
            {"AAPL": frame},
            pd.Timestamp("2024-01-02T00:00:00Z"),
            pd.Timestamp("2024-01-04T00:00:00Z"),
        )["AAPL"]
        assert trimmed.index.tolist() == index[1:4].tolist()

    def test_restrict_frames_trims_tz_aware_index_with_naive_bounds(self) -> None:
        # Naive bounds must be localized to the timezone-aware index (tz_localize),
        # not converted; the tz-aware-bounds test above covers the tz_convert path.
        index = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
        frame = pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0, 5.0]}, index=index)
        trimmed = _restrict_frames_to_range(
            {"AAPL": frame},
            pd.Timestamp("2024-01-02"),
            pd.Timestamp("2024-01-04"),
        )["AAPL"]
        assert trimmed.index.tolist() == index[1:4].tolist()

    def test_restrict_frames_interprets_aware_bounds_as_utc_for_naive_index(self) -> None:
        frame = self._frame()
        trimmed = _restrict_frames_to_range(
            {"AAPL": frame},
            pd.Timestamp("2024-01-03T00:00:00Z"),
            pd.Timestamp("2024-01-05T00:00:00Z"),
        )["AAPL"]
        assert trimmed.index.tolist() == frame.index[2:5].tolist()

    def test_restrict_frames_skips_empty_and_non_dataframe_inputs(self) -> None:
        frame = self._frame()
        result = _restrict_frames_to_range(
            cast(
                dict[str, pd.DataFrame],
                {"EMPTY": pd.DataFrame(), "NOT_A_FRAME": "nope", "AAPL": frame},
            ),
            pd.Timestamp("2024-01-01"),
            pd.Timestamp("2024-01-10"),
        )
        assert list(result) == ["AAPL"]

    def test_restrict_frames_passes_through_non_datetime_index(self) -> None:
        frame = pd.DataFrame({"close": [1.0, 2.0]}, index=[0, 1])
        result = _restrict_frames_to_range(
            {"AAPL": frame},
            pd.Timestamp("2024-01-01"),
            pd.Timestamp("2024-01-10"),
        )
        assert result["AAPL"] is frame

    def test_run_swaps_reversed_start_and_end(self) -> None:
        frame = self._frame()
        engine = BacktestEngine(
            config=BacktestConfig(initial_capital=100000.0),
            data_manager=DataManager([_FrameDataProvider({"AAPL": frame})]),
        )
        engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
        result = engine.run(["AAPL"], frame.index.max(), frame.index.min(), "1d")
        assert result.equity_curve.iloc[0] == pytest.approx(100000.0)
        assert len(result.equity_curve) == len(frame) + 1

    def test_run_swaps_reversed_start_and_end_with_filtering_provider(self) -> None:
        """A provider that filters by window still receives the normalized range."""
        end = datetime(2024, 12, 31)
        start = end - timedelta(days=40)
        provider = create_synthetic_provider(["AAPL"], days=100, seed=42, end_date=end)
        engine = BacktestEngine(
            config=BacktestConfig(initial_capital=100000.0),
            data_manager=DataManager([provider]),
        )
        engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
        result = engine.run(["AAPL"], end, start, "1d")
        assert result.equity_curve.iloc[0] == pytest.approx(100000.0)
        assert len(result.equity_curve) > 1

    def test_run_raises_when_requested_range_has_no_data(self) -> None:
        frame = self._frame()
        engine = BacktestEngine(
            config=BacktestConfig(initial_capital=100000.0),
            data_manager=DataManager([_FrameDataProvider({"AAPL": frame})]),
        )
        engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
        with pytest.raises(ValueError, match="No market data within the requested date range"):
            engine.run(["AAPL"], pd.Timestamp("2030-01-01"), pd.Timestamp("2030-02-01"), "1d")

    def test_run_swaps_start_and_end_when_end_defaults_before_start(self) -> None:
        """The post-fetch swap normalizes the window when ``end`` is None and
        defaults to the max index that falls before ``start`` (engine.py:1806).

        ``_FrameDataProvider`` does not filter by window, so fetch returns the
        full frame; defaulting ``end = max(index)`` then leaves ``start > end``
        and the swap at engine.py:1807 runs.
        """
        frame = self._frame()
        engine = BacktestEngine(
            config=BacktestConfig(initial_capital=100000.0),
            data_manager=DataManager([_FrameDataProvider({"AAPL": frame})]),
        )
        engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
        start = frame.index.max() + timedelta(days=5)
        result = engine.run(["AAPL"], start, None, "1d")
        assert result.equity_curve.iloc[0] == pytest.approx(100000.0)
        assert len(result.equity_curve) >= 1


class TestBacktestDataNormalization:
    """The engine normalizes provider frames before generating signals."""

    @staticmethod
    def _frame() -> pd.DataFrame:
        index = pd.date_range("2020-01-01", periods=80, freq="D")
        closes = 100 + np.cumsum(np.random.default_rng(1).normal(0, 1, 80))
        df: pd.DataFrame = pd.DataFrame(
            {
                "open": closes,
                "high": closes * 1.005,
                "low": closes * 0.995,
                "close": closes,
                "volume": 1000.0,
            },
            index=index,
        )
        return df

    def test_duplicate_timestamps_match_deduplicated_frame(self) -> None:
        frame = self._frame()
        duplicated = pd.concat([frame, frame.iloc[[10, 11]]])
        baseline = _run_normalized_frame(frame)
        result = _run_normalized_frame(duplicated)
        assert result.metrics.num_trades == baseline.metrics.num_trades
        assert result.final_value == pytest.approx(baseline.final_value)

    def test_unsorted_index_matches_sorted_frame(self) -> None:
        frame = self._frame()
        baseline = _run_normalized_frame(frame)
        result = _run_normalized_frame(frame.iloc[::-1])
        assert result.metrics.num_trades == baseline.metrics.num_trades
        assert result.final_value == pytest.approx(baseline.final_value)

    def test_rows_without_finite_close_are_dropped(self) -> None:
        frame = self._frame()
        with_nan = frame.copy()
        with_nan.loc[with_nan.index[40], "close"] = np.nan
        expected = frame.drop(index=frame.index[40])
        baseline = _run_normalized_frame(expected)
        result = _run_normalized_frame(with_nan)
        assert result.metrics.num_trades == baseline.metrics.num_trades
        assert result.final_value == pytest.approx(baseline.final_value)

    def test_all_non_finite_close_raises(self) -> None:
        frame = self._frame()
        frame.loc[:, "close"] = np.nan
        with pytest.raises(ValueError, match="finite close"):
            _run_normalized_frame(frame)

    def test_helper_deduplicates_and_sorts(self) -> None:
        frame = self._frame()
        duplicated = pd.concat([frame, frame.iloc[[10, 11]]])
        cleaned = _prepare_market_data({"AAPL": duplicated})["AAPL"]
        assert cleaned.index.is_unique
        assert cleaned.equals(frame)

    def test_helper_raises_when_no_finite_close(self) -> None:
        frame = self._frame()
        frame.loc[:, "close"] = np.nan
        with pytest.raises(ValueError, match="finite close"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_drops_frame_without_close(self) -> None:
        frame = self._frame()
        without_close = frame.drop(columns=["close"])
        cleaned = _prepare_market_data({"GOOD": frame, "BAD": without_close})
        assert list(cleaned) == ["GOOD"]
        assert cleaned["GOOD"].equals(frame)

    @pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
    def test_helper_drops_rows_without_finite_close(self, value: float) -> None:
        frame = self._frame()
        bad_index = frame.index[40]
        with_bad_close = frame.copy()
        with_bad_close.loc[bad_index, "close"] = value
        cleaned = _prepare_market_data({"AAPL": with_bad_close})["AAPL"]
        assert cleaned.equals(frame.drop(index=bad_index))

    def test_helper_retains_row_with_finite_close_and_non_finite_open(self) -> None:
        frame = self._frame()
        bad_index = frame.index[40]
        with_bad_open = frame.copy()
        with_bad_open.loc[bad_index, "open"] = np.inf
        cleaned = _prepare_market_data({"AAPL": with_bad_open})["AAPL"]
        assert len(cleaned) == len(frame)
        assert bad_index in cleaned.index
        assert np.isinf(cleaned.loc[bad_index, "open"])
        assert cleaned["close"].equals(frame["close"])

    @pytest.mark.parametrize("value", ["inf", "-inf"])
    def test_helper_drops_rows_with_string_encoded_non_finite_close(self, value: str) -> None:
        frame = self._frame()
        frame["close"] = frame["close"].astype(object)
        frame["close"] = frame["close"].apply(lambda close: f"{float(close):.6f}")
        bad_index = frame.index[40]
        frame.loc[bad_index, "close"] = value
        cleaned = _prepare_market_data({"AAPL": frame})["AAPL"]
        assert bad_index not in cleaned.index
        assert len(cleaned) == 79
        expected = frame.drop(index=bad_index)
        pd.testing.assert_series_equal(
            cleaned["close"].astype(float), expected["close"].astype(float)
        )

    def test_helper_raises_on_string_encoded_nan_close(self) -> None:
        """A string-encoded ``"nan"`` close is non-numeric and raises.

        Unlike ``"inf"``/``"-inf"`` (which coerce to a non-finite float and are
        dropped by the finite-close filter), ``pd.to_numeric("nan")`` yields NaN,
        so ``_coerce_numeric_ohlcv`` rejects it as a non-numeric value before the
        close filter runs at engine.py:1479-1480.
        """
        frame = self._frame()
        frame["close"] = frame["close"].astype(object)
        frame["close"] = frame["close"].apply(lambda close: f"{float(close):.6f}")
        bad_index = frame.index[40]
        frame.loc[bad_index, "close"] = "nan"
        with pytest.raises(ValueError, match="non-numeric value"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_drops_frame_missing_close_before_required_columns(self) -> None:
        frame = self._frame().drop(columns=["close", "volume"])
        cleaned = _prepare_market_data({"GOOD": self._frame(), "BAD": frame})
        assert list(cleaned) == ["GOOD"]
        assert cleaned["GOOD"].equals(self._frame())

    def test_helper_missing_close_and_volume_raises_finite_close(self) -> None:
        frame = self._frame().drop(columns=["close", "volume"])
        with pytest.raises(ValueError, match="finite close"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_raises_when_only_frame_lacks_close(self) -> None:
        frame = self._frame().drop(columns=["close"])
        with pytest.raises(ValueError, match="finite close"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_passes_through_empty_frames(self) -> None:
        assert _prepare_market_data({"AAPL": pd.DataFrame()}) == {}

    def test_helper_raises_on_missing_volume(self) -> None:
        frame = self._frame().drop(columns=["volume"])
        with pytest.raises(ValueError, match="AAPL"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_raises_on_missing_high(self) -> None:
        frame = self._frame().drop(columns=["high"])
        with pytest.raises(ValueError, match="AAPL"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_raises_on_missing_low(self) -> None:
        frame = self._frame().drop(columns=["low"])
        with pytest.raises(ValueError, match="AAPL"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_raises_names_missing_columns(self) -> None:
        frame = self._frame().drop(columns=["high", "volume"])
        with pytest.raises(ValueError, match="high.*volume|volume.*high"):
            _prepare_market_data({"AAPL": frame})

    @staticmethod
    def _frame_with_non_numeric(column: str) -> pd.DataFrame:
        frame = TestBacktestDataNormalization._frame()
        frame[column] = frame[column].astype(object)
        frame.loc[frame.index[0], column] = "not-a-number"
        return frame

    @pytest.mark.parametrize("column", ["open", "high", "low", "close", "volume"])
    def test_helper_raises_on_non_numeric_ohlcv(self, column: str) -> None:
        frame = self._frame_with_non_numeric(column)
        with pytest.raises(
            ValueError,
            match=f"Symbol 'AAPL' column '{column}' contains a non-numeric value",
        ):
            _prepare_market_data({"AAPL": frame})

    def test_helper_coerces_numeric_string_ohlcv(self) -> None:
        frame = self._frame()
        string_frame = frame.copy()
        for column in ("open", "high", "low", "close", "volume"):
            string_frame[column] = string_frame[column].map(lambda value: f"{value:.6f}")
        cleaned = _prepare_market_data({"AAPL": string_frame})["AAPL"]
        assert cleaned["close"].dtype.kind in "if"
        assert cleaned["volume"].dtype.kind in "if"
        assert cleaned["close"].tolist() == pytest.approx(frame["close"].tolist())
        assert cleaned["volume"].tolist() == pytest.approx(frame["volume"].tolist())

    def test_helper_ignores_non_numeric_extra_columns(self) -> None:
        frame = self._frame()
        frame["notes"] = "note"
        cleaned = _prepare_market_data({"AAPL": frame})["AAPL"]
        assert "notes" in cleaned.columns
        assert cleaned["notes"].iloc[0] == "note"

    def test_helper_preserves_decimal_ohlcv(self) -> None:
        frame = self._frame()
        decimal_frame = frame.copy()
        for column in ("open", "high", "low", "close", "volume"):
            decimal_frame[column] = decimal_frame[column].map(Decimal)
        cleaned = _prepare_market_data({"AAPL": decimal_frame})["AAPL"]
        assert cleaned["close"].dtype == object
        assert all(isinstance(value, Decimal) for value in cleaned["close"])

    def test_helper_tolerates_missing_open(self) -> None:
        """Missing ``open`` is tolerated; high/low/volume remain required."""
        frame = self._frame().drop(columns=["open"])
        cleaned = _prepare_market_data({"AAPL": frame})["AAPL"]
        assert "open" not in cleaned.columns
        assert cleaned["close"].equals(frame["close"])
        assert cleaned["volume"].equals(frame["volume"])

    def test_helper_coerces_all_null_object_ohlcv_to_float(self) -> None:
        """An all-null object column coerces to float NaN rather than raising."""
        frame = self._frame()
        frame["open"] = pd.Series([None] * len(frame), index=frame.index, dtype=object)
        cleaned = _prepare_market_data({"AAPL": frame})["AAPL"]
        assert cleaned["open"].isna().all()
        assert cleaned["open"].dtype.kind == "f"
        assert cleaned["close"].equals(frame["close"])

    def test_helper_raises_on_non_numeric_ohlcv_dtype(self) -> None:
        """A non-object/non-string non-numeric dtype (e.g. datetime) raises."""
        frame = self._frame()
        frame["volume"] = pd.date_range("2020-01-01", periods=len(frame))
        with pytest.raises(ValueError, match="must be numeric"):
            _prepare_market_data({"AAPL": frame})

    def test_helper_coerces_numeric_string_ohlcv_for_engine(self) -> None:
        frame = self._frame()
        string_frame = frame.copy()
        for column in ("open", "high", "low", "close", "volume"):
            string_frame[column] = string_frame[column].map(lambda value: f"{value:.6f}")
        baseline = self._run_engine({"AAPL": frame})
        result = self._run_engine({"AAPL": string_frame})
        assert result.metrics.num_trades == baseline.metrics.num_trades
        assert result.final_value == pytest.approx(baseline.final_value)

    def test_run_raises_clear_error_on_non_numeric_close(self) -> None:
        frame = self._frame_with_non_numeric("close")
        with pytest.raises(
            ValueError,
            match="Symbol 'AAPL' column 'close' contains a non-numeric value",
        ):
            self._run_engine({"AAPL": frame})

    def test_helper_raises_on_missing_column_in_mixed_batch(self) -> None:
        frame = self._frame()
        without_volume = frame.drop(columns=["volume"])
        with pytest.raises(ValueError, match="BAD"):
            _prepare_market_data({"GOOD": frame, "BAD": without_volume})

    def test_complete_frames_run_identically(self) -> None:
        frame = self._frame()
        baseline = _run_normalized_frame(frame)
        result = _run_normalized_frame(frame)
        assert result.metrics.num_trades == baseline.metrics.num_trades
        assert result.final_value == pytest.approx(baseline.final_value)

    def _run_engine(self, frames: dict[str, pd.DataFrame]) -> BacktestResult:
        engine = BacktestEngine(
            config=BacktestConfig(initial_capital=100000.0),
            data_manager=DataManager([_FrameDataProvider(frames)]),
        )
        engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
        symbols = list(frames)
        frame = frames[symbols[0]]
        return engine.run(symbols, frame.index.min(), frame.index.max(), "1d")

    def test_run_raises_when_symbol_missing_volume(self) -> None:
        frame = self._frame().drop(columns=["volume"])
        with pytest.raises(ValueError, match="Symbol 'AAPL' is missing required columns: volume"):
            self._run_engine({"AAPL": frame})

    def test_run_raises_when_symbol_missing_high_and_low(self) -> None:
        frame = self._frame().drop(columns=["high", "low"])
        with pytest.raises(
            ValueError, match="Symbol 'AAPL' is missing required columns: high, low"
        ):
            self._run_engine({"AAPL": frame})

    def test_run_raises_naming_bad_symbol_in_mixed_batch(self) -> None:
        frame = self._frame()
        without_volume = frame.drop(columns=["volume"])
        with pytest.raises(ValueError, match="Symbol 'BAD' is missing required columns: volume"):
            self._run_engine({"GOOD": frame, "BAD": without_volume})

    def test_run_complete_frame_matches_cleaned_baseline(self) -> None:
        frame = self._frame()
        duplicated = pd.concat([frame, frame.iloc[[10, 11]]])
        baseline = self._run_engine({"AAPL": frame})
        result = self._run_engine({"AAPL": duplicated})
        assert result.metrics.num_trades == baseline.metrics.num_trades
        assert result.final_value == pytest.approx(baseline.final_value)
