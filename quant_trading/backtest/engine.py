"""Backtest engine for strategy validation.

The engine fetches market data for a set of symbols over a date range,
generates trading signals.

from registered strategies on each bar, executes
the signals against a :class:`~quant_trading.portfolio.portfolio.Portfolio`,
and records the resulting equity curve and trades. It is the core entry
point for offline backtesting and is exercised by the test suite with
synthetic data so that no network access is required.

Examples:
    >>> from datetime import datetime, timedelta
    >>> from quant_trading.backtest.engine import BacktestEngine, run_backtest
    >>> from quant_trading.config.settings import BacktestConfig
    >>> from quant_trading.data.providers import DataManager
    >>> from quant_trading.data.synthetic import create_synthetic_provider
    >>> from quant_trading.strategies.examples import MovingAverageCrossover
    >>> symbols = ["AAPL"]
    >>> end = datetime(2023, 12, 31)
    >>> start = end - timedelta(days=100)
    >>> provider = create_synthetic_provider(symbols, days=100, seed=42, end_date=end)
    >>> data_manager = DataManager([provider])
    >>> engine = BacktestEngine(
    ...     config=BacktestConfig(initial_capital=100000.0),
    ...     data_manager=data_manager,
    ... )
    >>> engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
    >>> result = engine.run(symbols, start, end)
    >>> result is not None
    True
    >>> bool(result.final_value >= result.initial_capital * 0.5)
    True

    Use the convenience function to run a single strategy offline::

    >>> from quant_trading.backtest.engine import run_backtest
    >>> result = run_backtest(
    ...     strategy=MovingAverageCrossover(fast_period=5, slow_period=20),
    ...     symbols=symbols,
    ...     start=start,
    ...     end=end,
    ...     initial_capital=100000.0,
    ...     data_manager=data_manager,
    ... )
    >>> result.trades is not None
    True

"""

from __future__ import annotations

__all__ = [
    "BacktestEngine",
    "BacktestResult",
    "Trade",
    "get_default_data_manager",
    "reset_default_data_manager",
    "run_backtest",
]

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import pandas as pd

from quant_trading.backtest.metrics import BacktestMetrics
from quant_trading.config.settings import (
    BacktestConfig,
    Config,
    DataConfig,
    PortfolioConfig,
    RiskConfig,
)
from quant_trading.data.providers import DataManager, create_data_manager_from_config
from quant_trading.portfolio.portfolio import Holding, Portfolio
from quant_trading.risk.manager import RiskAttribution, RiskManager
from quant_trading.strategies.base import Signal, Strategy

if TYPE_CHECKING:
    from quant_trading.backtest.analysis import BacktestRegimeAnalysis
    from quant_trading.backtest.trade_analysis import TradeAnalysis
    from quant_trading.monte_carlo.simulator import MonteCarloResult

_default_data_manager: DataManager | None = None


def _coerce_finite_float(value: Any) -> float | None:
    """Return ``value`` as a plain ``float`` if it is a finite non-bool Real.

    Booleans (including ``np.bool_``), non-``Real`` values (``Decimal``,
    ``str``, ``None``, ...), non-finite values, and oversized reals whose
    ``float()`` conversion overflows all return ``None`` so callers can
    sanitize them instead of leaking ``TypeError``/``OverflowError``.
    Numeric strings are *not* parsed. Mirrors the local helpers in
    ``strategies/base.py``, ``portfolio/portfolio.py``, and
    ``risk/manager.py``.

    Args:
        value: The value to coerce to a finite float.

    Returns:
        A plain ``float`` if ``value`` is a finite non-bool ``Real``, otherwise ``None``.

    Examples:
        >>> _coerce_finite_float(1.5)
        1.5
        >>> _coerce_finite_float(42)
        42.0
        >>> _coerce_finite_float(float("nan"))
        >>> _coerce_finite_float(float("inf"))
        >>> _coerce_finite_float("not a number")
        >>> _coerce_finite_float(None)
        >>> _coerce_finite_float(True)
        >>> _coerce_finite_float(False)
        >>> _coerce_finite_float("3.14")
    """
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return result if math.isfinite(result) else None


def _require_finite_order_quantity(
    quantity: float,
    *,
    symbol: str,
    action: str,
    price: float,
) -> None:
    """Raise when a computed order size is NaN or infinite.

    Args:
        quantity: The computed order quantity.
        symbol: Symbol being traded, used in the error message.
        action: Action being executed, used in the error message.
        price: Execution price, used in the error message.

    Raises:
        ValueError: If ``quantity`` is NaN or infinite.

    Examples:
        >>> try:
        ...     _require_finite_order_quantity(
        ...         float("inf"), symbol="AAA", action="buy", price=1.0
        ...     )
        ... except ValueError as exc:
        ...     print(exc)
        Cannot execute a buy for 'AAA': computed quantity inf is not finite at price 1.0.

    """
    if math.isfinite(quantity):
        return
    raise ValueError(
        f"Cannot execute a {action} for {symbol!r}: computed quantity "
        f"{quantity!r} is not finite at price {price!r}."
    )


def _iso(value: datetime | None) -> str | None:
    """Return ISO-8601 string for a datetime, or None for anything else.

    A ``datetime`` (including ``pd.Timestamp``, a ``datetime`` subclass)
    whose ``isoformat()`` succeeds and returns a ``str`` serializes to that
    string, and ``None`` serializes as ``None``, as before. Every other
    value — a ``str`` (never parsed at serialization time), a plain
    ``date``/``time``, a number, a ``Decimal``, a broken-``isoformat``
    subclass, or a non-``str`` ``isoformat()`` result — serializes as
    ``None`` so a post-construction mutation cannot leak at ``to_dict``
    or break ``json.dumps``. The input is never mutated. Mirrors the
    local helpers in ``portfolio/rebalancer.py`` and ``risk/limits.py``.

    Args:
        value: A ``datetime`` object (or ``None``) to serialize.

    Returns:
        An ISO-8601 string if ``value`` is a valid ``datetime``, otherwise ``None``.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.backtest.engine import _iso
        >>> _iso(datetime(2024, 1, 15, 12, 30, 45))
        '2024-01-15T12:30:45'
        >>> _iso(None)
        >>> _iso("2024-01-15T12:30:45")

    """
    if not isinstance(value, datetime):
        return None
    try:
        serialized = value.isoformat()
    except Exception:  # noqa: BLE001
        return None
    return serialized if isinstance(serialized, str) else None


def _plain_signal_strength(signal: Signal) -> float:
    """Return a signal's strength as a plain finite float (unusable → ``0.0``).

    A signal mutated after construction (``str``/``Decimal``/oversized/bool
    strength assigned directly) would otherwise leak ``TypeError``/
    ``OverflowError`` at the sizing multiplications, or trade as ``1`` for a
    bool. Coercing locally preserves finite numpy/Fraction/int strengths and
    never mutates the signal.

    Args:
        signal: The signal whose strength to extract and sanitize.

    Returns:
        A plain finite ``float`` strength, or ``0.0`` if the strength is
        unusable (non-finite, bool, non-Real, etc.).

    Examples:
        >>> from quant_trading.strategies.base import Signal
        >>> s = Signal("AAPL", 1, 0.5)
        >>> _plain_signal_strength(s)
        0.5
        >>> s = Signal("AAPL", 1, float("nan"))
        >>> _plain_signal_strength(s)
        0.0
        >>> s = Signal("AAPL", 1, float("inf"))
        >>> _plain_signal_strength(s)
        0.0
        >>> s = Signal("AAPL", 1, "strong")
        >>> _plain_signal_strength(s)
        0.0
        >>> s = Signal("AAPL", 1, None)
        >>> _plain_signal_strength(s)
        0.0
    """
    strength = _coerce_finite_float(signal.strength)
    return strength if strength is not None else 0.0


def get_default_data_manager() -> DataManager:
    """Get or create the module-level default DataManager with YFinanceProvider.

    Returns a shared DataManager instance that can be reused across backtest
    runs. The manager is created lazily on first access and uses a
    YFinanceProvider with default cache settings.

    Returns:
        The shared default :class:`~quant_trading.data.providers.DataManager`
        instance.

    Examples:
        >>> reset_default_data_manager()
        >>> dm = get_default_data_manager()
        >>> type(dm).__name__
        'DataManager'

    """
    global _default_data_manager
    if _default_data_manager is None:
        from quant_trading.data.yfinance_provider import YFinanceProvider

        _default_data_manager = DataManager([YFinanceProvider()])
    return _default_data_manager


def reset_default_data_manager() -> None:
    """Reset the module-level default DataManager.

    Useful for testing to ensure a fresh DataManager with cleared cache.

    Returns:
        None.

    Examples:
        >>> reset_default_data_manager() is None
        True

    """
    global _default_data_manager
    _default_data_manager = None


