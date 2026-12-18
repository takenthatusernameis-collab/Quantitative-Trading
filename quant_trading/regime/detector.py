"""Market regime detection for backtest analysis.

This module classifies a price or equity series into a sequence of market
regimes. Each regime is a combination of a direction signal
(bull/bear/sideways) and a volatility signal (high/low) computed relative to
rolling reference statistics. The classification is performed by
:class:`RegimeDetector`, with :func:`detect_regimes` providing a convenient
convenience wrapper around it.

Examples:
    >>> import pandas as pd
    >>> prices = pd.Series(
    ...     [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
    ...     index=pd.date_range("2024-01-01", periods=6, freq="D"),
    ... )
    >>> from quant_trading.regime.detector import detect_regimes
    >>> result = detect_regimes(prices, window=2, vol_threshold=10.0, return_threshold=10.0)
    >>> result.n_segments
    1
    >>> result.current_regime.value
    'sideways_low_vol'
    >>> round(result.segments[0].return_pct, 2)
    2.94

"""

import math
import numbers
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, cast

import numpy as np
import pandas as pd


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
        0.0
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


class Regime(Enum):
    """Market regime labels.

    Regimes combine a direction (bull/bear/sideways) with a volatility level
    (high/low). The :attr:`UNKNOWN` label is used when a regime cannot be
    determined, for example when the input series is too short or contains
    non-finite values.

    Attributes:
        BULL_LOW_VOL: Rising prices with below-threshold volatility.
        BULL_HIGH_VOL: Rising prices with above-threshold volatility.
        BEAR_LOW_VOL: Falling prices with below-threshold volatility.
        BEAR_HIGH_VOL: Falling prices with above-threshold volatility.
        SIDEWAYS_LOW_VOL: Flat prices with below-threshold volatility.
        SIDEWAYS_HIGH_VOL: Flat prices with above-threshold volatility.
        UNKNOWN: Regime could not be determined.

    Examples:
        >>> from quant_trading.regime import Regime
        >>> Regime.BULL_LOW_VOL.value
        'bull_low_vol'
        >>> Regime.UNKNOWN.value
        'unknown'

    """

    BULL_LOW_VOL = "bull_low_vol"
    BULL_HIGH_VOL = "bull_high_vol"
    BEAR_LOW_VOL = "bear_low_vol"
    BEAR_HIGH_VOL = "bear_high_vol"
    SIDEWAYS_LOW_VOL = "sideways_low_vol"
    SIDEWAYS_HIGH_VOL = "sideways_high_vol"
    UNKNOWN = "unknown"


