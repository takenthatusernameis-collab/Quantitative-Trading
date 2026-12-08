"""Example script demonstrating mean-variance portfolio optimization.

This example shows how to use the MeanVarianceOptimizer to find optimal
portfolio weights that balance expected return against risk (variance).

It runs offline with synthetic expected returns and covariance matrices,
producing deterministic output on every run.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from quant_trading.portfolio.mean_variance import (
    MeanVarianceOptimizer,
    MeanVarianceResult,
    optimize_mean_variance,
)


def _print_result(title: str, result: MeanVarianceResult) -> None:
    print(f"\n{'=' * 60}")
    print(title)
    print("=" * 60)
    print(f"Success:      {result.success}")
    print(f"Message:      {result.message}")
    print(f"Expected Ret: {result.expected_return:.4%}")
    print(f"Expected Vol: {result.expected_volatility:.4%}")
    print(f"Expected Var: {result.expected_variance:.6f}")
    print("\nOptimal Weights:")
    for symbol, weight in sorted(result.weights.items()):
        print(f"  {symbol:<8} {weight:>8.2%}")
    print(f"\nSum of weights: {sum(result.weights.values()):.6f}")


def main() -> None:
    # Example 1: Basic mean-variance optimization with 3 assets
    print("Example 1: Basic 3-asset portfolio")
    print("-" * 60)

    expected_returns = {
        "AAPL": 0.10,  # 10% expected annual return
        "MSFT": 0.12,  # 12% expected annual return
        "GOOGL": 0.08,  # 8% expected annual return
    }

    covariance = {
        "AAPL": {"AAPL": 0.04, "MSFT": 0.01, "GOOGL": 0.005},
        "MSFT": {"AAPL": 0.01, "MSFT": 0.05, "GOOGL": 0.008},
        "GOOGL": {"AAPL": 0.005, "MSFT": 0.008, "GOOGL": 0.03},
    }

    # Using the convenience function
    result = optimize_mean_variance(expected_returns, covariance, risk_aversion=1.0)
    _print_result("Long-only, risk_aversion=1.0", result)

    # Example 2: Different risk aversion levels
    print("\n\nExample 2: Varying risk aversion")
    print("-" * 60)

    for risk_aversion in [0.5, 1.0, 2.0, 5.0, 10.0]:
        result = optimize_mean_variance(expected_returns, covariance, risk_aversion=risk_aversion)
        print(
            f"  risk_aversion={risk_aversion:4.1f} -> "
            f"ret={result.expected_return:.4%}, "
            f"vol={result.expected_volatility:.4%}, "
            f"weights={dict(sorted(result.weights.items()))}"
        )

    # Example 3: Target return constraint
    print("\n\nExample 3: Target return constraint")
    print("-" * 60)

    result = optimize_mean_variance(
        expected_returns, covariance, target_return=0.10, long_only=True
    )
    _print_result("Target return >= 10%", result)

    # Example 4: Allowing short selling
    print("\n\nExample 4: Long-short portfolio (short selling allowed)")
    print("-" * 60)

    result = optimize_mean_variance(
        expected_returns, covariance, long_only=False, risk_aversion=1.0
    )
    _print_result("Long-short, risk_aversion=1.0", result)

    # Example 5: 5-asset portfolio
    print("\n\nExample 5: 5-asset portfolio")
    print("-" * 60)

    expected_returns_5 = {
        "AAPL": 0.10,
        "MSFT": 0.12,
        "GOOGL": 0.08,
        "AMZN": 0.11,
        "META": 0.09,
    }

    # Create a realistic covariance matrix
    n = len(expected_returns_5)
    symbols_5 = list(expected_returns_5.keys())
    np.random.seed(42)
    # Generate random positive definite covariance matrix
    A = np.random.randn(n, n)
    cov_matrix = A @ A.T * 0.01  # Scale to realistic variance levels
    np.fill_diagonal(cov_matrix, np.diag(cov_matrix) * 2)  # Increase diagonal

    covariance_5 = {
        row: {col: float(cov_matrix[i, j]) for j, col in enumerate(symbols_5)}
        for i, row in enumerate(symbols_5)
    }

    result = optimize_mean_variance(expected_returns_5, covariance_5, risk_aversion=1.0)
    _print_result("5-asset portfolio", result)

    # Example 6: Single asset (edge case)
    print("\n\nExample 6: Single asset (edge case)")
    print("-" * 60)

    result = optimize_mean_variance({"AAPL": 0.10}, {"AAPL": {"AAPL": 0.04}}, risk_aversion=1.0)
    _print_result("Single asset", result)

    # Example 7: Using the class directly for more control
    print("\n\nExample 7: Using MeanVarianceOptimizer class directly")
    print("-" * 60)

    optimizer = MeanVarianceOptimizer(
        expected_returns,
        covariance,
        risk_aversion=2.0,
        long_only=True,
        target_return=None,
    )

    # Access internal matrices
    symbols, mu, sigma = optimizer._matrices()
    print(f"Symbols: {symbols}")
    print(f"Expected returns vector: {mu}")
    print(f"Covariance matrix:\n{sigma}")

    # Evaluate objective at equal weights
    equal_weights = np.full(len(symbols), 1.0 / len(symbols))
    obj_val = optimizer._objective(equal_weights, mu, sigma)
    print(f"Objective at equal weights: {obj_val:.6f}")

    result = optimizer.optimize()
    _print_result("Class-based optimization", result)

    print("\n\nAll examples completed successfully!")


if __name__ == "__main__":
    main()