@dataclass
class Trade:
    """Represents a single trade.

    Attributes:
        symbol: Traded symbol.
        action: Trade action ("buy", "sell", "short", or "cover"). A "buy"
            opens or adds to a long position, a "sell" reduces or closes one,
            a "short" opens or adds to a short position, and a "cover" reduces
            or closes one.
        quantity: Number of units traded. It is always positive; the action
            says which way the trade went.
        price: Execution price.
        timestamp: Trade timestamp.
        commission: Commission rate applied.
        slippage: Slippage rate applied.
        realized_pnl: Realized PnL. It is 0.0 when a position is opened and
            holds the PnL of the closed part when a position is reduced. A
            short entry books the entry fee it paid, because a short keeps
            the raw execution price as its cost basis.

    """

    symbol: str
    action: str  # 'buy', 'sell', 'short', 'cover'
    quantity: float
    price: float
    timestamp: datetime
    commission: float = 0.0
    slippage: float = 0.0
    realized_pnl: float = 0.0

    @property
    def cost(self) -> float:
        """Total cost of the trade including commission and slippage.

        Buys and covers are charged (cost is increased) and sells and shorts
        are credited (cost is reduced) by the commission and slippage rates.

        Returns:
            The gross trade value adjusted for commission and slippage as a
            plain ``float``. Each of ``quantity``, ``price``, ``commission``
            and ``slippage`` is coerced through the module's strict
            ``_coerce_finite_float``: a finite non-bool ``Real`` becomes a
            plain ``float`` (finite negatives preserved); bool/``np.bool_``,
            ``Decimal``, ``str`` (numeric strings are never parsed), ``None``,
            list, non-finite and oversized values yield plain ``0.0``. The
            final result is likewise coerced, so an overflowing multiplication
            yields ``0.0`` instead of ``inf``. Stored fields are never
            mutated.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.backtest.engine import Trade
            >>> t = Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=datetime(2024, 1, 1))
            >>> t.cost
            15000.0
            >>> from decimal import Decimal
            >>> t = Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=datetime(2024, 1, 1), commission=Decimal("0.001"))
            >>> t.cost
            0.0
            >>> t.quantity = "x"
            >>> t.cost
            0.0
            >>> t = Trade(symbol="AAPL", action="buy", quantity=100, price=None, timestamp=datetime(2024, 1, 1))
            >>> t.cost
            0.0
            >>> t.quantity = True
            >>> t.cost
            0.0
            >>> t = Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=datetime(2024, 1, 1), commission=0.001, slippage=0.0005)
            >>> t.cost
            15022.499999999998

        """
        quantity = _coerce_finite_float(self.quantity)
        price = _coerce_finite_float(self.price)
        commission = _coerce_finite_float(self.commission)
        slippage = _coerce_finite_float(self.slippage)
        if quantity is None or price is None or commission is None or slippage is None:
            return 0.0
        base = quantity * price
        if self.action in ("buy", "cover"):
            result = base * (1 + commission + slippage)
        else:
            result = base * (1 - commission - slippage)
        coerced = _coerce_finite_float(result)
        return coerced if coerced is not None else 0.0

    @property
    def fee(self) -> float:
        """Total commission and slippage charged for this trade.

                The fee is always paid on the gross trade value, so it is positive
                for both buys and sells.

                Returns:
            ``quantity * price * (commission + slippage)`` as a plain
            ``float``. Each operand is coerced through the module's strict
            ``_coerce_finite_float``: a finite non-bool ``Real`` becomes a
            plain ``float``; bool/``np.bool_``, ``Decimal``, ``str`` (numeric
            strings are never parsed), ``None``, list, non-finite and oversized
            values yield plain ``0.0``. An overflowing result yields ``0.0``.
            Stored fields are never mutated.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.backtest.engine import Trade
            >>> buy = Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=datetime(2024, 1, 1), commission=0.001, slippage=0.0005)
            >>> buy.fee
            22.5
            >>> buy.quantity = "x"
            >>> buy.fee
            0.0
            >>> from decimal import Decimal
            >>> buy = Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=datetime(2024, 1, 1), commission=Decimal("5"))
            >>> buy.fee
            0.0
            >>> buy.price = None
            >>> buy.fee
            0.0

        """
        quantity = _coerce_finite_float(self.quantity)
        price = _coerce_finite_float(self.price)
        commission = _coerce_finite_float(self.commission)
        slippage = _coerce_finite_float(self.slippage)
        if quantity is None or price is None or commission is None or slippage is None:
            return 0.0
        coerced = _coerce_finite_float(quantity * price * (commission + slippage))
        return coerced if coerced is not None else 0.0

    @property
    def pnl(self) -> float:
        """Realized PnL for this trade.

        Returns:
            The realized PnL as a plain ``float``. ``realized_pnl`` is
            coerced through the module's strict ``_coerce_finite_float``: a
            finite non-bool ``Real`` becomes a plain ``float`` (finite
            negatives preserved); bool/``np.bool_``, ``Decimal``, ``str``,
            ``None``, list, non-finite and oversized values yield plain
            ``0.0``. Stored fields are never mutated.

        Examples:
            >>> from datetime import datetime
            >>> from decimal import Decimal
            >>> from quant_trading.backtest.engine import Trade
            >>> t = Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=datetime(2024, 1, 1))
            >>> t.pnl
            0.0
            >>> t.realized_pnl = -25.0
            >>> t.pnl
            -25.0
            >>> t.realized_pnl = Decimal(5)
            >>> t.pnl
            0.0
            >>> t.realized_pnl = "x"
            >>> t.pnl
            0.0
            >>> t.realized_pnl = float("nan")
            >>> t.pnl
            0.0

        """
        coerced = _coerce_finite_float(self.realized_pnl)
        return coerced if coerced is not None else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the trade to a plain dictionary.

        ``symbol``/``action`` are type-gated: a ``str`` (incl. ``str``
        subclass/``np.str_``) passes through unchanged (with no enum
        validation on ``action``), while every other value serializes as
        the ``from_dict`` default (``""`` for ``symbol``, ``"hold"`` for
        ``action``) without mutating the stored field, so ``json.dumps``
        works for those fields. ``timestamp`` is serialized through
        :func:`_iso` (see its contract for post-construction mutations);
        note ``from_dict`` maps a ``None`` timestamp to the epoch
        ``datetime(1970, 1, 1)``. The numeric fields ``quantity``,
        ``price``, ``commission``, ``slippage``, and ``realized_pnl`` are
        coerced through ``_coerce_finite_float`` at serialization time: a
        finite non-bool ``Real`` (incl. int/``np.float64``/``np.int64``/
        ``Fraction``) serializes as a plain ``float`` equal to the value
        (finite negatives preserved exactly), while an unusable value
        serializes as plain ``0.0`` (the ``from_dict`` ``_finite`` default)
        without mutating the stored field, so ``json.dumps`` always works.
        The computed ``cost``, ``fee``, and ``pnl`` properties
        are derived and are not included.

        Returns:
            Dictionary with keys ``symbol``, ``action``, ``quantity``,
            ``price``, ``timestamp``, ``commission``, ``slippage``, and
            ``realized_pnl``.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.backtest.engine import Trade
            >>> ts = datetime(2024, 1, 1, 12, 0, 0)
            >>> trade = Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=ts, commission=0.001, slippage=0.0005)
            >>> isinstance(trade.to_dict(), dict)
            True
            >>> trade.symbol = 123
            >>> trade.action = None
            >>> trade.timestamp = "2024-01-01T12:00:00"
            >>> d = trade.to_dict()
            >>> d["symbol"], d["action"], d["timestamp"]
            ('', 'hold', None)
            >>> trade.quantity = "100"
            >>> trade.price = None
            >>> trade.to_dict()["quantity"], trade.to_dict()["price"]
            (0.0, 0.0)
            >>> trade.quantity, trade.price
            ('100', None)

        """

        def _plain(value: Any) -> float:
            coerced = _coerce_finite_float(value)
            return coerced if coerced is not None else 0.0

        serialized_symbol = self.symbol if isinstance(self.symbol, str) else ""
        serialized_action = self.action if isinstance(self.action, str) else "hold"
        return {
            "symbol": serialized_symbol,
            "action": serialized_action,
            "quantity": _plain(self.quantity),
            "price": _plain(self.price),
            "timestamp": _iso(self.timestamp),
            "commission": _plain(self.commission),
            "slippage": _plain(self.slippage),
            "realized_pnl": _plain(self.realized_pnl),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Trade:
        """Deserialize a :class:`Trade` from a dictionary.

        Missing optional keys fall back to the field defaults. Extra keys are
        ignored.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`Trade`.

        Examples:
            >>> from quant_trading.backtest.engine import Trade
            >>> restored = Trade.from_dict({"symbol": "AAPL", "action": "sell", "quantity": 100, "price": 155.0, "timestamp": "2024-01-02T12:00:00"})
            >>> restored.symbol
            'AAPL'

        """
        timestamp_raw = data.get("timestamp")
        if isinstance(timestamp_raw, datetime):
            timestamp = timestamp_raw
        elif isinstance(timestamp_raw, str):
            timestamp = datetime.fromisoformat(timestamp_raw)
        else:
            timestamp = datetime(1970, 1, 1)

        def _finite(value: Any, default: Any = 0.0) -> Any:
            if isinstance(value, (bool, np.bool_)):
                return default
            if isinstance(value, numbers.Real):
                try:
                    if math.isfinite(value):
                        return value
                except OverflowError:
                    return default
            try:
                result = float(value)
            except (TypeError, ValueError, OverflowError):
                return default
            return result if math.isfinite(result) else default

        return cls(
            symbol=data.get("symbol", ""),
            action=data.get("action", "hold"),
            quantity=_finite(data.get("quantity", 0.0)),
            price=_finite(data.get("price", 0.0)),
            timestamp=timestamp,
            commission=_finite(data.get("commission", 0.0)),
            slippage=_finite(data.get("slippage", 0.0)),
            realized_pnl=_finite(data.get("realized_pnl", 0.0)),
        )


@dataclass
class BacktestResult:
    """Result of a backtest run.

    Attributes:
        equity_curve: Equity curve as a pandas Series indexed by date.
        trades: DataFrame containing trade details (symbol, action, quantity,
            price, timestamp, commission, slippage, cost, fee, pnl).
        positions: Current positions dictionary.
        metrics: Backtest performance metrics.
        start_date: Backtest start date.
        end_date: Backtest end date.
        initial_capital: Initial capital amount.
        final_value: Final portfolio value.
        total_return: Total dollar return.
        total_return_pct: Total return percentage.
        portfolio_violations: List of portfolio-level violation messages.
        total_costs: Total commission and slippage paid over the run. It is
            the sum of the per-trade fees, i.e. ``quantity * price *
            (commission + slippage)`` for every executed trade.

    The headline numbers reconcile against the trade log as follows:

    - ``final_value - initial_capital`` equals the sum of the signed
      ``Trade.cost`` values (buys and covers reduce cash, sells and shorts
      increase it), because commission and slippage are charged to cash on
      both sides.
    - Entry fees are capitalized into the position's cost basis
      (``Holding.avg_cost``), so realized PnL is net of both buy-side and
      sell-side fees. For a fully liquidated round trip,
      ``final_value - initial_capital == sum(Trade.pnl)``; with open
      positions remaining, realized PnL excludes the basis of unsold shares.
    - The mark-to-market PnL of the positions that are still open is reported
      as ``unrealized_pnl``, and it completes the reconciliation:
      ``final_value - initial_capital == metrics.total_pnl +
      unrealized_pnl``.
    - A short keeps the raw execution price as its cost basis, so the entry
      fee it pays is booked as realized PnL on the short trade itself and the
      cover books the price move and the cover fee. A fully liquidated short
      round trip therefore reconciles the same way.
    - The buy-side share of costs is
      ``trades[trades["action"] == "buy"]["fee"].sum()`` and the sell-side
      share is the remainder of ``total_costs``.

    Examples:
        Inspect key result fields after a backtest run::

        >>> from datetime import datetime, timedelta
        >>> from quant_trading.backtest.engine import run_backtest
        >>> from quant_trading.data.providers import DataManager
        >>> from quant_trading.data.synthetic import create_synthetic_provider
        >>> from quant_trading.strategies.examples import MovingAverageCrossover
        >>> symbols = ["AAPL"]
        >>> end = datetime(2023, 12, 31)
        >>> start = end - timedelta(days=100)
        >>> provider = create_synthetic_provider(symbols, days=100, seed=42, end_date=end)
        >>> data_manager = DataManager([provider])
        >>> result = run_backtest(
        ...     strategy=MovingAverageCrossover(fast_period=5, slow_period=20),
        ...     symbols=symbols,
        ...     start=start,
        ...     end=end,
        ...     initial_capital=100000.0,
        ...     data_manager=data_manager,
        ... )
        >>> result.initial_capital > 0
        True
        >>> bool(result.final_value >= 0)
        True
        >>> isinstance(result.metrics.sharpe_ratio, float)
        True
        >>> result.trades is not None
        True
        >>> result.equity_curve is not None
        True
        >>> bool(result.total_costs >= 0)
        True

    """

    equity_curve: pd.Series
    trades: pd.DataFrame
    positions: dict[str, Any]
    metrics: BacktestMetrics
    start_date: datetime
    end_date: datetime
    initial_capital: float
    final_value: float
    total_return: float
    total_return_pct: float
    portfolio_violations: list[str] = field(default_factory=list)
    total_costs: float = 0.0
    regime_analysis: BacktestRegimeAnalysis | None = None
    monte_carlo: MonteCarloResult | None = None
    trade_analysis: TradeAnalysis | None = None
    risk_attribution: RiskAttribution | None = None

    @property
    def unrealized_pnl(self) -> float:
        """Mark-to-market PnL of the positions that are still open.

        This is the same figure as ``metrics.unrealized_pnl``: the engine
        populates the metrics with the unrealized PnL of the open positions,
        because it is the only place that knows them. It is ``0.0`` when the
        run ended with every position closed.

        Returns:
            The unrealized PnL of the open positions. A missing ``metrics``
            attribute and any non-``Real``, non-finite, or overflowing value
            (including ``nan``/``inf``, ``Decimal``, strings, lists, and
            oversized ints) are sanitized to ``0.0``; the stored metric is
            never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"unrealized_pnl": 250.0})
            >>> result.unrealized_pnl
            250.0
            >>> result = BacktestResult.from_dict({})
            >>> result.unrealized_pnl
            0.0
            >>> result.metrics.unrealized_pnl = "x"
            >>> result.unrealized_pnl
            0.0
            >>> result.metrics.unrealized_pnl = 10**400
            >>> result.unrealized_pnl
            0.0
            >>> result.metrics.unrealized_pnl = float("nan")
            >>> result.unrealized_pnl
            0.0
            >>> result.metrics.unrealized_pnl = -25.0
            >>> result.unrealized_pnl
            -25.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "unrealized_pnl", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def num_trades(self) -> int:
        """Number of completed round trips.

        A finite non-bool integral (including integral floats and
        ``Fraction``) becomes a plain ``int`` equal to the stored value
        (negative counts preserved); bool/``np.bool_``, ``Decimal``,
        ``str`` (never parsed), ``None``, list, non-integral, non-finite,
        and oversized values become plain ``0``, mirroring ``to_dict``'s
        ``total_trades`` gate. A missing ``metrics`` attribute yields
        ``0``. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"num_trades": 4})
            >>> result.num_trades
            4
            >>> result.metrics.num_trades = "x"
            >>> result.num_trades
            0
            >>> result.metrics.num_trades = 5.5
            >>> result.num_trades
            0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "num_trades", None) if metrics is not None else None
        if isinstance(value, (bool, np.bool_)):
            return 0
        if isinstance(value, numbers.Integral):
            return int(value) if _coerce_finite_float(value) is not None else 0
        coerced = _coerce_finite_float(value)
        if coerced is None or not coerced.is_integer():
            return 0
        return int(coerced)

    @property
    def trade_count(self) -> int:
        """Alias for :attr:`num_trades`.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"num_trades": 4})
            >>> result.trade_count
            4

        """

        return self.num_trades

    @property
    def win_rate(self) -> float:
        """Win rate as a fraction (0.0-1.0).

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"win_rate": 0.75})
            >>> result.win_rate
            0.75
            >>> result.metrics.win_rate = "x"
            >>> result.win_rate
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "win_rate", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def sharpe_ratio(self) -> float:
        """Annualized Sharpe ratio.

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"sharpe_ratio": 1.5})
            >>> result.sharpe_ratio
            1.5
            >>> result.metrics.sharpe_ratio = "x"
            >>> result.sharpe_ratio
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "sharpe_ratio", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def sortino_ratio(self) -> float:
        """Annualized Sortino ratio.

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"sortino_ratio": 2.0})
            >>> result.sortino_ratio
            2.0
            >>> result.metrics.sortino_ratio = "x"
            >>> result.sortino_ratio
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "sortino_ratio", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def calmar_ratio(self) -> float:
        """Calmar ratio.

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"calmar_ratio": 0.8})
            >>> result.calmar_ratio
            0.8
            >>> result.metrics.calmar_ratio = "x"
            >>> result.calmar_ratio
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "calmar_ratio", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def profit_factor(self) -> float:
        """Profit factor.

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"profit_factor": 1.3})
            >>> result.profit_factor
            1.3
            >>> result.metrics.profit_factor = "x"
            >>> result.profit_factor
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "profit_factor", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def max_drawdown_pct(self) -> float:
        """Maximum drawdown as a percentage.

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"max_drawdown_pct": -12.5})
            >>> result.max_drawdown_pct
            -12.5
            >>> result.metrics.max_drawdown_pct = "x"
            >>> result.max_drawdown_pct
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "max_drawdown_pct", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def max_drawdown(self) -> float:
        """Maximum drawdown as a decimal.

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"max_drawdown": -0.125})
            >>> result.max_drawdown
            -0.125
            >>> result.metrics.max_drawdown = "x"
            >>> result.max_drawdown
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "max_drawdown", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    @property
    def total_pnl(self) -> float:
        """Total realized PnL.

        A missing ``metrics`` attribute and any non-``Real``, non-finite,
        or overflowing value (including ``nan``/``inf``, ``Decimal``,
        strings, lists, and oversized ints) are sanitized to ``0.0``;
            finite negatives and finite out-of-range values are preserved
        exactly. The stored metric is never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({"total_pnl": 5000.0})
            >>> result.total_pnl
            5000.0
            >>> result.metrics.total_pnl = "x"
            >>> result.total_pnl
            0.0

        """
        metrics = getattr(self, "metrics", None)
        value = getattr(metrics, "total_pnl", None) if metrics is not None else None
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else 0.0

    def to_dataframe(self) -> pd.DataFrame:
        """Convert key results to a DataFrame.

        Returns:
            DataFrame with one row containing summary metrics and totals.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({})
            >>> result.to_dataframe().shape
            (1, 19)

        """

        metrics = self.metrics
        return cast(
            pd.DataFrame,
            pd.DataFrame(
                [
                    {
                        "start_date": self.start_date,
                        "end_date": self.end_date,
                        "initial_capital": self.initial_capital,
                        "final_value": self.final_value,
                        "total_return": self.total_return,
                        "total_return_pct": self.total_return_pct,
                        "total_costs": self.total_costs,
                        "total_pnl": getattr(metrics, "total_pnl", None),
                        "total_trades": getattr(metrics, "num_trades", None),
                        "win_rate": getattr(metrics, "win_rate", None),
                        "profit_factor": getattr(metrics, "profit_factor", None),
                        "sharpe_ratio": getattr(metrics, "sharpe_ratio", None),
                        "sortino_ratio": getattr(metrics, "sortino_ratio", None),
                        "calmar_ratio": getattr(metrics, "calmar_ratio", None),
                        "max_drawdown": getattr(metrics, "max_drawdown", None),
                        "max_drawdown_pct": getattr(metrics, "max_drawdown_pct", None),
                        "volatility": getattr(metrics, "volatility", None),
                        "annual_return": getattr(metrics, "annual_return", None),
                        "unrealized_pnl": self.unrealized_pnl,
                    }
                ]
            ),
        )

    def to_csv(self, path: str | None = None) -> str:
        """Export the summary metrics to CSV.

        Args:
            path: Optional destination file path. When provided the CSV is
                written to that file.

        Returns:
            The CSV-formatted summary string.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({})
            >>> isinstance(result.to_csv(), str)
            True

        """

        from pathlib import Path

        csv = str(self.to_dataframe().to_csv(index=False))
        if path is not None:
            output_path = Path(path)
            if output_path.parent != Path("."):
                output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as handle:
                handle.write(csv)
        return csv

    def to_dict(self) -> dict[str, Any]:
        """Convert the backtest result to a dictionary.

        Every field this method reads is gated at serialization time, so a
        post-construction mutation cannot break ``json.dumps`` or leak a
        type/range error from a bare ``.isoformat()``; stored fields are
        never mutated. ``start_date``/``end_date`` serialize through
        :func:`_iso` (a mutated ``str`` is never parsed here; ``from_dict``
        maps the resulting ``None`` back to the epoch
        ``datetime(1970, 1, 1)``, so bad dates stabilize on the epoch after
        one round-trip while good dates round-trip exactly). The direct
        numerics (``initial_capital``, ``final_value``, ``total_return``,
        ``total_return_pct``, ``total_costs``) and the metrics-derived
        floats (``total_pnl``, ``unrealized_pnl``, ``win_rate``,
        ``profit_factor``, ``sharpe_ratio``, ``sortino_ratio``,
        ``calmar_ratio``, ``max_drawdown``, ``max_drawdown_pct``,
        ``volatility``, ``annual_return``) serialize through
        ``_coerce_finite_float``: a finite non-bool ``Real`` (incl.
        int/``np.float64``/``np.int64``/``Fraction``) serializes as a plain
        ``float`` equal to the value (finite negatives/out-of-range values
        preserved exactly — range validation stays ``from_dict``'s job,
        which rejects e.g. a ``win_rate`` outside ``[0, 1]``), while an
        unusable value (bool/``np.bool_``, ``Decimal``, ``str``, ``None``,
        list, non-finite, oversized) serializes as plain ``0.0`` (the
        ``from_dict`` ``_finite`` default). A missing metrics attribute
        (e.g. ``metrics=None``) therefore reads as ``0.0`` instead of the
        former ``None``; constructed metrics carry every field, so
        constructed output is unchanged. ``total_trades`` (from
        ``metrics.num_trades``) uses a plain-``int`` preserving gate: a
        finite non-bool integral value (incl. integral floats,
        ``np.int64``, and integral ``Fraction``) serializes as a plain
        ``int`` of equal value, while a bool/``Decimal``/``str``/``None``/
        non-integral/non-finite/oversized value serializes as plain ``0``
        (a negative count is preserved as-is by this gate; ``from_dict``
        rejects it via ``BacktestMetrics`` validation, as before).
        ``unrealized_pnl`` is read from ``metrics`` directly through the
        float gate rather than via the :attr:`unrealized_pnl` property,
        whose own ``float(...)`` conversion can still leak for a mutated
        string/list metric when the property is accessed directly (that
        property is unchanged and out of scope here).
        ``portfolio_violations`` keeps only the ``str`` items (incl.
        ``np.str_``) of a ``list``; every non-``list`` value (incl. a
        tuple or a bare ``str``) serializes as ``[]``. The optional
        analysis fields (``regime_analysis``, ``monte_carlo``,
        ``trade_analysis``, ``risk_attribution``) are present only when
        the stored value's callable ``to_dict()`` result — or the raw
        value itself when it has no callable ``to_dict`` — is a mapping,
        recursively sanitized: ``None``/``str``/plain ``int``/plain
        ``bool``/finite plain ``float`` are preserved exactly (nested
        analysis dicts carry counts, so ints stay ints), non-finite or
        oversized reals become ``0.0``, mappings recurse with ``str(k)``
        for non-``str`` keys, lists/tuples become lists, a container
        revisited through a cycle becomes ``None`` at the revisit, and
        everything else (``Decimal``, bytes, sets, datetimes, arbitrary
        objects) becomes ``None``. A ``to_dict()`` that raises, a
        non-callable ``to_dict``, a non-mapping result, or any
        non-mapping raw value omits the field entirely (the ``None``
        default), which round-trips idempotently; a raw or fake mapping
        stabilizes on the second cycle, since ``from_dict`` rebuilds the
        real analysis objects from it, exactly as before.

        Returns:
            Dictionary containing summary metrics and optional analysis results.

        Examples:
            >>> from decimal import Decimal
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({})
            >>> result.to_dict()["initial_capital"]
            0.0
            >>> result.start_date = "2024-01-01T12:00:00"
            >>> result.initial_capital = Decimal("100000")
            >>> result.metrics.sharpe_ratio = "1.5"
            >>> result.metrics.num_trades = 5.0
            >>> result.portfolio_violations = "x"
            >>> d = result.to_dict()
            >>> d["start_date"], d["initial_capital"], d["sharpe_ratio"], d["total_trades"], d["portfolio_violations"]
            (None, 0.0, 0.0, 5, [])
            >>> result.initial_capital, result.portfolio_violations
            (Decimal('100000'), 'x')
            >>> result.monte_carlo = Decimal("5")
            >>> result.trade_analysis = {"n": 2, "bad": Decimal("5")}
            >>> d = result.to_dict()
            >>> ("monte_carlo" in d, d["trade_analysis"])
            (False, {'n': 2, 'bad': None})

        """

        def _plain(value: Any) -> float:
            coerced = _coerce_finite_float(value)
            return coerced if coerced is not None else 0.0

        def _safe(value: Any, active: tuple[int, ...] = ()) -> Any:
            if value is None or isinstance(value, str):
                return value
            if isinstance(value, (bool, np.bool_)):
                return bool(value)
            if isinstance(value, numbers.Integral):
                coerced = _coerce_finite_float(value)
                if coerced is None:
                    return 0.0
                return int(value)
            if isinstance(value, numbers.Real):
                return _plain(value)
            if isinstance(value, Mapping):
                marker = id(value)
                if marker in active:
                    return None
                nested = active + (marker,)
                return {
                    (k if isinstance(k, str) else str(k)): _safe(v, nested)
                    for k, v in value.items()
                }
            if isinstance(value, (list, tuple)):
                marker = id(value)
                if marker in active:
                    return None
                nested = active + (marker,)
                return [_safe(item, nested) for item in value]
            return None

        def _plain_int(value: Any) -> int:
            if isinstance(value, (bool, np.bool_)):
                return 0
            if isinstance(value, numbers.Integral):
                return int(value) if _coerce_finite_float(value) is not None else 0
            coerced = _coerce_finite_float(value)
            if coerced is None or not coerced.is_integer():
                return 0
            return int(coerced)

        metrics = self.metrics
        data: dict[str, Any] = {
            "start_date": _iso(self.start_date),
            "end_date": _iso(self.end_date),
            "initial_capital": _plain(self.initial_capital),
            "final_value": _plain(self.final_value),
            "total_return": _plain(self.total_return),
            "total_return_pct": _plain(self.total_return_pct),
            "total_costs": _plain(self.total_costs),
            "total_pnl": _plain(getattr(metrics, "total_pnl", None)),
            "unrealized_pnl": _plain(getattr(metrics, "unrealized_pnl", None)),
            "total_trades": _plain_int(getattr(metrics, "num_trades", None)),
            "win_rate": _plain(getattr(metrics, "win_rate", None)),
            "profit_factor": _plain(getattr(metrics, "profit_factor", None)),
            "sharpe_ratio": _plain(getattr(metrics, "sharpe_ratio", None)),
            "sortino_ratio": _plain(getattr(metrics, "sortino_ratio", None)),
            "calmar_ratio": _plain(getattr(metrics, "calmar_ratio", None)),
            "max_drawdown": _plain(getattr(metrics, "max_drawdown", None)),
            "max_drawdown_pct": _plain(getattr(metrics, "max_drawdown_pct", None)),
            "volatility": _plain(getattr(metrics, "volatility", None)),
            "annual_return": _plain(getattr(metrics, "annual_return", None)),
            "portfolio_violations": (
                [item for item in self.portfolio_violations if isinstance(item, str)]
                if isinstance(self.portfolio_violations, list)
                else []
            ),
        }

        for attr in ("regime_analysis", "monte_carlo", "trade_analysis", "risk_attribution"):
            value = getattr(self, attr, None)
            if value is None:
                continue
            try:
                to_dict = getattr(value, "to_dict", None)
                serialized = to_dict() if callable(to_dict) else value
            except Exception:  # noqa: BLE001
                serialized = None
            if isinstance(serialized, Mapping):
                data[attr] = _safe(serialized)

        return data

    def to_json(self, path: str | None = None, indent: int = 2) -> str:
        """Export the summary metrics to JSON.

        Args:
            path: Optional destination file path. When provided the JSON is
                written to that file.
            indent: Indentation level for the JSON output.

        Returns:
            The JSON-formatted summary object.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> result = BacktestResult.from_dict({})
            >>> __import__("json").loads(result.to_json())["initial_capital"]
            0.0

        """

        import json
        from pathlib import Path

        data = self.to_dict()
        content = json.dumps(data, indent=indent, default=str)
        if path is not None:
            output_path = Path(path)
            if output_path.parent != Path("."):
                output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as handle:
                handle.write(content)
        return content

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BacktestResult:
        """Deserialize a backtest result from a dictionary.

        Reconstructs :class:`BacktestMetrics` from the summary fields and, when
        present, nested ``regime_analysis``, ``monte_carlo``, and
        ``trade_analysis`` objects via their respective ``from_dict`` methods.

        ``equity_curve``, ``trades``, and ``positions`` are not serialized by
        :meth:`to_dict`; missing values default to an empty series/dataframe/dict.

        Missing keys fall back to safe defaults and extra keys are ignored.

        Args:
            data: Dictionary whose keys match :meth:`to_dict` output.

        Returns:
            BacktestResult populated from the dictionary.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> BacktestResult.from_dict({}).initial_capital
            0.0

        """
        from datetime import datetime as _datetime

        def _parse_dt(value: Any) -> datetime:
            if isinstance(value, datetime):
                return value
            if isinstance(value, str):
                return _datetime.fromisoformat(value.replace("Z", "+00:00"))
            return _datetime(1970, 1, 1)

        def _finite(value: Any, default: float = 0.0) -> float:
            if isinstance(value, (bool, np.bool_)):
                return default
            try:
                result = float(value)
            except (TypeError, ValueError, OverflowError):
                return default
            return result if math.isfinite(result) else default

        # Non-finite numeric fields (NaN/inf) can appear in a hand-built or
        # JSON-serialized dictionary; they are sanitized to 0.0 so a
        # deserialized result never carries NaN/inf into downstream
        # aggregation, the same way the engine sanitizes live inputs.
        metrics_data = dict(data)
        # to_dict() exports total_trades; BacktestMetrics.from_dict() reads num_trades.
        if "num_trades" not in metrics_data and "total_trades" in metrics_data:
            metrics_data["num_trades"] = metrics_data["total_trades"]
        for _key in (
            "total_return",
            "total_pnl",
            "total_return_pct",
            "annual_return",
            "annual_return_pct",
            "volatility",
            "max_drawdown",
            "max_drawdown_pct",
            "sharpe_ratio",
            "sortino_ratio",
            "calmar_ratio",
            "win_rate",
            "profit_factor",
            "avg_win",
            "avg_loss",
            "largest_win",
            "largest_loss",
            "var_95",
            "var_99",
            "cvar_95",
            "cvar_99",
            "beta",
            "alpha",
            "treynor_ratio",
            "information_ratio",
            "omega_ratio",
            "ulcer_index",
            "unrealized_pnl",
        ):
            if _key in metrics_data:
                metrics_data[_key] = _finite(metrics_data[_key])
        metrics = BacktestMetrics.from_dict(metrics_data)

        initial_capital = _finite(data.get("initial_capital", 0.0))
        final_value = _finite(data.get("final_value", 0.0))
        total_return = _finite(data.get("total_return", final_value - initial_capital))
        total_return_pct = _finite(
            data.get(
                "total_return_pct",
                (total_return / initial_capital * 100) if initial_capital else 0.0,
            )
        )

        result = cls(
            equity_curve=pd.Series(dtype=float),
            trades=pd.DataFrame(),
            positions={},
            metrics=metrics,
            start_date=_parse_dt(data.get("start_date")),
            end_date=_parse_dt(data.get("end_date")),
            initial_capital=initial_capital,
            final_value=final_value,
            total_return=total_return,
            total_return_pct=total_return_pct,
            portfolio_violations=(
                list(_violations)
                if isinstance(_violations := data.get("portfolio_violations"), (list, tuple))
                else []
            ),
            total_costs=_finite(data.get("total_costs", 0.0)),
        )

        regime_data = data.get("regime_analysis")
        if isinstance(regime_data, dict):
            from quant_trading.backtest.analysis import BacktestRegimeAnalysis

            result.regime_analysis = BacktestRegimeAnalysis.from_dict(regime_data)

        monte_carlo_data = data.get("monte_carlo")
        if isinstance(monte_carlo_data, dict):
            from quant_trading.monte_carlo.simulator import MonteCarloResult

            result.monte_carlo = MonteCarloResult.from_dict(monte_carlo_data)

        trade_analysis_data = data.get("trade_analysis")
        if isinstance(trade_analysis_data, dict):
            from quant_trading.backtest.trade_analysis import TradeAnalysis

            result.trade_analysis = TradeAnalysis.from_dict(trade_analysis_data)

        risk_attribution_data = data.get("risk_attribution")
        if isinstance(risk_attribution_data, dict):
            from quant_trading.risk.manager import RiskAttribution

            result.risk_attribution = RiskAttribution.from_dict(risk_attribution_data)

        return result