@dataclass
class RegimeSegment:
    """A single labeled regime segment.

    A segment is a maximal contiguous run of price bars that share the same
    :class:`Regime` label. Segments are produced by merging consecutive
    identical labels emitted by the rolling classifier.

    Attributes:
        regime: The :class:`Regime` label assigned to every bar in the segment.
        start: Timestamp of the segment's first labeled price bar.
        end: Timestamp of the segment's last labeled price bar.
        start_index: Position of the segment's first label within the label
            series (0-based index into the rolling-statistics series, which is
            ``prices.index[1:]`` after ``pct_change``).
        end_index: Exclusive end position of the segment within the label
            series.
        volatility: Mean annualized volatility over the segment's labeled
            bars.
        return_pct: Percentage price change across the segment's labeled bars
            (end price relative to start price). For a single-bar segment the
            start and end coincide, so this is that bar's own close-to-close
            return rather than 0.0.

    Examples:
        >>> import pandas as pd
        >>> from quant_trading.regime import Regime, RegimeSegment
        >>> seg = RegimeSegment(
        ...     regime=Regime.BULL_LOW_VOL,
        ...     start=pd.Timestamp("2024-01-01"),
        ...     end=pd.Timestamp("2024-01-31"),
        ...     start_index=0,
        ...     end_index=20,
        ...     volatility=0.1,
        ...     return_pct=5.0,
        ... )
        >>> seg.to_dict()["regime"]
        'bull_low_vol'
        >>> seg.to_dict()["return_pct"]
        5.0

    """

    regime: Regime
    start: Any
    end: Any
    start_index: int
    end_index: int
    volatility: float = 0.0
    return_pct: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the segment to a plain dictionary.

        Returns:
            Dictionary with keys ``regime`` (the label's string value),
            ``start``, ``end``, ``start_index``, ``end_index``,
            ``volatility``, and ``return_pct``.

        A post-construction mutation of a numeric field is sanitized: the
        float fields are gated through the strict local ``_plain`` and the
        index fields through a plain-``int`` preserving gate (see
        ``BacktestMetrics.to_dict``); a label without a string ``value``
        serializes as ``"unknown"``. ``start``/``end`` keep their ``str()``
        serialization. Numeric strings are never parsed, stored fields are
        never mutated, and range validation remains ``from_dict``'s job.

        Examples:
            >>> import pandas as pd
            >>> from decimal import Decimal
            >>> from quant_trading.regime.detector import RegimeSegment, Regime
            >>> seg = RegimeSegment(regime=Regime.BULL_LOW_VOL, start=pd.Timestamp("2024-01-01"), end=pd.Timestamp("2024-01-31"), start_index=0, end_index=20, volatility=0.1, return_pct=5.0)
            >>> seg.to_dict()["regime"]
            'bull_low_vol'
            >>> seg.to_dict()["return_pct"]
            5.0
            >>> seg.volatility = Decimal("5")
            >>> seg.start_index = "x"
            >>> seg.to_dict()["volatility"], seg.to_dict()["start_index"]
            (0.0, 0)

        """
        return {
            "regime": _regime_value(getattr(self, "regime", None)),
            "start": str(getattr(self, "start", None)),
            "end": str(getattr(self, "end", None)),
            "start_index": _plain_int(getattr(self, "start_index", None)),
            "end_index": _plain_int(getattr(self, "end_index", None)),
            "volatility": _plain(getattr(self, "volatility", None)),
            "return_pct": _plain(getattr(self, "return_pct", None)),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RegimeSegment":
        """Deserialize a regime segment from a dictionary.

        Missing keys fall back to the dataclass defaults. Extra keys are
        ignored. The ``regime`` value is rebuilt from its serialized string
        form, and ``start``/``end`` are parsed back into timestamps. A segment
        without ``start``/``end`` falls back to a fixed epoch (1970-01-01)
        rather than the wall clock so deserialization is deterministic: the
        same input dictionary always reconstructs the same object, matching
        :meth:`BacktestRegimeAnalysis.from_dict` and ``MonteCarloResult``.
        Non-finite numeric values (NaN/inf) are sanitized to safe defaults.

        Args:
            data: Dictionary whose keys match segment attribute names.

        Returns:
            RegimeSegment object populated from the dictionary.

        Examples:
            >>> from quant_trading.regime.detector import RegimeSegment
            >>> data = {"regime": "bull_low_vol", "start": "2024-01-01", "end": "2024-01-31", "start_index": 0, "end_index": 20, "volatility": 0.1, "return_pct": 5.0}
            >>> seg = RegimeSegment.from_dict(data)
            >>> seg.regime.value
            'bull_low_vol'
            >>> seg.return_pct
            5.0
            >>> RegimeSegment.from_dict({"regime": "bull_low_vol", "start_index": float("nan"), "volatility": float("inf")}).start_index
            0
            >>> missing = RegimeSegment.from_dict({"regime": "bull_low_vol"})
            >>> missing.start == missing.end == pd.Timestamp(1970, 1, 1)
            True

        """
        # A missing timestamp falls back to a fixed epoch sentinel rather than
        # ``pd.Timestamp.now()`` so deserialization is deterministic: the same
        # input dictionary always reconstructs the same object, matching
        # ``BacktestRegimeAnalysis.from_dict`` and ``MonteCarloResult``. A
        # wall-clock default made two calls on equal input produce different
        # ``start``/``end`` values.
        epoch = pd.Timestamp(1970, 1, 1)
        return cls(
            regime=Regime(data.get("regime", Regime.UNKNOWN.value)),
            start=pd.Timestamp(data.get("start", epoch)),
            end=pd.Timestamp(data.get("end", epoch)),
            start_index=int(_finite(data.get("start_index", 0))),
            end_index=int(_finite(data.get("end_index", 0))),
            volatility=_finite(data.get("volatility", 0.0)),
            return_pct=_finite(data.get("return_pct", 0.0)),
        )


@dataclass
class RegimeResult:
    """Result of a regime detection run.

    Aggregates the labeled segments produced by :class:`RegimeDetector`
    along with summary statistics for the whole series.

    Attributes:
        segments: Ordered list of :class:`RegimeSegment` objects.
        regimes: Ordered list of :class:`Regime` labels, one per segment.
        n_segments: Number of detected segments (``len(segments)``).
        current_regime: The regime of the last segment, or
            :attr:`Regime.UNKNOWN` when no segment was detected.
        total_volatility: Annualized volatility of the last labeled bar
            (0.0 when not computable).
        total_return_pct: Percentage change from the first to the last price
            bar of the full input series.

    Examples:
        >>> import pandas as pd
        >>> from quant_trading.regime.detector import detect_regimes
        >>> prices = pd.Series(
        ...     [100.0, 101.0, 102.0, 103.0, 104.0, 105.0],
        ...     index=pd.date_range("2024-01-01", periods=6, freq="D"),
        ... )
        >>> result = detect_regimes(prices, window=2, vol_threshold=10.0, return_threshold=10.0)
        >>> result.n_segments
        1
        >>> result.current_regime.value
        'sideways_low_vol'
        >>> result.to_dict()["n_segments"]
        1

    """

    segments: list[RegimeSegment] = field(default_factory=list)
    regimes: list[Regime] = field(default_factory=list)
    n_segments: int = 0
    current_regime: Regime = Regime.UNKNOWN
    total_volatility: float = 0.0
    total_return_pct: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to a plain dictionary.

        Returns:
            Dictionary with keys ``segments`` (list of segment dicts),
            ``regimes`` (list of regime string values), ``n_segments``,
            ``current_regime``, ``total_volatility``, and
            ``total_return_pct``.

        A post-construction mutation is sanitized like
        :meth:`RegimeSegment.to_dict`: the float fields are gated through
        the strict local ``_plain``, ``n_segments`` through a plain-``int``
        preserving gate, labels without a string ``value`` serialize as
        ``"unknown"``, a non-list/tuple ``segments``/``regimes`` serializes
        as ``[]``, and a segment element without a callable ``to_dict``
        returning a dict is skipped (a returned mapping is recursively
        sanitized, see ``_safe``). Stored fields are never mutated.

        Examples:
            >>> import pandas as pd
            >>> from decimal import Decimal
            >>> from quant_trading.regime.detector import RegimeResult, RegimeSegment, Regime
            >>> seg = RegimeSegment(regime=Regime.BULL_LOW_VOL, start=pd.Timestamp("2024-01-01"), end=pd.Timestamp("2024-01-31"), start_index=0, end_index=20, volatility=0.1, return_pct=5.0)
            >>> result = RegimeResult(segments=[seg], regimes=[Regime.BULL_LOW_VOL], n_segments=1, current_regime=Regime.BULL_LOW_VOL, total_volatility=0.15, total_return_pct=10.0)
            >>> result.to_dict()["n_segments"]
            1
            >>> result.to_dict()["current_regime"]
            'bull_low_vol'
            >>> len(result.to_dict()["segments"])
            1
            >>> result.total_volatility = Decimal("5")
            >>> result.n_segments = "x"
            >>> result.to_dict()["total_volatility"], result.to_dict()["n_segments"]
            (0.0, 0)

        """
        segments: list[dict[str, Any]] = []
        raw_segments = getattr(self, "segments", None)
        if not isinstance(raw_segments, (list, tuple)):
            raw_segments = []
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
        raw_regimes = getattr(self, "regimes", None)
        if not isinstance(raw_regimes, (list, tuple)):
            raw_regimes = []
        return {
            "segments": segments,
            "regimes": [_regime_value(regime) for regime in raw_regimes],
            "n_segments": _plain_int(getattr(self, "n_segments", None)),
            "current_regime": _regime_value(getattr(self, "current_regime", None)),
            "total_volatility": _plain(getattr(self, "total_volatility", None)),
            "total_return_pct": _plain(getattr(self, "total_return_pct", None)),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RegimeResult":
        """Deserialize a regime result from a dictionary.

        Missing keys fall back to the dataclass defaults. Extra keys are
        ignored. Segments are rebuilt from their serialized form and the
        ``regimes``, ``n_segments``, and ``current_regime`` are derived from
        them, so a stale or missing serialized ``current_regime`` cannot leave
        the result inconsistent with its segments (``current_regime`` is the
        last segment's regime, or :attr:`Regime.UNKNOWN` when there are none).
        Non-finite numeric values (NaN/inf) are sanitized to safe defaults.

        Args:
            data: Dictionary whose keys match result attribute names.

        Returns:
            RegimeResult object populated from the dictionary.

        Examples:
            >>> from quant_trading.regime.detector import RegimeResult
            >>> data = {"segments": [{"regime": "bull_low_vol", "start": "2024-01-01", "end": "2024-01-31", "start_index": 0, "end_index": 20, "volatility": 0.1, "return_pct": 5.0}], "regimes": ["bull_low_vol"], "n_segments": 1, "current_regime": "bull_low_vol", "total_volatility": 0.15, "total_return_pct": 10.0}
            >>> result = RegimeResult.from_dict(data)
            >>> result.n_segments
            1
            >>> result.current_regime.value
            'bull_low_vol'
            >>> RegimeResult.from_dict({"segments": [], "total_volatility": float("nan"), "total_return_pct": float("inf")}).total_volatility
            0.0

        """
        raw_segments = data.get("segments")
        if not isinstance(raw_segments, (list, tuple)):
            raw_segments = []
        segments = [
            RegimeSegment.from_dict(seg_data)
            for seg_data in raw_segments
            if isinstance(seg_data, dict)
        ]
        regimes = [seg.regime for seg in segments]
        current_regime = segments[-1].regime if segments else Regime.UNKNOWN

        return cls(
            segments=segments,
            regimes=regimes,
            n_segments=len(segments),
            current_regime=current_regime,
            total_volatility=_finite(data.get("total_volatility", 0.0)),
            total_return_pct=_finite(data.get("total_return_pct", 0.0)),
        )

    def to_dataframe(self) -> pd.DataFrame:
        """Convert the segments to a DataFrame.

        Returns:
            DataFrame with one row per segment and columns ``regime``,
            ``start``, ``end``, ``start_index``, ``end_index``,
            ``volatility``, and ``return_pct``. An empty DataFrame is
            returned when there are no segments.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.regime.detector import detect_regimes
            >>> prices = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], index=pd.date_range("2024-01-01", periods=6, freq="D"))
            >>> result = detect_regimes(prices, window=2, vol_threshold=10.0, return_threshold=10.0)
            >>> df = result.to_dataframe()
            >>> len(df)
            1
            >>> "regime" in df.columns
            True

        """
        if not self.segments:
            empty: pd.DataFrame = pd.DataFrame()
            return empty
        frame: pd.DataFrame = pd.DataFrame([s.to_dict() for s in self.segments])
        return frame

    def summary(self) -> dict[str, Any]:
        """Return a compact summary of the detection result.

        Returns:
            Dictionary with keys ``n_segments``, ``current_regime``,
            ``total_volatility``, ``total_return_pct``, and
            ``regime_counts`` (a mapping from regime string value to the
            number of segments with that label).

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.regime.detector import detect_regimes
            >>> prices = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], index=pd.date_range("2024-01-01", periods=6, freq="D"))
            >>> result = detect_regimes(prices, window=2, vol_threshold=10.0, return_threshold=10.0)
            >>> summary = result.summary()
            >>> summary["n_segments"]
            1
            >>> "regime_counts" in summary
            True

        """
        counts: dict[str, int] = {}
        for r in self.regimes:
            counts[r.value] = counts.get(r.value, 0) + 1
        return {
            "n_segments": self.n_segments,
            "current_regime": self.current_regime.value,
            "total_volatility": self.total_volatility,
            "total_return_pct": self.total_return_pct,
            "regime_counts": counts,
        }


class RegimeDetector:
    """Detector that classifies market regimes over a price or equity series.

    Regimes are determined by combining a direction signal (bull/bear/sideways)
    with a volatility signal (high/low) relative to rolling reference statistics.
    Rolling volatility and rolling mean return are computed over a trailing
    ``window`` of returns, then compared against thresholds. When a threshold
    is left at its default (``0.0`` or below), it is derived from the series
    itself (the mean of the rolling statistics).

    Attributes:
        window: Number of trailing returns used for the rolling statistics.
        vol_threshold: Annualized volatility threshold separating low and
            high volatility. Defaults to the mean rolling volatility when
            ``<= 0``.
        return_threshold: Annualized return threshold separating sideways
            from trending markets. Defaults to the mean rolling return when
            ``<= 0``.
        periods_per_year: Number of trading periods per year used to
            annualize volatility and return (default 252 for daily data).

    Examples:
        >>> from quant_trading.regime.detector import RegimeDetector
        >>> detector = RegimeDetector()
        >>> detector.window
        20
        >>> detector.periods_per_year
        252

    """

    window: int
    vol_threshold: float
    return_threshold: float
    periods_per_year: int

    def __init__(
        self,
        window: int = 20,
        vol_threshold: float = 0.0,
        return_threshold: float = 0.0,
        periods_per_year: int = 252,
    ) -> None:
        """Configure the regime detector.

        Args:
            window: Number of trailing returns used for the rolling
                statistics (default 20). Must be an integer of at least 1.
            vol_threshold: Annualized volatility threshold separating low
                and high volatility. A non-positive value triggers automatic
                derivation from the mean rolling volatility. Must be finite.
            return_threshold: Annualized return threshold separating
                sideways from trending markets. A non-positive value triggers
                automatic derivation from the mean rolling return. Must be
                finite.
            periods_per_year: Trading periods per year used to annualize
                volatility and return (default 252 for daily data). Must be an
                integer, finite, and at least 1. A fractional float raises
                ``ValueError``; an integer-valued float (e.g. ``252.0``) is
                coerced to ``int``.

        Raises:
            ValueError: If ``window`` is not an integer of at least 1, if
                ``periods_per_year`` is not an integer, finite, and at least 1,
                or if ``vol_threshold``/``return_threshold`` is not finite.

        """
        if (
            isinstance(window, bool)
            or not isinstance(window, numbers.Real)
            or not math.isfinite(window)
            or window < 1
        ):
            raise ValueError(
                f"invalid window: the value must be an integer of at least 1 " f"(got {window})"
            )
        if not isinstance(window, int) and window != int(window):
            raise ValueError(f"invalid window: the value must be an integer (got {window})")
        window = int(window)
        if (
            isinstance(periods_per_year, bool)
            or not isinstance(periods_per_year, numbers.Real)
            or not math.isfinite(periods_per_year)
            or periods_per_year < 1
        ):
            raise ValueError(
                f"invalid periods_per_year: the value must be at least 1 and "
                f"finite (got {periods_per_year})"
            )
        if not isinstance(periods_per_year, int):
            if periods_per_year != int(periods_per_year):
                raise ValueError(
                    f"invalid periods_per_year: the value must be an integer (got {periods_per_year})"
                )
            periods_per_year = int(periods_per_year)
        if (
            isinstance(vol_threshold, bool)
            or not isinstance(vol_threshold, numbers.Real)
            or not math.isfinite(vol_threshold)
        ):
            raise ValueError(
                f"invalid vol_threshold: the value must be finite " f"(got {vol_threshold})"
            )
        if (
            isinstance(return_threshold, bool)
            or not isinstance(return_threshold, numbers.Real)
            or not math.isfinite(return_threshold)
        ):
            raise ValueError(
                f"invalid return_threshold: the value must be finite " f"(got {return_threshold})"
            )

        self.window = window
        self.vol_threshold = vol_threshold
        self.return_threshold = return_threshold
        self.periods_per_year = periods_per_year

    def detect(self, prices: pd.Series | Sequence[float]) -> RegimeResult:
        """Classify regimes over a price or equity series.

        The input may be any iterable convertible to a :class:`pandas.Series`.
        When the series is too short to compute returns (fewer than two
        points) or when the returns are entirely non-finite, an empty
        :class:`RegimeResult` is returned with ``current_regime`` set to
        :attr:`Regime.UNKNOWN`.

        Args:
            prices: Price or equity curve series indexed by time. Any
                non-Series input is converted to a ``pd.Series``.

        Returns:
            A :class:`RegimeResult` containing the labeled segments and
            summary statistics.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.regime.detector import RegimeDetector
            >>> prices = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], index=pd.date_range("2024-01-01", periods=6, freq="D"))
            >>> result = RegimeDetector(window=2, vol_threshold=10.0, return_threshold=10.0).detect(prices)
            >>> result.n_segments
            1
            >>> result.current_regime.value
            'sideways_low_vol'

        """
        if not isinstance(prices, pd.Series):
            prices = pd.Series(prices)
        if len(prices) < 2:
            return RegimeResult()

        returns = prices.pct_change(fill_method=None).dropna()
        if len(returns) < 1 or returns.isna().all():
            return RegimeResult()

        rolling_vol = returns.rolling(self.window).std() * np.sqrt(self.periods_per_year)
        rolling_mean = returns.rolling(self.window).mean() * self.periods_per_year

        vol_threshold = self.vol_threshold
        if vol_threshold is None or vol_threshold <= 0:
            vol_threshold = float(rolling_vol.mean())

        ret_threshold = self.return_threshold
        if ret_threshold is None or ret_threshold <= 0:
            ret_threshold = float(rolling_mean.mean()) if not np.isnan(rolling_mean.mean()) else 0.0

        segments = self._build_segments(
            prices, returns, rolling_vol, rolling_mean, vol_threshold, ret_threshold
        )

        regimes = [s.regime for s in segments]
        current = segments[-1].regime if segments else Regime.UNKNOWN
        total_vol = float(rolling_vol.iloc[-1]) if not np.isnan(rolling_vol.iloc[-1]) else 0.0
        total_ret = float((prices.iloc[-1] / prices.iloc[0] - 1) * 100)

        return RegimeResult(
            segments=segments,
            regimes=regimes,
            n_segments=len(segments),
            current_regime=current,
            total_volatility=total_vol,
            total_return_pct=total_ret,
        )

    def _build_segments(
        self,
        prices: pd.Series,
        returns: pd.Series,
        rolling_vol: pd.Series,
        rolling_mean: pd.Series,
        vol_threshold: float,
        ret_threshold: float,
    ) -> list[RegimeSegment]:
        """Build regime segments from rolling statistics and thresholds.

        First labels every bar with a :class:`Regime` (or ``None`` for bars
        where the rolling statistics are non-finite), then merges consecutive
        identical labels into :class:`RegimeSegment` objects.

        Args:
            prices: Full price series indexed by time.
            returns: Daily returns derived from ``prices``.
            rolling_vol: Rolling annualized volatility series.
            rolling_mean: Rolling annualized mean return series.
            vol_threshold: Volatility threshold separating low/high vol.
            ret_threshold: Return threshold separating sideways/trending.

        Returns:
            Ordered list of :class:`RegimeSegment` objects.

        """
        labels = self._label_series(rolling_vol, rolling_mean, vol_threshold, ret_threshold)
        return self._merge_segments(labels, prices, returns, rolling_vol)

    def _label_series(
        self,
        rolling_vol: pd.Series,
        rolling_mean: pd.Series,
        vol_threshold: float,
        ret_threshold: float,
    ) -> list[Regime | None]:
        """Classify each bar into a :class:`Regime` label.

        For every position in the rolling statistics, the volatility and mean
        return are compared against the configured thresholds to derive a
        direction (bull/bear/sideways) and a volatility level (high/low).
        Bars whose rolling statistics are non-finite are labeled ``None`` so
        they are skipped during segment merging.

        Args:
            rolling_vol: Rolling annualized volatility series.
            rolling_mean: Rolling annualized mean return series.
            vol_threshold: Volatility threshold separating low/high vol.
            ret_threshold: Return threshold separating sideways/trending.

        Returns:
            Ordered list of :class:`Regime` labels (or ``None`` for bars that
            could not be classified), one entry per bar in the rolling series.

        """
        labels: list[Regime | None] = []
        for i in range(len(rolling_vol)):
            vol = rolling_vol.iloc[i]
            mean = rolling_mean.iloc[i]
            if np.isnan(vol) or np.isnan(mean):
                labels.append(None)
                continue
            high_vol = vol > vol_threshold
            if mean > ret_threshold:
                regime: Regime = Regime.BULL_HIGH_VOL if high_vol else Regime.BULL_LOW_VOL
            elif mean < -ret_threshold:
                regime = Regime.BEAR_HIGH_VOL if high_vol else Regime.BEAR_LOW_VOL
            else:
                regime = Regime.SIDEWAYS_HIGH_VOL if high_vol else Regime.SIDEWAYS_LOW_VOL
            labels.append(regime)
        return labels

    def _merge_segments(
        self,
        labels: list[Regime | None],
        prices: pd.Series,
        returns: pd.Series,
        rolling_vol: pd.Series,
    ) -> list[RegimeSegment]:
        """Merge consecutive identical labels into :class:`RegimeSegment` objects.

        Runs of ``None`` labels are skipped, so a segment only spans bars that
        received a concrete :class:`Regime`. Each maximal run of the same
        label becomes a single segment; the segment's start/end positions and
        volatility/return statistics are computed by :meth:`_make_segment`.

        Args:
            labels: Ordered per-bar labels (or ``None``) from
                :meth:`_label_series`.
            prices: Full price series indexed by time.
            returns: Daily returns derived from ``prices``.
            rolling_vol: Rolling annualized volatility series.

        Returns:
            Ordered list of :class:`RegimeSegment` objects.

        """
        segments: list[RegimeSegment] = []
        current: Regime | None = None
        start_idx = 0
        for i, label in enumerate(labels):
            if label is None:
                continue
            if current is None:
                current = label
                start_idx = i
            elif label != current:
                segments.append(
                    self._make_segment(current, start_idx, i, prices, returns, rolling_vol)
                )
                current = label
                start_idx = i
        if current is not None:
            segments.append(
                self._make_segment(current, start_idx, len(labels), prices, returns, rolling_vol)
            )
        return segments

    def _make_segment(
        self,
        regime: Regime,
        start_idx: int,
        end_idx: int,
        prices: pd.Series,
        returns: pd.Series,
        rolling_vol: pd.Series,
    ) -> RegimeSegment:
        """Build a single :class:`RegimeSegment` from a label range.

        Labels are indexed into the rolling-statistics series, which corresponds
        to ``returns.index`` (``pct_change`` drops the first bar of ``prices``,
        and ``dropna`` compacts non-finite returns). A segment spanning labels
        ``[start_idx, end_idx)`` therefore covers price bars
        ``returns.index[start_idx] .. returns.index[end_idx - 1]``. The segment's
        start/end timestamps, mean volatility, and percentage return are derived
        from those bars; a single-bar segment reports that bar's own
        close-to-close return.

        Args:
            regime: The :class:`Regime` label assigned to the segment.
            start_idx: Inclusive start index of the label range.
            end_idx: Exclusive end index of the label range.
            prices: Full price series indexed by time.
            returns: Daily returns derived from ``prices``.
            rolling_vol: Rolling annualized volatility series.

        Returns:
            A :class:`RegimeSegment` describing the labeled span.

        """
        # Label i is the regime of price bar returns.index[i] (pct_change drops
        # the first bar of the input series, and dropna() compacts the result).
        # A segment spanning labels [start_idx, end_idx) therefore covers price
        # bars returns.index[start_idx] .. returns.index[end_idx - 1].
        price_start_ts = returns.index[start_idx]
        price_end_ts = returns.index[end_idx - 1]
        seg_vol = rolling_vol.iloc[start_idx:end_idx]
        if end_idx > start_idx + 1:
            ret_pct = float((prices.loc[price_end_ts] / prices.loc[price_start_ts] - 1) * 100)
        elif end_idx > start_idx:
            # Single labeled bar: start and end coincide, so "end price relative to
            # start price" is 0.0 and uninformative. Report that bar's own
            # close-to-close return vs its predecessor price bar instead.
            start_pos = cast(int, prices.index.get_loc(price_start_ts))
            if start_pos > 0:
                pred_ts = prices.index[start_pos - 1]
                ret_pct = float((prices.loc[price_start_ts] / prices.loc[pred_ts] - 1) * 100)
            else:
                ret_pct = 0.0
        else:
            ret_pct = 0.0
        vol = float(seg_vol.mean()) if len(seg_vol) > 0 and not np.isnan(seg_vol.mean()) else 0.0
        return RegimeSegment(
            regime=regime,
            start=price_start_ts,
            end=price_end_ts,
            start_index=start_idx,
            end_index=end_idx,
            volatility=vol,
            return_pct=ret_pct,
        )


def detect_regimes(
    prices: pd.Series | Sequence[float],
    window: int = 20,
    vol_threshold: float = 0.0,
    return_threshold: float = 0.0,
    periods_per_year: int = 252,
) -> RegimeResult:
    """Detect market regimes over a price series using default thresholds.

    Convenience wrapper around :class:`RegimeDetector` that constructs a
    detector with the given parameters and runs :meth:`RegimeDetector.detect`.

    Args:
        prices: Price or equity curve series indexed by time. Any
            non-Series input is converted to a ``pd.Series``.
        window: Number of trailing returns used for the rolling
            statistics (default 20).
        vol_threshold: Annualized volatility threshold separating low and
            high volatility. A non-positive value triggers automatic
            derivation from the mean rolling volatility.
        return_threshold: Annualized return threshold separating sideways
            from trending markets. A non-positive value triggers automatic
            derivation from the mean rolling return.
        periods_per_year: Trading periods per year used to annualize
            volatility and return (default 252 for daily data).

    Returns:
        A :class:`RegimeResult` containing the labeled segments and summary
        statistics.

    Examples:
        >>> import pandas as pd
        >>> from quant_trading.regime.detector import detect_regimes
        >>> prices = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0], index=pd.date_range("2024-01-01", periods=6, freq="D"))
        >>> result = detect_regimes(prices, window=2, vol_threshold=10.0, return_threshold=10.0)
        >>> result.n_segments
        1
        >>> result.current_regime.value
        'sideways_low_vol'

    """
    detector = RegimeDetector(
        window=window,
        vol_threshold=vol_threshold,
        return_threshold=return_threshold,
        periods_per_year=periods_per_year,
    )
    return detector.detect(prices)


__all__ = [
    "Regime",
    "RegimeDetector",
    "RegimeResult",
    "RegimeSegment",
    "detect_regimes",
]
