import math

import pytest

from quant_trading.portfolio.portfolio import Portfolio
from quant_trading.portfolio.rebalancer import RebalanceAction, Rebalancer
from quant_trading.risk.manager import RiskManager
from quant_trading.strategies.base import Signal


def test_execute_actions_unknown_action_raises() -> None:
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    rebalancer = Rebalancer(portfolio)
    with pytest.raises(ValueError):
        rebalancer.execute_actions(
            [RebalanceAction(symbol="AAPL", action="short", quantity=10)], prices={"AAPL": 100.0}
        )


def test_execute_actions_hold_and_zero_quantity() -> None:
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    portfolio.add_holding("AAPL", 10, 100.0)
    rebalancer = Rebalancer(portfolio)
    # hold action
    results = rebalancer.execute_actions(
        [RebalanceAction(symbol="AAPL", action="hold", quantity=0)], prices={"AAPL": 100.0}
    )
    assert results[0].executed_quantity == 0.0
    # zero quantity buy/sell
    results = rebalancer.execute_actions(
        [RebalanceAction(symbol="AAPL", action="buy", quantity=0)], prices={"AAPL": 100.0}
    )
    assert results[0].executed_quantity == 0.0


def test_risk_adjust_buy_no_room_left() -> None:
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    rm = RiskManager(initial_capital=100000.0, max_position_size=0.01)
    rebalancer = Rebalancer(portfolio, risk_manager=rm)
    # position at limit already
    from quant_trading.portfolio.rebalancer import _RebalancePlan

    plan = _RebalancePlan(
        cash=50000, fee_rate=0.0, positions={"AAPL": 100.0}
    )  # already has position
    # max position value = min(0.01*100000, max_value) but need to look up limits
    # try to buy more - should return 0 if room <= 0
    result = rebalancer._risk_adjust_buy(plan, "AAPL", 10.0, 100.0, 100000.0)
    assert result == 0.0


def test_rebalancer_iso_none_returns_none() -> None:
    """_iso(None) returns None (rebalancer.py:43)."""
    from quant_trading.portfolio.rebalancer import _iso

    assert _iso(None) is None


def test_rebalancer_iso_datetime_returns_isoformat() -> None:
    """_iso(datetime) returns its ISO-8601 string (rebalancer.py:44)."""
    from datetime import datetime

    from quant_trading.portfolio.rebalancer import _iso

    dt = datetime(2024, 1, 2, 3, 4, 5)
    assert _iso(dt) == "2024-01-02T03:04:05"


def test_rebalancer_coerce_datetime_branches() -> None:
    """_coerce_datetime covers the None/datetime/str/fallback branches
    (rebalancer.py:50-55)."""
    from datetime import datetime

    from quant_trading.portfolio.rebalancer import _coerce_datetime

    assert _coerce_datetime(None) is None
    dt = datetime(2024, 1, 2, 3, 4, 5)
    assert _coerce_datetime(dt) is dt
    assert _coerce_datetime("2024-01-02T03:04:05") == dt
    assert _coerce_datetime(12345) is None
    # A malformed (non-ISO) string is not coercible and yields None, not a raise.
    assert _coerce_datetime("not-a-date") is None


def test_rebalance_action_from_dict_malformed_timestamp_is_epoch() -> None:
    """RebalanceAction.from_dict falls back to the epoch for a malformed timestamp."""
    from datetime import datetime

    from quant_trading.portfolio.rebalancer import RebalanceAction

    action = RebalanceAction.from_dict(
        {"symbol": "AAPL", "action": "buy", "quantity": 1, "price": 10.0, "timestamp": "not-a-date"}
    )
    assert action.timestamp == datetime(1970, 1, 1)


def test_set_target_allocation_rejects_non_finite_weight() -> None:
    """set_target_allocation rejects NaN and infinite weights."""
    rebalancer = Rebalancer(Portfolio(cash=100000.0, initial_capital=100000.0))
    with pytest.raises(ValueError, match="invalid target_allocation"):
        rebalancer.set_target_allocation({"AAPL": float("nan")})
    with pytest.raises(ValueError, match="invalid target_allocation"):
        rebalancer.set_target_allocation({"AAPL": float("inf")})
    with pytest.raises(ValueError, match="invalid target_allocation"):
        rebalancer.set_target_allocation({"AAPL": float("-inf")})


def test_set_target_allocation_rejects_non_numeric_weight() -> None:
    """set_target_allocation rejects non-numeric weights with ValueError, not TypeError."""
    rebalancer = Rebalancer(Portfolio(cash=100000.0, initial_capital=100000.0))
    with pytest.raises(ValueError, match="invalid target_allocation"):
        rebalancer.set_target_allocation({"AAPL": "0.5"})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="invalid target_allocation"):
        rebalancer.set_target_allocation({"AAPL": None})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="invalid target_allocation"):
        rebalancer.set_target_allocation({"AAPL": True})


