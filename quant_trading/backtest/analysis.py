"""Backtest analysis helpers built on top of a completed BacktestResult.

The :mod:`quant_trading.regime` module labels an equity curve into market
regimes (bull/bear/sideways x low/high vol).  This module wires that
capability into the backtest package so a finished ``BacktestResult`` can be
inspected for the regimes it traversed, without requiring the caller to
reach into ``quant_trading.regime`` directly.

Examples:
    >>> from quant_trading.backtest.engine import BacktestResult
    >>> from quant_trading.backtest.metrics import BacktestMetrics
    >>> from quant_trading.backtest.analysis import analyze_regimes
    >>> import pandas as pd
    >>> metrics = BacktestMetrics()
    >>> eq = pd.Series(
    ...     [100000, 105000],
    ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
    ... )
    >>> res = BacktestResult(
    ...     equity_curve=eq,
    ...     trades=pd.DataFrame(),
    ...     positions={},
    ...     metrics=metrics,
    ...     start_date=pd.Timestamp("2024-01-01"),
    ...     end_date=pd.Timestamp("2024-01-31"),
    ...     initial_capital=100000,
    ...     final_value=105000,
    ...     total_return=5000,
    ...     total_return_pct=5.0,
    ... )
    >>> analysis = analyze_regimes(res)
    >>> analysis.n_segments
    0
    >>> analysis.current_regime.value
    'unknown'

"""

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any

import numpy as np
import pandas as pd

from quant_trading.backtest.engine import BacktestResult
from quant_trading.config.settings import _validate_init_param
from quant_trading.regime import (
    Regime,
    RegimeDetector,
    RegimeResult,
    RegimeSegment,
    detect_regimes,
)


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
    sanitize them instead of leaking ``TypeError``/``OverflowError``.
    Numeric strings are *not* parsed. Mirrors the local helper in
    ``backtest/metrics.py``.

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


def _plain(value: Any) -> float:
    """Coerce a float field value to a plain ``float``, falling back to 0.0.

    A finite non-bool ``Real`` (including ``int``, ``np.float64``, ``np.int64``,
    ``Fraction``) becomes a plain ``float`` equal to the stored value;
    bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list, non-finite, and
    oversized values become plain ``0.0``. Numeric strings are never parsed.

    Args:
        value: The value to coerce to a plain float.

    Returns:
        A plain ``float`` equal to the input if finite and non-bool, otherwise ``0.0``.

    Examples:
        >>> _plain(1.5)
        1.5
        >>> _plain(42)
        42.0
        >>> _plain(float("nan"))
        0.0
        >>> _plain(float("inf"))
        0.0
        >>> _plain("not a number")
        0.0
        >>> _plain(None)
        0.0
        >>> _plain(True)
        0.0
        >>> _plain(False)
        0.0
        >>> _plain("3.14")
        3.14
    """
    coerced = _coerce_finite_float(value)
    return coerced if coerced is not None else 0.0


def _plain_int(value: Any) -> int:
    """Coerce a count field value to a plain ``int``, falling back to 0.

    A finite non-bool integral (including integral floats/``Fraction``/
    ``np.int64``) becomes a plain ``int`` equal to the stored value;
    bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list, non-integral,
    non-finite, and oversized values become plain ``0``.

    Args:
        value: The value to coerce to a plain int.

    Returns:
        A plain ``int`` equal to the input if finite, integral, and non-bool,
        otherwise ``0``.

    Examples:
        >>> _plain_int(42)
        42
        >>> _plain_int(42.0)
        42
        >>> _plain_int(float("nan"))
        0
        >>> _plain_int(float("inf"))
        0
        >>> _plain_int("not a number")
        0
        >>> _plain_int(None)
        0
        >>> _plain_int(True)
        0
        >>> _plain_int(False)
        0
        >>> _plain_int("42")
        0
        >>> _plain_int(3.14)
        0
    """
    if isinstance(value, (bool, np.bool_)):
        return 0
    if isinstance(value, numbers.Integral):
        return int(value) if _coerce_finite_float(value) is not None else 0
    coerced = _coerce_finite_float(value)
    if coerced is None or not coerced.is_integer():
        return 0
    return int(coerced)