_OHLCV_NUMERIC_COLUMNS: tuple[str, ...] = ("open", "high", "low", "close", "volume")


def _coerce_numeric_ohlcv(symbol: str, frame: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of ``frame`` with convertible OHLCV columns as numeric.

    Columns that already have a numeric dtype are left untouched. Object/string
    columns whose non-null values are all numbers (``Decimal``, ``Fraction``,
    numpy scalars, ...) are also left untouched so their existing arithmetic
    behavior is preserved. Other columns are converted with
    :func:`pandas.to_numeric`; a non-null value that cannot be interpreted as
    a number raises :class:`ValueError` naming the symbol and the column.

    Args:
        symbol: Symbol key used in error messages.
        frame: Normalized frame for ``symbol``.

    Returns:
        A copy of ``frame`` with convertible OHLCV columns coerced to numeric.

    Raises:
        ValueError: If a non-null OHLCV value is not numeric.

    Examples:
        >>> import pandas as pd
        >>> frame = pd.DataFrame(
        ...     {
        ...         "open": [1.0, 2.0],
        ...         "high": [2.0, 3.0],
        ...         "low": [0.5, 1.5],
        ...         "close": [1.5, 2.5],
        ...         "volume": [100.0, 200.0],
        ...     }
        ... )
        >>> _coerce_numeric_ohlcv("AAPL", frame)["close"].tolist()
        [1.5, 2.5]

    """
    result: pd.DataFrame = frame.copy()
    for column in _OHLCV_NUMERIC_COLUMNS:
        if column not in result.columns:
            continue
        series = result[column]
        if pd.api.types.is_numeric_dtype(series.dtype):
            continue
        if not (
            pd.api.types.is_object_dtype(series.dtype) or pd.api.types.is_string_dtype(series.dtype)
        ):
            raise ValueError(
                f"Symbol '{symbol}' column '{column}' must be numeric, got {series.dtype}"
            )
        non_null = series.dropna()
        if non_null.empty:
            result[column] = pd.to_numeric(series, errors="coerce")
            continue
        if all(isinstance(value, numbers.Number) for value in non_null):
            continue
        converted = pd.to_numeric(series, errors="coerce")
        failed_index = non_null.index[converted.reindex(non_null.index).isna()]
        if len(failed_index) > 0:
            sample = series.loc[failed_index[0]]
            raise ValueError(
                f"Symbol '{symbol}' column '{column}' contains a non-numeric value: {sample!r}"
            )
        result[column] = converted
    return result


def _prepare_market_data(
    data: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    """Normalize per-symbol OHLCV frames before a backtest runs.

    Sorts each frame by timestamp and removes duplicate timestamps, keeping the
    last observation, so slice-based lookups and the per-bar loop are well
    defined. Rows without a finite close are dropped because such a bar cannot
    be priced or traded. OHLCV values that are stored as objects or strings but
    are numeric are coerced to numeric dtypes; a genuinely non-numeric value
    raises :class:`ValueError` instead of failing deep inside a strategy. A
    non-empty frame lacking any of ``high``, ``low``, or ``volume`` raises
    :class:`ValueError` naming the symbol and the missing columns, since
    strategies cannot derive those values and no price/volume data is
    synthesized. Symbols with no usable rows are omitted; if the input had rows
    but none remains usable, a :class:`ValueError` is raised.

    Args:
        data: Symbol-keyed OHLCV frames as returned by a data provider.

    Returns:
        A new dictionary of cleaned frames keyed by symbol. If the input
        contains no rows at all, an empty dictionary is returned so the engine
        can produce the usual zero-trade result.

    Raises:
        ValueError: If the input contains rows but none retains a finite close.
        ValueError: If a non-empty frame lacks ``high``, ``low``, or ``volume``.
        ValueError: If an OHLCV column contains a non-numeric value.

    Examples:
        >>> import pandas as pd
        >>> idx = pd.date_range("2024-01-01", periods=3, freq="D")
        >>> df = pd.DataFrame(
        ...     {
        ...         "open": [100.0, 100.0, 101.0, 102.0],
        ...         "high": [101.0, 101.0, 102.0, 103.0],
        ...         "low": [99.0, 99.0, 100.0, 101.0],
        ...         "close": [100.0, 100.0, 101.0, 102.0],
        ...         "volume": [1000.0, 1000.0, 1000.0, 1000.0],
        ...     },
        ...     index=idx.append(idx[:1]),
        ... )
        >>> cleaned = _prepare_market_data({"AAPL": df})
        >>> len(cleaned["AAPL"])
        3
        >>> cleaned["AAPL"].index.is_unique
        True

    """
    had_rows = any(isinstance(frame, pd.DataFrame) and not frame.empty for frame in data.values())
    cleaned: dict[str, pd.DataFrame] = {}
    for symbol, frame in data.items():
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            continue
        normalized = frame.sort_index()
        normalized = normalized[~normalized.index.duplicated(keep="last")]
        if "close" not in normalized.columns:
            continue
        missing = [col for col in ("high", "low", "volume") if col not in normalized.columns]
        if missing:
            raise ValueError(f"Symbol '{symbol}' is missing required columns: {', '.join(missing)}")
        normalized = _coerce_numeric_ohlcv(symbol, normalized)
        # Rows without a finite close cannot be priced or traded, so drop them.
        # A frame that had rows but none with a finite close is omitted from
        # ``cleaned``; the final check then raises the "finite close" error.
        close = pd.to_numeric(normalized["close"], errors="coerce")
        normalized = normalized.loc[np.isfinite(close.to_numpy())]
        if not normalized.empty:
            cleaned[symbol] = normalized
    if not cleaned:
        if had_rows:
            raise ValueError("No market data with a finite close price was retrieved")
        return {}
    return cleaned


def _restrict_frames_to_range(
    data: dict[str, pd.DataFrame],
    start: datetime,
    end: datetime,
) -> dict[str, pd.DataFrame]:
    """Keep only the bars whose timestamps fall within an inclusive window.

    Providers are expected to honor the requested window, but a provider may
    return cached or extra bars. Slicing here guarantees that the backtest
    loop and the reported equity curve cover exactly the requested range.
    Frames with a non-datetime index are returned unchanged because the
    engine already assumes a datetime-indexed frame. Naive bounds are
    localized to a timezone-aware index and timezone-aware bounds are
    converted to the index timezone; a timezone-naive index with timezone-aware
    bounds is interpreted as UTC wall time.

    Args:
        data: Symbol-keyed OHLCV frames as returned by a data provider.
        start: Inclusive start of the requested window.
        end: Inclusive end of the requested window.

    Returns:
        A new dictionary containing only the in-range bars of each frame.
        Frames with no bars in the window are omitted.

    Examples:
        >>> import pandas as pd
        >>> index = pd.date_range("2024-01-01", periods=5, freq="D")
        >>> frame = pd.DataFrame({"close": range(5)}, index=index)
        >>> trimmed = _restrict_frames_to_range({"AAPL": frame}, index[1], index[3])["AAPL"]
        >>> len(trimmed)
        3
        >>> trimmed.index[0].date()
        datetime.date(2024, 1, 2)
        >>> _restrict_frames_to_range({"AAPL": frame}, index[4], index[4])["AAPL"].shape
        (1, 1)
        >>> _restrict_frames_to_range({"AAPL": frame}, pd.Timestamp("2024-01-06"), pd.Timestamp("2024-01-07"))
        {}

    """
    result: dict[str, pd.DataFrame] = {}
    for symbol, frame in data.items():
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            continue
        index = frame.index
        if not isinstance(index, pd.DatetimeIndex):
            result[symbol] = frame
            continue
        frame_start = pd.Timestamp(start)
        frame_end = pd.Timestamp(end)
        if index.tz is not None:
            if frame_start.tzinfo is None:
                frame_start = frame_start.tz_localize(index.tz)
            else:
                frame_start = frame_start.tz_convert(index.tz)
            if frame_end.tzinfo is None:
                frame_end = frame_end.tz_localize(index.tz)
            else:
                frame_end = frame_end.tz_convert(index.tz)
        else:
            if frame_start.tzinfo is not None:
                frame_start = frame_start.tz_convert(None)
            if frame_end.tzinfo is not None:
                frame_end = frame_end.tz_convert(None)
        mask = (index >= frame_start) & (index <= frame_end)
        trimmed = frame.loc[mask]
        if not trimmed.empty:
            result[symbol] = trimmed
    return result


class BacktestEngine:
    """Engine for running backtests on trading strategies.

    The engine fetches market data for a set of symbols over a date range,
    generates trading signals from registered strategies on each bar,
    executes the signals against a :class:`Portfolio`, and records the
    resulting equity curve and trades.

    Attributes:
        config: Backtest configuration.
        data_manager: DataManager providing market data.
        risk_manager: Risk manager instance.
        portfolio: Portfolio tracking positions and cash.
        strategies: Registered strategies keyed by name.

    Examples:
        >>> from datetime import datetime, timedelta
        >>> from quant_trading.backtest.engine import BacktestEngine
        >>> from quant_trading.config.settings import BacktestConfig
        >>> from quant_trading.data.providers import DataManager
        >>> from quant_trading.data.synthetic import create_synthetic_provider
        >>> from quant_trading.strategies.examples import MovingAverageCrossover
        >>> symbols = ["AAPL"]
        >>> end = datetime(2023, 12, 31)
        >>> start = end - timedelta(days=100)
        >>> provider = create_synthetic_provider(symbols, days=100, seed=42, end_date=end)
        >>> data_manager = DataManager([provider])
        >>> engine = BacktestEngine(
        ...     config=BacktestConfig(initial_capital=100000.0),
        ...     data_manager=data_manager,
        ... )
        >>> engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
        >>> result = engine.run(symbols, start, end)
        >>> len(result.trades) >= 0
        True

    """

    def __init__(
        self,
        config: BacktestConfig | Config | None = None,
        data_manager: DataManager | None = None,
        risk_manager: RiskManager | None = None,
    ) -> None:
        """Initialize the backtest engine.

        Args:
            config: Backtest configuration or a full :class:`Config`. When a
                full ``Config`` is supplied, its ``risk`` and ``portfolio``
                sub-configs drive the default :class:`RiskManager`; when only a
                ``BacktestConfig`` is supplied, the risk/portfolio defaults are
                used. Defaults to ``BacktestConfig()``.
            data_manager: DataManager providing market data.
            risk_manager: Risk manager instance. Defaults to a new RiskManager.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestEngine
            >>> engine = BacktestEngine()
            >>> engine.portfolio.cash
            100000.0

        """
        if config is None:
            config = BacktestConfig()
        if isinstance(config, Config):
            backtest_cfg = config.backtest
            risk_cfg = config.risk
            portfolio_cfg = config.portfolio
        else:
            backtest_cfg = config
            risk_cfg = RiskConfig()
            portfolio_cfg = PortfolioConfig()
        self.config = backtest_cfg
        self.data_manager = data_manager

        self.risk_manager = risk_manager or RiskManager(
            initial_capital=backtest_cfg.initial_capital,
            max_position_size=risk_cfg.max_position_size,
            max_portfolio_risk=risk_cfg.max_portfolio_risk,
            max_leverage=risk_cfg.max_leverage,
            stop_loss_pct=risk_cfg.stop_loss_pct,
            take_profit_pct=risk_cfg.take_profit_pct,
            max_drawdown=risk_cfg.max_drawdown,
            max_positions=portfolio_cfg.max_positions,
            trailing_stop_pct=risk_cfg.trailing_stop_pct,
            trailing_stop_activation_pct=risk_cfg.trailing_stop_activation_pct,
        )
        self.portfolio = Portfolio(cash=backtest_cfg.initial_capital)
        self.strategies: dict[str, Strategy] = {}

    def add_strategy(self, strategy: Strategy) -> None:
        """Add a strategy to the backtest.

        Args:
            strategy: Strategy instance to register.

        Examples:
            >>> from datetime import datetime, timedelta
            >>> from quant_trading.backtest.engine import BacktestEngine
            >>> from quant_trading.config.settings import BacktestConfig
            >>> from quant_trading.data.providers import DataManager
            >>> from quant_trading.data.synthetic import create_synthetic_provider
            >>> from quant_trading.strategies.examples import MovingAverageCrossover
            >>> symbols = ["AAPL"]
            >>> end = datetime(2023, 12, 31)
            >>> start = end - timedelta(days=100)
            >>> provider = create_synthetic_provider(symbols, days=100, seed=42, end_date=end)
            >>> data_manager = DataManager([provider])
            >>> engine = BacktestEngine(config=BacktestConfig(initial_capital=100000.0), data_manager=data_manager)
            >>> engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
            >>> list(engine.strategies)
            ['MA_Crossover']

        """
        self.strategies[strategy.name] = strategy

    def remove_strategy(self, name: str) -> None:
        """Remove a strategy from the backtest.

        Args:
            name: Name of the strategy to remove.

        Examples:
            >>> from datetime import datetime, timedelta
            >>> from quant_trading.backtest.engine import BacktestEngine
            >>> from quant_trading.config.settings import BacktestConfig
            >>> from quant_trading.data.providers import DataManager
            >>> from quant_trading.data.synthetic import create_synthetic_provider
            >>> from quant_trading.strategies.examples import MovingAverageCrossover
            >>> symbols = ["AAPL"]
            >>> end = datetime(2023, 12, 31)
            >>> start = end - timedelta(days=100)
            >>> provider = create_synthetic_provider(symbols, days=100, seed=42, end_date=end)
            >>> data_manager = DataManager([provider])
            >>> engine = BacktestEngine(config=BacktestConfig(initial_capital=100000.0), data_manager=data_manager)
            >>> engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
            >>> engine.remove_strategy("MA_Crossover")
            >>> list(engine.strategies)
            []

        """
        self.strategies.pop(name, None)

    def run(
        self,
        symbols: list[str],
        start: datetime | None,
        end: datetime | None,
        interval: str = "1d",
        benchmark: str | None = None,
    ) -> BacktestResult:
        """Run backtest for given symbols and date range.

        Only bars whose timestamps fall within the inclusive
        ``[start, end]`` window are processed; bars a provider returns
        outside that window are ignored, so the equity curve and trades
        always cover the requested range.

        The bar loop generates the signals of the registered strategies,
        executes them, marks the portfolio to the bar's close and then
        refreshes the risk manager. When ``enable_stop_exits`` is set, a
        position whose bar close hit its stop loss, its take profit or its
        trailing stop is closed at that close before the bar is closed out.

        When ``benchmark`` names a symbol, its close series is fetched
        over the same range and interval, aligned to the equity curve and
        passed to the metrics as ``market_returns``. The market-relative
        metrics (beta, alpha, Treynor and information ratio) are then
        populated; without a benchmark they stay at their ``0.0`` default.
        A benchmark that cannot be fetched leaves them at ``0.0`` instead
        of failing the run.

        Args:
            symbols: List of symbols to trade.
            start: Backtest start date. When None, the earliest bar in
                the fetched data is used.
            end: Backtest end date. When None, the latest bar in the
                fetched data is used.
            interval: Data interval. Defaults to the configured value, or
                to "1d" when nothing is configured.
            benchmark: Optional benchmark symbol whose returns the backtest
                is compared against (for example ``"SPY"``). When omitted
                the market-relative metrics stay at their defaults.

        Returns:
            BacktestResult containing equity curve, trades, metrics, and metadata.

        Raises:
            ValueError: If no data_manager is configured, no data
                retrieved, no bar has a finite close price, or no bar
                falls within the requested date range.
            RuntimeError: If data fetch errors occur.

        Examples:
            >>> from datetime import datetime, timedelta
            >>> from quant_trading.backtest.engine import BacktestEngine
            >>> from quant_trading.config.settings import BacktestConfig
            >>> from quant_trading.data.providers import DataManager
            >>> from quant_trading.data.synthetic import create_synthetic_provider
            >>> from quant_trading.strategies.examples import MovingAverageCrossover
            >>> symbols = ["AAPL"]
            >>> end = datetime(2023, 12, 31)
            >>> start = end - timedelta(days=100)
            >>> provider = create_synthetic_provider(symbols, days=100, seed=42, end_date=end)
            >>> data_manager = DataManager([provider])
            >>> engine = BacktestEngine(config=BacktestConfig(initial_capital=100000.0), data_manager=data_manager)
            >>> engine.add_strategy(MovingAverageCrossover(fast_period=5, slow_period=20))
            >>> result = engine.run(symbols, start, end)
            >>> result.initial_capital
            100000.0
            >>> result.num_trades >= 0
            True

        """
        if self.data_manager is None:
            raise ValueError(
                "No data_manager configured. Provide a DataManager instance "
                "to BacktestEngine or use run_backtest() with a data_manager parameter."
            )

        if start is not None and end is not None and start > end:
            start, end = end, start

        fetch_result = self.data_manager.fetch(
            symbols=symbols,
            start=start,
            end=end,
            interval=interval,
        )

        if fetch_result.has_errors:
            error_msg = ", ".join(f"{s}: {e}" for s, e in fetch_result.errors.items())
            raise RuntimeError(f"Data fetch errors: {error_msg}")

        if not fetch_result.data:
            raise ValueError("No market data retrieved for any symbol")

        # When the caller omits start or end, use the full range of the
        # retrieved data so a run with no explicit window still backtests
        # over every bar the provider made available.
        if start is None:
            start = min(md.data.index.min() for md in fetch_result.data.values())
        if end is None:
            end = max(md.data.index.max() for md in fetch_result.data.values())
        if start is not None and end is not None and start > end:
            start, end = end, start

        data = _restrict_frames_to_range(
            {symbol: md.data for symbol, md in fetch_result.data.items()},
            start,
            end,
        )
        if not data:
            raise ValueError(f"No market data within the requested date range: {start} to {end}")

        # Prepare data dict for strategies, normalizing timestamps and dropping
        # bars without a usable close so strategies and lookups see clean frames.
        data = _prepare_market_data(data)

        # Reset portfolio and risk manager
        self.portfolio.reset(self.config.initial_capital)
        self.risk_manager.reset()

        equity_curve = [self.config.initial_capital]
        processed_dates: list[datetime] = []
        trades_list: list[Trade] = []
        portfolio_violations: list[str] = []
        dates = sorted(set().union(*[df.index for df in data.values()]))

        for current_date in dates:
            # Get data up to current date
            current_data = {
                symbol: df.loc[:current_date]
                for symbol, df in data.items()
                if current_date >= df.index[0]
            }

            # Generate and process signals from all strategies
            for strategy in self.strategies.values():
                for signal in strategy.generate_signals(current_data):
                    self._process_signal(signal, trades_list, current_date)

            # Update portfolio value
            prices = {
                symbol: df.loc[current_date, "close"]
                for symbol, df in current_data.items()
                if current_date in df.index
            }
            self.portfolio.update_prices(prices)

            # Update risk manager
            self.risk_manager.update_portfolio_value(
                self.portfolio.get_positions(),
                self.portfolio.cash,
            )

            # Close the positions whose stop loss, take profit or trailing
            # stop was hit. This runs after the risk manager has seen the
            # bar's close, so the trailing stop is up to date before it is
            # checked.
            if self.config.enable_stop_exits:
                self._process_stop_exits(prices, trades_list, current_date)

            equity_curve.append(self.portfolio.total_value)
            processed_dates.append(current_date)

            # Enforce portfolio-level limits (max drawdown, max positions, etc.)
            portfolio_check = self.risk_manager.check_portfolio()
            portfolio_violations.extend(portfolio_check.violations)
            if not portfolio_check.ok and self.config.halt_on_portfolio_violation:
                break

        # Create result
        equity_series = pd.Series(equity_curve, index=[start] + processed_dates)
        benchmark_returns = self._benchmark_returns(
            benchmark, start, end, interval, equity_series.index
        )
        trades_df = pd.DataFrame(
            [
                {
                    "symbol": t.symbol,
                    "action": t.action,
                    "quantity": t.quantity,
                    "price": t.price,
                    "timestamp": t.timestamp,
                    "commission": t.commission,
                    "slippage": t.slippage,
                    "cost": t.cost,
                    "fee": t.fee,
                    "pnl": t.pnl,
                }
                for t in trades_list
            ]
        )

        # Total commission and slippage paid across the run. It is derived from
        # the executed trades so it always matches the trade log.
        total_costs = sum(t.fee for t in trades_list)

        from quant_trading.backtest.metrics import calculate_backtest_metrics

        positions = self.portfolio.get_positions()

        metrics = calculate_backtest_metrics(
            equity_series,
            trades_df,
            risk_free_rate=self.config.risk_free_rate,
            periods_per_year=self.config.periods_per_year,
            positions=positions,
            market_returns=benchmark_returns,
        )

        initial_capital = self.config.initial_capital
        total_return_pct = (
            (self.portfolio.total_value / initial_capital - 1) * 100
            if initial_capital != 0
            else 0.0
        )

        # Calculate risk attribution for the final portfolio
        risk_attribution = None
        if positions:
            try:
                risk_attribution = self.risk_manager.calculate_risk_attribution(
                    confidence=0.95,
                    annualize=True,
                    periods_per_year=self.config.periods_per_year,
                )
            except (ValueError, KeyError):
                # Insufficient data for risk attribution (e.g., no return history)
                risk_attribution = None

        return BacktestResult(
            equity_curve=equity_series,
            trades=trades_df,
            positions=positions,
            metrics=metrics,
            start_date=start,
            end_date=end,
            initial_capital=initial_capital,
            final_value=float(self.portfolio.total_value),
            total_return=float(self.portfolio.total_value - initial_capital),
            total_return_pct=float(total_return_pct),
            portfolio_violations=portfolio_violations,
            total_costs=float(total_costs),
            risk_attribution=risk_attribution,
        )

    def _benchmark_returns(
        self,
        benchmark: str | None,
        start: datetime,
        end: datetime,
        interval: str,
        equity_index: pd.Index,
    ) -> pd.Series | None:
        """Fetch a benchmark and return its returns aligned to the equity curve.

        The benchmark close series is fetched over the same range and interval
        as the backtest, forward-filled onto the equity curve's dates so the
        returns share an index with the equity curve's own returns, and turned
        into simple returns. Duplicate equity labels (the initial-capital bar
        and the first post-trade bar share the start date when a run begins on
        the first data bar) are dropped before reindexing, so the benchmark
        series has exactly one row per equity bar and no spurious zero return
        is fabricated at the duplicated label. A missing benchmark, a fetch
        error or an empty series yields ``None`` so the market-relative metrics
        stay at their defaults instead of failing the run.

        Args:
            benchmark: Benchmark symbol, or ``None`` to skip the fetch.
            start: Backtest start date.
            end: Backtest end date.
            interval: Data interval of the run.
            equity_index: Index of the equity curve the returns are aligned to.

        Returns:
            The aligned benchmark return series, or ``None`` when unavailable.

        """
        if not benchmark or self.data_manager is None:
            return None

        result = self.data_manager.fetch([benchmark], start=start, end=end, interval=interval)
        if result.has_errors or not result.data:
            return None

        market_data = result.data.get(benchmark)
        if market_data is None or market_data.data.empty or "close" not in market_data.data:
            return None

        close = market_data.data["close"]
        try:
            # The equity curve can carry a duplicated first timestamp (the
            # initial-capital bar and the first post-trade bar share the
            # start date). Reindexing the benchmark close onto that duplicated
            # index forward-fills a duplicate row, so pct_change fabricates a
            # spurious zero return at the duplicated label and the market
            # metrics are computed over an extra observation. Drop the
            # duplicates before reindexing so the benchmark series has exactly
            # one row per equity bar.
            unique_index = pd.DatetimeIndex(equity_index).drop_duplicates()
            aligned = close.reindex(unique_index, method="ffill")
        except (TypeError, ValueError):
            return None

        returns = aligned.pct_change().dropna()
        return returns if len(returns) else None

    def _process_signal(
        self,
        signal: Signal,
        trades_list: list[Trade],
        timestamp: datetime,
    ) -> None:
        """Process a single trading signal and append any resulting trades.

        The signal is first validated against the risk manager. If it is
        rejected, no trade is recorded. For buy signals the position size is
        derived from the signal strength and the configured position limit,
        trimmed to fit available cash. A buy against an open short covers
        that short instead, because a buy never flips a position. For sell
        signals the holding is sold in proportion to the signal strength,
        capped at the size of the position, and the realized PnL is recorded.
        A short signal opens a short position of the same size a buy would
        open; the sale credits its proceeds to cash. Signals with an
        unrecognized action or insufficient price information are ignored.

        Args:
            signal: The trading signal to process.
            trades_list: List that executed trades are appended to.
            timestamp: Timestamp assigned to any trade created.

        Returns:
            None.

        """
        # Check risk limits
        risk_result = self.risk_manager.check_signal(signal, self.portfolio.total_value)
        if not risk_result.ok:
            return

        symbol = signal.symbol
        holding = self.portfolio.holdings.get(symbol)
        # Coerce a post-mutation signal/holding price through the finite-float
        # contract: an unusable signal price (or ``0.0``/``None``) falls back
        # to the holding's (also coerced) price, mirroring a constructed
        # signal whose bad price was sanitized to ``0.0`` at construction,
        # instead of leaking ``TypeError``/``OverflowError`` at the raw
        # ``isfinite``/comparison below.
        coerced_price = _coerce_finite_float(signal.price) if signal.price is not None else None
        if coerced_price is not None:
            price: float | None = coerced_price
        elif holding is not None:
            price = _coerce_finite_float(holding.current_price)
        else:
            price = None
        if price is None or not math.isfinite(price) or price <= 0:
            return

        if signal.action == "buy":
            if holding is not None and holding.quantity < 0:
                # A buy against an open short covers it.
                self._cover_short(symbol, signal, trades_list, timestamp, price, holding)
            else:
                self._open_long(symbol, signal, trades_list, timestamp, price)

        elif signal.action == "sell":
            self._reduce_long(symbol, signal, trades_list, timestamp, price)

        elif signal.action == "short":
            self._open_short(symbol, signal, trades_list, timestamp, price)

    def _process_stop_exits(
        self,
        prices: dict[str, float],
        trades_list: list[Trade],
        timestamp: datetime,
    ) -> None:
        """Close the positions whose stop or target was hit on this bar.

        Every open position is measured against the levels the risk manager
        computes for it: the stop loss (the fixed stop, or the trailing stop
        when it is the tighter one) and the take profit. A position whose bar
        close reached one of them is closed at that close, which is the price
        the engine knows on the bar: no intrabar path and no look-ahead are
        assumed.

        The stop loss is evaluated before the take profit, and the position is
        closed once, at the bar's close, whichever level was reached. A
        trailing stop can only be hit on a bar after the one that ratcheted
        it, because the stop is always placed below (above, for a short) the
        best price the position has reached.

        The exit is recorded like any other trade, so the trade log and the
        accounting stay consistent: a run that is liquidated this way still
        reconciles ``final_value - initial_capital == sum(trades["pnl"])``.

        Args:
            prices: Close price of every symbol that has a bar on this date.
            trades_list: List that executed trades are appended to.
            timestamp: Timestamp assigned to any trade created.

        Returns:
            None.

        """
        # The holdings are closed while the loop runs, so the symbols are
        # snapshotted first.
        for symbol in list(self.portfolio.holdings):
            price = prices.get(symbol)
            if price is None or not math.isfinite(price) or price <= 0:
                # The symbol has no usable price on this bar, so no level can
                # be measured against it. A non-finite close (NaN/inf) must
                # not be treated as a stop or target hit: the portfolio's
                # remove_holding would no-op on it, so a trade recorded here
                # would not actually close the position and would poison the
                # trade log with a non-finite price/PnL.
                continue

            holding = self.portfolio.holdings.get(symbol)
            if holding is None or holding.quantity == 0:
                continue

            stopped = self.risk_manager.should_stop_loss(symbol, price)
            targeted = self.risk_manager.should_take_profit(symbol, price)
            if not stopped and not targeted:
                continue

            if holding.quantity < 0:
                # A short is closed by buying it back.
                self._cover_short(
                    symbol,
                    Signal(symbol=symbol, action="buy", strength=1.0, price=price),
                    trades_list,
                    timestamp,
                    price,
                    holding,
                )
            else:
                self._reduce_long(
                    symbol,
                    Signal(symbol=symbol, action="sell", strength=1.0, price=price),
                    trades_list,
                    timestamp,
                    price,
                )

    def _open_long(
        self,
        symbol: str,
        signal: Signal,
        trades_list: list[Trade],
        timestamp: datetime,
        price: float,
    ) -> None:
        """Open or add to a long position.

        The position size is derived from the signal strength and the
        configured position limit, less the value the symbol already holds,
        and is trimmed to fit the available cash.

        Args:
            symbol: Symbol that is traded.
            signal: The trading signal that triggered the trade.
            trades_list: List that executed trades are appended to.
            timestamp: Timestamp assigned to the trade.
            price: Execution price of the trade.

        Returns:
            None.

        """
        # Calculate position size based on signal strength and risk limits
        max_position_value = self.portfolio.total_value * self.risk_manager.position_limit.max_size
        target_value = max_position_value * _plain_signal_strength(signal)
        current_value = self.portfolio.get_position_value(symbol)
        available_value = target_value - current_value

        if available_value <= 0:
            return

        quantity = available_value / price
        cost = quantity * price * (1 + self.config.commission + self.config.slippage)

        if cost > self.portfolio.cash:
            quantity = self.portfolio.cash / (
                price * (1 + self.config.commission + self.config.slippage)
            )
            if quantity <= 0:
                return

        _require_finite_order_quantity(quantity, symbol=symbol, action="buy", price=price)

        self.portfolio.add_holding(
            symbol,
            quantity,
            price,
            commission=self.config.commission,
            slippage=self.config.slippage,
        )
        # Keep the risk manager's view of the portfolio current, so a
        # later signal in this same bar is measured against the exposure
        # this trade just added instead of the exposure of the previous bar.
        self.risk_manager.sync_position(symbol, self.portfolio.get_position(symbol))
        trades_list.append(
            Trade(
                symbol=symbol,
                action="buy",
                quantity=quantity,
                price=price,
                timestamp=timestamp,
                commission=self.config.commission,
                slippage=self.config.slippage,
            )
        )

    def _reduce_long(
        self,
        symbol: str,
        signal: Signal,
        trades_list: list[Trade],
        timestamp: datetime,
        price: float,
    ) -> None:
        """Sell part of a long position or close it completely.

        The holding is sold in proportion to the signal strength and capped
        at the size of the position, and the realized PnL is recorded.

        Args:
            symbol: Symbol that is traded.
            signal: The trading signal that triggered the trade.
            trades_list: List that executed trades are appended to.
            timestamp: Timestamp assigned to the trade.
            price: Execution price of the trade.

        Returns:
            None.

        """
        holding = self.portfolio.holdings.get(symbol)
        if holding is None or holding.quantity <= 0:
            return

        # The portfolio caps the removal at the position size, so the
        # executed quantity is capped here as well. Otherwise a signal with
        # ``strength > 1`` would record a trade larger than the position it
        # actually closed.
        quantity = min(holding.quantity * _plain_signal_strength(signal), holding.quantity)
        _require_finite_order_quantity(quantity, symbol=symbol, action="sell", price=price)
        if quantity <= 0:
            return

        avg_cost = holding.avg_cost
        self.portfolio.remove_holding(
            symbol,
            quantity,
            price,
            commission=self.config.commission,
            slippage=self.config.slippage,
        )
        realized_pnl = (
            quantity * price * (1 - self.config.commission - self.config.slippage)
            - avg_cost * quantity
        )
        # The risk manager's view of the portfolio is refreshed here as
        # well, so a position closed in this bar stops counting towards
        # the exposure of the signals that follow it.
        self.risk_manager.sync_position(symbol, self.portfolio.get_position(symbol))
        trades_list.append(
            Trade(
                symbol=symbol,
                action="sell",
                quantity=quantity,
                price=price,
                timestamp=timestamp,
                commission=self.config.commission,
                slippage=self.config.slippage,
                realized_pnl=realized_pnl,
            )
        )

    def _open_short(
        self,
        symbol: str,
        signal: Signal,
        trades_list: list[Trade],
        timestamp: datetime,
        price: float,
    ) -> None:
        """Open or add to a short position.

        A short is sized exactly like a long: the signal strength times the
        configured position limit, less the gross exposure the symbol already
        carries. The sale credits its proceeds to the cash balance, so there
        is no cash constraint on the size of a short; the position size, the
        risk budget and the leverage limit of the risk manager are what bound
        it.

        Args:
            symbol: Symbol that is traded.
            signal: The trading signal that triggered the trade.
            trades_list: List that executed trades are appended to.
            timestamp: Timestamp assigned to the trade.
            price: Execution price of the trade.

        Returns:
            None.

        """
        max_position_value = self.portfolio.total_value * self.risk_manager.position_limit.max_size
        target_value = max_position_value * _plain_signal_strength(signal)
        # The exposure of an open short is its gross value, so a short is
        # sized against the same budget as a long of the same size.
        current_value = abs(self.portfolio.get_position_value(symbol))
        available_value = target_value - current_value

        if available_value <= 0:
            return

        quantity = available_value / price
        _require_finite_order_quantity(quantity, symbol=symbol, action="short", price=price)

        self.portfolio.add_holding(
            symbol,
            -quantity,
            price,
            commission=self.config.commission,
            slippage=self.config.slippage,
        )
        # Keep the risk manager's view of the portfolio current, so a later
        # signal in this same bar is measured against the exposure this
        # trade just added instead of the exposure of the previous bar.
        self.risk_manager.sync_position(symbol, self.portfolio.get_position(symbol))
        # A short keeps the raw execution price as its cost basis, so the
        # entry fee that is deducted from the proceeds is booked as realized
        # PnL here. The cover books the price move and its own fee.
        entry_fee = quantity * price * (self.config.commission + self.config.slippage)
        trades_list.append(
            Trade(
                symbol=symbol,
                action="short",
                quantity=quantity,
                price=price,
                timestamp=timestamp,
                commission=self.config.commission,
                slippage=self.config.slippage,
                realized_pnl=-entry_fee,
            )
        )

    def _cover_short(
        self,
        symbol: str,
        signal: Signal,
        trades_list: list[Trade],
        timestamp: datetime,
        price: float,
        holding: Holding,
    ) -> None:
        """Buy back part of an open short position or close it completely.

        The short is covered in proportion to the signal strength and capped
        at the size of the position. Covering costs cash, so the cover is
        trimmed to what the cash balance can pay for.

        Args:
            symbol: Symbol that is traded.
            signal: The trading signal that triggered the trade.
            trades_list: List that executed trades are appended to.
            timestamp: Timestamp assigned to the trade.
            price: Execution price of the trade.
            holding: The open short position that is covered.

        Returns:
            None.

        """
        size = abs(holding.quantity)
        quantity = min(size * _plain_signal_strength(signal), size)
        if quantity <= 0:
            return

        cost = quantity * price * (1 + self.config.commission + self.config.slippage)
        if cost > self.portfolio.cash:
            quantity = self.portfolio.cash / (
                price * (1 + self.config.commission + self.config.slippage)
            )
            if quantity <= 0:
                return

        _require_finite_order_quantity(quantity, symbol=symbol, action="cover", price=price)

        avg_cost = holding.avg_cost
        self.portfolio.remove_holding(
            symbol,
            quantity,
            price,
            commission=self.config.commission,
            slippage=self.config.slippage,
        )
        # The short was opened at ``avg_cost``, so covering it realizes the
        # price move and pays the cover fee. The entry fee was already
        # booked by the short itself.
        realized_pnl = quantity * avg_cost - quantity * price * (
            1 + self.config.commission + self.config.slippage
        )
        # The risk manager's view of the portfolio is refreshed here as
        # well, so a short closed in this bar stops counting towards the
        # exposure of the signals that follow it.
        self.risk_manager.sync_position(symbol, self.portfolio.get_position(symbol))
        trades_list.append(
            Trade(
                symbol=symbol,
                action="cover",
                quantity=quantity,
                price=price,
                timestamp=timestamp,
                commission=self.config.commission,
                slippage=self.config.slippage,
                realized_pnl=realized_pnl,
            )
        )


def _resolve_backtest_config(
    config: Config | DataConfig | None,
    initial_capital: float | None,
    commission: float | None,
    slippage: float | None,
    risk_free_rate: float | None,
    periods_per_year: int | None,
) -> BacktestConfig:
    """Resolve the backtest settings a run is driven by.

    A value that is passed explicitly wins over the one the configuration
    carries, and the configuration wins over the built-in default. The
    ``backtest`` section of a full :class:`~quant_trading.config.settings.Config`
    is the only source of a configured value: a
    :class:`~quant_trading.config.settings.DataConfig` only describes the data
    layer, so the defaults of the backtest settings are used for it.

    The configuration is never modified: the resolved settings are a copy.
    Every overridden value runs through :class:`BacktestConfig` construction,
    so :meth:`__post_init__` validation (rejecting booleans, non-numeric, and
    non-finite values) applies to overrides just as it does to direct
    construction.

    Args:
        config: The configuration of the run, or ``None``.
        initial_capital: Explicit starting capital, or ``None``.
        commission: Explicit commission rate, or ``None``.
        slippage: Explicit slippage rate, or ``None``.
        risk_free_rate: Explicit risk-free rate, or ``None``.
        periods_per_year: Explicit number of periods per year, or ``None``.

    Returns:
        The backtest settings the run is driven by.

    Examples:
        >>> from quant_trading.backtest.engine import _resolve_backtest_config
        >>> cfg = _resolve_backtest_config(None, None, None, None, None, None)
        >>> cfg.initial_capital
        100000.0
        >>> cfg = _resolve_backtest_config(None, 50000.0, None, None, None, None)
        >>> cfg.initial_capital
        50000.0

    """
    base = config.backtest if isinstance(config, Config) else BacktestConfig()
    overrides: dict[str, Any] = {}
    if initial_capital is not None:
        overrides["initial_capital"] = initial_capital
    if commission is not None:
        overrides["commission"] = commission
    if slippage is not None:
        overrides["slippage"] = slippage
    if risk_free_rate is not None:
        overrides["risk_free_rate"] = risk_free_rate
    if periods_per_year is not None:
        overrides["periods_per_year"] = periods_per_year
    return replace(base, **overrides)


def _resolve_data_interval(
    config: Config | DataConfig | None,
    interval: str | None,
) -> str:
    """Resolve the bar interval a run fetches with.

    A value that is passed explicitly wins over the one the configuration
    carries, and the configuration wins over the built-in default. The
    ``default_interval`` of the ``data`` section is the configured value: a
    :class:`~quant_trading.config.settings.DataConfig` describes the data
    layer, so it is the section that carries the interval, and a full
    :class:`~quant_trading.config.settings.Config` carries it as well.

    The configuration is never modified.

    Args:
        config: The configuration of the run, or ``None``.
        interval: Explicit interval, or ``None``.

    Returns:
        The interval the run is driven by (``"1d"`` when nothing is
        configured).

    Examples:
        >>> from quant_trading.backtest.engine import _resolve_data_interval
        >>> _resolve_data_interval(None, None)
        '1d'
        >>> _resolve_data_interval(None, "1h")
        '1h'

    """
    if interval is not None:
        return interval
    if isinstance(config, Config):
        return config.data.default_interval
    if isinstance(config, DataConfig):
        return config.default_interval
    return "1d"


def run_backtest(
    strategy: Strategy,
    symbols: list[str],
    start: datetime,
    end: datetime,
    initial_capital: float | None = None,
    commission: float | None = None,
    slippage: float | None = None,
    risk_free_rate: float | None = None,
    interval: str | None = None,
    data_manager: DataManager | None = None,
    config: Config | DataConfig | None = None,
    periods_per_year: int | None = None,
    benchmark: str | None = None,
) -> BacktestResult:
    """Run a single strategy backtest.

        When a full :class:`~quant_trading.config.settings.Config` is given, its
        ``backtest``, ``risk`` and ``portfolio`` sections drive the run: the
        ``backtest`` section provides the starting capital, the costs, the
        annualization period and the engine switches, the ``risk`` section
        provides the limits of the risk manager and the ``portfolio`` section
        provides the limit on the number of open positions. A value that is
        passed explicitly wins over the configured one, and the configured one
        wins over the built-in default. The configuration itself is never
        modified.

        Args:
            strategy: The strategy to backtest.
            symbols: List of symbols to trade.
            start: Start date for backtest.
            end: End date for backtest.
            initial_capital: Initial capital. Defaults to the configured value, or
                to 100000.0 when nothing is configured.
            commission: Commission rate. Defaults to the configured value, or to
                0.001 when nothing is configured.
            slippage: Slippage rate. Defaults to the configured value, or to
                0.0005 when nothing is configured.
            risk_free_rate: Risk-free rate used for risk-adjusted metrics.
                Defaults to the configured value, or to 0.02 when nothing is
                configured.
            interval: Data interval (default: "1d").
            data_manager: Optional DataManager for offline/testing. If not provided
                and no config is given, a shared default DataManager with
                YFinanceProvider will be used (requires network).
            config: Optional Config or DataConfig. When no data manager is given,
                a DataManager is created from the config (supporting
                offline/synthetic modes). A full Config also configures the
                backtest, the risk limits and the position limit.
            periods_per_year: Trading periods per year used to annualize the
                return, volatility, Sharpe, Sortino and Calmar metrics. Defaults to
                the configured value, or to 252 (daily data) when nothing is
                configured.
            benchmark: Optional benchmark symbol (for example ``"SPY"``) whose
                returns the backtest is compared against. When given, the
                market-relative metrics (beta, alpha, Treynor and information
                ratio) are populated; otherwise they stay at their defaults.

        Returns:
            BacktestResult containing equity curve, trades, metrics, and metadata.

    Examples:
        >>> from datetime import datetime, timedelta
        >>> from quant_trading.backtest.engine import run_backtest
        >>> from quant_trading.data.providers import DataManager
        >>> from quant_trading.data.synthetic import create_synthetic_provider
        >>> from quant_trading.strategies.examples import MovingAverageCrossover
        >>> symbols = ["AAPL", "MSFT"]
        >>> end = datetime(2023, 12, 31)
        >>> start = end - timedelta(days=100)
        >>> provider = create_synthetic_provider(symbols, days=100, seed=42, end_date=end)
        >>> data_manager = DataManager([provider])
        >>> result = run_backtest(strategy=MovingAverageCrossover(fast_period=5, slow_period=20), symbols=symbols, start=start, end=end, initial_capital=100000.0, commission=0.001, slippage=0.0005, data_manager=data_manager)
        >>> result is not None
        True
        >>> result.initial_capital == 100000.0
        True
        >>> result.metrics is not None
        True

        A configuration drives the risk limits of the run::

        >>> from quant_trading.config.settings import Config, RiskConfig
        >>> config = Config(risk=RiskConfig(max_position_size=0.05))
        >>> result = run_backtest(strategy=MovingAverageCrossover(fast_period=5, slow_period=20), symbols=symbols, start=start, end=end, config=config, data_manager=data_manager)
        >>> result is not None
        True

    """
    backtest_config = _resolve_backtest_config(
        config,
        initial_capital=initial_capital,
        commission=commission,
        slippage=slippage,
        risk_free_rate=risk_free_rate,
        periods_per_year=periods_per_year,
    )

    if data_manager is None:
        if config is not None:
            data_config = config.data if isinstance(config, Config) else config
            data_manager = create_data_manager_from_config(data_config)
        else:
            data_manager = get_default_data_manager()

    # The interval is resolved the same way as the backtest settings: an
    # explicit value wins over the configured one, and the configured one
    # wins over the built-in default. The data section carries it.
    interval = _resolve_data_interval(config, interval)

    if isinstance(config, Config):
        # The full configuration drives the risk limits and the position limit
        # of the run. A copy is used so the caller's configuration is untouched.
        engine_config: BacktestConfig | Config = replace(config, backtest=backtest_config)
    else:
        engine_config = backtest_config

    engine = BacktestEngine(config=engine_config, data_manager=data_manager)
    engine.add_strategy(strategy)
    return engine.run(symbols, start, end, interval, benchmark=benchmark)