def test_rebalance_plan_sanitizes_non_finite_fee_rate() -> None:
    """_RebalancePlan.__post_init__ sanitizes non-finite fee_rate to 0.0 (rebalancer.py:369-370)."""
    from quant_trading.portfolio.rebalancer import _RebalancePlan

    for bad in (float("nan"), float("inf"), float("-inf")):
        plan = _RebalancePlan(cash=1000.0, fee_rate=bad)
        assert plan.fee_rate == 0.0
    assert _RebalancePlan(cash=1000.0, fee_rate=0.001).fee_rate == 0.001


def test_risk_adjust_execution_buy_rejects_non_finite_inputs() -> None:
    """_risk_adjust_execution_buy returns 0.0 for non-finite quantity/price/total_value (rebalancer.py:823-829)."""
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    rebalancer = Rebalancer(portfolio)

    assert rebalancer._risk_adjust_execution_buy("AAPL", float("nan"), 100.0) == 0.0
    assert rebalancer._risk_adjust_execution_buy("AAPL", 10.0, float("inf")) == 0.0
    assert rebalancer._risk_adjust_execution_buy("AAPL", float("-inf"), 100.0) == 0.0
    assert rebalancer._risk_adjust_execution_buy("AAPL", 10.0, float("nan")) == 0.0

    portfolio.total_value = float("nan")
    assert rebalancer._risk_adjust_execution_buy("AAPL", 10.0, 100.0) == 0.0
    portfolio.total_value = float("inf")
    assert rebalancer._risk_adjust_execution_buy("AAPL", 10.0, 100.0) == 0.0


def test_risk_adjust_buy_rejects_non_finite_inputs() -> None:
    """_risk_adjust_buy returns 0.0 for non-finite quantity/price/total_value (rebalancer.py:1170-1175)."""
    from quant_trading.portfolio.rebalancer import _RebalancePlan

    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    rm = RiskManager(initial_capital=100000.0, max_position_size=0.01)
    rebalancer = Rebalancer(portfolio, risk_manager=rm)
    plan = _RebalancePlan(cash=50000.0, fee_rate=0.0, positions={})

    assert rebalancer._risk_adjust_buy(plan, "AAPL", float("nan"), 100.0, 100000.0) == 0.0
    assert rebalancer._risk_adjust_buy(plan, "AAPL", 10.0, float("inf"), 100000.0) == 0.0
    assert rebalancer._risk_adjust_buy(plan, "AAPL", float("-inf"), 100.0, 100000.0) == 0.0
    assert rebalancer._risk_adjust_buy(plan, "AAPL", 10.0, float("nan"), 100000.0) == 0.0
    assert rebalancer._risk_adjust_buy(plan, "AAPL", 10.0, 100.0, float("inf")) == 0.0
    assert rebalancer._risk_adjust_buy(plan, "AAPL", 10.0, 100.0, float("-inf")) == 0.0


def test_generate_rebalance_actions_tolerates_non_finite_prices() -> None:
    """generate_rebalance_actions never crashes or emits non-finite quantities
    when the prices map contains NaN/inf (rebalancer.py:631)."""
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    portfolio.add_holding("AAPL", 100, 150.0)
    portfolio.add_holding("MSFT", 100, 300.0)
    rebalancer = Rebalancer(
        portfolio,
        target_allocation={"AAPL": 0.4, "MSFT": 0.6},
        rebalance_threshold=0.05,
    )
    actions = rebalancer.generate_rebalance_actions(
        prices={"AAPL": float("nan"), "MSFT": float("inf"), "GOOGL": float("-inf")}
    )
    assert isinstance(actions, list)
    for action in actions:
        assert math.isfinite(action.quantity)
        assert action.quantity >= 0.0


def test_generate_rebalance_actions_tolerates_non_finite_signals() -> None:
    """generate_rebalance_actions never crashes on signals with NaN/inf
    strength or price (rebalancer.py:631)."""
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    rebalancer = Rebalancer(portfolio)
    signals = [
        Signal(symbol="GOOGL", action="buy", strength=float("nan"), price=float("inf")),
        Signal(symbol="MSFT", action="sell", strength=float("inf"), price=float("nan")),
        Signal(symbol="AAPL", action="buy", strength=1.0, price=float("nan")),
    ]
    actions = rebalancer.generate_rebalance_actions(signals=signals, prices={"GOOGL": 150.0})
    assert isinstance(actions, list)
    for action in actions:
        assert math.isfinite(action.quantity)
        assert action.quantity >= 0.0


def test_execute_actions_tolerates_non_finite_quantity() -> None:
    """execute_actions never crashes on an action with a non-finite quantity
    and reports an executed quantity of 0.0 (rebalancer.py:937)."""
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    portfolio.add_holding("AAPL", 100, 150.0)
    rebalancer = Rebalancer(portfolio)
    executions = rebalancer.execute_actions(
        [
            RebalanceAction(symbol="AAPL", action="buy", quantity=float("nan")),
            RebalanceAction(symbol="AAPL", action="sell", quantity=float("inf")),
            RebalanceAction(symbol="AAPL", action="sell", quantity=float("-inf")),
        ],
        prices={"AAPL": 150.0},
    )
    assert len(executions) == 3
    for execution in executions:
        assert math.isfinite(execution.executed_quantity)
        assert execution.executed_quantity >= 0.0
