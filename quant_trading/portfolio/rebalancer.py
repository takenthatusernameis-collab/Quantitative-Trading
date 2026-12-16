"""Portfolio rebalancing logic.

This module translates a portfolio's current allocation and a set of trading
signals into concrete :class:`RebalanceAction` objects that should be
executed to bring the portfolio back to its target allocation.

>>> from quant_trading.portfolio.portfolio import Portfolio
>>> from quant_trading.portfolio.rebalancer import Rebalancer
>>> from quant_trading.strategies.base import Signal
>>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
>>> portfolio.add_holding("AAPL", 100, 100.0)
>>> rebalancer = Rebalancer(
...     portfolio,
...     frequency="monthly",
...     target_allocation={"AAPL": 0.6, "MSFT": 0.4},
... )
>>> actions = rebalancer.generate_rebalance_actions()
>>> all(a.reason == "target_allocation" for a in actions)
True
>>> sell_signal = Signal(symbol="AAPL", action="sell", price=150.0)
>>> actions = rebalancer.generate_rebalance_actions(signals=[sell_signal])
>>> any(a.action == "sell" for a in actions)
True
>>> executions = rebalancer.execute_actions(actions, prices={"AAPL": 150.0})
>>> all(e.executed_quantity >= 0 for e in executions)
True

"""

import numbers
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from math import copysign, isfinite
from typing import Any

import numpy as np

from quant_trading.portfolio.portfolio import Portfolio
from quant_trading.risk.manager import RiskManager
from quant_trading.strategies.base import Signal


def _finite(value: Any, default: float = 0.0) -> float:
    """Convert a value to a finite float, falling back to ``default``.

    Non-numeric, non-finite (NaN/inf), and unconvertible values are replaced
    with ``default`` so a corrupted dictionary cannot poison a reconstructed
    object with NaN/inf.

    Args:
        value: The value to sanitize.
        default: The fallback value when ``value`` is not a finite number.

    Returns:
        A finite float.

    Examples:
        >>> _finite(1.5)
        1.5
        >>> _finite(float("nan"))
        0.0
        >>> _finite(float("inf"))
        0.0
        >>> _finite("not a number")
        0.0
        >>> _finite(None)
        0.0
        >>> _finite(True)
        0.0
        >>> _finite(False)
        0.0
        >>> _finite("3.14")
        3.14
    """
    # Explicitly reject bool since bool is a subclass of int but we don't want
    # True/False to be treated as 1.0/0.0
    if isinstance(value, (bool, np.bool_)):
        return default
    if isinstance(value, numbers.Real):
        try:
            if isfinite(value):
                return float(value)
        except OverflowError:
            return default
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if isfinite(result) else default


def _coerce_finite_float(value: Any) -> float | None:
    """Return ``value`` as a plain ``float`` if it is a finite non-bool Real.

    Booleans (including ``np.bool_``), non-``Real`` values (``Decimal``,
    ``str``, ``None``, ...), non-finite values, and oversized reals whose
    ``float()`` conversion overflows all return ``None`` so callers can
    sanitize them to ``0.0`` instead of leaking ``TypeError``/``OverflowError``.

    Unlike :func:`_finite`, numeric strings are *not* parsed: direct
    construction keeps the lenient ``from_dict`` contract out of the
    constructor, which only ever receives already-sanitized values from
    :meth:`RebalanceAction.from_dict`.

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
    return result if isfinite(result) else None


def _iso(value: datetime | None) -> str | None:
    """Return ISO-8601 string for a datetime, or None for anything else.

    A ``datetime`` (including ``pd.Timestamp``, a ``datetime`` subclass)
    whose ``isoformat()`` succeeds and returns a ``str`` serializes to that
    string, and ``None`` serializes as ``None``, as before. Every other
    value — a ``str`` (never parsed at serialization time), a plain
    ``date``/``time``, a number, a ``Decimal``, a broken-``isoformat``
    subclass, or a non-``str`` ``isoformat()`` result — serializes as
    ``None`` so a post-construction mutation cannot leak at ``to_dict``
    or break ``json.dumps``. The input is never mutated.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.portfolio.rebalancer import _iso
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


