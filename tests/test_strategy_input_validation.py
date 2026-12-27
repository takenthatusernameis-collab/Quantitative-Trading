"""Parametrized input-validation contract tests for all built-in strategies.

Covers the contract from HANDOFF_NEXT_AGENT.md item (a): direct strategy
construction and ``set_parameter`` must reject invalid values with
``ValueError`` and leave state unchanged.

For every registered strategy, every numeric ``__init__`` parameter (excluding
``self``, ``name``, boolean flags, optional ``None``-able params, and
``**kwargs``) is probed with values that are invalid for any numeric parameter
(``None``, ``NaN``, ``inf``, ``-inf``, ``True``). Each must raise ``ValueError``
at construction. The same values passed to ``set_parameter`` must raise
``ValueError`` and leave both the instance attribute and the ``parameters``
dict unchanged.

A second table (``TestDocumentedBounds``) covers each strategy's documented
numeric bounds and ordering constraints, asserting rejection at construction
and through ``set_parameter`` with rollback.
"""

import inspect

import numpy as np
import pytest

from quant_trading.strategies.base import Strategy
from quant_trading.strategies.examples import (
    MovingAverageCrossover,
    RSIStrategy,
)
from quant_trading.strategies.factory import list_strategies

# Values that are invalid for any numeric parameter under both
# _validate_init_param and _validate_int_init_param.
INVALID_NUMERIC_VALUES = [None, float("nan"), float("inf"), float("-inf"), True]


def _init_param_cases() -> list[tuple[str, type, str, object]]:
    """Collect (registry key, class, param name, default) for numeric init params.

    Skips ``self``, ``name``, ``**kwargs``, boolean-flag parameters (their
    defaults are ``bool`` so True/False are valid), date/optional parameters
    (``anchor_date`` accepts None; ``exit_period`` accepts None), and
    non-numeric parameters.
    """
    cases: list[tuple[str, type, str, object]] = []
    boolish_params = {"use_middle_cross", "use_zero_line", "use_midline"}
    noneable_params = {"anchor_date", "exit_period"}
    for key, cls in sorted(list_strategies().items()):
        sig = inspect.signature(cls.__init__)
        for param_name, param in sig.parameters.items():
            if param_name in ("self", "name") or param.kind is param.VAR_KEYWORD:
                continue
            if param_name in boolish_params or param_name in noneable_params:
                continue
            default = param.default
            # Only numeric parameters (int/float defaults) are probed.
            if isinstance(default, bool) or not isinstance(default, (int, float)):
                continue
            cases.append((key, cls, param_name, default))
    return cases


INIT_PARAM_CASES = _init_param_cases()


def _case_id(case: tuple[str, type, str, object]) -> str:
    key, _cls, param_name, _default = case
    return f"{key}.{param_name}"


class TestStrategyConstructionInputValidation:
    """Direct construction with invalid numeric values raises ValueError."""

    def test_cases_cover_every_registered_strategy_with_numeric_params(self) -> None:
        keys = {key for key, _cls, _param, _default in INIT_PARAM_CASES}
        # Strategies without numeric init params beyond name: vwap,
        # anchored_vwap (date param).
        assert keys == set(list_strategies()) - {"vwap", "anchored_vwap"}

    @pytest.mark.parametrize("case", INIT_PARAM_CASES, ids=_case_id)
    @pytest.mark.parametrize("invalid", INVALID_NUMERIC_VALUES, ids=str)
    def test_invalid_init_value_raises_value_error(
        self, case: tuple[str, type, str, object], invalid: object
    ) -> None:
        _key, cls, param_name, _default = case
        kwargs: dict[str, object] = {param_name: invalid}
        with pytest.raises(ValueError, match=f"invalid {param_name}"):
            cls(**kwargs)

    @pytest.mark.parametrize("case", INIT_PARAM_CASES, ids=_case_id)
    def test_valid_default_construction_succeeds(self, case: tuple[str, type, str, object]) -> None:
        _key, cls, _param_name, _default = case
        strategy = cls()
        assert isinstance(strategy, Strategy)


