"""Numpy-scalar acceptance tests for framework validators.

The framework validators that previously accepted only ``(int, float)`` now
accept any ``numbers.Real`` (so numpy scalars such as ``np.int64``,
``np.int32``, ``np.uint64``, ``np.float64`` and ``np.float32`` are accepted),
while ``bool``/``np.bool_``, strings, ``None`` and fractional values keep
their existing rejections. Integer-typed validators coerce integer-valued
inputs (including integral numpy scalars) to ``int``; float-typed validators
return a ``float``.
"""

import numpy as np
import pytest

from quant_trading.backtest.analysis import _finite as _backtest_analysis_fin
from quant_trading.backtest.engine import BacktestConfig
from quant_trading.backtest.metrics import _finite as _backtest_metrics_fin
from quant_trading.backtest.report import _finite as _backtest_report_fin
from quant_trading.backtest.trade_analysis import _finite as _backtest_trade_analysis_fin
from quant_trading.config.settings import BacktestConfig as ConfigBacktestConfig
from quant_trading.config.settings import _finite as _config_settings_fin
from quant_trading.data.synthetic import _validate_synthetic_days, _validate_synthetic_seed
from quant_trading.monte_carlo.simulator import MonteCarloSimulator, _validate_percentile
from quant_trading.optimization.base import _finite as _optimization_fin
from quant_trading.optimization.base import _validate_non_negative_int
from quant_trading.optimization.sensitivity import _finite as _sensitivity_fin
from quant_trading.portfolio.rebalancer import _finite as _rebalancer_fin
from quant_trading.regime.detector import RegimeDetector
from quant_trading.risk.limits import PortfolioLimit, _finite, _validate_init_param
from quant_trading.risk.manager import _validate_confidence as _manager_confidence
from quant_trading.risk.manager import _validate_periods_per_year as _manager_periods_per_year
from quant_trading.risk.metrics import _validate_confidence as _metrics_confidence
from quant_trading.risk.metrics import _validate_periods_per_year as _metrics_periods_per_year
from quant_trading.risk.metrics import _validate_risk_free_rate as _metrics_risk_free_rate
from quant_trading.utils.formatting import _finite as _formatting_fin

PERIODS_PER_YEAR_FUNCS = (_manager_periods_per_year, _metrics_periods_per_year)
PERIODS_PER_YEAR_NUMPY_INT = (np.int64(252), np.int32(252), np.uint64(252))
PERIODS_PER_YEAR_NUMPY_FLOAT = (np.float64(252.0), np.float32(252.0), np.float16(252.0))
PERIODS_PER_YEAR_FRACTIONAL = (np.float64(252.5), np.float32(252.5))
PERIODS_PER_YEAR_INVALID = (np.bool_(True), True, "252", None)

FINITE_FUNCS = (
    _finite,
    _config_settings_fin,
    _formatting_fin,
    _optimization_fin,
    _sensitivity_fin,
    _rebalancer_fin,
    _backtest_analysis_fin,
    _backtest_metrics_fin,
    _backtest_report_fin,
    _backtest_trade_analysis_fin,
)


class TestPeriodsPerYearValidators:
    """``_validate_periods_per_year`` (manager and metrics copies)."""

    def test_accepts_numpy_int_scalars_and_coerces_to_int(self) -> None:
        """Numpy integer scalars are accepted and returned as ``int``."""
        for func in PERIODS_PER_YEAR_FUNCS:
            for value in PERIODS_PER_YEAR_NUMPY_INT:
                result = func(value)
                assert result == 252
                assert isinstance(result, int)

    def test_accepts_integral_numpy_floats_and_coerces_to_int(self) -> None:
        """Integral numpy floats are accepted and coerced to ``int``."""
        for func in PERIODS_PER_YEAR_FUNCS:
            for value in PERIODS_PER_YEAR_NUMPY_FLOAT:
                result = func(value)
                assert result == 252
                assert isinstance(result, int)

    def test_rejects_fractional_numpy_floats(self) -> None:
        """Fractional numpy floats keep the existing rejection."""
        for func in PERIODS_PER_YEAR_FUNCS:
            for value in PERIODS_PER_YEAR_FRACTIONAL:
                with pytest.raises(ValueError, match="must be an integer"):
                    func(value)

    def test_rejects_bool_str_and_none(self) -> None:
        """Python bool, strings and ``None`` keep their existing rejection."""
        for func in PERIODS_PER_YEAR_FUNCS:
            for value in PERIODS_PER_YEAR_INVALID:
                with pytest.raises(ValueError, match="must be at least 1"):
                    func(value)


