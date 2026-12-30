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
"""

import inspect
from typing import cast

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
            RSIStrategy(period=cast(int, np.float64(float("nan"))))
        with pytest.raises(ValueError, match="invalid period"):
            RSIStrategy(period=cast(int, np.int64(0)))


# ---------------------------------------------------------------------------
# Documented bounds table (completion of item (a)).
#
# Encodes the per-strategy documented contract independently of the
# implementation:
#   * window/period parameters must be positive (<= 0 raises ValueError)
#   * threshold parameters must fall within their documented ranges
#   * ordered parameter pairs must respect their documented ordering
# Each case asserts ValueError at construction and that ``set_parameter``
# rolls both the attribute and the ``parameters`` dict back unchanged.
# ---------------------------------------------------------------------------

_STRATEGIES = list_strategies()


def _period_bound_cases() -> list[tuple[str, type, str, int]]:
    """Every window/period parameter with values 0 and -1 (both invalid)."""
    cases: list[tuple[str, type, str, int]] = []
    for key, cls, param_name, _default in INIT_PARAM_CASES:
        if "period" in param_name:
            for invalid in (0, -1):
                cases.append((key, cls, param_name, invalid))
    return cases


PERIOD_BOUND_CASES = _period_bound_cases()


def _period_case_id(case: tuple[str, type, str, int]) -> str:
    key, _cls, param, invalid = case
    return f"{key}.{param}={invalid}"


# (registry key, parameter, invalid value, expected match fragment).
# Values are chosen outside each parameter's documented range.
DOCUMENTED_THRESHOLD_CASES: list[tuple[str, str, object, str]] = [
    # (0, 100) thresholds
    ("rsi", "oversold", 0, "invalid oversold"),
    ("rsi", "oversold", 100, "invalid oversold"),
    ("rsi", "overbought", 0, "invalid overbought"),
    ("rsi", "overbought", 100, "invalid overbought"),
    ("stoch", "oversold", 0, "invalid oversold"),
    ("stoch", "oversold", 100, "invalid oversold"),
    ("stoch", "overbought", 0, "invalid overbought"),
    ("stoch", "overbought", 100, "invalid overbought"),
    ("stochrsi", "oversold", 0, "invalid oversold"),
    ("stochrsi", "oversold", 100, "invalid oversold"),
    ("stochrsi", "overbought", 0, "invalid overbought"),
    ("stochrsi", "overbought", 100, "invalid overbought"),
    ("connors_rsi", "oversold", 0, "invalid oversold"),
    ("connors_rsi", "oversold", 100, "invalid oversold"),
    ("connors_rsi", "overbought", 0, "invalid overbought"),
    ("connors_rsi", "overbought", 100, "invalid overbought"),
    # [0, 1] thresholds
    ("bbpct", "oversold", -0.1, "invalid oversold"),
    ("bbpct", "oversold", 1.1, "invalid oversold"),
    ("bbpct", "overbought", -0.1, "invalid overbought"),
    ("bbpct", "overbought", 1.1, "invalid overbought"),
    # (-100, 0) thresholds
    ("williamsr", "overbought", -100.0, "invalid overbought"),
    ("williamsr", "overbought", 0.0, "invalid overbought"),
    ("williamsr", "oversold", -100.0, "invalid oversold"),
    ("williamsr", "oversold", 0.0, "invalid oversold"),
    # threshold ranges
    ("chop", "low_threshold", -1.0, "invalid low_threshold"),
    ("chop", "high_threshold", 101.0, "invalid high_threshold"),
    ("bbw", "low_threshold", -1.0, "invalid low_threshold"),
    ("bbw", "high_threshold", 0.0, "invalid high_threshold"),
    ("ker", "entry_threshold", 0.0, "invalid entry_threshold"),
    ("ker", "entry_threshold", 1.5, "invalid entry_threshold"),
    ("ker", "exit_threshold", 0.0, "invalid exit_threshold"),
    ("ker", "exit_threshold", 1.5, "invalid exit_threshold"),
    ("momentum", "threshold", -1.0, "invalid threshold"),
    ("adx", "threshold", 0.0, "invalid threshold"),
    ("adx", "threshold", 100.0, "invalid threshold"),
    ("cci", "threshold", 0.0, "invalid threshold"),
    ("cci", "threshold", -1.0, "invalid threshold"),
]


def _threshold_case_id(case: tuple[str, str, object, str]) -> str:
    key, param, invalid, _match = case
    return f"{key}.{param}={invalid}"


# (registry key, constructor kwargs, expected match fragment).
DOCUMENTED_ORDERING_CONSTRUCTION_CASES: list[tuple[str, dict[str, object], str]] = [
    # fast < slow
    ("ma", {"fast_period": 30, "slow_period": 10}, "invalid fast_period"),
    ("vwma", {"fast_period": 30, "slow_period": 10}, "invalid fast_period"),
    ("ema", {"fast_period": 30, "slow_period": 10}, "invalid fast_period"),
    ("macd", {"fast_period": 30, "slow_period": 10}, "invalid fast_period"),
    ("macd_hist", {"fast_period": 30, "slow_period": 10}, "invalid fast_period"),
    ("vol", {"fast_period": 13, "slow_period": 5}, "invalid fast_period"),
    ("vpt", {"fast_period": 13, "slow_period": 5}, "invalid fast_period"),
    ("klinger", {"fast_period": 200, "slow_period": 55}, "invalid fast_period"),
    ("cho", {"fast_period": 10, "slow_period": 3}, "invalid fast_period"),
    ("ppo", {"fast_period": 30, "slow_period": 10}, "invalid fast_period"),
    ("pvo", {"fast_period": 30, "slow_period": 10}, "invalid fast_period"),
    ("ao", {"short_period": 34, "long_period": 5}, "invalid short_period"),
    # increasing triple
    (
        "ultimate_oscillator",
        {"short_period": 14, "medium_period": 7, "long_period": 28},
        "invalid periods",
    ),
    # oversold < overbought
    ("rsi", {"oversold": 75, "overbought": 70}, "invalid oversold"),
    ("bbpct", {"oversold": 0.5, "overbought": 0.5}, "invalid oversold"),
    ("stoch", {"oversold": 80, "overbought": 20}, "invalid oversold"),
    ("stochrsi", {"oversold": 80, "overbought": 20}, "invalid oversold"),
    ("connors_rsi", {"oversold": 80, "overbought": 20}, "invalid oversold"),
    ("williamsr", {"oversold": -20, "overbought": -80}, "invalid oversold"),
    # step <= max_step / fast <= slow / low < high / exit < entry
    ("sar", {"step": 0.3, "max_step": 0.2}, "invalid step"),
    ("kama", {"fast_period": 30, "slow_period": 2}, "invalid fast_period"),
    ("chop", {"low_threshold": 70, "high_threshold": 60}, "invalid low_threshold"),
    ("bbw", {"low_threshold": 0.2, "high_threshold": 0.1}, "invalid low_threshold"),
    ("ker", {"entry_threshold": 0.2, "exit_threshold": 0.5}, "invalid exit_threshold"),
]


def _ordering_construction_case_id(case: tuple[str, dict[str, object], str]) -> str:
    key, _kwargs, _match = case
    return f"{key}.ordering_constructor"


# (registry key, parameter to set, invalid value, valid base kwargs, match).
DOCUMENTED_ORDERING_SETPARAM_CASES: list[tuple[str, str, object, dict[str, object], str]] = [
    # fast < slow
    ("ma", "fast_period", 20, {"fast_period": 5, "slow_period": 20}, "invalid fast_period"),
    ("vwma", "fast_period", 30, {"fast_period": 10, "slow_period": 30}, "invalid fast_period"),
    ("ema", "fast_period", 26, {"fast_period": 12, "slow_period": 26}, "invalid fast_period"),
    ("macd", "fast_period", 26, {"fast_period": 12, "slow_period": 26}, "invalid fast_period"),
    ("macd_hist", "fast_period", 26, {"fast_period": 12, "slow_period": 26}, "invalid fast_period"),
    ("vol", "fast_period", 13, {"fast_period": 5, "slow_period": 13}, "invalid fast_period"),
    ("vpt", "fast_period", 13, {"fast_period": 5, "slow_period": 13}, "invalid fast_period"),
    ("klinger", "fast_period", 200, {"fast_period": 55, "slow_period": 200}, "invalid fast_period"),
    ("cho", "fast_period", 10, {"fast_period": 3, "slow_period": 10}, "invalid fast_period"),
    ("ppo", "fast_period", 26, {"fast_period": 12, "slow_period": 26}, "invalid fast_period"),
    ("pvo", "fast_period", 26, {"fast_period": 12, "slow_period": 26}, "invalid fast_period"),
    ("ao", "short_period", 34, {"short_period": 5, "long_period": 34}, "invalid short_period"),
    # increasing triple
    (
        "ultimate_oscillator",
        "medium_period",
        7,
        {"short_period": 7, "medium_period": 14, "long_period": 28},
        "invalid periods",
    ),
    # oversold < overbought
    ("rsi", "oversold", 70, {}, "invalid oversold"),
    ("bbpct", "oversold", 0.8, {}, "invalid oversold"),
    ("stoch", "oversold", 80, {}, "invalid oversold"),
    ("stochrsi", "oversold", 80, {}, "invalid oversold"),
    ("connors_rsi", "oversold", 80, {}, "invalid oversold"),
    ("williamsr", "oversold", -20.0, {}, "invalid oversold"),
    # step <= max_step / fast <= slow / low < high / exit < entry
    ("sar", "step", 0.3, {"step": 0.02, "max_step": 0.2}, "invalid step"),
    ("kama", "fast_period", 40, {"fast_period": 2, "slow_period": 30}, "invalid fast_period"),
    ("chop", "low_threshold", 61.8, {}, "invalid low_threshold"),
    ("bbw", "low_threshold", 0.15, {}, "invalid low_threshold"),
    (
        "ker",
        "exit_threshold",
        0.3,
        {"entry_threshold": 0.3, "exit_threshold": 0.15},
        "invalid exit_threshold",
    ),
]


def _ordering_setparam_case_id(case: tuple[str, str, object, dict[str, object], str]) -> str:
    key, param, invalid, _base, _match = case
    return f"{key}.{param}={invalid}_setparam"


def _cls_for(key: str) -> type:
    try:
        return _STRATEGIES[key]
    except KeyError as exc:
        raise KeyError(f"registry key {key!r} is not registered") from exc


class TestStrategyPeriodBounds:
    """window/period parameters must be positive (<= 0 raises ValueError)."""

    @pytest.mark.parametrize("case", PERIOD_BOUND_CASES, ids=_period_case_id)
    def test_period_nonpositive_construction_raises(self, case: tuple[str, type, str, int]) -> None:
        _key, cls, param, invalid = case
        with pytest.raises(ValueError, match=f"invalid {param}"):
            cls(**{param: invalid})

    @pytest.mark.parametrize("case", PERIOD_BOUND_CASES, ids=_period_case_id)
    def test_period_nonpositive_set_parameter_rolls_back(
        self, case: tuple[str, type, str, int]
    ) -> None:
        _key, cls, param, invalid = case
        strategy = cls()
        old_attr = getattr(strategy, param)
        old_param = strategy.parameters[param]
        with pytest.raises(ValueError, match=f"invalid {param}"):
            strategy.set_parameter(param, invalid)
        assert getattr(strategy, param) == old_attr
        assert strategy.parameters[param] == old_param


class TestStrategyThresholdBounds:
    """threshold parameters outside their documented ranges raise ValueError."""

    @pytest.mark.parametrize("case", DOCUMENTED_THRESHOLD_CASES, ids=_threshold_case_id)
    def test_threshold_out_of_range_construction_raises(
        self, case: tuple[str, str, object, str]
    ) -> None:
        key, param, invalid, match = case
        with pytest.raises(ValueError, match=match):
            _cls_for(key)(**{param: invalid})

    @pytest.mark.parametrize("case", DOCUMENTED_THRESHOLD_CASES, ids=_threshold_case_id)
    def test_threshold_out_of_range_set_parameter_rolls_back(
        self, case: tuple[str, str, object, str]
    ) -> None:
        key, param, invalid, match = case
        cls = _cls_for(key)
        strategy = cls()
        old_attr = getattr(strategy, param)
        old_param = strategy.parameters[param]
        with pytest.raises(ValueError, match=match):
            strategy.set_parameter(param, invalid)
        assert getattr(strategy, param) == old_attr
        assert strategy.parameters[param] == old_param


class TestStrategyOrderingConstraints:
    """documented parameter ordering constraints raise ValueError."""

    @pytest.mark.parametrize(
        "case", DOCUMENTED_ORDERING_CONSTRUCTION_CASES, ids=_ordering_construction_case_id
    )
    def test_ordering_violation_construction_raises(
        self, case: tuple[str, dict[str, object], str]
    ) -> None:
        key, kwargs, match = case
        with pytest.raises(ValueError, match=match):
            _cls_for(key)(**kwargs)

    @pytest.mark.parametrize(
        "case", DOCUMENTED_ORDERING_SETPARAM_CASES, ids=_ordering_setparam_case_id
    )
    def test_ordering_violation_set_parameter_rolls_back(
        self, case: tuple[str, str, object, dict[str, object], str]
    ) -> None:
        key, param, invalid, base_kwargs, match = case
        cls = _cls_for(key)
        strategy = cls(**base_kwargs)
        old_attr = getattr(strategy, param)
        old_param = strategy.parameters[param]
        with pytest.raises(ValueError, match=match):
            strategy.set_parameter(param, invalid)
        assert getattr(strategy, param) == old_attr
        assert strategy.parameters[param] == old_param


# ---------------------------------------------------------------------------
# Positive-value parameter bounds (completion of item (a)).
#
# The remaining numeric constructor params that must be strictly positive but
# are neither window/period nor ordering/threshold parameters: std_dev,
# multiplier, atr_multiplier, num_std, percentage, step and max_step. Both 0
# and -1 are invalid and must raise ValueError at construction and roll back
# set_parameter unchanged.
# ---------------------------------------------------------------------------

POSITIVE_BOUND_PARAMS = {
    "std_dev",
    "multiplier",
    "atr_multiplier",
    "num_std",
    "percentage",
    "step",
    "max_step",
}


def _positive_bound_cases() -> list[tuple[str, type, str, int]]:
    """Every strategy's strictly positive param with values 0 and -1."""
    cases: list[tuple[str, type, str, int]] = []
    for key, cls, param_name, _default in INIT_PARAM_CASES:
        if param_name in POSITIVE_BOUND_PARAMS:
            for invalid in (0, -1):
                cases.append((key, cls, param_name, invalid))
    return cases


