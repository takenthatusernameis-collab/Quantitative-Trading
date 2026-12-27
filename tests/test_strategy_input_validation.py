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
