"""Base strategy classes and interfaces."""

import functools
import inspect
import math
import numbers
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

import numpy as np
import pandas as pd

__all__ = ["BaseStrategy", "Position", "Signal", "Strategy", "StrategyManager"]

_RESERVED_STRATEGY_ATTRIBUTES = frozenset(
    {
        "name",
        "parameters",
        "signals",
        "positions",
        "validate_parameters",
        "generate_signals",
        "set_parameter",
        "get_parameters",
        "update_positions",
        "from_config",
        "description",
        "category",
    }
)


def _flat_parameter_names(strategy_cls: type[Any]) -> frozenset[str] | None:
    """Return the parameter names accepted as flat config keys for a class.

    Returns ``None`` when the constructor takes ``**kwargs`` but names no
    strategy parameters of its own, in which case flat keys cannot be
    validated up front and are forwarded to the constructor instead.

    Args:
        strategy_cls: Strategy class to inspect.

    Returns:
        The explicit parameter names, or ``None`` for permissive constructors.

    Examples:
        >>> from quant_trading.strategies.examples import MovingAverageCrossover
        >>> _flat_parameter_names(MovingAverageCrossover) == {"fast_period", "slow_period"}
        True

    """
    signature = inspect.signature(strategy_cls.__init__)
    names = {
        param.name
        for param in signature.parameters.values()
        if param.name not in ("self", "name", "parameters")
        and param.kind
        in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        )
    }
    has_var_keyword = any(
        param.kind is inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values()
    )
    if not has_var_keyword or names:
        return frozenset(names)
    return None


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
        >>> _finite("3.14")
        3.14
    """
    # Explicitly reject bool since bool is a subclass of int but we don't want
    # True/False to be treated as 1.0/0.0
    if isinstance(value, (bool, np.bool_)):
        return default
    if isinstance(value, numbers.Real):
        try:
            if math.isfinite(value):
                return float(value)
        except OverflowError:
            return default
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if math.isfinite(result) else default


def _coerce_finite_float(value: Any) -> float | None:
    """Return ``value`` as a plain ``float`` if it is a finite non-bool Real.

    Booleans (including ``np.bool_``), non-``Real`` values (``Decimal``,
    ``str``, ``None``, ...), non-finite values, and oversized reals whose
    ``float()`` conversion overflows all return ``None`` so callers can
    sanitize them to ``0.0`` instead of leaking ``TypeError``/``OverflowError``.

    Unlike :func:`_finite`, numeric strings are *not* parsed: direct
    construction keeps the lenient ``from_dict`` contract out of the
    constructor, which only ever receives already-sanitized values from
    :meth:`Position.from_dict`.

    Args:
        value: The value to coerce to a finite float.

    Returns:
        A plain ``float`` if ``value`` is a finite non-bool ``Real``, otherwise ``None``.

    Examples:
        >>> from quant_trading.strategies.base import _coerce_finite_float
        >>> _coerce_finite_float(1.5)
        1.5
        >>> _coerce_finite_float(np.int64(7))
        7.0
        >>> _coerce_finite_float(True) is None
        True
        >>> _coerce_finite_float("3.14") is None
        True
        >>> _coerce_finite_float(float("nan")) is None
        True
        >>> _coerce_finite_float(10**400) is None
        True
    """
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return result if math.isfinite(result) else None


@dataclass
class Signal:
    """Trading signal emitted by a strategy.

    The action is the order the strategy wants to place:

    - ``"buy"``: a buy order. It opens or adds to a long position. Against an
      open short it covers that short instead (up to the size of the short);
      a buy never flips a position.
    - ``"sell"``: a sell order. It reduces or closes a long position. It is
      rejected when no long position is held, so the framework never shorts a
      symbol through a plain sell.
    - ``"short"``: a short sale. It opens or adds to a short position. It is
      rejected while a long position is held; close the long first.
    - ``"hold"``: no order at all.

    Attributes:
        symbol: Ticker symbol the signal applies to.
        action: Direction of the signal ("buy", "sell", "short", or "hold").
        strength: Signal strength from 0.0 (no strength) to 1.0 (maximum).
        price: Limit price for the signal, if known.
        timestamp: Time the signal was created (defaults to a fixed epoch for
            deterministic deserialization).
        metadata: Optional extra context keyed by arbitrary strings.

    Examples:
        >>> from quant_trading.strategies.base import Signal
        >>> signal = Signal(symbol="AAPL", action="buy", price=150.0, strength=1.0)
        >>> signal.action
        'buy'
        >>> signal.timestamp is not None
        True
        >>> hold = Signal(symbol="AAPL", action="hold")
        >>> hold.price is None
        True
        >>> short = Signal(symbol="AAPL", action="short", price=150.0)
        >>> short.action
        'short'

    """

    symbol: str
    action: str  # 'buy', 'sell', 'short', 'hold'
    strength: float = 1.0  # 0.0 to 1.0
    price: float | None = None
    timestamp: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Set default timestamp and coerce strength/price to plain finite floats.

        If no timestamp is given, a fixed epoch (1970-01-01) is assigned to
        ensure deterministic deserialization. This matches the pattern used in
        :meth:`MarketData.from_dict` and :class:`MonteCarloResult`.

        ``strength`` and ``price`` (when not ``None``) are coerced through
        :func:`_coerce_finite_float` so that finite non-bool ``numbers.Real``
        inputs are stored as plain ``float`` while booleans, non-``Real`` values
        (``Decimal``, ``str``, ``None``, ...), non-finite values, and oversized
        reals are sanitized to ``0.0`` rather than raising. A ``price`` of
        ``None`` is preserved as ``None`` (only a non-``None`` unusable price
        takes the fallback). Numeric strings are *not* parsed by direct
        construction (the lenient ``from_dict`` path handles that).

        Returns:
            None.

        Examples:
            >>> from quant_trading.strategies.base import Signal
            >>> signal = Signal(symbol="AAPL", action="buy")
            >>> signal.timestamp is not None
            True
            >>> from datetime import datetime
            >>> explicit = datetime(2024, 1, 1, 12, 0, 0)
            >>> signal2 = Signal(symbol="AAPL", action="buy", timestamp=explicit)
            >>> signal2.timestamp
            datetime.datetime(2024, 1, 1, 12, 0)
            >>> signal3 = Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0)
            >>> signal3.strength, type(signal3.strength) is float
            (0.5, True)
            >>> signal4 = Signal(symbol="AAPL", action="buy", strength=True, price="150")
            >>> signal4.strength, signal4.price
            (0.0, 0.0)
            >>> signal5 = Signal(symbol="AAPL", action="buy", strength=float("nan"), price=10**400)
            >>> signal5.strength, signal5.price
            (0.0, 0.0)

        """
        if self.timestamp is None:
            self.timestamp = datetime(1970, 1, 1)

        coerced_strength = _coerce_finite_float(self.strength)
        self.strength = coerced_strength if coerced_strength is not None else 0.0

        if self.price is not None:
            coerced_price = _coerce_finite_float(self.price)
            self.price = coerced_price if coerced_price is not None else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the signal to a plain, JSON-safe dictionary.

        ``timestamp`` is serialized as an ISO 8601 string and ``metadata``
        is copied so the returned dictionary shares no mutable state with the
        signal. ``strength``/``price`` are coerced through
        ``_coerce_finite_float`` at serialization time (after direct attribute
        mutation, an unusable value serializes as plain ``0.0`` and a finite
        numpy/Fraction value as a plain ``float`` equal to its pre-mutation
        value) without mutating the stored fields; a ``price`` of ``None``
        stays ``None``. ``timestamp``/``metadata`` are sanitized the same
        way: a ``datetime`` timestamp (with a working ``isoformat``) serializes
        as its ISO string and ``None`` stays ``None``, while every other
        timestamp value (``str`` is not parsed, ``Decimal``, ``int``, a plain
        ``date``, ...) serializes as ``None``; a ``Mapping`` metadata
        serializes as a shallow ``dict`` copy, while every other metadata
        value serializes as ``{}``. Values inside a metadata mapping are not
        deep-sanitized. ``symbol``/``action`` are likewise type-gated: a
        ``str`` passes through unchanged, while every other value (``123``,
        ``None``, ...) serializes as the ``from_dict`` default (``""`` for
        ``symbol``, ``"hold"`` for ``action``) without mutating the stored
        fields. No enum validation is applied to a string ``action``.

        Returns:
            Dictionary with keys ``symbol``, ``action``, ``strength``,
            ``price``, ``timestamp``, and ``metadata``.

        Examples:
            >>> from quant_trading.strategies.base import Signal
            >>> from datetime import datetime
            >>> ts = datetime(2024, 1, 1, 12, 0, 0)
            >>> signal = Signal(symbol="AAPL", action="buy", price=150.0, strength=0.5, timestamp=ts, metadata={"key": "value"})
            >>> d = signal.to_dict()
            >>> d["symbol"], d["action"], d["strength"]
            ('AAPL', 'buy', 0.5)
            >>> d["timestamp"]
            '2024-01-01T12:00:00'
            >>> signal.symbol = 123
            >>> signal.action = None
            >>> d = signal.to_dict()
            >>> d["symbol"], d["action"]
            ('', 'hold')

        """
        coerced_strength = _coerce_finite_float(self.strength)
        coerced_price: float | None = None
        if self.price is not None:
            coerced_price_value = _coerce_finite_float(self.price)
            coerced_price = coerced_price_value if coerced_price_value is not None else 0.0
        serialized_timestamp: str | None = None
        if isinstance(self.timestamp, datetime):
            try:
                serialized_timestamp = self.timestamp.isoformat()
            except Exception:  # noqa: BLE001
                serialized_timestamp = None
        serialized_metadata: dict[str, Any] = {}
        if isinstance(self.metadata, Mapping):
            try:
                serialized_metadata = dict(self.metadata)
            except Exception:  # noqa: BLE001
                serialized_metadata = {}
        serialized_symbol = self.symbol if isinstance(self.symbol, str) else ""
        serialized_action = self.action if isinstance(self.action, str) else "hold"
        return {
            "symbol": serialized_symbol,
            "action": serialized_action,
            "strength": coerced_strength if coerced_strength is not None else 0.0,
            "price": coerced_price,
            "timestamp": serialized_timestamp,
            "metadata": serialized_metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Signal":
        """Deserialize a :class:`Signal` from a dictionary.

        Missing keys fall back to the class defaults (a missing timestamp is
        assigned a fixed epoch by :meth:`__post_init__` for deterministic
        deserialization). Extra keys are ignored.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`Signal`.

        Examples:
            >>> from quant_trading.strategies.base import Signal
            >>> restored = Signal.from_dict({"symbol": "AAPL", "action": "sell"})
            >>> restored.symbol, restored.action
            ('AAPL', 'sell')
            >>> restored.strength
            1.0
            >>> restored.timestamp is not None
            True
            >>> sanitized = Signal.from_dict({"symbol": "AAPL", "action": "buy", "strength": float("nan"), "price": float("inf")})
            >>> sanitized.strength, sanitized.price
            (1.0, 0.0)
            >>> restored = Signal.from_dict({"symbol": "AAPL", "action": "hold"})
            >>> restored.price is None
            True

        """
        timestamp = data.get("timestamp")
        if timestamp is not None:
            timestamp = datetime.fromisoformat(timestamp)
        price = data.get("price")
        if price is not None:
            price = _finite(price, 0.0)
        return cls(
            symbol=data.get("symbol", ""),
            action=data.get("action", "hold"),
            strength=_finite(data.get("strength", 1.0), 1.0),
            price=price,
            timestamp=timestamp,
            metadata=dict(data.get("metadata") or {}),
        )


@dataclass
class Position:
    """Current position in a symbol.

    Attributes:
        symbol: Ticker symbol the position is in.
        quantity: Position quantity (positive for long, negative for short).
        avg_price: Average entry price per unit.
        current_price: Latest market price per unit.
        unrealized_pnl: Unrealized profit and loss.
        realized_pnl: Realized profit and loss.

    Examples:
        >>> from quant_trading.strategies.base import Position
        >>> pos = Position(
        ...     symbol="AAPL",
        ...     quantity=100,
        ...     avg_price=150.0,
        ...     current_price=160.0,
        ...     unrealized_pnl=1000.0,
        ...     realized_pnl=500.0,
        ... )
        >>> pos.market_value
        16000.0
        >>> pos.pnl
        1500.0
        >>> flat = Position(symbol="AAPL")
        >>> flat.market_value
        0.0
        >>> flat.pnl
        0.0

    """

    symbol: str
    quantity: float = 0.0
    avg_price: float = 0.0
    current_price: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0

    def __post_init__(self) -> None:
        """Coerce numeric fields to plain finite floats (unusable → 0.0).

        Finite non-bool ``numbers.Real`` inputs are stored as plain ``float``
        so ``quantity``/``avg_price``/``current_price``/``unrealized_pnl``/
        ``realized_pnl`` stay JSON-serializable for numpy/Fraction/int inputs.
        Booleans, non-``Real`` values (``Decimal``, ``str``, ``None``, ...),
        non-finite values, and oversized reals are sanitized to ``0.0`` rather
        than raising. Numeric strings are not parsed by direct construction
        (the lenient ``from_dict`` path handles that).

        Examples:
            >>> from quant_trading.strategies.base import Position
            >>> pos = Position(symbol="AAPL", quantity=100, avg_price=150.0)
            >>> pos.quantity, type(pos.quantity) is float
            (100.0, True)
            >>> pos = Position(symbol="AAPL", quantity=True, avg_price="150")
            >>> pos.quantity, pos.avg_price
            (0.0, 0.0)
            >>> pos = Position(symbol="AAPL", quantity=10**400)
            >>> pos.quantity
            0.0
            >>> import numpy as np
            >>> pos = Position(symbol="AAPL", quantity=np.int64(100), avg_price=np.float64(150.0))
            >>> pos.quantity, pos.avg_price, type(pos.quantity) is float
            (100.0, 150.0, True)

        """
        for field_name in (
            "quantity",
            "avg_price",
            "current_price",
            "unrealized_pnl",
            "realized_pnl",
        ):
            coerced = _coerce_finite_float(getattr(self, field_name))
            setattr(self, field_name, coerced if coerced is not None else 0.0)

    @property
    def market_value(self) -> float:
        """Current market value of the position.

        After direct attribute mutation, ``quantity``/``current_price`` are
        coerced through the module sanitize contract (an unusable value
        reports ``0.0``; a finite numpy/Fraction value reports its plain
        ``float`` value), and a non-finite computed value is sanitized to
        ``0.0``. The stored fields are not mutated.

        Returns:
            Quantity multiplied by the latest price.

        """
        quantity = _coerce_finite_float(self.quantity)
        current_price = _coerce_finite_float(self.current_price)
        if quantity is None or current_price is None:
            return 0.0
        value = quantity * current_price
        return value if math.isfinite(value) else 0.0

    @property
    def pnl(self) -> float:
        """Total profit and loss (realized plus unrealized).

        After direct attribute mutation, each PnL component is coerced
        through the module sanitize contract (an unusable component counts
        as plain ``0.0``, mirroring construction; a finite numpy/Fraction
        component counts as its plain ``float`` value), and a non-finite
        computed sum is sanitized to ``0.0``. The stored fields are not
        mutated.

        Returns:
            Sum of unrealized and realized PnL.

        """
        unrealized = _coerce_finite_float(self.unrealized_pnl)
        realized = _coerce_finite_float(self.realized_pnl)
        total = (unrealized if unrealized is not None else 0.0) + (
            realized if realized is not None else 0.0
        )
        return total if math.isfinite(total) else 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the position to a plain, JSON-safe dictionary.

        Numeric fields are coerced through ``_coerce_finite_float`` at
        serialization time (after direct attribute mutation, an unusable
        value serializes as plain ``0.0`` and a finite numpy/Fraction
        value as a plain ``float`` equal to its pre-mutation value)
        without mutating the stored fields, mirroring the read-path
        contract. ``symbol`` is likewise type-gated: a ``str`` passes
        through unchanged, while every other value (``123``, ``None``, ...)
        serializes as the ``from_dict`` default ``""`` without mutating the
        stored field.

        Returns:
            Dictionary with keys ``symbol``, ``quantity``, ``avg_price``,
            ``current_price``, ``unrealized_pnl``, and ``realized_pnl``.
            The computed ``market_value`` and ``pnl`` properties are not
            included; they are derived from these fields.

        Examples:
            >>> from quant_trading.strategies.base import Position
            >>> pos = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=160.0)
            >>> d = pos.to_dict()
            >>> d["quantity"], d["avg_price"]
            (100.0, 150.0)
            >>> pos.symbol = 123
            >>> pos.to_dict()["symbol"]
            ''

        """

        def _plain(value: Any) -> float:
            coerced = _coerce_finite_float(value)
            return coerced if coerced is not None else 0.0

        serialized_symbol = self.symbol if isinstance(self.symbol, str) else ""
        return {
            "symbol": serialized_symbol,
            "quantity": _plain(self.quantity),
            "avg_price": _plain(self.avg_price),
            "current_price": _plain(self.current_price),
            "unrealized_pnl": _plain(self.unrealized_pnl),
            "realized_pnl": _plain(self.realized_pnl),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Position":
        """Deserialize a :class:`Position` from a dictionary.

        Missing keys fall back to the class defaults. Extra keys are ignored.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`Position`.

        Examples:
            >>> from quant_trading.strategies.base import Position
            >>> restored = Position.from_dict({"symbol": "AAPL", "quantity": 100, "avg_price": 150.0})
            >>> restored.symbol, restored.quantity, restored.avg_price
            ('AAPL', 100.0, 150.0)
            >>> restored.current_price
            0.0
            >>> sanitized = Position.from_dict({"symbol": "AAPL", "quantity": float("nan"), "avg_price": float("inf"), "current_price": "not a number", "unrealized_pnl": None})
            >>> sanitized.quantity, sanitized.avg_price, sanitized.current_price
            (0.0, 0.0, 0.0)
            >>> sanitized.unrealized_pnl, sanitized.realized_pnl
            (0.0, 0.0)

        """
        return cls(
            symbol=data.get("symbol", ""),
            quantity=_finite(data.get("quantity", 0.0), 0.0),
            avg_price=_finite(data.get("avg_price", 0.0), 0.0),
            current_price=_finite(data.get("current_price", 0.0), 0.0),
            unrealized_pnl=_finite(data.get("unrealized_pnl", 0.0), 0.0),
            realized_pnl=_finite(data.get("realized_pnl", 0.0), 0.0),
        )


class Strategy(ABC):
    """Abstract base class for trading strategies.

    Subclasses implement :meth:`generate_signals` to produce trading signals
    from market data and may override :meth:`validate_parameters` to enforce
    parameter constraints.

    Attributes:
        name: Human-readable strategy name.
        parameters: Dictionary of strategy parameters.
        signals: List of signals generated by the most recent call.
        positions: Dictionary of current positions keyed by symbol.

    Examples:
        >>> from quant_trading.strategies.base import Strategy, Signal
        >>> class MyStrategy(Strategy):
        ...     def generate_signals(self, data):
        ...         return [Signal(symbol="AAPL", action="buy", price=150.0)]
        >>> strategy = MyStrategy(name="My")
        >>> strategy.name
        'My'
        >>> strategy.parameters
        {}

    """

    description: str | None = None
    category: str | None = None

    def __init_subclass__(cls: type[Any], **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if cls.description is None and cls.__doc__:
            cls.description = cls.__doc__.strip().splitlines()[0].rstrip(".")
        original_validate = cls.validate_parameters

        def _wrapped(self: Any) -> None:
            original_validate(self)
            # Sync coerced integer periods back into the parameters dict,
            # preserving intentional None storage (e.g. Donchian exit_period).
            for key in list(self.parameters):
                value = self.parameters[key]
                if value is None or isinstance(value, bool):
                    continue
                if hasattr(self, key):
                    attr = getattr(self, key)
                    if (
                        isinstance(attr, int)
                        and not isinstance(attr, bool)
                        and isinstance(value, numbers.Real)
                        and not isinstance(value, int)
                    ):
                        self.parameters[key] = attr

        cls.validate_parameters = _wrapped

        original_generate_signals = cls.generate_signals
        if original_generate_signals is not Strategy.generate_signals and not getattr(
            original_generate_signals, "_dedups_duplicate_index", False
        ):

            @functools.wraps(original_generate_signals)
            def _wrapped_generate_signals(self: Any, data: dict[str, pd.DataFrame]) -> list[Signal]:
                cleaned = {
                    symbol: (
                        frame
                        if not frame.index.has_duplicates
                        else frame[~frame.index.duplicated(keep="last")]
                    )
                    for symbol, frame in data.items()
                }
                return cast(list[Signal], original_generate_signals(self, cleaned))

            cast(Any, _wrapped_generate_signals)._dedups_duplicate_index = True
            cls.generate_signals = _wrapped_generate_signals

    def __init__(self, name: str, parameters: dict[str, Any] | None = None) -> None:
        """Initialize the strategy.

        Args:
            name: Strategy name.
            parameters: Optional dictionary of strategy parameters.

        Returns:
            None.

        """
        self.name = name
        self.parameters = parameters or {}
        self.signals: list[Signal] = []
        self.positions: dict[str, Position] = {}

    @abstractmethod
    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        """Generate trading signals from market data.

        Args:
            data: Dictionary mapping symbols to their price DataFrames.

        Returns:
            List of trading signals.

        """
        ...  # pragma: no cover  # abstract body; uncallable by design

    def validate_parameters(self) -> None:
        """Validate strategy parameters.

        The default implementation is a no-op. Subclasses should override
        this method to enforce constraints on ``self.parameters`` and raise
        ``ValueError`` when parameters are invalid.

        Returns:
            None.

        Raises:
            ValueError: If parameters are invalid.

        """
        return

    def update_positions(self, positions: dict[str, Position]) -> None:
        """Update internal position tracking.

        Args:
            positions: Current positions keyed by symbol.

        Returns:
            None.

        """
        self.positions = positions

    def get_parameters(self) -> dict[str, Any]:
        """Get a copy of the strategy parameters.

        Returns:
            Shallow copy of the parameters dictionary.

        """
        result = self.parameters.copy()
        for key in list(result):
            value = result[key]
            if value is None or isinstance(value, bool):
                continue
            if hasattr(self, key):
                attr = getattr(self, key)
                if (
                    isinstance(attr, int)
                    and not isinstance(attr, bool)
                    and isinstance(value, numbers.Real)
                    and not isinstance(value, int)
                ):
                    result[key] = attr
        return result

    def set_parameter(self, key: str, value: Any) -> None:
        """Set a strategy parameter with validation and rollback.

        The new value is applied tentatively; if :meth:`validate_parameters`
        raises a ``ValueError`` the previous state is restored and the
        exception is re-raised. When the key did not previously exist it is
        removed from the parameters dictionary on rollback.

        Args:
            key: Parameter name.
            value: New parameter value.

        Returns:
            None.

        Raises:
            ValueError: If ``key`` is a reserved strategy attribute, or if
                validation fails after the tentative update.

        """
        if key in _RESERVED_STRATEGY_ATTRIBUTES:
            raise ValueError(
                f"cannot set reserved strategy attribute {key!r} via set_parameter; "
                "use the strategy constructor or update its parameters"
            )

        # Store old values for rollback on validation failure. The parameter
        # entry is restored only when the key existed before the tentative
        # update; a key that was absent is removed. Distinguishing "absent"
        # from "present with value None" matters because some strategies
        # legitimately store None in their parameters dict (e.g. an optional
        # exit period that defaults to the entry period).
        key_existed = key in self.parameters
        old_param_value = self.parameters.get(key)
        old_attr_value = getattr(self, key, None) if hasattr(self, key) else None

        # Tentatively update
        self.parameters[key] = value
        if hasattr(self, key):
            setattr(self, key, value)

        try:
            self.validate_parameters()
        except (ValueError, TypeError):
            # Rollback on validation failure. validate_parameters may raise
            # ValueError (_validate_init_param) or TypeError (e.g. a manual
            # comparison of a non-numeric parameter); either way the tentative
            # update must be undone so the strategy is never left in an
            # inconsistent state.
            if key_existed:
                self.parameters[key] = old_param_value
            else:
                self.parameters.pop(key, None)
            if hasattr(self, key):
                if old_attr_value is not None:
                    setattr(self, key, old_attr_value)
                else:
                    delattr(self, key)
            raise

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "Strategy":
        """Create strategy instance from configuration dictionary.

        The supported top-level keys are ``type`` (required), ``name``
        (optional), and ``parameters`` (a mapping of strategy parameters).
        Flat parameter keys at the top level are also accepted and merged
        into ``parameters``; nested ``parameters`` take precedence when a key
        appears in both, so a direct-construction-style config behaves the same
        as passing those keywords to the constructor. A ``name`` key inside
        nested ``parameters`` is treated as the strategy name (and takes
        precedence over a top-level ``name``) instead of being passed as a
        constructor keyword alongside it. Unknown top-level keys
        and flat keys the target strategy does not accept raise ``ValueError``
        instead of silently falling back to the strategy defaults; unknown keys
        inside a nested ``parameters`` mapping raise ``TypeError`` from the
        constructor.

        Args:
            config: Dictionary with 'name' (optional), 'type' (strategy key),
                'parameters' (dict of strategy parameters), and optionally
                flat parameter keys at the top level.

        Returns:
            Strategy instance.

        Raises:
            ValueError: If the config does not contain a 'type' key or
                contains a top-level/flat key the strategy does not accept.
            TypeError: If 'parameters' is not a mapping or contains a key
                the strategy constructor does not accept.

        """
        from quant_trading.strategies.factory import create_strategy, get_strategy

        if not isinstance(config, dict):
            raise TypeError("'config' must be a mapping, got " f"{type(config).__name__}")
        strategy_type = config.get("type")
        if not strategy_type:
            raise ValueError("Strategy config must contain 'type' key")

        nested_parameters = config.get("parameters", {})
        if nested_parameters is None:
            nested_parameters = {}
        if not isinstance(nested_parameters, dict):
            raise TypeError("'parameters' must be a mapping")
        parameters = dict(nested_parameters)

        flat_keys = set(config) - {"type", "name", "parameters"}
        if flat_keys:
            strategy_cls = get_strategy(strategy_type)
            if strategy_cls is not None:
                allowed = _flat_parameter_names(strategy_cls)
                if allowed is not None:
                    unknown = flat_keys - allowed
                    if unknown:
                        raise ValueError(
                            f"unsupported strategy config key(s): "
                            f"{', '.join(sorted(unknown))}; "
                            f"'{strategy_type}' accepts flat parameters: "
                            f"{', '.join(sorted(allowed))}"
                        )
            parameters = {**{key: config[key] for key in flat_keys}, **parameters}

        if "name" in parameters:
            # 'name' is the strategy name, not a strategy parameter. Nested
            # configs may carry it inside 'parameters'; pop it so it is not
            # passed alongside the explicit ``name`` keyword below.
            name = parameters.pop("name")
        else:
            name = config.get("name", strategy_type)

        return create_strategy(strategy_type, name=name, **parameters)


class StrategyManager:
    """Manages multiple strategies.

    Attributes:
        strategies: Dictionary of strategies keyed by their name.

    Examples:
        >>> from quant_trading.strategies.base import Strategy, StrategyManager
        >>> import pandas as pd
        >>> class NoOpStrategy(Strategy):
        ...     def generate_signals(self, data):
        ...         return []
        >>> manager = StrategyManager()
        >>> manager.add_strategy(NoOpStrategy(name="Strat1"))
        >>> manager.add_strategy(NoOpStrategy(name="Strat2"))
        >>> set(manager.strategies) == {"Strat1", "Strat2"}
        True
        >>> signals = manager.generate_all_signals({"AAPL": pd.DataFrame()})
        >>> set(signals) == {"Strat1", "Strat2"}
        True

    """

    def __init__(self) -> None:
        """Initialize an empty strategy manager.

        Returns:
            None.

        """
        self.strategies: dict[str, Strategy] = {}

    def add_strategy(self, strategy: Strategy) -> None:
        """Add a strategy to the manager.

        If a strategy with the same name already exists it is overwritten.

        Args:
            strategy: Strategy instance to register.

        Returns:
            None.

        """
        self.strategies[strategy.name] = strategy

    def remove_strategy(self, name: str) -> None:
        """Remove a strategy by name.

        No error is raised if the strategy does not exist.

        Args:
            name: Strategy name to remove.

        Returns:
            None.

        """
        self.strategies.pop(name, None)

    def get_strategy(self, name: str) -> Strategy | None:
        """Get a strategy by name.

        Args:
            name: Strategy name to look up.

        Returns:
            The matching strategy, or None if not found.

        """
        return self.strategies.get(name)

    def generate_all_signals(self, data: dict[str, pd.DataFrame]) -> dict[str, list[Signal]]:
        """Generate signals from all registered strategies.

        Args:
            data: Dictionary mapping symbols to their price DataFrames.

        Returns:
            Dictionary mapping each strategy name to its list of signals.

        """
        signals: dict[str, list[Signal]] = {}
        for name, strategy in self.strategies.items():
            signals[name] = strategy.generate_signals(data)
        return signals


# Alias for compatibility
BaseStrategy = Strategy