class TestConfidenceValidators:
    """``_validate_confidence`` (metrics returns a float; manager rejects)."""

    def test_metrics_accepts_numpy_floats(self) -> None:
        """Numpy floats in (0, 1) are accepted and returned as ``float``."""
        for value in (np.float64(0.9), np.float32(0.9), np.float16(0.9)):
            result = _metrics_confidence(value)
            assert isinstance(result, float)
            assert result == pytest.approx(float(value))

    def test_metrics_rejects_invalid(self) -> None:
        """Bool, out-of-range numbers, strings and ``None`` are rejected."""
        for value in (np.bool_(True), np.int64(1), 1.5, 1.0, 0.0, "x", None):
            with pytest.raises(ValueError, match="must be in the range"):
                _metrics_confidence(value)

    def test_manager_accepts_numpy_floats(self) -> None:
        """Numpy floats in (0, 1) pass the manager confidence check."""
        for value in (np.float64(0.9), np.float32(0.9), np.float16(0.9)):
            _manager_confidence(value)

    def test_manager_rejects_invalid(self) -> None:
        """Bool and out-of-range numbers are rejected by the manager check."""
        for value in (np.bool_(True), np.int64(1), 1.5, 1.0, 0.0):
            with pytest.raises(ValueError, match="must be in the range"):
                _manager_confidence(value)


class TestRiskFreeRateValidator:
    """``_validate_risk_free_rate`` returns a ``float``."""

    def test_accepts_numpy_scalars(self) -> None:
        """Numpy scalars are accepted and returned as ``float``."""
        for value in (np.float64(-0.01), np.float32(-0.01)):
            result = _metrics_risk_free_rate(value)
            assert isinstance(result, float)
            assert result == pytest.approx(-0.01)

    def test_rejects_invalid(self) -> None:
        """Bool, strings, ``None`` and non-finite values are rejected."""
        for value in (np.bool_(True), "x", None, float("nan"), float("inf")):
            with pytest.raises(ValueError, match="must be finite"):
                _metrics_risk_free_rate(value)


class TestNonNegativeIntValidator:
    """``_validate_non_negative_int`` must return a Python ``int``."""

    def test_accepts_numpy_int_scalars_and_coerces_to_int(self) -> None:
        """Numpy integer scalars are accepted and returned as ``int``."""
        for value in (np.int64(5), np.int32(5), np.uint64(5)):
            result = _validate_non_negative_int(value)
            assert result == 5
            assert isinstance(result, int)

    def test_rejects_non_integral_values_with_type_error(self) -> None:
        """Floats (even integral), bools, strings and ``None`` raise TypeError."""
        bad_values = (
            np.float64(5.0),
            np.float64(5.5),
            np.float32(5.0),
            np.bool_(True),
            True,
            "x",
            None,
        )
        for value in bad_values:
            with pytest.raises(TypeError, match="must be a non-negative integer"):
                _validate_non_negative_int(value)

    def test_rejects_negative_with_value_error(self) -> None:
        """Negative integers raise ValueError."""
        with pytest.raises(ValueError, match="must be a non-negative integer"):
            _validate_non_negative_int(-1)


class TestFiniteHelpers:
    """The shared ``_finite`` sanitize helpers accept numpy scalars."""

    def test_accepts_numpy_scalars_across_copies(self) -> None:
        """Every ``_finite`` copy converts numpy ints/floats to ``float``."""
        for func in FINITE_FUNCS:
            assert func(np.float64(1.5)) == 1.5
            assert func(np.float32(1.5)) == pytest.approx(1.5)
            assert func(np.float16(1.5)) == pytest.approx(1.5)
            assert func(np.int64(3)) == 3.0
            assert func(np.int32(2)) == 2.0

    def test_fallbacks_unchanged(self) -> None:
        """Strings, ``None`` and Python bools still fall back to ``default``."""
        for func in FINITE_FUNCS:
            assert func("x") == 0.0
            assert func(None) == 0.0
            assert func(True) == 0.0


class TestPercentileValidator:
    """``_validate_percentile`` accepts numpy floats."""

    def test_accepts_numpy_scalars(self) -> None:
        """Numpy floats are accepted and returned as ``float``."""
        for value in (np.float64(0.9), np.float32(0.9), np.float16(0.9)):
            result = _validate_percentile(value)
            assert isinstance(result, float)
            assert result == pytest.approx(float(value))

    def test_rejects_invalid(self) -> None:
        """Bool, strings and ``None`` are rejected."""
        for value in (np.bool_(True), "x", None):
            with pytest.raises(ValueError, match="must be in the range"):
                _validate_percentile(value)


