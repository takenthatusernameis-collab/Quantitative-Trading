"""Tests for trade analysis module."""

import json
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.backtest.engine import BacktestResult
from quant_trading.backtest.metrics import BacktestMetrics
from quant_trading.backtest.trade_analysis import (
    TradeAnalysis,
    analyze_trades,
    print_trade_analysis,
)


def _create_mock_result() -> BacktestResult:
    """Create a mock BacktestResult for testing."""
    dates = pd.date_range("2024-01-01", periods=100, freq="D")
    equity = pd.Series(100000 + np.arange(100) * 100 + np.random.randn(100) * 500, index=dates)

    trades_data = [
        {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 10,
            "price": 150.0,
            "timestamp": datetime(2024, 1, 5),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 1500.0,
            "pnl": 0.0,
        },
        {
            "symbol": "AAPL",
            "action": "sell",
            "quantity": 10,
            "price": 160.0,
            "timestamp": datetime(2024, 1, 15),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 1600.0,
            "pnl": 95.0,
        },
        {
            "symbol": "MSFT",
            "action": "buy",
            "quantity": 5,
            "price": 300.0,
            "timestamp": datetime(2024, 2, 1),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 1500.0,
            "pnl": 0.0,
        },
        {
            "symbol": "MSFT",
            "action": "sell",
            "quantity": 5,
            "price": 290.0,
            "timestamp": datetime(2024, 2, 20),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 1450.0,
            "pnl": -55.0,
        },
        {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 8,
            "price": 165.0,
            "timestamp": datetime(2024, 3, 1),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 1320.0,
            "pnl": 0.0,
        },
        {
            "symbol": "AAPL",
            "action": "sell",
            "quantity": 8,
            "price": 175.0,
            "timestamp": datetime(2024, 3, 15),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 1400.0,
            "pnl": 72.0,
        },
        {
            "symbol": "GOOGL",
            "action": "buy",
            "quantity": 3,
            "price": 140.0,
            "timestamp": datetime(2024, 4, 1),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 420.0,
            "pnl": 0.0,
        },
        {
            "symbol": "GOOGL",
            "action": "sell",
            "quantity": 3,
            "price": 150.0,
            "timestamp": datetime(2024, 4, 10),
            "commission": 0.001,
            "slippage": 0.0005,
            "cost": 450.0,
            "pnl": 28.0,
        },
    ]
    trades = pd.DataFrame(trades_data)

    metrics = BacktestMetrics(
        total_return=1500.0,
        total_return_pct=1.5,
        annual_return=0.02,
        annual_return_pct=2.0,
        volatility=0.15,
        max_drawdown=0.05,
        max_drawdown_pct=5.0,
        sharpe_ratio=1.2,
        sortino_ratio=1.5,
        calmar_ratio=0.8,
        win_rate=0.75,
        profit_factor=2.5,
        num_trades=4,
        num_winning_trades=3,
        num_losing_trades=1,
        avg_win=65.0,
        avg_loss=-55.0,
        largest_win=95.0,
        largest_loss=-55.0,
        var_95=-2.0,
    )

    return BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 4, 10),
        initial_capital=100000.0,
        final_value=101500.0,
        total_return=1500.0,
        total_return_pct=1.5,
    )


def test_analyze_trades_basic() -> None:
    """Test basic trade analysis."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)

    assert isinstance(analysis, TradeAnalysis)
    assert analysis.total_trades == 4
    assert analysis.winning_trades == 3
    assert analysis.losing_trades == 1
    assert analysis.win_rate == 0.75
    assert analysis.total_pnl == 140.0  # 95 - 55 + 72 + 28


def test_analyze_trades_rejects_fractional_periods_per_year() -> None:
    """analyze_trades must reject fractional periods_per_year at entry."""
    result = _create_mock_result()
    with pytest.raises(ValueError, match="invalid periods_per_year: the value must be an integer"):
        analyze_trades(result, periods_per_year=cast(int, 252.5))


def test_analyze_trades_coerces_integer_valued_float_periods_per_year() -> None:
    """analyze_trades must coerce integer-valued floats to int."""
    result = _create_mock_result()
    analysis = analyze_trades(result, periods_per_year=cast(int, 252.0))
    assert analysis.total_trades == 4


def test_analyze_trades_pnl_stats() -> None:
    """Test PnL statistics calculation."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)

    # PnLs: 95, -55, 72, 28
    assert abs(analysis.avg_pnl - 35.0) < 0.01
    assert abs(analysis.median_pnl - 50.0) < 0.01
    assert analysis.largest_win == 95.0
    assert analysis.largest_loss == -55.0
    assert abs(analysis.avg_win - 65.0) < 0.01  # (95 + 72 + 28) / 3
    assert analysis.avg_loss == pytest.approx(-55.0)  # the mean of the losing PnL


def test_analyze_trades_holding_periods() -> None:
    """Test holding period calculation."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)

    # Holding periods: 10 days (AAPL), 19 days (MSFT), 14 days (AAPL), 9 days (GOOGL)
    assert abs(analysis.avg_holding_period - 13.0) < 0.1
    assert analysis.min_holding_period == 9.0
    assert analysis.max_holding_period == 19.0


def test_analyze_trades_streaks() -> None:
    """Test consecutive streaks calculation."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)

    # Sequence: Win, Loss, Win, Win
    assert analysis.max_consecutive_wins == 2
    assert analysis.max_consecutive_losses == 1
    assert analysis.current_streak == 2
    assert analysis.current_streak_type == "win"


def test_analyze_trades_symbol_stats() -> None:
    """Test per-symbol statistics."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)

    assert analysis.symbol_stats is not None
    assert "AAPL" in analysis.symbol_stats
    assert "MSFT" in analysis.symbol_stats
    assert "GOOGL" in analysis.symbol_stats

    # AAPL: 2 trades, 2 wins, PnL = 95 + 72 = 167
    assert analysis.symbol_stats["AAPL"]["total_trades"] == 2
    assert analysis.symbol_stats["AAPL"]["winning_trades"] == 2
    assert analysis.symbol_stats["AAPL"]["total_pnl"] == 167.0

    # MSFT: 1 trade, 1 loss, PnL = -55
    assert analysis.symbol_stats["MSFT"]["total_trades"] == 1
    assert analysis.symbol_stats["MSFT"]["losing_trades"] == 1
    assert analysis.symbol_stats["MSFT"]["total_pnl"] == -55.0


def test_analyze_trades_monthly_returns() -> None:
    """Test monthly returns calculation."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)

    assert analysis.monthly_returns is not None
    assert len(analysis.monthly_returns) > 0


def test_analyze_trades_empty() -> None:
    """Test analysis with empty trades."""
    import numpy as np

    np.random.seed(42)
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    equity = pd.Series(100000.0, index=dates)
    trades = pd.DataFrame()

    metrics = BacktestMetrics()
    result = BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 10),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )

    analysis = analyze_trades(result)
    assert analysis.total_trades == 0
    assert analysis.winning_trades == 0
    assert analysis.losing_trades == 0