class TestStrategySetParameterValidation:
    """set_parameter rejects invalid numeric values and leaves state unchanged."""

    @pytest.mark.parametrize("case", INIT_PARAM_CASES, ids=_case_id)
    @pytest.mark.parametrize("invalid", INVALID_NUMERIC_VALUES, ids=str)
    def test_set_parameter_invalid_raises_and_rolls_back(
        self, case: tuple[str, type, str, object], invalid: object
    ) -> None:
        _key, cls, param_name, _default = case
        strategy = cls()
        old_attr = getattr(strategy, param_name)
        old_param = strategy.parameters[param_name]
        with pytest.raises(ValueError, match=f"invalid {param_name}"):
            strategy.set_parameter(param_name, invalid)
        assert getattr(strategy, param_name) == old_attr
        assert strategy.parameters[param_name] == old_param

    @pytest.mark.parametrize("case", INIT_PARAM_CASES, ids=_case_id)
    def test_set_parameter_valid_succeeds(self, case: tuple[str, type, str, object]) -> None:
        _key, cls, param_name, _default = case
        strategy = cls()
        strategy.set_parameter(param_name, _default)
        assert getattr(strategy, param_name) == _default


class TestStrategyDirectConstructionContract:
    """The base Strategy contract: validate_parameters is the enforcement
    point; set_parameter rolls back on failure; construction rejects invalid
    values."""

    def test_set_parameter_rollback_leaves_state_unchanged(self) -> None:
        strategy = MovingAverageCrossover(fast_period=5, slow_period=20)
        old_fast, old_slow = strategy.fast_period, strategy.slow_period
        old_params = dict(strategy.parameters)
        with pytest.raises(ValueError, match="invalid fast_period"):
            strategy.set_parameter("fast_period", 0)
        assert strategy.fast_period == old_fast
        assert strategy.slow_period == old_slow
        assert strategy.parameters == old_params

    def test_construction_invalid_raises_value_error(self) -> None:
        """Cross-strategy checks that invalid constructor values raise."""
        with pytest.raises(ValueError, match="invalid fast_period"):
            MovingAverageCrossover(fast_period=0, slow_period=20)
        with pytest.raises(ValueError, match="invalid slow_period"):
            MovingAverageCrossover(fast_period=5, slow_period=0)
        with pytest.raises(ValueError, match="invalid fast_period"):
            MovingAverageCrossover(fast_period=30, slow_period=10)
        with pytest.raises(ValueError, match="invalid oversold"):
            RSIStrategy(period=14, oversold=0)
        with pytest.raises(ValueError, match="invalid overbought"):
            RSIStrategy(period=14, overbought=101)
        with pytest.raises(ValueError, match="invalid oversold"):
            RSIStrategy(period=14, oversold=75, overbought=70)

    def test_numpy_scalar_invalid_rejected(self) -> None:
        with pytest.raises(ValueError, match="invalid period"):
            RSIStrategy(period=np.float64(float("nan")))
        with pytest.raises(ValueError, match="invalid period"):
            RSIStrategy(period=np.int64(0))


# ---------------------------------------------------------------------------
# Documented bounds
#
# The tables below encode the constraints enforced by each strategy's
# ``validate_parameters`` (see quant_trading/strategies/examples.py). A bound
# row is ``(key, parameter, invalid_values, message_fragment)``; the invalid
# values are those outside the documented predicate (for example ``0``/``-1``
# for a strictly positive window, or ``0``/``100``/``101`` for an exclusive
# ``(0, 100)`` threshold). An ordering row is
# ``(key, parameter, value, message_fragment)`` for a cross-parameter rule such
# as ``fast_period < slow_period`` or ``oversold < overbought``. Every row is
# checked both at construction and through ``set_parameter``, including rollback
# of the attribute and the ``parameters`` dict.
# ---------------------------------------------------------------------------