class TestSyntheticValidators:
    """Synthetic day/seed validators accept numpy integer scalars."""

    def test_days_accepts_numpy_int(self) -> None:
        """Numpy integer scalars pass the day check."""
        _validate_synthetic_days(np.int64(10))

    def test_days_rejects_non_integral(self) -> None:
        """Floats (even integral), strings and ``None`` raise ValueError."""
        for value in (np.float64(10.0), np.float64(10.5), 10.5, "x", None):
            with pytest.raises(ValueError, match="must be an integer"):
                _validate_synthetic_days(value)

    def test_seed_accepts_numpy_int(self) -> None:
        """Numpy integer scalars in range pass the seed check."""
        _validate_synthetic_seed(np.int64(42))
        _validate_synthetic_seed(np.uint64(7))

    def test_seed_rejects_out_of_range(self) -> None:
        """Seeds outside [0, 2**32 - 1] raise ValueError."""
        with pytest.raises(ValueError, match="between 0 and 4294967295"):
            _validate_synthetic_seed(np.int64(2**32))


class TestPortfolioLimitMaxPositions:
    """``max_positions`` is an int-typed parameter and is coerced."""

    def test_numpy_int_is_coerced_to_int(self) -> None:
        limit = PortfolioLimit(max_positions=np.int64(5))
        assert limit.max_positions == 5
        assert isinstance(limit.max_positions, int)

    def test_integral_numpy_float_is_coerced_to_int(self) -> None:
        limit = PortfolioLimit(max_positions=np.float64(5.0))
        assert limit.max_positions == 5
        assert isinstance(limit.max_positions, int)

    def test_fractional_numpy_float_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="must be an integer"):
            PortfolioLimit(max_positions=np.float64(5.5))


class TestInitParamValidation:
    """``_validate_init_param`` accepts numpy ``Real`` values."""

    def test_accepts_numpy_real(self) -> None:
        """A numpy float passes the predicate check."""
        _validate_init_param(np.float64(0.5), "v", lambda v: True, "msg")

    def test_rejects_numpy_bool(self) -> None:
        """``np.bool_`` is rejected like ``bool``."""
        with pytest.raises(ValueError, match="invalid v: msg"):
            _validate_init_param(np.bool_(True), "v", lambda v: True, "msg")


class TestConfigConstructorNumpyScalars:
    """Config constructors coerce integer-typed numpy scalars to ``int``."""

    def test_backtest_config_periods_per_year_numpy_scalars(self) -> None:
        """``BacktestConfig`` accepts numpy ints and integral numpy floats."""
        cfg = BacktestConfig(periods_per_year=np.int64(252))
        assert cfg.periods_per_year == 252
        assert isinstance(cfg.periods_per_year, int)
        cfg = BacktestConfig(periods_per_year=np.float64(252.0))
        assert cfg.periods_per_year == 252
        assert isinstance(cfg.periods_per_year, int)
        with pytest.raises(ValueError, match="must be an integer"):
            BacktestConfig(periods_per_year=np.float64(252.5))

    def test_config_backtest_config_periods_per_year_numpy_scalars(self) -> None:
        """The config.settings BacktestConfig behaves the same."""
        cfg = ConfigBacktestConfig(periods_per_year=np.int64(252))
        assert cfg.periods_per_year == 252
        assert isinstance(cfg.periods_per_year, int)
        with pytest.raises(ValueError, match="must be an integer"):
            ConfigBacktestConfig(periods_per_year=np.float64(252.5))

    def test_regime_detector_periods_per_year_numpy_scalars(self) -> None:
        """``RegimeDetector`` accepts numpy ints and integral numpy floats."""
        detector = RegimeDetector(periods_per_year=np.int64(252))
        assert detector.periods_per_year == 252
        assert isinstance(detector.periods_per_year, int)
        detector = RegimeDetector(periods_per_year=np.float64(252.0))
        assert isinstance(detector.periods_per_year, int)
        with pytest.raises(ValueError, match="must be an integer"):
            RegimeDetector(periods_per_year=np.float64(252.5))

    def test_monte_carlo_simulator_numpy_int_params(self) -> None:
        """``MonteCarloSimulator`` coerces integer-typed numpy params to ``int``."""
        sim = MonteCarloSimulator(n_simulations=np.int64(100), periods_per_year=np.int64(252))
        assert sim.n_simulations == 100
        assert isinstance(sim.n_simulations, int)
        assert sim.periods_per_year == 252
        assert isinstance(sim.periods_per_year, int)
        sim = MonteCarloSimulator(n_simulations=np.float64(50.0))
        assert sim.n_simulations == 50
        assert isinstance(sim.n_simulations, int)
        with pytest.raises(ValueError, match="must be an integer"):
            MonteCarloSimulator(n_simulations=np.float64(50.5))
