"""Tests for the mean-variance portfolio optimizer."""

from unittest.mock import patch

import pytest

from quant_trading.portfolio.mean_variance import (
    SCIPY_AVAILABLE,
    MeanVarianceOptimizer,
    MeanVarianceResult,
    optimize_mean_variance,
)

# ``optimize()`` raises ImportError without SciPy (see
# ``test_optimize_raises_without_scipy``, which deliberately stays unguarded
# so the no-SciPy path keeps coverage in core-only environments).
requires_scipy = pytest.mark.skipif(
    not SCIPY_AVAILABLE, reason="MeanVarianceOptimizer.optimize requires SciPy"
)

EXPECTED_RETURNS = {"AAPL": 0.10, "MSFT": 0.12, "GOOGL": 0.08}

COVARIANCE = {
    "AAPL": {"AAPL": 0.04, "MSFT": 0.01, "GOOGL": 0.005},
    "MSFT": {"AAPL": 0.01, "MSFT": 0.05, "GOOGL": 0.008},
    "GOOGL": {"AAPL": 0.005, "MSFT": 0.008, "GOOGL": 0.03},
}


class TestMeanVarianceOptimizerConstruction:
    """Tests for MeanVarianceOptimizer construction and validation."""

    def test_constructor_stores_inputs(self) -> None:
        optimizer = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE)
        assert optimizer.expected_returns == EXPECTED_RETURNS
        assert optimizer.risk_aversion == 1.0
        assert optimizer.long_only is True
        assert optimizer.target_return is None

    def test_constructor_custom_parameters(self) -> None:
        optimizer = MeanVarianceOptimizer(
            EXPECTED_RETURNS,
            COVARIANCE,
            risk_aversion=2.5,
            long_only=False,
            target_return=0.10,
        )
        assert optimizer.risk_aversion == 2.5
        assert optimizer.long_only is False
        assert optimizer.target_return == 0.10

    def test_empty_expected_returns_raises(self) -> None:
        with pytest.raises(ValueError, match="expected_returns must not be empty"):
            MeanVarianceOptimizer({}, COVARIANCE)

    def test_empty_covariance_raises(self) -> None:
        with pytest.raises(ValueError, match="covariance must not be empty"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, {})

    def test_negative_risk_aversion_raises(self) -> None:
        with pytest.raises(ValueError, match="risk_aversion must be non-negative"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, risk_aversion=-1.0)

    def test_bool_risk_aversion_raises(self) -> None:
        with pytest.raises(TypeError, match="risk_aversion must be a number"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, risk_aversion=True)

    def test_bool_target_return_raises(self) -> None:
        with pytest.raises(ValueError, match="target_return must be a number"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, target_return=True)

    @pytest.mark.parametrize("value", ["no", 1, 0, None])
    def test_non_bool_long_only_raises(self, value: object) -> None:
        with pytest.raises(TypeError, match="long_only must be a bool"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, long_only=value)  # type: ignore[arg-type]

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_risk_aversion_raises(self, value: float) -> None:
        with pytest.raises(ValueError, match="risk_aversion must be finite"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, risk_aversion=value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_target_return_raises(self, value: float) -> None:
        with pytest.raises(ValueError, match="target_return must be finite"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, target_return=value)

    def test_bool_expected_return_raises(self) -> None:
        with pytest.raises(TypeError, match="expected_returns\\[.AAPL.\\] must be a number"):
            MeanVarianceOptimizer({"AAPL": True, "MSFT": 0.08}, COVARIANCE)  # type: ignore[dict-item]

    def test_non_numeric_expected_return_raises(self) -> None:
        with pytest.raises(TypeError, match="expected_returns\\[.AAPL.\\] must be a number"):
            MeanVarianceOptimizer({"AAPL": "0.10", "MSFT": 0.08}, COVARIANCE)  # type: ignore[dict-item]

    def test_non_finite_expected_return_raises(self) -> None:
        with pytest.raises(ValueError, match="expected_returns\\[.AAPL.\\] must be finite"):
            MeanVarianceOptimizer({"AAPL": float("inf"), "MSFT": 0.08}, COVARIANCE)

    def test_bool_covariance_value_raises(self) -> None:
        covariance_with_bool = {
            "AAPL": {"AAPL": True, "MSFT": 0.01},  # type: ignore[dict-item]
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
        }
        with pytest.raises(TypeError, match="covariance\\[.AAPL.\\]\\[.AAPL.\\] must be a number"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, covariance_with_bool)  # type: ignore[arg-type]

    def test_non_numeric_covariance_value_raises(self) -> None:
        covariance_with_string = {
            "AAPL": {"AAPL": "0.04", "MSFT": 0.01},  # type: ignore[dict-item]
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
        }
        with pytest.raises(TypeError, match="covariance\\[.AAPL.\\]\\[.AAPL.\\] must be a number"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, covariance_with_string)  # type: ignore[arg-type]

    def test_non_finite_covariance_value_raises(self) -> None:
        covariance_with_nan = {
            "AAPL": {"AAPL": float("nan"), "MSFT": 0.01},
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
        }
        with pytest.raises(ValueError, match="covariance\\[.AAPL.\\]\\[.AAPL.\\] must be finite"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, covariance_with_nan)  # type: ignore[arg-type]

    def test_non_mapping_expected_returns_raises(self) -> None:
        with pytest.raises(TypeError, match="expected_returns must be a mapping"):
            MeanVarianceOptimizer(["AAPL", "MSFT"], COVARIANCE)  # type: ignore[arg-type]

    def test_non_mapping_covariance_raises(self) -> None:
        with pytest.raises(TypeError, match="covariance must be a mapping"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, "x")  # type: ignore[arg-type]

    def test_non_mapping_covariance_row_raises(self) -> None:
        covariance_with_non_mapping_row: dict[str, object] = {
            "AAPL": "not a dict",  # type: ignore[dict-item]
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
        }
        with pytest.raises(TypeError, match="covariance\\[.AAPL.\\] must be a mapping"):
            MeanVarianceOptimizer(EXPECTED_RETURNS, covariance_with_non_mapping_row)  # type: ignore[arg-type]


class TestMeanVarianceResultFromDict:
    """Tests for MeanVarianceResult.from_dict validation."""

    @staticmethod
    def _payload(**overrides: object) -> dict:
        data: dict[str, object] = {
            "weights": {"AAPL": 0.6, "MSFT": 0.4},
            "expected_return": 0.108,
            "expected_variance": 0.02,
            "expected_volatility": 0.1414,
            "success": True,
            "message": "ok",
        }
        data.update(overrides)
        return data

    def test_round_trip_and_int_numbers_accepted(self) -> None:
        result = MeanVarianceResult.from_dict(
            self._payload(weights={"AAPL": 1}, expected_return=1, extra="ignored")
        )
        assert result.weights == {"AAPL": 1.0}
        assert result.expected_return == 1.0
        assert result.success is True
        assert result.message == "ok"

    def test_missing_keys_fall_back_to_defaults(self) -> None:
        result = MeanVarianceResult.from_dict({})
        assert result == MeanVarianceResult(
            weights={},
            expected_return=0.0,
            expected_variance=0.0,
            expected_volatility=0.0,
            success=False,
            message="",
        )

    @pytest.mark.parametrize(
        "field", ["expected_return", "expected_variance", "expected_volatility"]
    )
    @pytest.mark.parametrize("value", [True, False, "0.1", None])
    def test_non_numeric_fields_raise_type_error(self, field: str, value: object) -> None:
        with pytest.raises(TypeError, match=f"{field} must be a number"):
            MeanVarianceResult.from_dict(self._payload(**{field: value}))

    @pytest.mark.parametrize(
        "field", ["expected_return", "expected_variance", "expected_volatility"]
    )
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_fields_raise_value_error(self, field: str, value: float) -> None:
        with pytest.raises(ValueError, match=f"{field} must be finite"):
            MeanVarianceResult.from_dict(self._payload(**{field: value}))

    @pytest.mark.parametrize("value", [True, "0.6", None])
    def test_non_numeric_weight_raises_type_error(self, value: object) -> None:
        with pytest.raises(TypeError, match=r"weights\[.AAPL.\] must be a number"):
            MeanVarianceResult.from_dict(self._payload(weights={"AAPL": value}))

    def test_non_finite_weight_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match=r"weights\[.AAPL.\] must be finite"):
            MeanVarianceResult.from_dict(self._payload(weights={"AAPL": float("inf")}))

    def test_non_mapping_weights_raises_type_error(self) -> None:
        with pytest.raises(TypeError, match="weights must be a mapping"):
            MeanVarianceResult.from_dict(self._payload(weights="AAPL"))

    def test_non_str_weight_key_raises_type_error(self) -> None:
        with pytest.raises(TypeError, match="weights keys must be str"):
            MeanVarianceResult.from_dict(self._payload(weights={1: 0.5}))

    @pytest.mark.parametrize("value", ["no", 1, 0, None])
    def test_non_bool_success_raises_type_error(self, value: object) -> None:
        with pytest.raises(TypeError, match="success must be a bool"):
            MeanVarianceResult.from_dict(self._payload(success=value))

    @pytest.mark.parametrize("value", [123, None, True])
    def test_non_str_message_raises_type_error(self, value: object) -> None:
        with pytest.raises(TypeError, match="message must be a str"):
            MeanVarianceResult.from_dict(self._payload(message=value))

    def test_non_mapping_data_raises_type_error(self) -> None:
        with pytest.raises(TypeError, match="data must be a mapping"):
            MeanVarianceResult.from_dict("not a dict")  # type: ignore[arg-type]