def test_analyze_trades_only_opening() -> None:
    """Test analysis with only opening trades (no PnL)."""
    import numpy as np

    np.random.seed(42)
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    equity = pd.Series(100000.0, index=dates)
    trades = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10,
                "price": 150.0,
                "timestamp": datetime(2024, 1, 5),
                "commission": 0.001,
                "slippage": 0.0005,
                "cost": 1500.0,
                "pnl": 0.0,
            }
        ]
    )

    metrics = BacktestMetrics()
    result = BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 10),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )

    analysis = analyze_trades(result)
    assert analysis.total_trades == 0  # Only opening trades, no closed trades with PnL


def test_trade_analysis_to_dict() -> None:
    """Test TradeAnalysis to_dict method."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)

    d = analysis.to_dict()
    assert isinstance(d, dict)
    assert d["total_trades"] == 4
    assert d["win_rate"] == 0.75


def test_print_trade_analysis() -> None:
    """Test print_trade_analysis runs without error."""
    import numpy as np

    np.random.seed(42)
    result = _create_mock_result()
    analysis = analyze_trades(result)
    print_trade_analysis(analysis)  # Should not raise


# Additional tests for coverage


def test_calculate_holding_periods_empty() -> None:
    """Test _calculate_holding_periods with empty trades."""
    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_holding_periods

    # Empty trades
    trades = pd.DataFrame()
    result = _calculate_holding_periods(trades)
    assert result == []

    # Trades without pnl column
    trades = pd.DataFrame({"symbol": ["AAPL"], "action": ["buy"]})
    result = _calculate_holding_periods(trades)
    assert result == []


def test_calculate_holding_periods_partial_fill_executes() -> None:
    """Ensure partial fill else branch executes (lines 124-125)."""
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_holding_periods

    # Buy 10, sell 3: qty_sold < entry_qty triggers else branch
    trades = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10.0,
                "timestamp": datetime(2024, 1, 1),
                "pnl": 0.0,
            },
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 3.0,
                "timestamp": datetime(2024, 1, 11),
                "pnl": 5.0,
            },
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 7.0,
                "timestamp": datetime(2024, 1, 21),
                "pnl": 15.0,
            },
        ]
    )
    result = _calculate_holding_periods(trades)
    # Partial sell records a holding period for the 3 units sold on Jan 11
    # (10 days), then the remaining 7 units are sold fully on Jan 21 (20 days).
    assert len(result) == 2
    assert abs(result[0] - 10.0) < 0.001  # Jan 1 -> Jan 11
    assert abs(result[1] - 20.0) < 0.001  # Jan 1 -> Jan 21


def test_calculate_consecutive_streaks_empty() -> None:
    """Test _calculate_consecutive_streaks with empty/no-pnl cases."""
    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_consecutive_streaks

    # Empty trades
    trades = pd.DataFrame()
    result = _calculate_consecutive_streaks(trades)
    assert result == (0, 0, 0, "")

    # Trades without pnl column
    trades = pd.DataFrame(
        {"symbol": ["AAPL"], "pnl": [10.0]}
    )  # but we'll remove? no - just structure
    trades_no_pnl = pd.DataFrame({"symbol": ["AAPL"], "action": ["buy"]})
    result = _calculate_consecutive_streaks(trades_no_pnl)
    assert result == (0, 0, 0, "")


def test_calculate_consecutive_streaks_loss_streak() -> None:
    """Test _calculate_consecutive_streaks with loss streak branch."""
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_consecutive_streaks

    # Consecutive losses to hit the elif current_losses > 0 branch
    trades = pd.DataFrame(
        [
            {"symbol": "AAPL", "pnl": -10.0, "timestamp": datetime(2024, 1, 1)},
            {"symbol": "AAPL", "pnl": -5.0, "timestamp": datetime(2024, 1, 2)},
        ]
    )
    result = _calculate_consecutive_streaks(trades)
    assert result[1] == 2  # max_losses
    assert result[2] == 2  # current_streak
    assert result[3] == "loss"


def test_calculate_monthly_returns_short() -> None:
    """Test _calculate_monthly_returns with short series."""
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_monthly_returns

    # Less than 2 points
    equity = pd.Series([100000.0], index=[datetime(2024, 1, 1)])
    result = _calculate_monthly_returns(equity)
    assert result == {}

    # 2 points but same month? Or resample gives < 2
    equity = pd.Series([100000.0, 101000.0], index=[datetime(2024, 1, 1), datetime(2024, 1, 31)])
    result = _calculate_monthly_returns(equity)
    # Both in same month - after resample last, len < 2?
    assert isinstance(result, dict)


def test_calculate_weekly_returns_short() -> None:
    """Test _calculate_weekly_returns with short series."""
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_weekly_returns

    # Less than 2 points
    equity = pd.Series([100000.0], index=[datetime(2024, 1, 1)])
    result = _calculate_weekly_returns(equity)
    assert result == {}

    # 2 points same week
    equity = pd.Series([100000.0, 101000.0], index=[datetime(2024, 1, 1), datetime(2024, 1, 2)])
    result = _calculate_weekly_returns(equity)
    assert isinstance(result, dict)


def test_analyze_trades_single_trade() -> None:
    """Test analyze_trades with single completed trade (to hit len<=1 sharpe case)."""
    from datetime import datetime

    import numpy as np
    import pandas as pd

    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import BacktestMetrics
    from quant_trading.backtest.trade_analysis import analyze_trades

    np.random.seed(42)
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    equity = pd.Series([100000.0, 100500.0, 100500.0, 100500.0, 100500.0], index=dates)

    trades = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10,
                "price": 150.0,
                "timestamp": datetime(2024, 1, 1),
                "commission": 0.0,
                "slippage": 0.0,
                "cost": 1500.0,
                "pnl": 0.0,
            },
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 10,
                "price": 155.0,
                "timestamp": datetime(2024, 1, 3),
                "commission": 0.0,
                "slippage": 0.0,
                "cost": 1550.0,
                "pnl": 50.0,
            },
        ]
    )

    metrics = BacktestMetrics()
    result = BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 5),
        initial_capital=100000.0,
        final_value=100050.0,
        total_return=50.0,
        total_return_pct=0.05,
    )

    analysis = analyze_trades(result)
    assert analysis.total_trades == 1


def test_calculate_symbol_stats_empty_cases() -> None:
    """Test _calculate_symbol_stats edge cases."""
    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_symbol_stats

    # Empty trades
    assert _calculate_symbol_stats(pd.DataFrame(), pd.DataFrame()) == {}
    # No pnl column
    assert _calculate_symbol_stats(pd.DataFrame(), pd.DataFrame({"symbol": ["AAPL"]})) == {}
    # No symbol column
    assert _calculate_symbol_stats(pd.DataFrame(), pd.DataFrame({"pnl": [10.0]})) == {}


def test_calculate_holding_periods_sell_without_entry() -> None:
    """A sell with no prior buy leaves entry_times empty, so the
    `elif trade["action"] == "sell" and entry_times` guard is False (110->105)."""
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_holding_periods

    trades = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 5.0,
                "timestamp": datetime(2024, 1, 11),
                "pnl": 5.0,
            },
        ]
    )
    assert _calculate_holding_periods(trades) == []


def test_calculate_consecutive_streaks_zero_pnl() -> None:
    """Trades with pnl == 0 fall through both `if pnl > 0` and `elif pnl < 0`,
    leaving current_wins and current_losses at 0 (148->142 and 156->160)."""
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_consecutive_streaks

    trades = pd.DataFrame(
        [
            {"symbol": "AAPL", "pnl": 0.0, "timestamp": datetime(2024, 1, 1)},
            {"symbol": "AAPL", "pnl": 0.0, "timestamp": datetime(2024, 1, 2)},
        ]
    )
    result = _calculate_consecutive_streaks(trades)
    assert result == (0, 0, 0, "")


def test_print_trade_analysis_empty_report() -> None:
    """print_trade_analysis with no monthly_returns or symbol_stats exercises the
    `if analysis.monthly_returns` (354->359) and `if analysis.symbol_stats`
    (359->exit) False branches."""
    from quant_trading.backtest.trade_analysis import TradeAnalysis, print_trade_analysis

    print_trade_analysis(TradeAnalysis())  # Should not raise


def test_calculate_consecutive_streaks_with_zeros() -> None:
    """Zeros should not break or count as part of streaks."""
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_consecutive_streaks

    # Win, zero, win - zeros don't increment, so win streak continues
    trades = pd.DataFrame(
        [
            {"symbol": "AAPL", "pnl": 10.0, "timestamp": datetime(2024, 1, 1)},
            {"symbol": "AAPL", "pnl": 0.0, "timestamp": datetime(2024, 1, 2)},
            {"symbol": "AAPL", "pnl": 5.0, "timestamp": datetime(2024, 1, 3)},
        ]
    )
    result = _calculate_consecutive_streaks(trades)
    assert result == (2, 0, 2, "win")

    # Loss, zero, loss
    trades = pd.DataFrame(
        [
            {"symbol": "AAPL", "pnl": -10.0, "timestamp": datetime(2024, 1, 1)},
            {"symbol": "AAPL", "pnl": 0.0, "timestamp": datetime(2024, 1, 2)},
            {"symbol": "AAPL", "pnl": -5.0, "timestamp": datetime(2024, 1, 3)},
        ]
    )
    result = _calculate_consecutive_streaks(trades)
    assert result == (0, 2, 2, "loss")

    # Win streak followed by zero - current streak remains win
    trades = pd.DataFrame(
        [
            {"symbol": "AAPL", "pnl": 10.0, "timestamp": datetime(2024, 1, 1)},
            {"symbol": "AAPL", "pnl": 5.0, "timestamp": datetime(2024, 1, 2)},
            {"symbol": "AAPL", "pnl": 0.0, "timestamp": datetime(2024, 1, 3)},
        ]
    )
    result = _calculate_consecutive_streaks(trades)
    assert result == (2, 0, 2, "win")


def test_calculate_holding_periods_partial_sell_records_each_leg() -> None:
    """Regression: a partial sell must record a holding period for the sold
    portion, not silently drop it (previously only the final full sell was
    recorded, undercounting round-trip holding periods).

    Buy 10 on day 0; sell 3 on day 10 (partial); sell 7 on day 20 (rest).
    Expected holding periods: 10 and 20 days.
    """
    from datetime import datetime

    import pandas as pd

    from quant_trading.backtest.trade_analysis import _calculate_holding_periods

    trades = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10.0,
                "timestamp": datetime(2024, 1, 1),
                "pnl": 0.0,
            },
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 3.0,
                "timestamp": datetime(2024, 1, 11),
                "pnl": 5.0,
            },
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 7.0,
                "timestamp": datetime(2024, 1, 21),
                "pnl": 15.0,
            },
        ]
    )
    result = _calculate_holding_periods(trades)
    assert len(result) == 2
    assert abs(result[0] - 10.0) < 0.001
    assert abs(result[1] - 20.0) < 0.001


def _result_with_trades(
    pnls: list[float], equity_values: list[float] | None = None
) -> BacktestResult:
    """Build a BacktestResult with one completed round trip per PnL.

    Each PnL is a buy (opening entry, no PnL) followed by a sell that closes
    it, so every sell is a completed round trip and the PnL of the round trip
    is the sell's PnL. The equity curve is indexed by day starting at
    2024-01-01, so the n-th round trip is stamped on the n-th equity point.
    """
    from datetime import datetime, timedelta

    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import BacktestMetrics

    start = datetime(2024, 1, 1)
    rows = []
    for index, pnl in enumerate(pnls):
        timestamp = start + timedelta(days=index)
        rows.append(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10,
                "price": 100.0,
                "timestamp": timestamp,
                "commission": 0.0,
                "slippage": 0.0,
                "cost": 1000.0,
                "pnl": 0.0,
            }
        )
        rows.append(
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 10,
                "price": 100.0,
                "timestamp": timestamp,
                "commission": 0.0,
                "slippage": 0.0,
                "cost": 1000.0,
                "pnl": pnl,
            }
        )
    trades = pd.DataFrame(rows)

    if equity_values is None:
        equity_values = [10000.0] * len(pnls)
    equity = pd.Series(equity_values, index=pd.date_range(start, periods=len(equity_values)))

    return BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=BacktestMetrics(),
        start_date=start,
        end_date=start + timedelta(days=max(len(pnls) - 1, 0)),
        initial_capital=10000.0,
        final_value=10000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )


def test_expectancy_is_positive_when_every_trade_wins() -> None:
    """Regression: expectancy must not collapse to zero when no trade lost.

    The expectancy is ``win_rate * avg_win + loss_rate * avg_loss``, with
    ``avg_loss`` the signed (negative) mean of the losing trades. With no
    losing trades the second term is zero, so the expectancy is the average
    winning trade.
    """
    analysis = analyze_trades(_result_with_trades([50.0, 75.0]))

    assert analysis.losing_trades == 0
    assert analysis.avg_win == pytest.approx(62.5)
    assert analysis.expectancy == pytest.approx(62.5)


def test_expectancy_is_negative_when_every_trade_loses() -> None:
    """Every trade losing must give the negative average loss as expectancy."""
    analysis = analyze_trades(_result_with_trades([-50.0, -20.0]))

    assert analysis.winning_trades == 0
    assert analysis.avg_loss == pytest.approx(-35.0)
    assert analysis.expectancy == pytest.approx(-35.0)


def test_expectancy_matches_the_weighted_average() -> None:
    """The expectancy is the win rate weighted average of wins and losses."""
    analysis = analyze_trades(_result_with_trades([50.0, -20.0]))

    assert analysis.expectancy == pytest.approx(0.5 * 50.0 + 0.5 * -20.0)


def test_expectancy_ignores_breakeven_trades_in_the_loss_weight() -> None:
    """Break-even round trips must not inflate the loss weight.

    A zero-PnL round trip counts as a trade but is neither a win nor a loss.
    Weighting the losses by ``1 - win_rate`` would lump break-even trades in
    with the losers, so expectancy would fall below the true mean PnL per
    round trip (``avg_pnl``). Both are documented as the expected PnL per
    round trip and must agree.
    """
    analysis = analyze_trades(_result_with_trades([50.0, -20.0, 0.0]))

    assert analysis.total_trades == 3
    assert analysis.winning_trades == 1
    assert analysis.losing_trades == 1
    assert analysis.avg_pnl == pytest.approx(10.0)
    assert analysis.expectancy == pytest.approx(analysis.avg_pnl)


def test_expectancy_equals_avg_pnl_with_mixed_breakeven_and_non_finite() -> None:
    """Expectancy tracks avg_pnl when break-even and non-finite PnLs mix in."""
    analysis = analyze_trades(_result_with_trades([50.0, -20.0, 0.0, float("nan")]))

    assert analysis.total_trades == 4
    assert analysis.avg_pnl == pytest.approx(10.0)
    assert analysis.expectancy == pytest.approx(analysis.avg_pnl)


def test_trade_sharpe_changes_with_the_risk_free_rate() -> None:
    """Regression: the documented risk_free_rate must reach the trade Sharpe."""
    result = _result_with_trades([50.0, -20.0, -30.0, 10.0])

    without_risk_free = analyze_trades(result, risk_free_rate=0.0)
    with_risk_free = analyze_trades(result, risk_free_rate=0.10)

    assert without_risk_free.sharpe_ratio != pytest.approx(with_risk_free.sharpe_ratio)
    assert with_risk_free.sharpe_ratio < without_risk_free.sharpe_ratio


def test_trade_sharpe_uses_the_per_trade_return_series() -> None:
    """The trade-level Sharpe is the Sharpe of the per-trade return series."""
    from quant_trading.risk.metrics import calculate_sharpe_ratio

    pnls = [50.0, -20.0, -30.0, 10.0]
    equity_values = [10000.0, 10200.0, 10000.0, 9800.0, 9900.0]
    result = _result_with_trades(pnls, equity_values=equity_values)

    analysis = analyze_trades(result, risk_free_rate=0.02, periods_per_year=252)

    expected_returns = pd.Series([pnl / equity for pnl, equity in zip(pnls, equity_values)])
    expected = calculate_sharpe_ratio(expected_returns, 0.02, periods_per_year=252)
    assert analysis.sharpe_ratio == pytest.approx(expected)


def test_trade_sortino_uses_the_per_trade_return_series() -> None:
    """The trade-level Sortino is the Sortino of the per-trade return series."""
    from quant_trading.risk.metrics import calculate_sortino_ratio

    pnls = [50.0, -20.0, -30.0, 10.0]
    equity_values = [10000.0, 10200.0, 10000.0, 9800.0, 9900.0]
    result = _result_with_trades(pnls, equity_values=equity_values)

    analysis = analyze_trades(result, risk_free_rate=0.02, periods_per_year=252)

    expected_returns = pd.Series([pnl / equity for pnl, equity in zip(pnls, equity_values)])
    expected = calculate_sortino_ratio(expected_returns, 0.02, periods_per_year=252)
    assert analysis.sortino_ratio == pytest.approx(expected)


def test_trade_risk_metrics_are_zero_without_a_usable_equity_curve() -> None:
    """An unusable equity curve yields zero risk metrics instead of raising."""
    result = _result_with_trades([50.0, -20.0, -30.0])
    result.equity_curve = pd.Series(dtype=float)

    analysis = analyze_trades(result)

    assert analysis.sharpe_ratio == 0.0
    assert analysis.sortino_ratio == 0.0


def test_trade_risk_metrics_survive_an_equity_curve_without_dates() -> None:
    """An equity curve that is not indexed by time yields zero risk metrics."""
    result = _result_with_trades([50.0, -20.0, -30.0])
    result.equity_curve = pd.Series([10000.0, 10000.0, 10000.0], index=[0, 1, 2])

    analysis = analyze_trades(result)

    assert analysis.sharpe_ratio == 0.0
    assert analysis.sortino_ratio == 0.0


def test_calculate_consecutive_streaks_uses_chronological_order() -> None:
    """Regression: streaks are temporal, so trades are ordered by timestamp."""
    from datetime import datetime

    from quant_trading.backtest.trade_analysis import _calculate_consecutive_streaks

    trades = pd.DataFrame(
        [
            {"symbol": "AAPL", "pnl": -10.0, "timestamp": datetime(2024, 1, 3)},
            {"symbol": "AAPL", "pnl": 10.0, "timestamp": datetime(2024, 1, 1)},
            {"symbol": "AAPL", "pnl": 10.0, "timestamp": datetime(2024, 1, 2)},
        ]
    )

    max_wins, max_losses, current_streak, current_type = _calculate_consecutive_streaks(trades)

    assert max_wins == 2
    assert max_losses == 1
    assert current_streak == 1
    assert current_type == "loss"


def test_analyze_trades_reports_the_chronological_current_streak() -> None:
    """The reported current streak follows the order the trades happened in."""
    from datetime import datetime, timedelta

    start = datetime(2024, 1, 1)
    rows = []
    for offset, pnl in ((2, -10.0), (0, 10.0), (1, 10.0)):
        timestamp = start + timedelta(days=offset)
        rows.append(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10,
                "price": 100.0,
                "timestamp": timestamp,
                "commission": 0.0,
                "slippage": 0.0,
                "cost": 1000.0,
                "pnl": 0.0,
            }
        )
        rows.append(
            {
                "symbol": "AAPL",
                "action": "sell",
                "quantity": 10,
                "price": 100.0,
                "timestamp": timestamp,
                "commission": 0.0,
                "slippage": 0.0,
                "cost": 1000.0,
                "pnl": pnl,
            }
        )
    trades = pd.DataFrame(rows)
    equity = pd.Series([10000.0, 10000.0, 10000.0], index=pd.date_range(start, periods=3))
    result = BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=BacktestMetrics(),
        start_date=start,
        end_date=start + timedelta(days=2),
        initial_capital=10000.0,
        final_value=10000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )

    analysis = analyze_trades(result)

    assert analysis.max_consecutive_wins == 2
    assert analysis.max_consecutive_losses == 1
    assert analysis.current_streak == 1
    assert analysis.current_streak_type == "loss"


def test_analyze_trades_non_finite_pnl_stays_finite() -> None:
    """Every numeric field stays finite when round-trip PnL holds NaN/inf.

    Non-finite PnL is treated as missing data: the round trips still count as
    trades but are excluded from the win/loss split and from every derived
    PnL statistic.
    """
    import math

    analysis = analyze_trades(
        _result_with_trades([float("nan"), float("inf"), float("-inf"), 50.0, -20.0])
    )

    # Non-finite PnL still counts as a trade but is neither winning nor losing.
    assert analysis.total_trades == 5
    assert analysis.winning_trades == 1
    assert analysis.losing_trades == 1
    assert analysis.win_rate == 0.2

    # Every scalar numeric field is finite.
    for name, value in analysis.to_dict().items():
        if isinstance(value, bool):
            continue
        if isinstance(value, dict):
            for stat in value.values():
                if isinstance(stat, (int, float)) and not isinstance(stat, bool):
                    assert math.isfinite(float(stat)), f"{name} stat is not finite: {stat!r}"
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            assert math.isfinite(float(value)), f"{name} is not finite: {value!r}"


def test_analyze_trades_non_finite_pnl_agrees_with_metrics() -> None:
    """Trade counts and total PnL match calculate_backtest_metrics with dirty PnL."""
    import math

    from quant_trading.backtest.metrics import calculate_backtest_metrics

    pnls = [float("nan"), float("inf"), float("-inf"), 50.0, -20.0]
    result = _result_with_trades(pnls)
    metrics = calculate_backtest_metrics(result.equity_curve, result.trades)
    analysis = analyze_trades(result)

    assert metrics.num_trades == analysis.total_trades == 5
    assert metrics.num_winning_trades == analysis.winning_trades == 1
    assert metrics.num_losing_trades == analysis.losing_trades == 1
    assert metrics.win_rate == pytest.approx(analysis.win_rate)
    assert metrics.total_pnl == pytest.approx(analysis.total_pnl)
    assert math.isfinite(metrics.total_pnl)
    assert math.isfinite(analysis.total_pnl)


def test_analyze_trades_all_non_finite_pnl_stays_finite() -> None:
    """When every round trip has non-finite PnL the analysis still yields zeros."""
    import math

    analysis = analyze_trades(_result_with_trades([float("nan"), float("inf"), float("-inf")]))

    assert analysis.total_trades == 3
    assert analysis.winning_trades == 0
    assert analysis.losing_trades == 0
    assert analysis.win_rate == 0.0
    assert analysis.total_pnl == 0.0
    assert analysis.avg_pnl == 0.0
    assert analysis.median_pnl == 0.0
    assert analysis.std_pnl == 0.0
    assert analysis.expectancy == 0.0
    assert analysis.sharpe_ratio == 0.0
    assert analysis.sortino_ratio == 0.0

    for name, value in analysis.to_dict().items():
        if isinstance(value, bool):
            continue
        if isinstance(value, dict):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            assert math.isfinite(float(value)), f"{name} is not finite: {value!r}"


def _short_result(trades_rows: list[dict[str, Any]]) -> BacktestResult:
    """Build a BacktestResult whose trades are the given short/cover rows."""
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import BacktestMetrics

    trades = pd.DataFrame(trades_rows)
    first = trades["timestamp"].min()
    last = trades["timestamp"].max()
    equity = pd.Series(100000.0, index=pd.date_range(first, last, freq="D"))

    return BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=BacktestMetrics(),
        start_date=first,
        end_date=last,
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )


def _trade(
    symbol: str,
    action: str,
    quantity: float,
    price: float,
    timestamp: datetime,
    pnl: float,
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "action": action,
        "quantity": quantity,
        "price": price,
        "timestamp": timestamp,
        "commission": 0.0,
        "slippage": 0.0,
        "cost": 0.0,
        "pnl": pnl,
    }


def test_short_round_trip_that_wins_counts_as_one_trade() -> None:
    """A short entered below the exit price is a winner: one trade, one holding
    period, and the entry fee is folded into the cover rather than counted as a
    separate losing trade."""
    from datetime import datetime

    result = _short_result(
        [
            _trade("TEST", "short", 200.0, 50.0, datetime(2024, 1, 1), 0.0),
            _trade("TEST", "cover", 200.0, 40.0, datetime(2024, 1, 3), 2000.0),
        ]
    )
    analysis = analyze_trades(result)

    assert analysis.total_trades == 1
    assert analysis.winning_trades == 1
    assert analysis.losing_trades == 0
    assert analysis.win_rate == 1.0
    assert analysis.total_pnl == 2000.0
    assert analysis.avg_holding_period == 2.0
    assert analysis.min_holding_period == 2.0
    assert analysis.max_holding_period == 2.0


def test_short_round_trip_that_loses_counts_as_one_trade() -> None:
    """A short exited above the entry price is a loser: one trade, one holding
    period."""
    from datetime import datetime

    result = _short_result(
        [
            _trade("TEST", "short", 200.0, 40.0, datetime(2024, 1, 1), 0.0),
            _trade("TEST", "cover", 200.0, 50.0, datetime(2024, 1, 3), -2000.0),
        ]
    )
    analysis = analyze_trades(result)

    assert analysis.total_trades == 1
    assert analysis.winning_trades == 0
    assert analysis.losing_trades == 1
    assert analysis.win_rate == 0.0
    assert analysis.total_pnl == -2000.0
    assert analysis.avg_holding_period == 2.0


def test_partially_covered_short_records_one_holding_period_per_cover() -> None:
    """Several covers against one short: each cover is its own trade (mirrors
    the long side selling in parts) and each cover records its own holding
    period against the FIFO short entry."""
    from datetime import datetime

    result = _short_result(
        [
            _trade("TEST", "short", 100.0, 50.0, datetime(2024, 1, 1), 0.0),
            _trade("TEST", "cover", 40.0, 40.0, datetime(2024, 1, 11), 400.0),
            _trade("TEST", "cover", 60.0, 40.0, datetime(2024, 1, 21), 600.0),
        ]
    )
    analysis = analyze_trades(result)

    assert analysis.total_trades == 2
    assert analysis.winning_trades == 2
    assert analysis.losing_trades == 0
    assert analysis.win_rate == 1.0
    assert analysis.total_pnl == 1000.0
    assert abs(analysis.avg_holding_period - 15.0) < 0.001
    assert analysis.min_holding_period == 10.0
    assert analysis.max_holding_period == 20.0
    assert analysis.symbol_stats is not None
    stats = analysis.symbol_stats["TEST"]
    assert stats["total_trades"] == 2
    assert stats["winning_trades"] == 2


def test_short_never_covered_is_not_counted() -> None:
    """A short with no cover is not a round trip: it contributes no trade even
    though its entry booked a (fee) PnL.

    The fee is not lost: it is the PnL of a position that is still open at
    the end of the run, so it is reported apart from the round trips.
    """
    from datetime import datetime

    result = _short_result([_trade("TEST", "short", 100.0, 50.0, datetime(2024, 1, 1), -5.0)])
    analysis = analyze_trades(result)

    assert analysis.total_trades == 0
    assert analysis.winning_trades == 0
    assert analysis.losing_trades == 0
    assert analysis.total_pnl == -5.0
    assert analysis.open_position_pnl == -5.0
    assert analysis.symbol_stats is not None
    assert analysis.symbol_stats["TEST"]["total_pnl"] == -5.0


def test_short_entry_fee_is_folded_into_the_cover() -> None:
    """The short's entry fee belongs to the cover that closes it.

    The entry fee is booked on the short row, but the short row is dropped
    because it is not a round trip on its own. The fee therefore has to be
    added to the cover, otherwise it is lost from the trade statistics.
    """
    from datetime import datetime

    result = _short_result(
        [
            _trade("TEST", "short", 100.0, 50.0, datetime(2024, 1, 1), -5.0),
            _trade("TEST", "cover", 100.0, 40.0, datetime(2024, 1, 3), 1000.0),
        ]
    )

    analysis = analyze_trades(result)

    assert analysis.total_trades == 1
    assert analysis.winning_trades == 1
    assert analysis.losing_trades == 0
    assert analysis.total_pnl == 995.0
    assert analysis.avg_holding_period == 2.0


def test_calculate_consecutive_streaks_without_a_timestamp_column() -> None:
    """Trades that carry no timestamp are counted in the order they are given.

    There is no chronology to sort by, so the given order is the order the
    trades happened in.
    """
    from quant_trading.backtest.trade_analysis import _calculate_consecutive_streaks

    trades = pd.DataFrame(
        [
            {"symbol": "AAPL", "pnl": 10.0},
            {"symbol": "AAPL", "pnl": 20.0},
            {"symbol": "AAPL", "pnl": -5.0},
        ]
    )

    max_wins, max_losses, current_streak, current_type = _calculate_consecutive_streaks(trades)

    assert max_wins == 2
    assert max_losses == 1
    assert current_streak == 1
    assert current_type == "loss"


def test_equity_at_trade_times_returns_nan_for_an_unusable_timestamp() -> None:
    """A trade timestamp that cannot be matched to the equity curve yields NaN.

    The lookup must not raise when a trade carries a timestamp the equity
    curve cannot be searched with; the trade simply has no known equity.
    """
    from quant_trading.backtest.trade_analysis import _equity_at_trade_times

    equity = pd.Series([100.0, 200.0], index=pd.date_range("2024-01-01", periods=2))
    timestamps = pd.Series([pd.Timestamp("2024-01-01"), "not-a-timestamp"])

    resolved = _equity_at_trade_times(equity, timestamps)

    assert resolved.iloc[0] == 100.0
    assert pd.isna(resolved.iloc[1])


def test_calculate_trade_returns_without_a_timestamp_column() -> None:
    """Trades without a timestamp cannot be turned into per-trade returns."""
    from quant_trading.backtest.trade_analysis import _calculate_trade_returns

    trades = pd.DataFrame([{"symbol": "AAPL", "pnl": 10.0}])
    equity = pd.Series([100.0, 200.0], index=pd.date_range("2024-01-01", periods=2))

    returns = _calculate_trade_returns(trades, equity)

    assert len(returns) == 1
    assert returns.isna().all()


def test_analyze_trades_without_an_action_column() -> None:
    """A trades frame without an action column is analysed instead of raising.

    Without an action column there are no entries and exits to pair, so there
    are no round trips and no holding periods, but the trades are still
    counted.
    """
    from datetime import datetime, timedelta

    start = datetime(2024, 1, 1)
    trades = pd.DataFrame(
        [
            {
                "symbol": "AAPL",
                "quantity": 10,
                "price": 100.0,
                "timestamp": start,
                "pnl": 25.0,
            },
            {
                "symbol": "AAPL",
                "quantity": 10,
                "price": 110.0,
                "timestamp": start + timedelta(days=5),
                "pnl": -10.0,
            },
        ]
    )
    equity = pd.Series([10000.0, 10000.0], index=pd.date_range(start, periods=2))
    result = BacktestResult(
        equity_curve=equity,
        trades=trades,
        positions={},
        metrics=BacktestMetrics(),
        start_date=start,
        end_date=start + timedelta(days=1),
        initial_capital=10000.0,
        final_value=10000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )

    analysis = analyze_trades(result)

    assert analysis.total_trades == 2
    assert analysis.winning_trades == 1
    assert analysis.losing_trades == 1
    assert analysis.total_pnl == 15.0
    assert analysis.avg_holding_period == 0.0
    assert analysis.max_holding_period == 0.0


class TestTradeAnalysisFromDict:
    """Tests for TradeAnalysis.from_dict deserialization."""

    def test_from_dict_round_trips_to_dict(self) -> None:
        """from_dict must reconstruct a metrics object equal to its to_dict output."""
        analysis = TradeAnalysis(
            total_trades=4,
            winning_trades=3,
            losing_trades=1,
            win_rate=0.75,
            total_pnl=140.0,
            open_position_pnl=0.0,
            avg_pnl=35.0,
            median_pnl=50.0,
            std_pnl=62.0,
            avg_win=65.0,
            avg_loss=-55.0,
            largest_win=95.0,
            largest_loss=-55.0,
            profit_factor=3.545,
            avg_holding_period=13.0,
            median_holding_period=12.0,
            min_holding_period=9.0,
            max_holding_period=19.0,
            max_consecutive_wins=2,
            max_consecutive_losses=1,
            current_streak=2,
            current_streak_type="win",
            monthly_returns={"2024-01-31": 1.5, "2024-02-29": -0.5},
            weekly_returns={"2024-01-07": 0.5, "2024-01-14": -0.2},
            symbol_stats={
                "AAPL": {
                    "total_trades": 2,
                    "winning_trades": 2,
                    "losing_trades": 0,
                    "win_rate": 1.0,
                    "total_pnl": 167.0,
                    "avg_pnl": 83.5,
                    "avg_win": 83.5,
                    "avg_loss": 0.0,
                    "largest_win": 95.0,
                    "largest_loss": 0.0,
                },
                "MSFT": {
                    "total_trades": 1,
                    "winning_trades": 0,
                    "losing_trades": 1,
                    "win_rate": 0.0,
                    "total_pnl": -55.0,
                    "avg_pnl": -55.0,
                    "avg_win": 0.0,
                    "avg_loss": -55.0,
                    "largest_win": 0.0,
                    "largest_loss": -55.0,
                },
            },
            expectancy=35.0,
            sharpe_ratio=1.2,
            sortino_ratio=1.5,
        )
        reconstructed = TradeAnalysis.from_dict(analysis.to_dict())
        assert reconstructed.total_trades == analysis.total_trades
        assert reconstructed.winning_trades == analysis.winning_trades
        assert reconstructed.losing_trades == analysis.losing_trades
        assert reconstructed.win_rate == analysis.win_rate
        assert reconstructed.total_pnl == analysis.total_pnl
        assert reconstructed.open_position_pnl == analysis.open_position_pnl
        assert reconstructed.avg_pnl == analysis.avg_pnl
        assert reconstructed.median_pnl == analysis.median_pnl
        assert reconstructed.std_pnl == analysis.std_pnl
        assert reconstructed.avg_win == analysis.avg_win
        assert reconstructed.avg_loss == analysis.avg_loss
        assert reconstructed.largest_win == analysis.largest_win
        assert reconstructed.largest_loss == analysis.largest_loss
        assert reconstructed.profit_factor == pytest.approx(analysis.profit_factor)
        assert reconstructed.avg_holding_period == analysis.avg_holding_period
        assert reconstructed.median_holding_period == analysis.median_holding_period
        assert reconstructed.min_holding_period == analysis.min_holding_period
        assert reconstructed.max_holding_period == analysis.max_holding_period
        assert reconstructed.max_consecutive_wins == analysis.max_consecutive_wins
        assert reconstructed.max_consecutive_losses == analysis.max_consecutive_losses
        assert reconstructed.current_streak == analysis.current_streak
        assert reconstructed.current_streak_type == analysis.current_streak_type
        assert reconstructed.monthly_returns == analysis.monthly_returns
        assert reconstructed.weekly_returns == analysis.weekly_returns
        assert reconstructed.symbol_stats == analysis.symbol_stats
        assert reconstructed.expectancy == analysis.expectancy
        assert reconstructed.sharpe_ratio == analysis.sharpe_ratio
        assert reconstructed.sortino_ratio == analysis.sortino_ratio

    def test_from_dict_defaults_missing_keys_to_zero(self) -> None:
        """Missing keys must fall back to the dataclass defaults."""
        analysis = TradeAnalysis.from_dict({"total_trades": 5, "sharpe_ratio": 1.5})

        assert analysis.total_trades == 5
        assert analysis.winning_trades == 0
        assert analysis.losing_trades == 0
        assert analysis.win_rate == 0.0
        assert analysis.total_pnl == 0.0
        assert analysis.open_position_pnl == 0.0
        assert analysis.avg_pnl == 0.0
        assert analysis.median_pnl == 0.0
        assert analysis.std_pnl == 0.0
        assert analysis.avg_win == 0.0
        assert analysis.avg_loss == 0.0
        assert analysis.largest_win == 0.0
        assert analysis.largest_loss == 0.0
        assert analysis.profit_factor == 0.0
        assert analysis.avg_holding_period == 0.0
        assert analysis.median_holding_period == 0.0
        assert analysis.min_holding_period == 0.0
        assert analysis.max_holding_period == 0.0
        assert analysis.max_consecutive_wins == 0
        assert analysis.max_consecutive_losses == 0
        assert analysis.current_streak == 0
        assert analysis.current_streak_type == ""
        assert analysis.monthly_returns is None
        assert analysis.weekly_returns is None
        assert analysis.symbol_stats is None
        assert analysis.expectancy == 0.0
        assert analysis.sharpe_ratio == 1.5
        assert analysis.sortino_ratio == 0.0

    def test_from_dict_preserves_integer_trade_counts(self) -> None:
        """Integer trade-count fields must survive a dictionary round-trip."""
        analysis = TradeAnalysis(total_trades=7, winning_trades=4, losing_trades=3)
        reconstructed = TradeAnalysis.from_dict(analysis.to_dict())
        assert reconstructed.total_trades == 7
        assert reconstructed.winning_trades == 4
        assert reconstructed.losing_trades == 3
        assert isinstance(reconstructed.total_trades, int)
        assert isinstance(reconstructed.winning_trades, int)
        assert isinstance(reconstructed.losing_trades, int)


class TestTradeAnalysisToDictPostMutationCoercion:
    """Post-construction mutation of ``TradeAnalysis`` fields is sanitized.

    ``TradeAnalysis.to_dict`` gates every field it reads: each float field
    is gated through the strict local ``_plain`` (a finite non-bool
    ``Real`` --- including ``int``/``np.float64``/``np.int64``/``Fraction`` ---
    becomes a plain ``float`` equal to the stored value, finite negatives and
    out-of-range values preserved exactly; bool/``np.bool_``/``Decimal``/
    ``str``/``None``/list/non-finite/oversized -> plain ``0.0``), and each
    count field is gated through a plain-``int`` preserving gate (a finite
    non-bool integral incl. integral floats/``Fraction``/``np.int64`` ->
    plain ``int`` equal value; unusable/non-integral -> plain ``0``).
    ``current_streak_type`` keeps its value only when it is a ``str``
    (else ``""``). The ``monthly_returns``/``weekly_returns`` mappings are
    copied with plain-``float`` values and ``symbol_stats`` is copied with
    each known count/float key gated by its declared type; a non-mapping
    container serializes as ``None``. Numeric strings are never parsed,
    stored fields are never mutated, and range validation remains
    ``from_dict``'s job.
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
        "3.14",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    FLOAT_FIELDS = (
        "win_rate",
        "total_pnl",
        "open_position_pnl",
        "avg_pnl",
        "median_pnl",
        "std_pnl",
        "avg_win",
        "avg_loss",
        "largest_win",
        "largest_loss",
        "profit_factor",
        "avg_holding_period",
        "median_holding_period",
        "min_holding_period",
        "max_holding_period",
        "expectancy",
        "sharpe_ratio",
        "sortino_ratio",
    )
    INT_FIELDS = (
        "total_trades",
        "winning_trades",
        "losing_trades",
        "max_consecutive_wins",
        "max_consecutive_losses",
        "current_streak",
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
    FINITE_VALUES = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
    )

    @staticmethod
    def _make() -> TradeAnalysis:
        return TradeAnalysis(
            total_trades=3,
            winning_trades=2,
            losing_trades=1,
            win_rate=0.75,
            total_pnl=1250.5,
            open_position_pnl=0.0,
            avg_pnl=35.0,
            median_pnl=50.0,
            std_pnl=62.0,
            avg_win=65.0,
            avg_loss=-55.0,
            largest_win=95.0,
            largest_loss=-55.0,
            profit_factor=3.545,
            avg_holding_period=13.0,
            median_holding_period=12.0,
            min_holding_period=9.0,
            max_holding_period=19.0,
            max_consecutive_wins=2,
            max_consecutive_losses=1,
            current_streak=2,
            current_streak_type="win",
            monthly_returns={"2024-01-31": 1.5, "2024-02-29": -0.5},
            weekly_returns={"2024-01-07": 0.5, "2024-01-14": -0.2},
            symbol_stats={
                "AAPL": {
                    "total_trades": 2,
                    "winning_trades": 2,
                    "losing_trades": 0,
                    "win_rate": 1.0,
                    "total_pnl": 167.0,
                    "avg_pnl": 83.5,
                    "avg_win": 83.5,
                    "avg_loss": 0.0,
                    "largest_win": 95.0,
                    "largest_loss": 0.0,
                },
                "MSFT": {
                    "total_trades": 1,
                    "winning_trades": 0,
                    "losing_trades": 1,
                    "win_rate": 0.0,
                    "total_pnl": -55.0,
                    "avg_pnl": -55.0,
                    "avg_win": 0.0,
                    "avg_loss": -55.0,
                    "largest_win": 0.0,
                    "largest_loss": -55.0,
                },
            },
            expectancy=35.0,
            sharpe_ratio=1.2,
            sortino_ratio=1.5,
        )

    @staticmethod
    def _constructed_expected() -> dict[str, object]:
        """Expected dict for a freshly constructed analysis (keys only, values vary)."""
        return {
            "total_trades": 3,
            "winning_trades": 2,
            "losing_trades": 1,
            "win_rate": 0.75,
            "total_pnl": 1250.5,
            "open_position_pnl": 0.0,
            "avg_pnl": 35.0,
            "median_pnl": 50.0,
            "std_pnl": 62.0,
            "avg_win": 65.0,
            "avg_loss": -55.0,
            "largest_win": 95.0,
            "largest_loss": -55.0,
            "profit_factor": 3.545,
            "avg_holding_period": 13.0,
            "median_holding_period": 12.0,
            "min_holding_period": 9.0,
            "max_holding_period": 19.0,
            "max_consecutive_wins": 2,
            "max_consecutive_losses": 1,
            "current_streak": 2,
            "current_streak_type": "win",
            "monthly_returns": {"2024-01-31": 1.5, "2024-02-29": -0.5},
            "weekly_returns": {"2024-01-07": 0.5, "2024-01-14": -0.2},
            "symbol_stats": {
                "AAPL": {
                    "total_trades": 2,
                    "winning_trades": 2,
                    "losing_trades": 0,
                    "win_rate": 1.0,
                    "total_pnl": 167.0,
                    "avg_pnl": 83.5,
                    "avg_win": 83.5,
                    "avg_loss": 0.0,
                    "largest_win": 95.0,
                    "largest_loss": 0.0,
                },
                "MSFT": {
                    "total_trades": 1,
                    "winning_trades": 0,
                    "losing_trades": 1,
                    "win_rate": 0.0,
                    "total_pnl": -55.0,
                    "avg_pnl": -55.0,
                    "avg_win": 0.0,
                    "avg_loss": -55.0,
                    "largest_win": 0.0,
                    "largest_loss": -55.0,
                },
            },
            "expectancy": 35.0,
            "sharpe_ratio": 1.2,
            "sortino_ratio": 1.5,
        }

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_float_field_unusable_serializes_zero(self, field: str, bad: object) -> None:
        """A mutated unusable float field serializes as plain ``0.0``."""
        analysis = self._make()
        setattr(analysis, field, bad)
        data = analysis.to_dict()
        assert getattr(analysis, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        json.dumps(data)

    @pytest.mark.parametrize("field", INT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_INT_VALUES)
    def test_int_field_unusable_serializes_zero_int(self, field: str, bad: object) -> None:
        """A mutated unusable int field serializes as plain ``0``."""
        analysis = self._make()
        setattr(analysis, field, bad)
        data = analysis.to_dict()
        assert getattr(analysis, field) is bad
        assert data[field] == 0
        assert type(data[field]) is int
        json.dumps(data)

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_float_field_finite_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated float field serializes as a plain ``float``."""
        analysis = self._make()
        setattr(analysis, field, mutated)
        data = analysis.to_dict()
        assert getattr(analysis, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        json.dumps(data)

    @pytest.mark.parametrize("field", INT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", GOOD_INT_VALUES)
    def test_int_field_integral_serializes_plain_int(
        self, field: str, mutated: object, expected_value: int
    ) -> None:
        """A finite integral mutated int field serializes as a plain ``int``."""
        analysis = self._make()
        setattr(analysis, field, mutated)
        data = analysis.to_dict()
        assert getattr(analysis, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is int
        json.dumps(data)

    def test_current_streak_type_non_str_serializes_empty(self) -> None:
        """A mutated non-str current_streak_type serializes as empty string."""
        analysis = self._make()
        analysis.current_streak_type = 123  # type: ignore[assignment]
        data = analysis.to_dict()
        assert data["current_streak_type"] == ""
        json.dumps(data)

    def test_monthly_returns_non_mapping_serializes_none(self) -> None:
        """A mutated non-mapping monthly_returns serializes as ``None``."""
        analysis = self._make()
        analysis.monthly_returns = "not a mapping"  # type: ignore[assignment]
        data = analysis.to_dict()
        assert data["monthly_returns"] is None
        json.dumps(data)

    def test_constructed_state_serializes_correctly(self) -> None:
        """A freshly constructed analysis serializes with correct structure."""
        analysis = self._make()
        data = analysis.to_dict()
        expected = self._constructed_expected()
        assert data == expected
        json.dumps(data)

    def test_round_trip_constructed(self) -> None:
        """A constructed analysis round-trips through from_dict/to_dict."""
        analysis = self._make()
        data = analysis.to_dict()
        restored = TradeAnalysis.from_dict(data)
        restored_data = restored.to_dict()
        assert restored_data == data
        json.dumps(restored_data)

    def test_all_bad_mutation_round_trip_stabilizes_on_cycle_2(self) -> None:
        """Mutating all gated fields to bad values stabilizes on the second cycle.

        Note: ``from_dict`` validates some fields (e.g. profit_factor >= 0,
        trade counts >= 0), so we test round-trip with valid but non-default
        values for the constrained fields and bad values for the unconstrained
        fields.
        """
        analysis = self._make()
        # Mutate unconstrained float fields to bad values
        for field in self.FLOAT_FIELDS:
            if field not in ("profit_factor",):
                setattr(analysis, field, Decimal(5))
        # Mutate int fields to bad values
        for field in self.INT_FIELDS:
            setattr(analysis, field, "x")
        # Use valid values for constrained fields (must be >= 0 for from_dict)
        analysis.profit_factor = 2.0
        analysis.total_trades = 10
        analysis.winning_trades = 6
        analysis.losing_trades = 4
        analysis.max_consecutive_wins = 3
        analysis.max_consecutive_losses = 2
        analysis.current_streak = 1
        data1 = analysis.to_dict()
        # Float fields mutated to bad should be 0.0 (except profit_factor)
        for field in self.FLOAT_FIELDS:
            if field != "profit_factor":
                assert data1[field] == 0.0, f"Field {field} should be 0.0"
        # Int fields that were mutated to bad should be 0
        # But the ones we set to valid values should be preserved
        assert data1["total_trades"] == 10
        assert data1["winning_trades"] == 6
        assert data1["losing_trades"] == 4
        assert data1["max_consecutive_wins"] == 3
        assert data1["max_consecutive_losses"] == 2
        assert data1["current_streak"] == 1
        assert data1["profit_factor"] == 2.0
        # Restore with valid values
        restored = TradeAnalysis.from_dict(data1)
        data2 = restored.to_dict()
        # Second cycle should be identical (stabilized)
        assert data2 == data1


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