def _safe(value: Any, active: tuple[int, ...] = ()) -> Any:
    """Recursively sanitize a serialized nested mapping, preserving ints.

    Mirrors the int-preserving ``_safe`` in ``backtest/engine.py``:
    ``None``/``str`` pass through, bool becomes plain ``bool``, finite
    non-bool integrals stay plain ``int``, other finite reals become plain
    ``float`` via ``_plain``, mappings become dicts with ``str(k)`` for
    non-``str`` keys, lists/tuples become lists, everything else becomes
    ``None``, and a container revisited through a cycle becomes ``None``.

    Args:
        value: The value to sanitize.
        active: Internal cycle-detection marker (tuple of object ids).

    Returns:
        A sanitized value safe for JSON serialization: ``None``, ``bool``,
        ``int``, ``float``, ``str``, ``dict``, or ``list``.

    Examples:
        >>> _safe(1.5)
        1.5
        >>> _safe(42)
        42
        >>> _safe(float("nan"))
        0.0
        >>> _safe("hello")
        'hello'
        >>> _safe(None)
        >>> _safe(True)
        True
        >>> _safe({"a": 1, "b": float("inf")})
        {'a': 1, 'b': 0.0}
        >>> _safe([1, float("nan"), "x"])
        [1, 0.0, 'x']
    """
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        return _plain(value)
    if isinstance(value, Mapping):
        marker = id(value)
        if marker in active:
            return None
        nested = active + (marker,)
        return {(k if isinstance(k, str) else str(k)): _safe(v, nested) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        marker = id(value)
        if marker in active:
            return None
        nested = active + (marker,)
        return [_safe(item, nested) for item in value]
    return None


def _regime_value(value: Any) -> str:
    """Return a regime label's string value, falling back to ``"unknown"``.

    Args:
        value: An object with a ``value`` attribute (typically a ``Regime`` enum).

    Returns:
        The string value of ``value.value`` if it is a string, otherwise ``"unknown"``.

    Examples:
        >>> from quant_trading.regime import Regime
        >>> _regime_value(Regime.BULL_LOW_VOL)
        'bull_low_vol'
        >>> _regime_value(Regime.BEAR_HIGH_VOL)
        'bear_high_vol'
        >>> _regime_value(None)
        'unknown'
        >>> _regime_value("not a regime")
        'unknown'
        >>> class FakeRegime:
        ...     value = "custom"
        >>> _regime_value(FakeRegime())
        'custom'
    """
    label = getattr(value, "value", None)
    return label if isinstance(label, str) else "unknown"


@dataclass
class BacktestRegimeAnalysis:
    """Regime analysis attached to a single ``BacktestResult``.

    Wraps a :class:`RegimeResult` together with the equity curve it was
    derived from so callers can correlate regime transitions with the
    backtest's trades and equity drawdowns.

    Attributes:
        result: The underlying :class:`RegimeResult` from detection.
        equity_curve: The equity curve the regimes were derived from.
        window: Rolling-window size used by the regime detector.
        vol_threshold: Optional explicit volatility threshold (<= 0 auto).
        return_threshold: Optional explicit return threshold (<= 0 auto).
        periods_per_year: Trading periods per year the rolling volatility and
            rolling mean return were annualized with.

    Examples:
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> from quant_trading.backtest.analysis import analyze_regimes
        >>> import pandas as pd
        >>> metrics = BacktestMetrics()
        >>> eq = pd.Series(
        ...     [100000, 105000],
        ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
        ... )
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> analysis = analyze_regimes(res)
        >>> analysis.window
        20
        >>> analysis.to_dict()["current_regime"]
        'unknown'

    """

    result: RegimeResult
    equity_curve: pd.Series
    window: int = 20
    vol_threshold: float = 0.0
    return_threshold: float = 0.0
    periods_per_year: int = 252

    def __post_init__(self) -> None:
        """Reject out-of-range regime-analysis inputs at construction time.

        Invalid values are rejected when the analysis is built (directly or
        from a dictionary) instead of silently propagating to the regime
        detector. Booleans and non-numeric values are rejected with a clear
        ``ValueError`` instead of being silently coerced (``True`` -> ``1``).

        Examples:
            >>> from quant_trading.backtest.analysis import BacktestRegimeAnalysis
            >>> from quant_trading.regime.detector import RegimeResult, Regime
            >>> import pandas as pd
            >>> eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
            >>> regime_res = RegimeResult()
            >>> analysis = BacktestRegimeAnalysis(result=regime_res, equity_curve=eq)
            >>> analysis.window
            20
            >>> analysis.periods_per_year
            252
            >>> analysis2 = BacktestRegimeAnalysis(result=regime_res, equity_curve=eq, window=10, periods_per_year=52)
            >>> analysis2.window
            10
            >>> analysis2.periods_per_year
            52
            >>> BacktestRegimeAnalysis(result=regime_res, equity_curve=eq, window=True)
            Traceback (most recent call last):
                ...
            ValueError: invalid window: the value must be at least 1 and finite (got True)
            >>> BacktestRegimeAnalysis(result=regime_res, equity_curve=eq, window=0)
            Traceback (most recent call last):
                ...
            ValueError: invalid window: the value must be at least 1 and finite (got 0)
            >>> BacktestRegimeAnalysis(result=regime_res, equity_curve=eq, vol_threshold=float("nan"))
            Traceback (most recent call last):
                ...
            ValueError: invalid vol_threshold: the value must be finite (got nan)
            >>> BacktestRegimeAnalysis(result=regime_res, equity_curve=eq, periods_per_year="252")
            Traceback (most recent call last):
                ...
            ValueError: invalid periods_per_year: the value must be at least 1 and finite (got 252)
            >>> BacktestRegimeAnalysis(result=regime_res, equity_curve=eq, periods_per_year=252.5)
            Traceback (most recent call last):
                ...
            ValueError: invalid periods_per_year: the value must be an integer (got 252.5)
            >>> BacktestRegimeAnalysis(result=regime_res, equity_curve=eq, periods_per_year=252.0).periods_per_year
            252
        """
        _validate_init_param(
            self.window,
            "window",
            lambda v: v >= 1,
            "the value must be at least 1 and finite",
        )
        if not isinstance(self.window, int) and self.window != int(self.window):
            raise ValueError(f"invalid window: the value must be an integer (got {self.window})")
        self.window = int(self.window)
        _validate_init_param(
            self.vol_threshold,
            "vol_threshold",
            lambda v: True,
            "the value must be finite",
        )
        _validate_init_param(
            self.return_threshold,
            "return_threshold",
            lambda v: True,
            "the value must be finite",
        )
        _validate_init_param(
            self.periods_per_year,
            "periods_per_year",
            lambda v: v >= 1,
            "the value must be at least 1 and finite",
        )
        if not isinstance(self.periods_per_year, int):
            if self.periods_per_year != int(self.periods_per_year):
                raise ValueError(
                    f"invalid periods_per_year: the value must be an integer (got {self.periods_per_year})"
                )
            self.periods_per_year = int(self.periods_per_year)

    @property
    def n_segments(self) -> int:
        """Number of detected regime segments.

        The delegate ``result`` is read via ``getattr(self, "result", None)``.
        The ``n_segments`` attribute is then read via ``getattr(result,
        "n_segments", None)`` and validated through a plain-``int`` gate
        (mirroring ``RegimeResult.to_dict``): a finite non-bool integral
        (including integral floats/``Fraction``/``np.int64``) becomes a plain
        ``int`` equal to the stored value; bool/``np.bool_``/``Decimal``/
        ``str``/``None``/list/non-integral/non-finite/oversized values become
        plain ``0``. A missing or deleted ``result`` attribute, or a
        non-``RegimeResult`` delegate, also yields ``0``. Stored fields are
        never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> from quant_trading.backtest.analysis import analyze_regimes
            >>> import pandas as pd
            >>> metrics = BacktestMetrics()
            >>> eq = pd.Series(
            ...     [100000, 105000],
            ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
            ... )
            >>> res = BacktestResult(
            ...     equity_curve=eq,
            ...     trades=pd.DataFrame(),
            ...     positions={},
            ...     metrics=metrics,
            ...     start_date=pd.Timestamp("2024-01-01"),
            ...     end_date=pd.Timestamp("2024-01-31"),
            ...     initial_capital=100000,
            ...     final_value=105000,
            ...     total_return=5000,
            ...     total_return_pct=5.0,
            ... )
            >>> analyze_regimes(res).n_segments
            0
            >>> from decimal import Decimal
            >>> from quant_trading.regime.detector import RegimeResult
            >>> analysis = analyze_regimes(res)
            >>> analysis.result.n_segments = "x"
            >>> analysis.n_segments
            0
            >>> analysis.result.n_segments = Decimal(5)
            >>> analysis.n_segments
            0
            >>> analysis.result.n_segments = None
            >>> analysis.n_segments
            0

        """
        result = getattr(self, "result", None)
        if result is None:
            return 0
        value = getattr(result, "n_segments", None)
        return _plain_int(value)

    @property
    def current_regime(self) -> Regime:
        """Regime of the most recent segment.

        The delegate ``result`` is read via ``getattr(self, "result", None)``.
        The ``current_regime`` attribute is then read via ``getattr(result,
        "current_regime", None)`` and validated: the value is returned only
        when it is a ``Regime`` enum member; otherwise ``Regime.UNKNOWN`` is
        returned. A missing or deleted ``result`` attribute, a non-``RegimeResult``
        delegate, or a mutated non-``Regime`` value (``str``, ``int``, ``None``,
        ``Decimal``, etc.) all yield ``Regime.UNKNOWN``. Stored fields are
        never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> from quant_trading.backtest.analysis import analyze_regimes
            >>> import pandas as pd
            >>> metrics = BacktestMetrics()
            >>> eq = pd.Series(
            ...     [100000, 105000],
            ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
            ... )
            >>> res = BacktestResult(
            ...     equity_curve=eq,
            ...     trades=pd.DataFrame(),
            ...     positions={},
            ...     metrics=metrics,
            ...     start_date=pd.Timestamp("2024-01-01"),
            ...     end_date=pd.Timestamp("2024-01-31"),
            ...     initial_capital=100000,
            ...     final_value=105000,
            ...     total_return=5000,
            ...     total_return_pct=5.0,
            ... )
            >>> analyze_regimes(res).current_regime.value
            'unknown'
            >>> from quant_trading.regime import Regime
            >>> from quant_trading.regime.detector import RegimeResult
            >>> analysis = analyze_regimes(res)
            >>> analysis.result.current_regime = "bull"
            >>> analysis.current_regime.value
            'unknown'
            >>> analysis.result.current_regime = 123
            >>> analysis.current_regime.value
            'unknown'
            >>> analysis.result.current_regime = None
            >>> analysis.current_regime.value
            'unknown'

        """
        result = getattr(self, "result", None)
        if result is None:
            return Regime.UNKNOWN
        value = getattr(result, "current_regime", None)
        return value if isinstance(value, Regime) else Regime.UNKNOWN

    @property
    def segments(self) -> list[RegimeSegment]:
        """Detected regime segments in chronological order.

        The delegate ``result`` is read via ``getattr(self, "result", None)``.
        The ``segments`` attribute is then read via ``getattr(result,
        "segments", None)`` and validated: the value is returned only when it
        is a ``list`` (the same list object is returned, preserving identity
        behavior); otherwise an empty list ``[]`` is returned. A missing or
        deleted ``result`` attribute, a non-``RegimeResult`` delegate, or a
        mutated non-list value (``str``, ``tuple``, ``int``, ``None``, etc.)
        all yield ``[]``. Stored fields are never mutated.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> from quant_trading.backtest.analysis import analyze_regimes
            >>> import pandas as pd
            >>> metrics = BacktestMetrics()
            >>> eq = pd.Series(
            ...     [100000, 105000],
            ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
            ... )
            >>> res = BacktestResult(
            ...     equity_curve=eq,
            ...     trades=pd.DataFrame(),
            ...     positions={},
            ...     metrics=metrics,
            ...     start_date=pd.Timestamp("2024-01-01"),
            ...     end_date=pd.Timestamp("2024-01-31"),
            ...     initial_capital=100000,
            ...     final_value=105000,
            ...     total_return=5000,
            ...     total_return_pct=5.0,
            ... )
            >>> analyze_regimes(res).segments
            []
            >>> from quant_trading.regime.detector import RegimeResult, RegimeSegment, Regime
            >>> analysis = analyze_regimes(res)
            >>> analysis.result.segments = "x"
            >>> analysis.segments
            []
            >>> analysis.result.segments = ("not", "a", "list")
            >>> analysis.segments
            []
            >>> analysis.result.segments = None
            >>> analysis.segments
            []
            >>> # Valid list is returned with identity preserved
            >>> seg = RegimeSegment(regime=Regime.BULL_LOW_VOL, start=pd.Timestamp("2024-01-01"), end=pd.Timestamp("2024-01-31"), start_index=0, end_index=20, volatility=0.1, return_pct=5.0)
            >>> analysis.result.segments = [seg]
            >>> analysis.segments is analysis.result.segments
            True

        """
        result = getattr(self, "result", None)
        if result is None:
            return []
        value = getattr(result, "segments", None)
        return value if isinstance(value, list) else []

    def to_dict(self) -> dict[str, Any]:
        """Serialize the analysis to a JSON-friendly dictionary.

        Returns:
            Dictionary with window thresholds, current regime, volatility,
            return percentage, the annualization factor, and serialized
            segments.

        A post-construction mutation is sanitized: ``window``/
        ``periods_per_year`` are gated through a plain-``int`` preserving
        gate, the threshold and result float fields through the strict
        local ``_plain`` (see ``BacktestMetrics.to_dict``), a result without
        a string-valued ``current_regime`` serializes as ``"unknown"``, and
        a missing/unusable ``result`` serializes its nested fields as the
        defaults (``"unknown"``/``0.0``/``[]``). A non-list/tuple
        ``segments`` serializes as ``[]`` and a segment element without a
        callable ``to_dict`` returning a dict is skipped; a returned
        segment mapping is recursively sanitized (see ``_safe``) so a
        bad-leaf custom ``to_dict`` cannot break ``json.dumps``. Numeric
        strings are never parsed, stored fields are never mutated, and
        range validation remains ``__post_init__``/``from_dict``'s job.

        Examples:
            >>> from decimal import Decimal
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> from quant_trading.backtest.analysis import analyze_regimes
            >>> import pandas as pd
            >>> metrics = BacktestMetrics()
            >>> eq = pd.Series(
            ...     [100000, 105000],
            ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
            ... )
            >>> res = BacktestResult(
            ...     equity_curve=eq,
            ...     trades=pd.DataFrame(),
            ...     positions={},
            ...     metrics=metrics,
            ...     start_date=pd.Timestamp("2024-01-01"),
            ...     end_date=pd.Timestamp("2024-01-31"),
            ...     initial_capital=100000,
            ...     final_value=105000,
            ...     total_return=5000,
            ...     total_return_pct=5.0,
            ... )
            >>> analysis = analyze_regimes(res)
            >>> analysis.to_dict()["window"]
            20
            >>> analysis.to_dict()["current_regime"]
            'unknown'
            >>> analysis.to_dict()["periods_per_year"]
            252
            >>> analysis.vol_threshold = Decimal("5")
            >>> analysis.window = "x"
            >>> analysis.to_dict()["vol_threshold"], analysis.to_dict()["window"]
            (0.0, 0)

        """
        result = getattr(self, "result", None)
        segments: list[dict[str, Any]] = []
        raw_segments = getattr(result, "segments", None)
        if isinstance(raw_segments, (list, tuple)):
            for segment in raw_segments:
                to_dict = getattr(segment, "to_dict", None)
                if not callable(to_dict):
                    continue
                try:
                    serialized = to_dict()
                except Exception:  # noqa: BLE001
                    serialized = None
                if isinstance(serialized, dict):
                    segments.append(_safe(serialized))
        return {
            "window": _plain_int(self.window),
            "vol_threshold": _plain(self.vol_threshold),
            "return_threshold": _plain(self.return_threshold),
            "periods_per_year": _plain_int(self.periods_per_year),
            "current_regime": _regime_value(getattr(result, "current_regime", None)),
            "total_volatility": _plain(getattr(result, "total_volatility", None)),
            "total_return_pct": _plain(getattr(result, "total_return_pct", None)),
            "segments": segments,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BacktestRegimeAnalysis":
        """Deserialize regime analysis from a dictionary.

        Missing keys fall back to the dataclass defaults. Extra keys are ignored.
        Non-finite numeric values (NaN/inf) are sanitized to safe defaults.
        A segment without ``start``/``end`` falls back to a fixed epoch
        (1970-01-01) so deserialization is deterministic and the same input
        always reconstructs the same object.

        Args:
            data: Dictionary whose keys match regime analysis attribute names.

        Returns:
            BacktestRegimeAnalysis object populated from the dictionary.

        Examples:
            >>> from quant_trading.backtest.analysis import BacktestRegimeAnalysis
            >>> data = {"segments": [{"regime": "bull_low_vol", "start": "2024-01-01", "end": "2024-01-31", "start_index": 0, "end_index": 20, "volatility": 0.1, "return_pct": 5.0}]}
            >>> analysis = BacktestRegimeAnalysis.from_dict(data)
            >>> analysis.n_segments
            1
            >>> analysis.current_regime.value
            'bull_low_vol'
            >>> analysis.to_dict()["current_regime"]
            'bull_low_vol'
            >>> len(analysis.to_dataframe())
            1

        """
        # Import here to avoid circular import at module load time
        from quant_trading.regime import Regime, RegimeResult, RegimeSegment

        segments_data = data.get("segments", [])
        segments = []
        regimes = []
        # Missing segment timestamps fall back to a fixed epoch sentinel rather
        # than ``pd.Timestamp.now()`` so deserialization is deterministic: the
        # same input dictionary always reconstructs the same object, matching
        # ``MonteCarloResult.from_dict``. A wall-clock default made two calls on
        # equal input produce different ``start``/``end`` values.
        epoch = pd.Timestamp(1970, 1, 1)
        if isinstance(segments_data, (list, tuple)):
            for seg_data in segments_data:
                regime = Regime(seg_data.get("regime", "unknown"))
                segments.append(
                    RegimeSegment(
                        regime=regime,
                        start=pd.Timestamp(seg_data.get("start", epoch)),
                        end=pd.Timestamp(seg_data.get("end", epoch)),
                        start_index=int(_finite(seg_data.get("start_index", 0))),
                        end_index=int(_finite(seg_data.get("end_index", 0))),
                        volatility=_finite(seg_data.get("volatility", 0.0)),
                        return_pct=_finite(seg_data.get("return_pct", 0.0)),
                    )
                )
                regimes.append(regime)

        # Reconstruct RegimeResult. ``current_regime`` is derived from the
        # segments (last segment's regime, or UNKNOWN when empty) rather than
        # read from the dictionary, so a stale or missing serialized value
        # cannot leave the analysis inconsistent with its segments.
        current_regime = segments[-1].regime if segments else Regime.UNKNOWN
        result = RegimeResult(
            segments=segments,
            regimes=regimes,
            n_segments=len(segments),
            current_regime=current_regime,
            total_volatility=_finite(data.get("total_volatility", 0.0)),
            total_return_pct=_finite(data.get("total_return_pct", 0.0)),
        )

        known = {f.name for f in fields(cls)} - {"result", "equity_curve"}
        init_kwargs = {name: value for name, value in data.items() if name in known}
        return cls(
            result=result,
            equity_curve=pd.Series(dtype=float),  # Placeholder, not serialized
            **init_kwargs,
        )

    def to_dataframe(self) -> pd.DataFrame:
        """Return regime segments as a DataFrame.

        Returns:
            DataFrame produced by the underlying :class:`RegimeResult`.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> from quant_trading.backtest.analysis import analyze_regimes
            >>> import pandas as pd
            >>> metrics = BacktestMetrics()
            >>> eq = pd.Series(
            ...     [100000, 105000],
            ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
            ... )
            >>> res = BacktestResult(
            ...     equity_curve=eq,
            ...     trades=pd.DataFrame(),
            ...     positions={},
            ...     metrics=metrics,
            ...     start_date=pd.Timestamp("2024-01-01"),
            ...     end_date=pd.Timestamp("2024-01-31"),
            ...     initial_capital=100000,
            ...     final_value=105000,
            ...     total_return=5000,
            ...     total_return_pct=5.0,
            ... )
            >>> analysis = analyze_regimes(res)
            >>> len(analysis.to_dataframe())
            0

        """
        return self.result.to_dataframe()

    def summary(self) -> dict[str, Any]:
        """Return a summary of the regime analysis.

        Returns:
            Summary dictionary augmented with window, threshold and
            annualization settings.

        Examples:
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> from quant_trading.backtest.analysis import analyze_regimes
            >>> import pandas as pd
            >>> metrics = BacktestMetrics()
            >>> eq = pd.Series(
            ...     [100000, 105000],
            ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
            ... )
            >>> res = BacktestResult(
            ...     equity_curve=eq,
            ...     trades=pd.DataFrame(),
            ...     positions={},
            ...     metrics=metrics,
            ...     start_date=pd.Timestamp("2024-01-01"),
            ...     end_date=pd.Timestamp("2024-01-31"),
            ...     initial_capital=100000,
            ...     final_value=105000,
            ...     total_return=5000,
            ...     total_return_pct=5.0,
            ... )
            >>> analysis = analyze_regimes(res)
            >>> analysis.summary()["window"]
            20
            >>> analysis.summary()["current_regime"]
            'unknown'

        """
        summary = self.result.summary()
        summary["window"] = self.window
        summary["vol_threshold"] = self.vol_threshold
        summary["return_threshold"] = self.return_threshold
        summary["periods_per_year"] = self.periods_per_year
        return summary


def analyze_regimes(
    result: BacktestResult,
    window: int = 20,
    vol_threshold: float = 0.0,
    return_threshold: float = 0.0,
    periods_per_year: int = 252,
) -> BacktestRegimeAnalysis:
    """Run regime detection on a backtest's equity curve.

    Args:
        result: A finished ``BacktestResult``.
        window: Rolling-window size used by the regime detector.
        vol_threshold: Optional explicit volatility threshold (<= 0 auto).
        return_threshold: Optional explicit return threshold (<= 0 auto).
        periods_per_year: Trading periods per year used to annualize
            volatility and return (default 252 for daily data).

    Returns:
        A :class:`BacktestRegimeAnalysis` wrapping the detection result.

    Examples:
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> from quant_trading.backtest.analysis import analyze_regimes
        >>> import pandas as pd
        >>> metrics = BacktestMetrics()
        >>> eq = pd.Series(
        ...     [100000, 105000],
        ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
        ... )
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> analysis = analyze_regimes(res, window=10)
        >>> analysis.window
        10
        >>> analysis.n_segments
        0

    """
    equity = result.equity_curve
    regime_result = detect_regimes(
        equity,
        window=window,
        vol_threshold=vol_threshold,
        return_threshold=return_threshold,
        periods_per_year=periods_per_year,
    )
    return BacktestRegimeAnalysis(
        result=regime_result,
        equity_curve=equity,
        window=window,
        vol_threshold=vol_threshold,
        return_threshold=return_threshold,
        periods_per_year=periods_per_year,
    )


def regime_for_backtest(
    result: BacktestResult,
    window: int = 20,
    vol_threshold: float = 0.0,
    return_threshold: float = 0.0,
    periods_per_year: int = 252,
) -> RegimeResult:
    """Return just the :class:`RegimeResult` from a backtest.

    Equivalent to ``analyze_regimes(...).result`` but cheaper to call when
    only the raw regime data is needed.

    Args:
        result: A finished ``BacktestResult``.
        window: Rolling-window size used by the regime detector.
        vol_threshold: Optional explicit volatility threshold (<= 0 auto).
        return_threshold: Optional explicit return threshold (<= 0 auto).
        periods_per_year: Trading periods per year used to annualize
            volatility and return (default 252 for daily data).

    Returns:
        The raw :class:`RegimeResult` from detection.

    Examples:
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> from quant_trading.backtest.analysis import regime_for_backtest
        >>> import pandas as pd
        >>> metrics = BacktestMetrics()
        >>> eq = pd.Series(
        ...     [100000, 105000],
        ...     index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
        ... )
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> regime_for_backtest(res).n_segments
        0
        >>> regime_for_backtest(res).current_regime.value
        'unknown'

    """
    equity = result.equity_curve
    return detect_regimes(
        equity,
        window=window,
        vol_threshold=vol_threshold,
        return_threshold=return_threshold,
        periods_per_year=periods_per_year,
    )


__all__ = [
    "BacktestRegimeAnalysis",
    "Regime",
    "RegimeDetector",
    "RegimeResult",
    "RegimeSegment",
    "analyze_regimes",
    "detect_regimes",
    "regime_for_backtest",
]