class TestMeanVarianceOptimize:
    """Tests for MeanVarianceOptimizer.optimize."""

    @requires_scipy
    def test_optimize_weights_sum_to_one(self) -> None:
        result = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE).optimize()
        assert isinstance(result, MeanVarianceResult)
        assert abs(sum(result.weights.values()) - 1.0) < 1e-6
        assert set(result.weights.keys()) == set(EXPECTED_RETURNS.keys())

    @requires_scipy
    def test_long_only_weights_non_negative(self) -> None:
        result = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, long_only=True).optimize()
        assert all(weight >= -1e-9 for weight in result.weights.values())

    @requires_scipy
    def test_optimize_returns_computed_metrics(self) -> None:
        result = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE).optimize()
        assert result.success is True
        assert result.expected_volatility >= 0.0
        assert abs(result.expected_variance - result.expected_volatility**2) < 1e-6

    @requires_scipy
    def test_target_return_respected(self) -> None:
        result = MeanVarianceOptimizer(
            EXPECTED_RETURNS, COVARIANCE, target_return=0.09, long_only=True
        ).optimize()
        assert result.success is True
        assert result.expected_return >= 0.09 - 1e-6
        assert abs(sum(result.weights.values()) - 1.0) < 1e-6

    @requires_scipy
    def test_single_asset_weight_is_one(self) -> None:
        result = MeanVarianceOptimizer({"AAPL": 0.10}, {"AAPL": {"AAPL": 0.04}}).optimize()
        assert result.weights == {"AAPL": 1.0}
        assert result.expected_return == 0.10

    @requires_scipy
    def test_short_selling_allowed(self) -> None:
        result = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE, long_only=False).optimize()
        assert result.success is True
        assert abs(sum(result.weights.values()) - 1.0) < 1e-6

    @requires_scipy
    def test_convenience_wrapper_matches_optimizer(self) -> None:
        direct = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE).optimize()
        wrapper = optimize_mean_variance(EXPECTED_RETURNS, COVARIANCE)
        assert direct.weights == pytest.approx(wrapper.weights, abs=1e-6)
        assert direct.expected_return == pytest.approx(wrapper.expected_return, abs=1e-6)

    def test_optimize_raises_without_scipy(self) -> None:
        optimizer = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE)
        with (
            patch.multiple(
                "quant_trading.portfolio.mean_variance",
                SCIPY_AVAILABLE=False,
                minimize=None,
            ),
            pytest.raises(ImportError, match="requires SciPy"),
        ):
            optimizer.optimize()

    @requires_scipy
    def test_optimize_ignores_extra_symbols_in_covariance(self) -> None:
        covariance_with_extra = {
            "AAPL": {"AAPL": 0.04, "MSFT": 0.01, "GOOGL": 0.005, "EXTRA": 0.001},
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05, "GOOGL": 0.008, "EXTRA": 0.002},
            "GOOGL": {"AAPL": 0.005, "MSFT": 0.008, "GOOGL": 0.03, "EXTRA": 0.003},
            "EXTRA": {"AAPL": 0.001, "MSFT": 0.002, "GOOGL": 0.003, "EXTRA": 0.01},
        }
        result = MeanVarianceOptimizer(EXPECTED_RETURNS, covariance_with_extra).optimize()
        assert result.success is True
        assert set(result.weights.keys()) == set(EXPECTED_RETURNS.keys())
        assert abs(sum(result.weights.values()) - 1.0) < 1e-6

    @requires_scipy
    def test_optimize_ignores_extra_symbols_in_covariance_rows(self) -> None:
        covariance_with_extra_cols = {
            "AAPL": {"AAPL": 0.04, "MSFT": 0.01, "GOOGL": 0.005, "EXTRA_COL": 0.001},
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05, "GOOGL": 0.008},
            "GOOGL": {"AAPL": 0.005, "MSFT": 0.008, "GOOGL": 0.03},
        }
        result = MeanVarianceOptimizer(EXPECTED_RETURNS, covariance_with_extra_cols).optimize()
        assert result.success is True
        assert set(result.weights.keys()) == set(EXPECTED_RETURNS.keys())
        assert abs(sum(result.weights.values()) - 1.0) < 1e-6

    @requires_scipy
    def test_optimize_failure_raises_runtime_error(self) -> None:
        import numpy as np

        def failing_minimize(*args, **kwargs):
            class MockResult:
                success = False
                message = "Optimization failed to converge"
                x = np.array([0.5, 0.5])

            return MockResult()

        optimizer = MeanVarianceOptimizer(EXPECTED_RETURNS, COVARIANCE)
        with (
            patch("quant_trading.portfolio.mean_variance.minimize", failing_minimize),
            pytest.raises(RuntimeError, match="failed to converge"),
        ):
            optimizer.optimize()