POSITIVE_BOUND_CASES = _positive_bound_cases()


def _positive_case_id(case: tuple[str, type, str, int]) -> str:
    key, _cls, param, invalid = case
    return f"{key}.{param}={invalid}"


class TestStrategyPositiveBounds:
    """strictly positive params reject 0/-1 at construction and on rollback."""

    @pytest.mark.parametrize("case", POSITIVE_BOUND_CASES, ids=_positive_case_id)
    def test_positive_param_nonpositive_construction_raises(
        self, case: tuple[str, type, str, int]
    ) -> None:
        _key, cls, param, invalid = case
        with pytest.raises(ValueError, match=f"invalid {param}"):
            cls(**{param: invalid})

    @pytest.mark.parametrize("case", POSITIVE_BOUND_CASES, ids=_positive_case_id)
    def test_positive_param_nonpositive_set_parameter_rolls_back(
        self, case: tuple[str, type, str, int]
    ) -> None:
        _key, cls, param, invalid = case
        strategy = cls()
        old_attr = getattr(strategy, param)
        old_param = strategy.parameters[param]
        with pytest.raises(ValueError, match=f"invalid {param}"):
            strategy.set_parameter(param, invalid)
        assert getattr(strategy, param) == old_attr
        assert strategy.parameters[param] == old_param