_BOUND_ROWS: tuple[tuple[str, str, tuple[object, ...], str], ...] = (
    ("adl", "signal_period", (-1, 0), "invalid signal_period"),
    ("adx", "period", (-1, 0), "invalid period"),
    ("adx", "threshold", (-1, 0, 100, 101), "invalid threshold"),
    ("ao", "long_period", (-1, 0), "invalid long_period"),
    ("ao", "short_period", (-1, 0), "invalid short_period"),
    ("aroon", "period", (-1, 0), "invalid period"),
    ("atr", "atr_multiplier", (-1, 0), "invalid atr_multiplier"),
    ("atr", "period", (-1, 0), "invalid period"),
    ("bb", "period", (-1, 0), "invalid period"),
    ("bb", "std_dev", (-1, 0), "invalid std_dev"),
    ("bbpct", "overbought", (-0.1, 1.1), "invalid overbought"),
    ("bbpct", "oversold", (-0.1, 1.1), "invalid oversold"),
    ("bbpct", "period", (-1, 0), "invalid period"),
    ("bbpct", "std_dev", (-1, 0), "invalid std_dev"),
    ("bbw", "high_threshold", (-1, 0), "invalid high_threshold"),
    ("bbw", "low_threshold", (-1,), "invalid low_threshold"),
    ("bbw", "period", (-1, 0), "invalid period"),
    ("bbw", "std_dev", (-1, 0), "invalid std_dev"),
    ("cci", "period", (-1, 0), "invalid period"),
    ("cci", "threshold", (-1, 0), "invalid threshold"),
    ("chande_kroll", "atr_period", (-1, 0), "invalid atr_period"),
    ("chande_kroll", "multiplier", (-1, 0), "invalid multiplier"),
    ("chande_kroll", "period", (-1, 0), "invalid period"),
    ("chande_kroll", "smooth_period", (-1, 0), "invalid smooth_period"),
    ("cho", "fast_period", (-1, 0), "invalid fast_period"),
    ("cho", "slow_period", (-1, 0), "invalid slow_period"),
    ("chop", "high_threshold", (101,), "invalid high_threshold"),
    ("chop", "low_threshold", (-1,), "invalid low_threshold"),
    ("chop", "period", (-1, 0), "invalid period"),
    ("cmf", "period", (-1, 0), "invalid period"),
    ("cmo", "period", (-1, 0), "invalid period"),
    ("connors_rsi", "overbought", (-1, 0, 100, 101), "invalid overbought"),
    ("connors_rsi", "oversold", (-1, 0, 100, 101), "invalid oversold"),
    ("connors_rsi", "rank_period", (-1, 0), "invalid rank_period"),
    ("connors_rsi", "rsi_period", (-1, 0), "invalid rsi_period"),
    ("connors_rsi", "streak_period", (-1, 0), "invalid streak_period"),
    ("coppock", "long_period", (-1, 0), "invalid long_period"),
    ("coppock", "short_period", (-1, 0), "invalid short_period"),
    ("coppock", "wma_period", (-1, 0), "invalid wma_period"),
    ("cvi", "change_period", (-1, 0), "invalid change_period"),
    ("cvi", "period", (-1, 0), "invalid period"),
    ("donchian", "exit_period", (-1, 0), "invalid exit_period"),
    ("donchian", "period", (-1, 0), "invalid period"),
    ("dpo", "period", (-1, 0), "invalid period"),
    ("elder_ray", "period", (-1, 0), "invalid period"),
    ("ema", "fast_period", (-1, 0), "invalid fast_period"),
    ("ema", "slow_period", (-1, 0), "invalid slow_period"),
    ("eom", "period", (-1, 0), "invalid period"),
    ("fisher", "period", (-1, 0), "invalid period"),
    ("force_index", "period", (-1, 0), "invalid period"),
    ("hma", "period", (0, 1), "invalid period"),
    ("ichimoku", "kijun_period", (-1, 0), "invalid kijun_period"),
    ("ichimoku", "senkou_b_period", (-1, 0), "invalid senkou_b_period"),
    ("ichimoku", "tenkan_period", (-1, 0), "invalid tenkan_period"),
    ("kama", "fast_period", (-1, 0), "invalid fast_period"),
    ("kama", "period", (-1, 0), "invalid period"),
    ("kama", "slow_period", (-1, 0), "invalid slow_period"),
    ("keltner", "atr_period", (-1, 0), "invalid atr_period"),
    ("keltner", "ema_period", (-1, 0), "invalid ema_period"),
    ("keltner", "multiplier", (-1, 0), "invalid multiplier"),
    ("ker", "entry_threshold", (-1, 0, 1.1), "invalid entry_threshold"),
    ("ker", "exit_threshold", (-1, 0, 1.1), "invalid exit_threshold"),
    ("ker", "period", (-1, 0), "invalid period"),
    ("klinger", "fast_period", (-1, 0), "invalid fast_period"),
    ("klinger", "slow_period", (-1, 0), "invalid slow_period"),
    ("kst", "signal_period", (-1, 0), "invalid signal_period"),
    ("lrc", "num_std", (-1, 0), "invalid num_std"),
    ("lrc", "period", (-1, 0), "invalid period"),
    ("ma", "fast_period", (-1, 0), "invalid fast_period"),
    ("ma", "slow_period", (-1, 0), "invalid slow_period"),
    ("ma_envelope", "percentage", (-1, 0), "invalid percentage"),
    ("ma_envelope", "period", (-1, 0), "invalid period"),
    ("macd", "fast_period", (-1, 0), "invalid fast_period"),
    ("macd", "signal_period", (-1, 0), "invalid signal_period"),
    ("macd", "slow_period", (-1, 0), "invalid slow_period"),
    ("macd_hist", "fast_period", (-1, 0), "invalid fast_period"),
    ("macd_hist", "signal_period", (-1, 0), "invalid signal_period"),
    ("macd_hist", "slow_period", (-1, 0), "invalid slow_period"),
    ("mfi", "period", (-1, 0), "invalid period"),
    ("momentum", "period", (-1, 0), "invalid period"),
    ("momentum", "threshold", (-1,), "invalid threshold"),
    ("nvi", "period", (-1, 0), "invalid period"),
    ("obv", "signal_period", (-1, 0), "invalid signal_period"),
    ("ppo", "fast_period", (-1, 0), "invalid fast_period"),
    ("ppo", "signal_period", (-1, 0), "invalid signal_period"),
    ("ppo", "slow_period", (-1, 0), "invalid slow_period"),
    ("pvi", "period", (-1, 0), "invalid period"),
    ("pvo", "fast_period", (-1, 0), "invalid fast_period"),
    ("pvo", "signal_period", (-1, 0), "invalid signal_period"),
    ("pvo", "slow_period", (-1, 0), "invalid slow_period"),
    ("roc", "period", (-1, 0), "invalid period"),
    ("rsi", "overbought", (-1, 0, 100, 101), "invalid overbought"),
    ("rsi", "oversold", (-1, 0, 100, 101), "invalid oversold"),
    ("rsi", "period", (-1, 0), "invalid period"),
    ("rvi", "period", (-1, 0), "invalid period"),
    ("sar", "max_step", (-1, 0), "invalid max_step"),
    ("sar", "step", (-1, 0), "invalid step"),
    ("smi", "k_period", (-1, 0), "invalid k_period"),
    ("smi", "signal_period", (-1, 0), "invalid signal_period"),
    ("stoch", "d_period", (-1, 0), "invalid d_period"),
    ("stoch", "k_period", (-1, 0), "invalid k_period"),
    ("stoch", "overbought", (-1, 0, 100, 101), "invalid overbought"),
    ("stoch", "oversold", (-1, 0, 100, 101), "invalid oversold"),
    ("stochrsi", "d_period", (-1, 0), "invalid d_period"),
    ("stochrsi", "k_period", (-1, 0), "invalid k_period"),
    ("stochrsi", "overbought", (-1, 0, 100, 101), "invalid overbought"),
    ("stochrsi", "oversold", (-1, 0, 100, 101), "invalid oversold"),
    ("stochrsi", "rsi_period", (-1, 0), "invalid rsi_period"),
    ("stochrsi", "stoch_period", (-1, 0), "invalid stoch_period"),
    ("supertrend", "multiplier", (-1, 0), "invalid multiplier"),
    ("supertrend", "period", (-1, 0), "invalid period"),
    ("trix", "period", (-1, 0), "invalid period"),
    ("tsi", "long_period", (-1, 0), "invalid long_period"),
    ("tsi", "short_period", (-1, 0), "invalid short_period"),
    ("tsi", "signal_period", (-1, 0), "invalid signal_period"),
    ("ultimate_oscillator", "long_period", (-1, 0), "invalid long_period"),
    ("ultimate_oscillator", "medium_period", (-1, 0), "invalid medium_period"),
    ("ultimate_oscillator", "short_period", (-1, 0), "invalid short_period"),
    ("vol", "fast_period", (-1, 0), "invalid fast_period"),
    ("vol", "slow_period", (-1, 0), "invalid slow_period"),
    ("vortex", "period", (-1, 0), "invalid period"),
    ("vpt", "fast_period", (-1, 0), "invalid fast_period"),
    ("vpt", "slow_period", (-1, 0), "invalid slow_period"),
    ("vroc", "period", (-1, 0), "invalid period"),
    ("vwap_bands", "period", (-1, 0), "invalid period"),
    ("vwap_bands", "std_dev", (-1, 0), "invalid std_dev"),
    ("vwma", "fast_period", (-1, 0), "invalid fast_period"),
    ("vwma", "slow_period", (-1, 0), "invalid slow_period"),
    ("vwma_envelope", "percentage", (-1, 0), "invalid percentage"),
    ("vwma_envelope", "period", (-1, 0), "invalid period"),
    ("williamsr", "overbought", (-101, -100, 0, 1), "invalid overbought"),
    ("williamsr", "oversold", (-101, -100, 0, 1), "invalid oversold"),
    ("williamsr", "period", (-1, 0), "invalid period"),
)