def _coerce_datetime(value: Any) -> datetime | None:
    """Coerce a value to a datetime, accepting ISO-8601 strings.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.portfolio.rebalancer import _coerce_datetime
        >>> _coerce_datetime("2024-01-15")
        datetime.datetime(2024, 1, 15, 0, 0)
        >>> _coerce_datetime("2024-01-15T12:30:45")
        datetime.datetime(2024, 1, 15, 12, 30, 45)
        >>> _coerce_datetime(None)

    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None
    return None  # fallback for unexpected types


# Relative cushion kept when a buy is sized against the available cash.  It
# keeps floating point rounding from pushing the cash balance below zero.
_CASH_SAFETY_MARGIN = 1e-9


@dataclass
class RebalanceAction:
    """A single rebalancing action produced by :class:`Rebalancer`.

    Each action describes one order that should be executed to move the
    portfolio toward its target allocation or to react to a trading signal.

    Attributes:
        symbol: Ticker symbol the action applies to.
        action: Order direction, one of ``"buy"``, ``"sell"``, or ``"hold"``.
        quantity: Absolute quantity to trade (always non-negative; the
            :attr:`action` field determines whether it is a buy or a sell).
        reason: Short explanation for the action, such as
            ``"target_allocation"`` or ``"signal_<type>"``.
        timestamp: Time the action was generated (defaults to now).

    Examples:
        >>> from quant_trading.portfolio.rebalancer import RebalanceAction
        >>> action = RebalanceAction(
        ...     symbol="AAPL", action="buy", quantity=10, reason="target_allocation"
        ... )
        >>> action.quantity
        10.0
        >>> sell = RebalanceAction(symbol="AAPL", action="sell", quantity=5)
        >>> sell.reason
        ''

    """

    symbol: str
    action: str  # 'buy', 'sell', 'hold'
    quantity: float = 0.0
    reason: str = ""
    timestamp: datetime = field(default_factory=datetime.now)

    def __post_init__(self) -> None:
        """Sanitize quantity to a plain finite non-negative float.

        Finite non-bool ``Real`` quantities are coerced to plain ``float``
        with their value preserved. Booleans (including ``np.bool_``),
        non-``Real`` values (``Decimal``, ``str``, ``None``, ...), non-finite
        values, oversized reals, and negative values are sanitized to plain
        ``0.0`` instead of raising, preserving the existing sanitize-to-``0.0``
        contract; numeric strings are *not* parsed by direct construction
        (the lenient :meth:`from_dict` path is unchanged).

        Examples:
            >>> from quant_trading.portfolio.rebalancer import RebalanceAction
            >>> a = RebalanceAction(symbol="AAPL", action="buy", quantity=float("nan"))
            >>> a.quantity
            0.0
            >>> RebalanceAction(symbol="AAPL", action="buy", quantity=True).quantity
            0.0
            >>> RebalanceAction(symbol="AAPL", action="buy", quantity=-1).quantity
            0.0
        """
        coerced = _coerce_finite_float(self.quantity)
        self.quantity = coerced if coerced is not None and coerced >= 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the rebalance action to a plain dictionary.

        The stored ``quantity`` is coerced through :func:`_coerce_finite_float`
        at serialization time so that a post-construction mutation to an
        unusable value (bool, non-``Real``, non-finite, oversized, or negative)
        emits plain ``0.0`` and finite non-negative numpy/Fraction/int mutations
        emit a plain ``float`` with the mutated value. The stored field is not
        mutated. ``symbol``/``action``/``reason`` are likewise type-gated: a
        ``str`` (incl. ``str`` subclass/``np.str_``) passes through unchanged
        (with no enum validation on ``action``), while every other value
        serializes as the ``from_dict`` default (``""`` for ``symbol`` and
        ``reason``, ``"hold"`` for ``action``) without mutating the stored
        field, so ``json.dumps`` always works. ``timestamp`` is serialized
        through :func:`_iso` (see its contract for post-construction mutations).

        Returns:
            Dictionary with keys ``symbol``, ``action``, ``quantity``,
            ``reason``, and ``timestamp`` (as ISO-8601 string).

        Examples:
            >>> from quant_trading.portfolio.rebalancer import RebalanceAction
            >>> from datetime import datetime
            >>> action = RebalanceAction(
            ...     symbol="AAPL", action="buy", quantity=10.0,
            ...     reason="target_allocation",
            ...     timestamp=datetime(2026, 1, 1, 12, 0, 0),
            ... )
            >>> d = action.to_dict()
            >>> d["symbol"], d["action"], d["quantity"], d["reason"]
            ('AAPL', 'buy', 10.0, 'target_allocation')
            >>> d["timestamp"]
            '2026-01-01T12:00:00'
            >>> action.symbol = 123
            >>> action.action = None
            >>> action.reason = 456
            >>> d = action.to_dict()
            >>> d["symbol"], d["action"], d["reason"]
            ('', 'hold', '')

        """
        q = _coerce_finite_float(self.quantity)
        quantity = q if q is not None and q >= 0 else 0.0
        serialized_symbol = self.symbol if isinstance(self.symbol, str) else ""
        serialized_action = self.action if isinstance(self.action, str) else "hold"
        serialized_reason = self.reason if isinstance(self.reason, str) else ""
        return {
            "symbol": serialized_symbol,
            "action": serialized_action,
            "quantity": quantity,
            "reason": serialized_reason,
            "timestamp": _iso(self.timestamp),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RebalanceAction":
        """Deserialize a :class:`RebalanceAction` from a dictionary.

        Missing keys fall back to safe defaults. ISO-8601 timestamps are
        accepted. Non-finite numeric values (NaN/inf) are sanitized to safe defaults.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`RebalanceAction`.

        Examples:
            >>> from quant_trading.portfolio.rebalancer import RebalanceAction
            >>> restored = RebalanceAction.from_dict(
            ...     {"symbol": "AAPL", "action": "buy", "quantity": 10.0}
            ... )
            >>> restored.symbol, restored.action, restored.quantity
            ('AAPL', 'buy', 10.0)
            >>> restored.reason
            ''

        """
        return cls(
            symbol=str(data.get("symbol", "")),
            action=str(data.get("action", "hold")),
            quantity=_finite(data.get("quantity", 0.0)),
            reason=str(data.get("reason", "")),
            timestamp=_coerce_datetime(data.get("timestamp")) or datetime(1970, 1, 1),
        )


@dataclass
class RebalanceExecution:
    """The outcome of applying a single :class:`RebalanceAction` to a portfolio.

    Attributes:
        symbol: Ticker symbol the action applied to.
        action: Order direction of the action (``"buy"``, ``"sell"`` or
            ``"hold"``).
        requested_quantity: Quantity the action asked for, as an absolute
            number of units.
        executed_quantity: Units actually traded. It is 0.0 for a ``"hold"``
            action and for an action that could not be executed, and it is
            capped at the size of the open position when the action trades
            against one.
        price: Price per unit resolved for the action, or 0.0 when no price
            could be resolved.
        cash_effect: Change in the portfolio's cash balance caused by the
            action (negative for a buy, positive for a sale).
        reason: The reason carried by the action.
        timestamp: Time the action was applied (defaults to now).

    Examples:
        >>> from quant_trading.portfolio.rebalancer import RebalanceExecution
        >>> execution = RebalanceExecution(
        ...     symbol="AAPL",
        ...     action="buy",
        ...     requested_quantity=10.0,
        ...     executed_quantity=10.0,
        ...     price=150.0,
        ...     cash_effect=-1500.0,
        ... )
        >>> execution.executed_quantity
        10.0

    """

    symbol: str
    action: str
    requested_quantity: float = 0.0
    executed_quantity: float = 0.0
    price: float = 0.0
    cash_effect: float = 0.0
    reason: str = ""
    timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, Any]:
        """Convert the rebalance execution to a plain dictionary.

        ``symbol``/``action``/``reason`` are type-gated: a ``str`` (incl.
        ``str`` subclass/``np.str_``) passes through unchanged (with no enum
        validation on ``action``), while every other value serializes as the
        ``from_dict`` default (``""`` for ``symbol`` and ``reason``,
        ``"hold"`` for ``action``) without mutating the stored field, so
        ``json.dumps`` always works. ``timestamp`` is serialized through
        :func:`_iso` (see its contract for post-construction mutations).
        The numeric fields ``requested_quantity``, ``executed_quantity``,
        ``price``, and ``cash_effect`` are coerced through
        :func:`_coerce_finite_float` at serialization time: a finite
        non-bool ``Real`` (incl. int/``np.float64``/``np.int64``/
        ``Fraction``) serializes as a plain ``float`` equal to the value
        (finite negatives preserved exactly, e.g. a negative
        ``cash_effect``; no ``>= 0`` gate is imported from
        ``RebalanceAction.quantity``), while an unusable value serializes
        as plain ``0.0`` (the ``from_dict`` ``_finite`` default) without
        mutating the stored field, so ``json.dumps`` always works.

        Returns:
            Dictionary with keys ``symbol``, ``action``,
            ``requested_quantity``, ``executed_quantity``, ``price``,
            ``cash_effect``, ``reason``, and ``timestamp`` (as ISO-8601
            string).

        Examples:
            >>> from quant_trading.portfolio.rebalancer import RebalanceExecution
            >>> from datetime import datetime
            >>> execution = RebalanceExecution(
            ...     symbol="AAPL",
            ...     action="buy",
            ...     requested_quantity=10.0,
            ...     executed_quantity=10.0,
            ...     price=150.0,
            ...     cash_effect=-1500.0,
            ...     timestamp=datetime(2026, 1, 1, 12, 0, 0),
            ... )
            >>> d = execution.to_dict()
            >>> d["symbol"], d["action"], d["price"], d["cash_effect"]
            ('AAPL', 'buy', 150.0, -1500.0)
            >>> d["timestamp"]
            '2026-01-01T12:00:00'
            >>> execution.symbol = 123
            >>> execution.action = None
            >>> execution.reason = 456
            >>> d = execution.to_dict()
            >>> d["symbol"], d["action"], d["reason"]
            ('', 'hold', '')
            >>> execution.requested_quantity = "100"
            >>> execution.price = None
            >>> execution.to_dict()["requested_quantity"], execution.to_dict()["price"]
            (0.0, 0.0)
            >>> execution.requested_quantity, execution.price
            ('100', None)

        """

        def _plain(value: Any) -> float:
            coerced = _coerce_finite_float(value)
            return coerced if coerced is not None else 0.0

        serialized_symbol = self.symbol if isinstance(self.symbol, str) else ""
        serialized_action = self.action if isinstance(self.action, str) else "hold"
        serialized_reason = self.reason if isinstance(self.reason, str) else ""
        return {
            "symbol": serialized_symbol,
            "action": serialized_action,
            "requested_quantity": _plain(self.requested_quantity),
            "executed_quantity": _plain(self.executed_quantity),
            "price": _plain(self.price),
            "cash_effect": _plain(self.cash_effect),
            "reason": serialized_reason,
            "timestamp": _iso(self.timestamp),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RebalanceExecution":
        """Deserialize a :class:`RebalanceExecution` from a dictionary.

        Missing keys fall back to safe defaults. ISO-8601 timestamps are
        accepted. Non-finite numeric values (NaN/inf) are sanitized to safe defaults.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`RebalanceExecution`.

        Examples:
            >>> from quant_trading.portfolio.rebalancer import RebalanceExecution
            >>> restored = RebalanceExecution.from_dict(
            ...     {"symbol": "AAPL", "action": "buy", "price": 150.0}
            ... )
            >>> restored.symbol, restored.action, restored.price
            ('AAPL', 'buy', 150.0)
            >>> restored.executed_quantity
            0.0

        """
        return cls(
            symbol=str(data.get("symbol", "")),
            action=str(data.get("action", "hold")),
            requested_quantity=_finite(data.get("requested_quantity", 0.0)),
            executed_quantity=_finite(data.get("executed_quantity", 0.0)),
            price=_finite(data.get("price", 0.0)),
            cash_effect=_finite(data.get("cash_effect", 0.0)),
            reason=str(data.get("reason", "")),
            timestamp=_coerce_datetime(data.get("timestamp")) or datetime(1970, 1, 1),
        )


@dataclass
class _RebalancePlan:
    """Cash and position state a planned batch of actions expects.

    The planner walks the actions in the order they will be executed and keeps
    track of the cash that is still available and of the positions the
    portfolio is expected to hold once the batch is done.  A buy is therefore
    never sized against cash that an earlier action of the same batch already
    committed.

    Attributes:
        cash: Cash the batch may still spend.
        fee_rate: Combined commission and slippage rate of the batch.
        positions: Signed quantity the batch expects to hold per symbol.
    """

    cash: float
    fee_rate: float = 0.0
    positions: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Sanitize non-finite inputs to prevent NaN/inf propagation.

        Examples:
            >>> from quant_trading.portfolio.rebalancer import _RebalancePlan
            >>> p = _RebalancePlan(cash=float("nan"))
            >>> p.cash
            0.0
        """
        if not isfinite(self.cash):
            self.cash = 0.0
        if not isfinite(self.fee_rate):
            self.fee_rate = 0.0
        # Filter out non-finite position quantities
        self.positions = {k: v for k, v in self.positions.items() if isfinite(v)}

    def to_dict(self) -> dict[str, Any]:
        """Convert the planned batch state to a plain dictionary.

        Returns:
            Dictionary with keys ``cash``, ``fee_rate``, and ``positions``
            (a plain ``dict[str, float]``).

        Examples:
            >>> from quant_trading.portfolio.rebalancer import _RebalancePlan
            >>> plan = _RebalancePlan(cash=10000.0, fee_rate=0.001)
            >>> plan.to_dict()["cash"]
            10000.0
            >>> plan.to_dict()["positions"]
            {}

        """
        return {
            "cash": self.cash,
            "fee_rate": self.fee_rate,
            "positions": dict(self.positions),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "_RebalancePlan":
        """Deserialize a :class:`_RebalancePlan` from a dictionary.

        Missing keys fall back to safe defaults. The ``positions`` mapping is
        coerced to ``dict[str, float]``. Non-finite numeric values (NaN/inf)
        are sanitized to safe defaults.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`_RebalancePlan`.

        Examples:
            >>> from quant_trading.portfolio.rebalancer import _RebalancePlan
            >>> restored = _RebalancePlan.from_dict(
            ...     {"cash": 10000.0, "positions": {"AAPL": 5.0}}
            ... )
            >>> restored.cash, restored.fee_rate
            (10000.0, 0.0)
            >>> restored.positions
            {'AAPL': 5.0}

        """
        raw_positions = data.get("positions")
        if not isinstance(raw_positions, dict):
            raw_positions = {}
        return cls(
            cash=_finite(data.get("cash", 0.0)),
            fee_rate=_finite(data.get("fee_rate", 0.0)),
            positions={str(k): _finite(v) for k, v in raw_positions.items()},
        )


class Rebalancer:
    """Manages portfolio rebalancing based on signals and targets.

    The rebalancer compares a portfolio's current allocation against a set of
    target allocations and emits :class:`RebalanceAction` objects describing
    the trades required to close the gap. It can also react to trading
    :class:`~quant_trading.strategies.base.Signal` objects for symbols that
    are not part of the target allocation.

    The emitted actions can be applied to the managed portfolio with
    :meth:`execute_actions`, which reports what each action actually traded.

    Attributes:
        portfolio: The :class:`~quant_trading.portfolio.portfolio.Portfolio`
            being managed.
        frequency: Rebalancing cadence, one of ``"daily"``, ``"weekly"``,
            ``"monthly"``, or ``"quarterly"``.
        target_allocation: Symbol-keyed target fractions of total portfolio
            value (e.g. ``{"AAPL": 0.6, "MSFT": 0.4}``).
        rebalance_threshold: Minimum deviation (as a fraction of total
            portfolio value) that triggers a rebalance; trades smaller than
            this are skipped.
        last_rebalance: Timestamp of the most recent rebalance, or ``None``
            if the rebalancer has not run yet.
        rebalance_history: List of dicts recording each rebalance's
            timestamp, affected symbols, and portfolio value.
        risk_manager: Optional :class:`~quant_trading.risk.manager.RiskManager`
            used to size buys against the position, leverage, and loss limits
            before actions are emitted, and to enforce the same limits plus
            the portfolio risk budget and the drawdown gate when actions are
            executed. When ``None`` (the default) no risk checks are applied.

    Examples:
        >>> from quant_trading.portfolio.portfolio import Portfolio
        >>> from quant_trading.portfolio.rebalancer import Rebalancer
        >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        >>> rebalancer = Rebalancer(
        ...     portfolio,
        ...     frequency="monthly",
        ...     target_allocation={"AAPL": 0.6, "MSFT": 0.4},
        ... )
        >>> rebalancer.should_rebalance()
        True

    """

    portfolio: Portfolio
    frequency: str
    target_allocation: dict[str, float]
    rebalance_threshold: float
    risk_manager: RiskManager | None
    last_rebalance: datetime | None
    rebalance_history: list[dict[str, Any]]

    def __init__(
        self,
        portfolio: Portfolio,
        frequency: str = "monthly",
        target_allocation: dict[str, float] | None = None,
        rebalance_threshold: float = 0.05,
        risk_manager: RiskManager | None = None,
    ) -> None:
        """Initialize the rebalancer.

        Args:
            portfolio: The portfolio to manage.
            frequency: Rebalancing cadence (``"daily"``, ``"weekly"``,
                ``"monthly"``, or ``"quarterly"``).
            target_allocation: Symbol-keyed target fractions of total portfolio
                value. Defaults to an empty dict when ``None``.
            rebalance_threshold: Minimum deviation (as a fraction of total
                portfolio value) that triggers a rebalance.
            risk_manager: Optional risk manager used to check buy sizes
                against the position and loss limits before actions are
                emitted. When ``None`` no risk checks are applied.

        Raises:
            ValueError: If ``frequency`` is not recognized, ``rebalance_threshold``
                is boolean, non-numeric, or not in ``[0, 1]``, or
                ``target_allocation`` contains non-numeric, boolean, or
                non-finite values.

        """
        self.portfolio = portfolio

        valid_frequencies = ("daily", "weekly", "monthly", "quarterly")
        if frequency not in valid_frequencies:
            raise ValueError(
                f"invalid frequency: must be one of {valid_frequencies} (got {frequency!r})"
            )
        self.frequency = frequency

        target = target_allocation or {}
        if target:
            for symbol, weight in target.items():
                if (
                    isinstance(weight, bool)
                    or not isinstance(weight, numbers.Real)
                    or not isfinite(weight)
                ):
                    raise ValueError(
                        f"invalid target_allocation: weight for {symbol!r} must be a finite number (got {weight!r})"
                    )
        self.target_allocation = target

        if (
            isinstance(rebalance_threshold, bool)
            or not isinstance(rebalance_threshold, numbers.Real)
            or not (0.0 <= rebalance_threshold <= 1.0)
        ):
            raise ValueError(
                f"invalid rebalance_threshold: the value must be in the range [0, 1] "
                f"(got {rebalance_threshold!r})"
            )
        self.rebalance_threshold = rebalance_threshold

        self.risk_manager = risk_manager
        self.last_rebalance: datetime | None = None
        self.rebalance_history: list[dict[str, Any]] = []

    def should_rebalance(self) -> bool:
        """Check if it is time to rebalance based on the configured frequency.

        The first call always returns ``True`` (since no prior rebalance has
        been recorded). Subsequent calls compare the elapsed time since
        :attr:`last_rebalance` against the cadence implied by
        :attr:`frequency`.

        A ``last_rebalance`` that is not a ``datetime`` — ``None`` as before,
        or any other value assigned after construction (a ``str`` is never
        parsed here, a plain ``date``/``time`` included) — is treated exactly
        like the ``None`` first-call sentinel and returns ``True`` before the
        frequency is dispatched on, so a post-construction mutation cannot
        leak ``AttributeError``/``TypeError`` from the per-frequency reads.
        The stored field is never mutated. A tz-aware ``last_rebalance`` is
        compared against a ``now`` taken in the same tzinfo, so the
        weekly/quarterly subtraction does not leak either.

        Returns:
            True if enough time has elapsed since the last rebalance (or if
            no usable rebalance time has been recorded yet), False otherwise.
            An unrecognized :attr:`frequency` value also returns False, unless
            there is no usable :attr:`last_rebalance` (see above).

        """
        last_rebalance = self.last_rebalance
        if not isinstance(last_rebalance, datetime):
            return True

        now = datetime.now()
        tzinfo = last_rebalance.tzinfo
        if tzinfo is not None and last_rebalance.utcoffset() is not None:
            now = datetime.now(tzinfo)

        if self.frequency == "daily":
            return now.date() > last_rebalance.date()
        elif self.frequency == "weekly":
            return (now - last_rebalance).days >= 7
        elif self.frequency == "monthly":
            return now.month != last_rebalance.month or now.year != last_rebalance.year
        elif self.frequency == "quarterly":
            return (now - last_rebalance).days >= 90
        else:
            return False

    def _portfolio_value_at_prices(self, prices: dict[str, float]) -> float:
        """Total value of the portfolio with every position marked at a price.

        The cash is added to the market value of every open position, with
        each position valued at the price it is traded at. The result is the
        value of the portfolio in the price space the trades are planned in,
        so the targets, the deviations and the trades that close them are all
        measured against the same value.

        Args:
            prices: Symbol-keyed price map used to mark the positions.

        Returns:
            The total value of the portfolio at the given prices.

        """
        total = self.portfolio.cash
        for symbol, holding in self.portfolio.holdings.items():
            total += holding.quantity * self._resolve_execution_price(symbol, prices)
        return total

    def calculate_target_values(self, prices: dict[str, float] | None = None) -> dict[str, float]:
        """Calculate target market values for every symbol in the allocation.

        Each target is the product of the portfolio's current total value and
        the symbol's target allocation fraction.

        Args:
            prices: Optional symbol-keyed price map. When given, the total
                value of the portfolio is computed with every position marked
                at that price, so the targets live in the same price space as
                the trades that are planned from them.

        Returns:
            Symbol-keyed target market values. Empty when no target
            allocation is configured.

        """
        total_value = self._portfolio_value_at_prices(prices or {})
        targets = {}
        for symbol, pct in self.target_allocation.items():
            targets[symbol] = total_value * pct
        return targets

    def generate_rebalance_actions(
        self,
        signals: list[Signal] | None = None,
        prices: dict[str, float] | None = None,
        commission: float = 0.0,
        slippage: float = 0.0,
    ) -> list[RebalanceAction]:
        """Generate rebalancing actions to move the portfolio to its targets.

        Two sources of actions are considered:

        1. **Target allocations** - for every symbol in
           :attr:`target_allocation`, a buy or sell action is emitted when the
           current deviation exceeds :attr:`rebalance_threshold`.
        2. **Trading signals** - buy signals for symbols outside the target
           allocation are sized to 5% of portfolio value times signal strength;
           sell signals liquidate the full holdings of the signaled symbol.

        Every trade is sized at the price it is planned at, and the deviation
        it closes is measured at that same price, so the trade releases
        exactly the dollars the deviation measured and the position lands on
        its target.

        The actions are **affordable**: a buy is sized against the cash the
        portfolio actually has, net of the fees, and against the cash that the
        earlier actions of the same batch have not committed yet.  A buy that
        cannot be paid for in full is reduced to what the remaining cash can
        buy, and a buy that cannot be paid for at all is dropped.  A sell
        releases cash that the buys later in the batch can use.

        The actions are planned in the order they are returned, so a buy is
        only sized against the cash that is available at that point of the
        sequence: a sell that comes later in the list cannot fund a buy that
        comes before it.

        The fees are part of the sizing, so the same ``commission`` and
        ``slippage`` must be passed to :meth:`execute_actions` that are passed
        here.  Passing the execution fees to this method is what keeps the
        cash balance of the portfolio non-negative.

        After computing the actions the rebalancer records the run in
        :attr:`rebalance_history` and updates :attr:`last_rebalance`.

        Args:
            signals: Optional list of :class:`~quant_trading.strategies.base.Signal`
                objects to act on.
            prices: Optional symbol-keyed price map used to resolve buy
                quantities when the portfolio has no holding for a symbol.
            commission: Commission rate the actions will be executed with.
            slippage: Slippage rate the actions will be executed with.

        Returns:
            List of :class:`RebalanceAction` objects to execute. May be empty
            when no deviation or signal warrants a trade.

        """
        actions = []
        prices = prices or {}
        total_value = self._portfolio_value_at_prices(prices)
        targets = self.calculate_target_values(prices)
        plan = _RebalancePlan(
            cash=self.portfolio.cash,
            fee_rate=commission + slippage,
            positions={
                symbol: holding.quantity for symbol, holding in self.portfolio.holdings.items()
            },
        )

        # Process target allocations
        for symbol in self.target_allocation:
            if total_value <= 0:
                continue
            # The price the trade is planned at is the price the deviation is
            # measured at, so the trade closes exactly the dollars the
            # deviation measured and the position lands on its target.
            price = self._resolve_plan_price(symbol, prices, signals)
            if price <= 0:
                # Without a price neither the deviation nor the quantity of a
                # trade can be determined, so the symbol is left alone.
                continue
            current_value = self._planned_position_value(plan, symbol, price)
            target_value = targets[symbol]
            diff = target_value - current_value

            if abs(diff) / total_value > self.rebalance_threshold:
                if diff > 0:
                    quantity = self._resolve_buy_quantity(symbol, diff, signals, prices, price)
                    quantity = self._risk_adjust_buy(plan, symbol, quantity, price, total_value)
                    if quantity > 0:
                        quantity = self._plan_buy(plan, symbol, quantity, price)
                        if quantity > 0:
                            actions.append(
                                RebalanceAction(
                                    symbol=symbol,
                                    action="buy",
                                    quantity=quantity,
                                    reason="target_allocation",
                                )
                            )
                elif diff < 0:
                    quantity = self._resolve_sell_quantity(symbol, abs(diff), price)
                    if quantity > 0:
                        self._plan_sell(plan, symbol, quantity, price)
                        actions.append(
                            RebalanceAction(
                                symbol=symbol,
                                action="sell",
                                quantity=quantity,
                                reason="target_allocation",
                            )
                        )

        # Process signals for additional buys/sells
        if signals:
            for signal in signals:
                if signal.action == "buy" and signal.symbol not in self.target_allocation:
                    # Buy based on signal strength: the position is topped up
                    # to 5% of the portfolio value times the strength of the
                    # signal.
                    # Coerce a post-mutation price/strength through the
                    # finite-float contract: an unusable price yields no
                    # action (as a missing/non-positive price already did)
                    # and an unusable strength sizes to 0.0, instead of
                    # leaking TypeError/OverflowError on the raw fields.
                    signal_price = (
                        _coerce_finite_float(signal.price) if signal.price is not None else None
                    )
                    if signal_price is None or signal_price <= 0:
                        # A signal-driven buy must carry its own price; a market
                        # price in `prices` is not substituted, so a price-less
                        # signal yields no action.
                        continue
                    price = signal_price
                    strength = _coerce_finite_float(signal.strength)
                    target_value = total_value * 0.05 * (strength if strength is not None else 0.0)
                    # The value the batch has already committed to the symbol
                    # counts towards the current value, so a second signal for
                    # the same symbol tops the position up to its target
                    # instead of buying another slice on top of it.
                    current_value = self._planned_position_value(plan, signal.symbol, price)
                    diff = target_value - current_value
                    if diff > 0:
                        quantity = self._resolve_buy_quantity(
                            signal.symbol, diff, signals, prices, price
                        )
                        quantity = self._risk_adjust_buy(
                            plan,
                            signal.symbol,
                            quantity,
                            price,
                            total_value,
                        )
                        if quantity > 0:
                            quantity = self._plan_buy(plan, signal.symbol, quantity, price)
                            if quantity > 0:
                                actions.append(
                                    RebalanceAction(
                                        symbol=signal.symbol,
                                        action="buy",
                                        quantity=quantity,
                                        reason=f"signal_{signal.metadata.get('signal_type', 'unknown')}",
                                    )
                                )
                elif signal.action == "sell":
                    holding = self.portfolio.holdings.get(signal.symbol)
                    if holding and holding.quantity != 0:
                        price = self._resolve_execution_price(signal.symbol, prices)
                        quantity = abs(holding.quantity)
                        before = plan.positions.get(signal.symbol, 0.0)
                        self._plan_sell(plan, signal.symbol, quantity, price)
                        after = plan.positions.get(signal.symbol, 0.0)
                        # Only record an action when the batch actually sold
                        # something; otherwise a target-allocation pass that
                        # already sold the symbol would produce a duplicate.
                        if after != before:
                            actions.append(
                                RebalanceAction(
                                    symbol=signal.symbol,
                                    action="sell",
                                    quantity=abs(before - after),
                                    reason=f"signal_{signal.metadata.get('signal_type', 'sell')}",
                                )
                            )

        self.last_rebalance = datetime.now()
        self.rebalance_history.append(
            {
                "timestamp": self.last_rebalance,
                "actions": [a.symbol for a in actions],
                "portfolio_value": self.portfolio.total_value,
            }
        )

        return actions

    def _risk_adjust_execution_buy(
        self,
        symbol: str,
        quantity: float,
        price: float,
    ) -> float:
        """Size a buy down so the resulting position stays within risk limits.

        Mirrors the risk checks in :meth:`_risk_adjust_buy` and
        :meth:`RiskManager.check_signal` but operates on the live portfolio
        state at execution time. Enforces the position limit (max position
        fraction and max position dollar value), the leverage limit (max gross
        exposure as a multiple of the portfolio value), the portfolio risk
        budget (max fraction of the portfolio value at risk), and the drawdown
        gate (blocks exposure-increasing buys during a drawdown breach). A buy
        that covers an open short reduces gross exposure and is only capped by
        the position limit.

        The leverage and risk-budget rooms are measured on the portfolio's
        current positions with the traded symbol marked at the execution
        price, so the increment the buy adds is measured in the same price
        space as the trade. A buy that would breach either limit is reduced to
        the largest quantity that still fits; a buy with no room left is
        dropped entirely.

        Args:
            symbol: Symbol being bought.
            quantity: Quantity the action requests to buy.
            price: Execution price for the buy.

        Returns:
            The risk-adjusted quantity to buy, or 0.0 when the buy is not
            permitted.

        """
        # Guard against non-finite inputs
        if not isfinite(quantity) or quantity <= 0:
            return 0.0
        if not isfinite(price) or price <= 0:
            return 0.0
        total_value = self.portfolio.total_value
        if not isfinite(total_value) or total_value <= 0:
            return 0.0

        if self.risk_manager is None or not self.risk_manager.risk_enabled:
            return quantity

        drawdown_limit = self.risk_manager.portfolio_limit.max_drawdown
        current_position = self._position_of(symbol)
        if (
            drawdown_limit > 0
            and self.risk_manager.portfolio_risk.current_drawdown <= -drawdown_limit
            and current_position >= 0
        ):
            # A buy that covers an open short reduces gross exposure, so it is
            # not halted by a drawdown breach (mirrors RiskManager.check_signal).
            return 0.0

        limit = self.risk_manager.position_limit
        max_position_value = min(limit.max_size * total_value, limit.max_value)
        current_position_value = current_position * price
        room = max_position_value - current_position_value
        if room <= 0:
            return 0.0
        quantity = min(quantity, room / price)

        if current_position >= 0:
            # The buy increases the gross exposure, so the leverage limit and
            # the portfolio risk budget must have room for the increment.
            quantity = self._risk_adjust_execution_exposure(symbol, quantity, price)

        return quantity

    def _risk_adjust_execution_exposure(
        self,
        symbol: str,
        quantity: float,
        price: float,
    ) -> float:
        """Cap an exposure-increasing buy at the leverage and risk-budget limits.

        The current gross exposure and open risk are measured on the live
        portfolio with the traded symbol marked at the execution price. The
        buy may add at most the room left under the leverage limit (max gross
        exposure) and under the portfolio risk budget (max fraction of the
        portfolio value at risk, each dollar of exposure adding
        ``stop_loss_pct`` of risk). A zero stop-loss distance disables the
        risk budget, mirroring :meth:`RiskManager.check_signal`.

        Args:
            symbol: Symbol being bought.
            quantity: Quantity the buy requests after the position limit.
            price: Execution price for the buy.

        Returns:
            The risk-adjusted quantity to buy, or 0.0 when a limit leaves no
            room.

        """
        risk_manager = self.risk_manager
        if risk_manager is None:  # pragma: no cover - guarded by the caller
            return quantity

        portfolio_limit = risk_manager.portfolio_limit
        total_value = self.portfolio.total_value
        positions = self.portfolio.get_positions()
        held = positions.get(symbol)
        if held is not None:
            # Mark the traded symbol at the execution price so the increment
            # the buy adds is measured in the same price space as the trade.
            positions[symbol] = replace(held, current_price=price)

        current_gross = sum(abs(position.market_value) for position in positions.values())
        leverage_room = portfolio_limit.max_leverage * total_value - current_gross
        if leverage_room <= 0:
            return 0.0
        quantity = min(quantity, leverage_room / price)

        stop_loss_pct = portfolio_limit.stop_loss_pct
        if stop_loss_pct > 0:
            current_risk = portfolio_limit.portfolio_risk(positions)
            risk_room = portfolio_limit.max_portfolio_risk * total_value - current_risk
            if risk_room <= 0:
                return 0.0
            quantity = min(quantity, risk_room / (stop_loss_pct * price))

        return quantity

    def execute_actions(
        self,
        actions: list[RebalanceAction],
        prices: dict[str, float] | None = None,
        commission: float = 0.0,
        slippage: float = 0.0,
    ) -> list[RebalanceExecution]:
        """Apply rebalancing actions to the managed portfolio.

        Each action is translated into a trade on :attr:`portfolio`:

        * a ``"buy"`` buys ``quantity`` units, opening a long position or
          adding to the one already held (and covering an open short);
        * a ``"sell"`` sells ``quantity`` units, reducing an open long or
          covering an open short;
        * a ``"hold"`` does nothing.

        The portfolio caps a trade against an open position at the size of that
        position, so an action can never open or flip a position, and a fully
        offset position is removed from the portfolio. The execution reports
        what was actually traded, which may be less than the quantity the
        action asked for.

        When a :class:`~quant_trading.risk.manager.RiskManager` is configured,
        buy actions are risk-adjusted at execution time to enforce the position
        limit, the leverage limit, the portfolio risk budget and the drawdown
        gate, mirroring the checks performed during signal evaluation in
        :meth:`RiskManager.check_signal`.

        The execution price of an action is taken from the ``prices`` map when
        it holds a positive price for the symbol, and otherwise from the
        current price of the holding. An action with no resolvable price, a
        zero quantity, or a ``"hold"`` direction is skipped and reported with
        an executed quantity of 0.0.

        After the actions are applied the run is recorded in
        :attr:`rebalance_history` and :attr:`last_rebalance` is updated.

        Args:
            actions: Actions to apply, typically the list returned by
                :meth:`generate_rebalance_actions`.
            prices: Optional symbol-keyed price map used to resolve the
                execution price of each action.
            commission: Commission rate applied to every trade.
            slippage: Slippage rate applied to every trade.

        Returns:
            One :class:`RebalanceExecution` per action, in the order the
            actions were given.

        Raises:
            ValueError: If an action carries an unrecognized direction.

        """
        prices = prices or {}
        executions: list[RebalanceExecution] = []

        for action in actions:
            if action.action not in ("buy", "sell", "hold"):
                raise ValueError(f"Unknown rebalance action: {action.action!r}")

            q = _coerce_finite_float(action.quantity)
            quantity = q if q is not None and q >= 0 else 0.0
            price = self._resolve_execution_price(action.symbol, prices)
            position_before = self._position_of(action.symbol)
            cash_before = self.portfolio.cash

            if quantity > 0 and price > 0:
                if action.action == "buy":
                    quantity = self._risk_adjust_execution_buy(action.symbol, quantity, price)
                    if quantity > 0:
                        self.portfolio.add_holding(
                            action.symbol, quantity, price, commission, slippage
                        )
                elif action.action == "sell":
                    self.portfolio.remove_holding(
                        action.symbol, quantity, price, commission, slippage
                    )

            position_after = self._position_of(action.symbol)
            executions.append(
                RebalanceExecution(
                    symbol=action.symbol,
                    action=action.action,
                    requested_quantity=quantity,
                    executed_quantity=abs(position_after - position_before),
                    price=price,
                    cash_effect=self.portfolio.cash - cash_before,
                    reason=action.reason,
                )
            )

        self.last_rebalance = datetime.now()
        self.portfolio.last_rebalance = self.last_rebalance
        self.rebalance_history.append(
            {
                "timestamp": self.last_rebalance,
                "actions": [e.symbol for e in executions],
                "portfolio_value": self.portfolio.total_value,
                "executions": [
                    {
                        "symbol": e.symbol,
                        "action": e.action,
                        "requested_quantity": e.requested_quantity,
                        "executed_quantity": e.executed_quantity,
                        "price": e.price,
                        "cash_effect": e.cash_effect,
                        "reason": e.reason,
                    }
                    for e in executions
                ],
            }
        )

        return executions

    def _resolve_execution_price(self, symbol: str, prices: dict[str, float]) -> float:
        """Resolve the price an action is executed at.

        The ``prices`` map wins when it holds a positive price for the symbol,
        and the current price of the holding is used otherwise.

        Args:
            symbol: Symbol the action applies to.
            prices: Symbol-keyed price map.

        Returns:
            The execution price, or 0.0 when no positive price is available.

        """
        return self._resolve_plan_price(symbol, prices)

    def _resolve_plan_price(
        self,
        symbol: str,
        prices: dict[str, float],
        signals: list[Signal] | None = None,
    ) -> float:
        """Resolve the price a planned trade is sized at.

        The precedence matches the execution price resolution -- the ``prices``
        map first, then the current price of the holding -- so that a planned
        trade is priced exactly like the trade it produces.  When neither is
        available the average price of the matching signals is used.
        Non-finite prices are treated as unavailable.

        Args:
            symbol: Symbol the trade applies to.
            prices: Symbol-keyed price map.
            signals: Optional signals for the symbol, used as a price source.

        Returns:
            The price, or 0.0 when no positive finite price is available.

        """
        price = prices.get(symbol)
        if price is not None and isfinite(price) and price > 0:
            return price
        holding = self.portfolio.holdings.get(symbol)
        if holding is not None and isfinite(holding.current_price) and holding.current_price > 0:
            return holding.current_price
        if signals:
            # Post-mutation signal prices are coerced through the finite-float
            # contract (unusable values are unavailable as a price source)
            # instead of leaking at ``isfinite``/``sum`` on the raw fields.
            signal_prices = [
                coerced
                for s in signals
                if s.symbol == symbol
                and s.price is not None
                and (coerced := _coerce_finite_float(s.price)) is not None
            ]
            if signal_prices:
                avg_price = sum(signal_prices) / len(signal_prices)
                if isfinite(avg_price) and avg_price > 0:
                    return avg_price
        return 0.0

    def _position_of(self, symbol: str) -> float:
        """Return the signed quantity currently held in a symbol.

        Args:
            symbol: Symbol to look up.

        Returns:
            The quantity held, or 0.0 when the symbol is not held.

        """
        holding = self.portfolio.holdings.get(symbol)
        return holding.quantity if holding is not None else 0.0

    def _plan_buy(
        self,
        plan: _RebalancePlan,
        symbol: str,
        quantity: float,
        price: float,
    ) -> float:
        """Size a planned buy so that the batch stays solvent.

        The buy is reduced to what the remaining cash can pay for, fees
        included, and a buy that covers an open short is capped at the size of
        that short exactly like the execution is.

        Args:
            plan: Cash and position state of the batch being planned.
            symbol: Symbol being bought.
            quantity: Quantity the plan would like to buy.
            price: Price the buy is planned at.

        Returns:
            The quantity that can actually be bought, or 0.0 when nothing can
            be afforded.

        """
        position = plan.positions.get(symbol, 0.0)
        if position < 0:
            # The buy covers an open short; it cannot flip it.
            quantity = min(quantity, -position)

        affordable = plan.cash * (1.0 - _CASH_SAFETY_MARGIN) / (price * (1.0 + plan.fee_rate))
        quantity = min(quantity, affordable)
        if quantity <= 0:
            return 0.0

        plan.cash -= quantity * price * (1.0 + plan.fee_rate)
        plan.positions[symbol] = position + quantity
        return quantity

    def _risk_adjust_buy(
        self,
        plan: _RebalancePlan,
        symbol: str,
        quantity: float,
        price: float,
        total_value: float,
    ) -> float:
        """Size a buy down so the resulting position stays within risk limits.

        Applies the position limit (the smaller of the maximum position
        fraction and the maximum position dollar value), the leverage limit
        (max gross exposure as a multiple of the portfolio value), the
        portfolio risk budget (max fraction of the portfolio value at risk),
        and the drawdown gate (blocks exposure-increasing buys during a
        drawdown breach). A buy that covers an open short reduces gross
        exposure and is only capped by the position limit. Available cash is
        enforced separately by :meth:`_plan_buy`.

        Args:
            plan: Cash and position state of the batch being planned.
            symbol: Symbol being bought.
            quantity: Quantity the plan would like to buy.
            price: Price the buy is planned at.
            total_value: Current total portfolio value.

        Returns:
            The risk-adjusted quantity to buy, or 0.0 when the buy is not
            permitted.

        """
        # Guard against non-finite inputs
        if not isfinite(quantity) or quantity <= 0:
            return 0.0
        if not isfinite(price) or price <= 0:
            return 0.0
        if not isfinite(total_value) or total_value <= 0:
            return 0.0

        if self.risk_manager is None or not self.risk_manager.risk_enabled:
            return quantity

        drawdown_limit = self.risk_manager.portfolio_limit.max_drawdown
        current_position = plan.positions.get(symbol, 0.0)
        if (
            drawdown_limit > 0
            and self.risk_manager.portfolio_risk.current_drawdown <= -drawdown_limit
            and current_position >= 0
        ):
            # A buy that covers an open short reduces gross exposure, so it is
            # not halted by a drawdown breach (mirrors RiskManager.check_signal).
            return 0.0

        limit = self.risk_manager.position_limit
        max_position_value = min(limit.max_size * total_value, limit.max_value)
        room = max_position_value - current_position * price
        if room <= 0:
            return 0.0
        quantity = min(quantity, room / price)

        if current_position >= 0:
            # The buy increases gross exposure, so the leverage limit and the
            # portfolio risk budget must have room for the increment.
            quantity = self._risk_adjust_planned_exposure(
                plan, symbol, quantity, price, total_value
            )

        return quantity

    def _risk_adjust_planned_exposure(
        self,
        plan: _RebalancePlan,
        symbol: str,
        quantity: float,
        price: float,
        total_value: float,
    ) -> float:
        """Cap an exposure-increasing planned buy at leverage and risk-budget limits.

        The current gross exposure and open risk are measured on the planned
        batch state with the traded symbol marked at the planning price. The
        buy may add at most the room left under the leverage limit and under
        the portfolio risk budget (each dollar of exposure adding
        ``stop_loss_pct`` of risk). A zero stop-loss distance disables the
        risk budget, mirroring :meth:`RiskManager.check_signal`.

        Args:
            plan: Cash and position state of the batch being planned.
            symbol: Symbol being bought.
            quantity: Quantity the buy requests after the position limit.
            price: Planning/execution price for the buy.
            total_value: Current total portfolio value.

        Returns:
            The risk-adjusted quantity to buy, or 0.0 when a limit leaves no
            room.

        """
        risk_manager = self.risk_manager
        if risk_manager is None:  # pragma: no cover - guarded by the caller
            return quantity

        portfolio_limit = risk_manager.portfolio_limit

        def position_value(sym: str, qty: float) -> float:
            if sym == symbol:
                return abs(qty) * price
            holding = self.portfolio.holdings.get(sym)
            mark = holding.current_price if holding is not None else price
            return abs(qty) * mark

        current_gross = sum(position_value(sym, qty) for sym, qty in plan.positions.items())
        leverage_room = portfolio_limit.max_leverage * total_value - current_gross
        if leverage_room <= 0:
            return 0.0
        quantity = min(quantity, leverage_room / price)

        stop_loss_pct = portfolio_limit.stop_loss_pct
        if stop_loss_pct > 0:
            current_risk = sum(
                position_value(sym, qty) * stop_loss_pct for sym, qty in plan.positions.items()
            )
            risk_room = portfolio_limit.max_portfolio_risk * total_value - current_risk
            if risk_room <= 0:
                return 0.0
            quantity = min(quantity, risk_room / (stop_loss_pct * price))

        return quantity

    def _plan_sell(
        self,
        plan: _RebalancePlan,
        symbol: str,
        quantity: float,
        price: float,
    ) -> None:
        """Book the cash a planned sell releases.

        A sell of a long position credits the cash the sale brings in, fees
        deducted.  A sell against an open short covers it and therefore costs
        cash.  Only the part of the position that is actually sold is booked,
        exactly like the execution does.

        Args:
            plan: Cash and position state of the batch being planned.
            symbol: Symbol being sold.
            quantity: Quantity the plan would like to sell.
            price: Price the sell is planned at.

        Returns:
            None.

        """
        if price <= 0:
            return  # pragma: no cover - price is always > 0 when _plan_sell is called

        position = plan.positions.get(symbol, 0.0)
        size = min(quantity, abs(position))
        if size <= 0:
            return

        if position > 0:
            plan.cash += size * price * (1.0 - plan.fee_rate)
        else:
            plan.cash -= size * price * (1.0 + plan.fee_rate)
        plan.positions[symbol] = position - copysign(size, position)

    def _planned_position_value(self, plan: _RebalancePlan, symbol: str, price: float) -> float:
        """Value of the position the batch expects to hold, at the given price.

        The batch's own trades are part of the position, so a symbol the batch
        has already bought is valued with the quantity the plan expects to
        hold, not with the quantity the portfolio holds. The position is
        valued at the price the batch trades it at, so the deviation that is
        measured and the trade that closes it live in the same price space.

        Args:
            plan: Cash and position state of the batch being planned.
            symbol: Symbol to value.
            price: Price the position is valued at.

        Returns:
            The market value of the position (negative for a short position),
            or 0.0 when the batch holds nothing in the symbol.

        """
        return plan.positions.get(symbol, 0.0) * price

    def _resolve_buy_quantity(
        self,
        symbol: str,
        diff: float,
        signals: list[Signal] | None,
        prices: dict[str, float],
        price: float | None = None,
    ) -> float:
        """Resolve a buy quantity for a symbol, guarding against zero prices.

        The price used to convert a dollar ``diff`` into a quantity is taken
        from the first available source in order: the ``prices`` map, the
        portfolio's existing holding, and finally the average price of matching
        signals.  The order matches the execution price resolution, so a
        planned buy is priced like the trade it produces.

        Args:
            symbol: Symbol being bought.
            diff: Dollar amount to buy (target value minus current value).
            signals: Optional signals for the symbol, used as a price source.
            prices: Optional symbol-keyed price map.
            price: Price the buy is planned at. When given it is used as is,
                so the quantity is derived from the same price the deviation
                was measured at.

        Returns:
            Quantity to buy, or 0.0 when no positive price could be resolved.

        """
        if price is None:
            price = self._resolve_plan_price(symbol, prices, signals)
        if price > 0:
            return diff / price
        return 0.0

    def _resolve_sell_quantity(self, symbol: str, diff: float, price: float | None = None) -> float:
        """Resolve a sell quantity for a symbol, guarding against zero prices.

        The quantity is derived from the price the sell is planned at, so the
        trade releases exactly the dollar amount the deviation measured. When
        no price is given the current price of the holding is used.

        Args:
            symbol: Symbol being sold.
            diff: Dollar amount to sell (absolute value of the deviation).
            price: Price the sell is planned at, or ``None`` to fall back to
                the current price of the holding.

        Returns:
            Quantity to sell, or 0.0 when the symbol is not held or the price
            is non-positive.

        """
        if symbol not in self.portfolio.holdings:
            return 0.0
        if price is not None and price > 0:
            return diff / price
        mark = self.portfolio.holdings[symbol].current_price
        if mark and mark > 0:
            return diff / mark
        return 0.0

    def set_target_allocation(self, allocation: dict[str, float]) -> None:
        """Set the target allocation, normalizing it to sum to 1.0.

        Args:
            allocation: Symbol-keyed target fractions of total portfolio value.
                When the fractions do not sum to 1.0 (within a 0.01 tolerance)
                they are rescaled so they do. An empty allocation clears the
                targets.

        Returns:
            None.

        Raises:
            ValueError: If any weight is not a finite number, or if the
                fractions sum to zero, because they cannot be rescaled to
                sum to 1.0.

        """
        for symbol, weight in allocation.items():
            if (
                isinstance(weight, bool)
                or not isinstance(weight, numbers.Real)
                or not isfinite(weight)
            ):
                raise ValueError(
                    f"invalid target_allocation: weight for {symbol!r} must be a finite number (got {weight!r})"
                )
        total = sum(allocation.values())
        if allocation and abs(total - 1.0) > 0.01:
            if total == 0:
                raise ValueError("Target allocation fractions must not sum to zero")
            # Normalize
            allocation = {k: v / total for k, v in allocation.items()}
        self.target_allocation = allocation

    def get_current_deviation(self) -> dict[str, float]:
        """Get the deviation of each symbol from its target allocation.

        Args:
            None.

        Returns:
            Symbol-keyed differences (current fraction minus target
            fraction) for every symbol in :attr:`target_allocation`.

        """
        current = self.portfolio.get_allocation()
        deviations = {}
        for symbol, target_pct in self.target_allocation.items():
            current_pct = current.get(symbol, 0.0)
            deviations[symbol] = current_pct - target_pct
        return deviations

    def needs_rebalance(self) -> bool:
        """Check if the portfolio needs rebalancing based on deviations.

        Returns:
            True if any symbol's absolute deviation from its target
            allocation exceeds :attr:`rebalance_threshold`, False otherwise.
            Returns False when no target allocation is configured.

        """
        if not self.target_allocation:
            return False
        deviations = self.get_current_deviation()
        for dev in deviations.values():
            if abs(dev) > self.rebalance_threshold:
                return True
        return False

    def to_dict(self) -> dict[str, Any]:
        """Serialize the rebalancer configuration and state to a dictionary.

        The portfolio reference is not serialized; it must be provided when
        reconstructing the rebalancer via :meth:`from_dict`.

        ``frequency`` is type-gated: a ``str`` (incl. ``str``
        subclass/``np.str_``) passes through unchanged (with no enum
        validation), while every non-``str`` serializes as the
        ``from_dict`` default ``"monthly"`` itself, not ``str(bad)``.
        ``target_allocation``: a non-mapping mutated value serializes as
        ``{}`` (the ``from_dict`` fallback) instead of leaking a
        ``TypeError`` from ``dict(...)``; for a mapping, each value is
        coerced through :func:`_coerce_finite_float` (a finite non-bool
        ``Real`` serializes as a plain ``float`` equal to the value —
        finite negatives preserved; an unusable value serializes as
        plain ``0.0``, numeric strings are *not* parsed at serialization
        even though lenient ``from_dict`` parses them) and each
        non-``str`` key serializes as ``str(k)``, mirroring
        ``from_dict``. ``rebalance_threshold`` mirrors ``from_dict``
        (this field has a validated range and a non-``0.0`` default): a
        finite non-bool ``Real`` in ``[0, 1]`` serializes as a plain
        ``float`` equal to the value, while every other value — including
        a finite out-of-range value — serializes as plain ``0.05``.
        Stored fields are never mutated, so ``json.dumps`` always works.

        ``last_rebalance`` and each ``rebalance_history`` entry timestamp are
        serialized through :func:`_iso`: a ``datetime`` (including
        ``pd.Timestamp``) with a working ``isoformat`` serializes as its ISO
        string and ``None`` as ``None``, while every other value serializes
        as ``None``. The ``rebalance_history`` container itself is gated:
        a ``list`` serializes its mapping entries (non-mapping entries are
        skipped; timestamps through ``_iso``; contents as below), while
        every non-``list`` mutated container (for example
        ``rebalance_history=123``, ``None``, a dict, or a tuple/generator)
        serializes as ``[]`` (the ``from_dict`` fallback), so iteration
        can never leak a ``TypeError`` or break ``json.dumps``. Stored
        fields are never mutated.

        Mapping entry *contents* are gated per present key (absent keys
        stay absent, except ``timestamp``): a present
        ``portfolio_value`` goes through the strict finite-float gate
        (finite non-bool ``Real`` -> plain ``float``, else plain ``0.0``);
        a present ``actions`` keeps only the ``str`` items of a ``list``
        (any non-``list``, including a tuple, -> ``[]``); a present
        ``executions`` keeps only the mapping items of a ``list`` (any
        non-``list`` -> ``[]``), gating each present execution
        ``symbol``/``reason`` to ``""`` and ``action`` to ``"hold"`` when
        not a ``str`` and each present numeric field
        (``requested_quantity``/``executed_quantity``/``price``/
        ``cash_effect``) through the strict finite-float gate. Every
        other key (including other execution keys) goes through a generic
        recursive sanitizer: ``None``/``str`` are preserved, ``bool``
        (incl. ``np.bool_``) -> plain ``bool``, a finite non-bool ``Real``
        -> plain ``float`` (non-finite/oversized -> plain ``0.0``),
        mappings -> dicts with ``str(k)`` for non-``str`` keys
        (last-wins on collision), ``list``/``tuple`` -> lists, and
        everything else (``Decimal``, bytes, sets, ``datetime``/``date``
        values, arbitrary objects) -> ``None``; a container revisited
        through a cycle -> ``None`` at the revisit. Non-``str`` entry
        keys likewise serialize as ``str(k)``. Stored fields are never
        mutated, so ``json.dumps`` always works.

        Returns:
            Dictionary with keys ``frequency``, ``target_allocation``,
            ``rebalance_threshold``, ``last_rebalance``, ``rebalance_history``,
            and ``risk_manager_config`` (the risk manager's limits as a dict,
            or ``None`` when no risk manager is configured).

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> from quant_trading.portfolio.rebalancer import Rebalancer
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> rebalancer = Rebalancer(
            ...     portfolio, frequency="monthly", target_allocation={"AAPL": 0.6}
            ... )
            >>> d = rebalancer.to_dict()
            >>> d["frequency"]
            'monthly'
            >>> d["target_allocation"]
            {'AAPL': 0.6}
            >>> rebalancer.frequency = 123
            >>> rebalancer.target_allocation = {"AAPL": "0.5"}
            >>> rebalancer.rebalance_threshold = 2.0
            >>> d = rebalancer.to_dict()
            >>> d["frequency"], d["target_allocation"], d["rebalance_threshold"]
            ('monthly', {'AAPL': 0.0}, 0.05)
            >>> rebalancer.frequency, rebalancer.rebalance_threshold
            (123, 2.0)
            >>> rebalancer.rebalance_history = 123
            >>> d = rebalancer.to_dict()
            >>> d["rebalance_history"]
            []
            >>> rebalancer.rebalance_history
            123
            >>> from decimal import Decimal
            >>> rebalancer.rebalance_history = [
            ...     {"actions": ["AAPL", 123], "portfolio_value": Decimal(5)}
            ... ]
            >>> d = rebalancer.to_dict()
            >>> d["rebalance_history"]
            [{'actions': ['AAPL'], 'portfolio_value': 0.0, 'timestamp': None}]
            >>> rebalancer.rebalance_history
            [{'actions': ['AAPL', 123], 'portfolio_value': Decimal('5')}]

        """
        risk_manager_config = None
        if self.risk_manager is not None:
            risk_manager_config = self.risk_manager.portfolio_limit.to_dict()

        def _plain(value: Any) -> float:
            coerced = _coerce_finite_float(value)
            return coerced if coerced is not None else 0.0

        serialized_frequency = self.frequency if isinstance(self.frequency, str) else "monthly"
        serialized_target_allocation: dict[str, float] = {}
        if isinstance(self.target_allocation, Mapping):
            for key, value in self.target_allocation.items():
                serialized_key = key if isinstance(key, str) else str(key)
                serialized_target_allocation[serialized_key] = _plain(value)
        coerced_threshold = _coerce_finite_float(self.rebalance_threshold)
        serialized_threshold = (
            coerced_threshold
            if coerced_threshold is not None and 0.0 <= coerced_threshold <= 1.0
            else 0.05
        )

        def _safe(value: Any, active: tuple[int, ...] = ()) -> Any:
            if value is None or isinstance(value, str):
                return value
            if isinstance(value, (bool, np.bool_)):
                return bool(value)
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

        def _safe_actions(value: Any) -> list[Any]:
            if not isinstance(value, list):
                return []
            return [item for item in value if isinstance(item, str)]

        def _safe_executions(value: Any) -> list[dict[str, Any]]:
            if not isinstance(value, list):
                return []
            serialized_executions: list[dict[str, Any]] = []
            for exec_entry in value:
                if not isinstance(exec_entry, Mapping):
                    continue
                serialized_exec: dict[str, Any] = {}
                for exec_key, exec_value in exec_entry.items():
                    serialized_key = exec_key if isinstance(exec_key, str) else str(exec_key)
                    if isinstance(exec_key, str) and exec_key in ("symbol", "reason"):
                        serialized_exec[serialized_key] = (
                            exec_value if isinstance(exec_value, str) else ""
                        )
                    elif isinstance(exec_key, str) and exec_key == "action":
                        serialized_exec[serialized_key] = (
                            exec_value if isinstance(exec_value, str) else "hold"
                        )
                    elif isinstance(exec_key, str) and exec_key in (
                        "requested_quantity",
                        "executed_quantity",
                        "price",
                        "cash_effect",
                    ):
                        serialized_exec[serialized_key] = _plain(exec_value)
                    else:
                        serialized_exec[serialized_key] = _safe(exec_value)
                serialized_executions.append(serialized_exec)
            return serialized_executions

        serialized_history: list[dict[str, Any]] = []
        if isinstance(self.rebalance_history, list):
            for entry in self.rebalance_history:
                if not isinstance(entry, Mapping):
                    continue
                serialized_entry: dict[str, Any] = {}
                has_timestamp = False
                for key, value in entry.items():
                    serialized_key = key if isinstance(key, str) else str(key)
                    if isinstance(key, str) and key == "timestamp":
                        has_timestamp = True
                        serialized_entry[serialized_key] = _iso(value)
                    elif isinstance(key, str) and key == "portfolio_value":
                        serialized_entry[serialized_key] = _plain(value)
                    elif isinstance(key, str) and key == "actions":
                        serialized_entry[serialized_key] = _safe_actions(value)
                    elif isinstance(key, str) and key == "executions":
                        serialized_entry[serialized_key] = _safe_executions(value)
                    else:
                        serialized_entry[serialized_key] = _safe(value)
                if not has_timestamp and "timestamp" not in serialized_entry:
                    serialized_entry["timestamp"] = _iso(entry.get("timestamp"))
                serialized_history.append(serialized_entry)

        return {
            "frequency": serialized_frequency,
            "target_allocation": serialized_target_allocation,
            "rebalance_threshold": serialized_threshold,
            "last_rebalance": _iso(self.last_rebalance),
            "rebalance_history": serialized_history,
            "risk_manager_config": risk_manager_config,
        }

    @classmethod
    def from_dict(
        cls, data: dict[str, Any], portfolio: Portfolio, risk_manager: RiskManager | None = None
    ) -> "Rebalancer":
        """Deserialize a rebalancer from a dictionary.

        The ``portfolio`` argument is required because the portfolio reference
        is not stored in the serialized form. An optional ``risk_manager`` can
        be provided to override the one reconstructed from ``risk_manager_config``.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.
            portfolio: The portfolio instance to manage.
            risk_manager: Optional risk manager to use instead of the one
                reconstructed from the serialized config.

        Returns:
            A reconstructed :class:`Rebalancer` instance.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> from quant_trading.portfolio.rebalancer import Rebalancer
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> rebalancer = Rebalancer(portfolio, frequency="weekly", target_allocation={"AAPL": 0.5})
            >>> d = rebalancer.to_dict()
            >>> restored = Rebalancer.from_dict(d, portfolio)
            >>> restored.frequency
            'weekly'
            >>> restored.target_allocation
            {'AAPL': 0.5}

        """
        frequency = str(data.get("frequency", "monthly"))
        target_allocation = data.get("target_allocation") or {}
        if not isinstance(target_allocation, dict):
            target_allocation = {}
        cleaned = {}
        for k, v in target_allocation.items():
            if isinstance(v, bool):
                val = 0.0
            else:
                try:
                    val = float(v)
                except (TypeError, ValueError):
                    val = 0.0
            if not isfinite(val):
                val = 0.0
            cleaned[str(k)] = val
        target_allocation = cleaned

        raw_threshold = data.get("rebalance_threshold", 0.05)
        if isinstance(raw_threshold, bool):
            rebalance_threshold = 0.05
        else:
            try:
                rebalance_threshold = float(raw_threshold)
            except (TypeError, ValueError):
                rebalance_threshold = 0.05
        if not isfinite(rebalance_threshold) or not (0.0 <= rebalance_threshold <= 1.0):
            rebalance_threshold = 0.05

        last_rebalance_raw = data.get("last_rebalance")
        last_rebalance: datetime | None = None
        if isinstance(last_rebalance_raw, str) and last_rebalance_raw:
            try:
                last_rebalance = datetime.fromisoformat(last_rebalance_raw)
            except (ValueError, TypeError):
                last_rebalance = None
        elif isinstance(last_rebalance_raw, datetime):
            last_rebalance = last_rebalance_raw

        rebalance_history = data.get("rebalance_history") or []
        if not isinstance(rebalance_history, list):
            rebalance_history = []

        risk_manager_config = data.get("risk_manager_config")
        if risk_manager is None and risk_manager_config is not None:
            from quant_trading.risk.limits import PortfolioLimit
            from quant_trading.risk.manager import RiskManager

            if isinstance(risk_manager_config, dict):
                portfolio_limits = PortfolioLimit.from_dict(risk_manager_config)
                risk_manager = RiskManager(
                    initial_capital=portfolio.initial_capital,
                    max_position_size=portfolio_limits.max_position_size,
                    max_portfolio_risk=portfolio_limits.max_portfolio_risk,
                    max_drawdown=portfolio_limits.max_drawdown,
                    max_positions=portfolio_limits.max_positions,
                    stop_loss_pct=portfolio_limits.stop_loss_pct,
                    max_leverage=portfolio_limits.max_leverage,
                )

        rebalancer = cls(
            portfolio=portfolio,
            frequency="monthly",
            target_allocation=target_allocation,
            rebalance_threshold=rebalance_threshold,
            risk_manager=risk_manager,
        )
        rebalancer.frequency = frequency
        rebalancer.last_rebalance = last_rebalance
        rebalancer.rebalance_history = rebalance_history
        return rebalancer


__all__ = [
    "RebalanceAction",
    "RebalanceExecution",
    "Rebalancer",
]