_ORDERING_ROWS: tuple[tuple[str, str, object, str], ...] = (
    ("ao", "long_period", 1, "invalid short_period: the value must be less than long_period"),
    ("bbpct", "oversold", 0.9, "invalid oversold: the value must be below overbought"),
    (
        "bbw",
        "low_threshold",
        0.2,
        "invalid low_threshold: the value must be less than high_threshold",
    ),
    ("cho", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    (
        "chop",
        "low_threshold",
        70,
        "invalid low_threshold: the value must be less than high_threshold",
    ),
    ("connors_rsi", "oversold", 80, "invalid oversold: the value must be less than overbought"),
    ("ema", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    (
        "kama",
        "fast_period",
        40,
        "invalid fast_period: the value must be less than or equal to slow_period",
    ),
    (
        "ker",
        "exit_threshold",
        0.5,
        "invalid exit_threshold: the value must be less than entry_threshold",
    ),
    ("klinger", "fast_period", 250, "invalid fast_period: the value must be less than slow_period"),
    ("ma", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    ("macd", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    (
        "macd_hist",
        "fast_period",
        40,
        "invalid fast_period: the value must be less than slow_period",
    ),
    ("ppo", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    ("pvo", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    ("rsi", "oversold", 80, "invalid oversold: the value must be less than overbought"),
    ("sar", "step", 0.5, "invalid step: the value must be less than or equal to max_step"),
    ("stoch", "oversold", 80, "invalid oversold: the value must be less than overbought"),
    ("stochrsi", "oversold", 80, "invalid oversold: the value must be less than overbought"),
    (
        "ultimate_oscillator",
        "medium_period",
        100,
        "invalid periods: the value must be in increasing order",
    ),
    ("vol", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    ("vpt", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    ("vwma", "fast_period", 40, "invalid fast_period: the value must be less than slow_period"),
    ("williamsr", "oversold", -10, "invalid oversold: the value must be below overbought"),
)

DOCUMENTED_BOUND_CASES: tuple[tuple[str, str, object, str], ...] = tuple(
    (key, target, value, match) for key, target, values, match in _BOUND_ROWS for value in values
) + tuple((key, target, value, match) for key, target, value, match in _ORDERING_ROWS)


def _bound_case_id(case: tuple[str, str, object, str]) -> str:
    key, target, value, _match = case
    return f"{key}.{target}={value!r}"


def _strategy_class(key: str) -> type:
    return list_strategies()[key]


class TestDocumentedBounds:
    """Every documented numeric bound and ordering constraint is enforced."""

    def test_table_covers_every_numeric_parameter(self) -> None:
        expected: dict[str, set[str]] = {}
        for key, _cls, target, _default in INIT_PARAM_CASES:
            expected.setdefault(key, set()).add(target)
        actual: dict[str, set[str]] = {}
        for key, target, _value, _match in DOCUMENTED_BOUND_CASES:
            actual.setdefault(key, set()).add(target)
        missing = sorted(
            f"{key}.{name}"
            for key, targets in expected.items()
            for name in targets - actual.get(key, set())
        )
        assert missing == []

    @pytest.mark.parametrize("case", DOCUMENTED_BOUND_CASES, ids=_bound_case_id)
    def test_documented_bound_construction_rejects_invalid_value(
        self, case: tuple[str, str, object, str]
    ) -> None:
        key, target, value, match = case
        strategy_cls = _strategy_class(key)
        with pytest.raises(ValueError, match=match):
            strategy_cls(**{target: value})

    @pytest.mark.parametrize("case", DOCUMENTED_BOUND_CASES, ids=_bound_case_id)
    def test_documented_bound_set_parameter_rejects_and_rolls_back(
        self, case: tuple[str, str, object, str]
    ) -> None:
        key, target, value, match = case
        strategy = _strategy_class(key)()
        old_attr = getattr(strategy, target)
        old_param = strategy.parameters[target]
        with pytest.raises(ValueError, match=match):
            strategy.set_parameter(target, value)
        assert getattr(strategy, target) == old_attr
        assert strategy.parameters[target] == old_param
