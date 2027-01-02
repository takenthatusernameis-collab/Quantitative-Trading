"""Parameter sensitivity analysis for optimization results.

This module provides functions for analyzing how strategy performance
varies with different parameter values, including heatmaps for 2D
parameter interactions and line plots for 1D sensitivity analysis.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
import pandas as pd

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False


def _finite(value: Any, default: float = 0.0) -> float:
    """Convert a value to a finite float, falling back to ``default``.

    Non-numeric, non-finite (NaN/inf), and unconvertible values are replaced
    with ``default`` so a corrupted dictionary cannot poison a reconstructed
    object with NaN/inf. Bool values are rejected and replaced with ``default``.

    Args:
        value: The value to sanitize.
        default: The fallback value when ``value`` is not a finite number.

    Returns:
        A finite float.

    Examples:
        >>> from quant_trading.optimization.sensitivity import _finite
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


@dataclass
class SensitivityConfig:
    """Configuration for sensitivity analysis plots.

    Attributes:
        include_charts: Whether to generate matplotlib charts.
        dpi: DPI for chart images (must be a finite number of at least 1).
        colormap: Colormap for heatmaps (must be a non-empty string).
        figure_size: Figure size as (width, height) in inches (each element must
            be a positive finite integer).

    Raises:
        ValueError: If ``dpi`` is not a finite number of at least 1, if
            ``colormap`` is not a non-empty string, if ``figure_size`` is not a
            two-element sequence of positive finite integers, or if
            ``include_charts`` is not a bool.

    Examples:
        >>> from quant_trading.optimization.sensitivity import SensitivityConfig
        >>> cfg = SensitivityConfig(dpi=200, figure_size=(12, 8))
        >>> cfg.dpi, cfg.figure_size
        (200, (12, 8))
        >>> cfg.colormap
        'RdYlGn'

    """

    include_charts: bool = True
    dpi: int = 150
    colormap: str = "RdYlGn"
    figure_size: tuple[int, int] = (10, 6)

    def __post_init__(self) -> None:
        """Reject invalid sensitivity-config inputs at construction time.

        Invalid values are rejected when a config is built (directly, from a
        dictionary, or from YAML) instead of silently propagating to the
        matplotlib rendering layer, where they would produce opaque errors.

        Examples:
            >>> from quant_trading.optimization.sensitivity import SensitivityConfig
            >>> config = SensitivityConfig(dpi=200, figure_size=(12, 8))
            >>> config.dpi, config.figure_size
            (200, (12, 8))
            >>> SensitivityConfig(include_charts="yes")  # doctest: +ELLIPSIS
            Traceback (most recent call last):
                ...
            ValueError: invalid include_charts: the value must be a bool (got 'yes')
        """
        if not isinstance(self.include_charts, bool):
            raise ValueError(  # noqa: TRY004
                f"invalid include_charts: the value must be a bool "
                f"(got {self.include_charts!r})"
            )
        if (
            isinstance(self.dpi, bool)
            or not isinstance(self.dpi, numbers.Real)
            or not math.isfinite(self.dpi)
            or self.dpi < 1
        ):
            raise ValueError(
                f"invalid dpi: the value must be a finite number of at least 1 "
                f"(got {self.dpi!r})"
            )
        if not isinstance(self.colormap, str) or not self.colormap:
            raise ValueError(
                f"invalid colormap: the value must be a non-empty string "
                f"(got {self.colormap!r})"
            )
        if (
            not isinstance(self.figure_size, (list, tuple))
            or len(self.figure_size) != 2
            or any(
                isinstance(v, bool) or not isinstance(v, numbers.Integral) or v < 1
                for v in self.figure_size
            )
        ):
            raise ValueError(
                f"invalid figure_size: the value must be a two-element sequence "
                f"of positive finite integers (got {self.figure_size!r})"
            )
        self.figure_size = cast("tuple[int, int]", tuple(self.figure_size))

    def to_dict(self) -> dict[str, Any]:
        """Convert the config to a plain, JSON-safe dictionary.

        Returns:
            Dictionary with keys ``include_charts``, ``dpi``, ``colormap``,
            and ``figure_size``.

        Examples:
            >>> from quant_trading.optimization.sensitivity import SensitivityConfig
            >>> cfg = SensitivityConfig(dpi=200, figure_size=(12, 8))
            >>> d = cfg.to_dict()
            >>> d["dpi"], d["figure_size"]
            (200, [12, 8])

        """
        return {
            "include_charts": self.include_charts,
            "dpi": self.dpi,
            "colormap": self.colormap,
            "figure_size": list(self.figure_size),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SensitivityConfig:
        """Deserialize a :class:`SensitivityConfig` from a dictionary.

        Missing keys fall back to the class defaults. Extra keys are ignored.

        Invalid values are rejected by :meth:`__post_init__` (booleans,
        non-numeric and non-finite dpi, dpi below 1, empty or non-string
        colormap, and figure sizes that are not two-element sequences of
        positive finite integers), so dictionary construction is consistent with
        direct construction instead of silently collapsing bad input to the
        defaults.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`SensitivityConfig`.

        Raises:
            ValueError: If any value fails :meth:`__post_init__` validation.

        Examples:
            >>> from quant_trading.optimization.sensitivity import SensitivityConfig
            >>> restored = SensitivityConfig.from_dict({"dpi": 200, "figure_size": [12, 8]})
            >>> restored.dpi, restored.figure_size
            (200, (12, 8))
            >>> restored.colormap
            'RdYlGn'
        """
        known = {"include_charts", "dpi", "colormap", "figure_size"}
        init_kwargs = {name: value for name, value in data.items() if name in known}
        return cls(**init_kwargs)


def _check_matplotlib() -> None:
    """Raise ImportError if matplotlib is not available."""
    if not MATPLOTLIB_AVAILABLE:
        raise ImportError(
            "matplotlib is required for sensitivity analysis charts. "
            "Install with: pip install quant-trading[reporting]"
        )


def _fig_to_base64(fig: Any, dpi: int = 150) -> str:
    """Convert a matplotlib figure to a base64-encoded PNG string."""
    import base64
    import io

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=fig.get_facecolor(), bbox_inches="tight")
    buf.seek(0)
    img_base64 = base64.b64encode(buf.read()).decode("utf-8")
    plt.close(fig)
    return img_base64


def prepare_sensitivity_data(
    all_results: list[dict[str, Any]],
    param_names: list[str] | None = None,
    score_key: str = "score",
) -> pd.DataFrame:
    """Prepare a DataFrame from optimization results for sensitivity analysis.

    Args:
        all_results: List of result dicts from grid search (each with 'params' and score_key).
        param_names: List of parameter names to include. If None, all parameters found in results are used.
        score_key: Key in result dict to use as the score (default: 'score').

    Returns:
        DataFrame with columns for each parameter and the score.

    Raises:
        TypeError: If an entry in ``all_results`` is not a dict, or if a
            result's ``params`` is present but not a dict. Such a corrupted
            result (for example a non-dict ``params`` read back from a JSON
            cache) is reported as a clear ``TypeError`` instead of leaking an
            ``AttributeError`` from ``.items()``/``in`` on the wrong type.

    Examples:
        >>> from quant_trading.optimization.sensitivity import prepare_sensitivity_data
        >>> import pandas as pd
        >>> import numpy as np
        >>> # Empty results
        >>> df = prepare_sensitivity_data([])
        >>> df.empty
        True
        >>> # Normal results with params and score
        >>> results = [
        ...     {"params": {"fast": 5, "slow": 20}, "score": 1.5},
        ...     {"params": {"fast": 10, "slow": 30}, "score": 2.0},
        ... ]
        >>> df = prepare_sensitivity_data(results)
        >>> list(df.columns)
        ['score', 'fast', 'slow']
        >>> len(df)
        2
        >>> # Results without params (skipped)
        >>> results = [{"score": 1.0}, {"params": {"x": 1}, "score": 2.0}]
        >>> df = prepare_sensitivity_data(results)
        >>> len(df)
        1
        >>> # Non-dict result raises TypeError
        >>> try:
        ...     prepare_sensitivity_data(["not a dict"])
        ... except TypeError as e:
        ...     "each result must be a dict" in str(e)
        True
        >>> # Non-dict params raises TypeError
        >>> try:
        ...     prepare_sensitivity_data([{"params": "not a dict", "score": 1.0}])
        ... except TypeError as e:
        ...     "params must be a dict" in str(e)
        True
        >>> # param_names filters columns
        >>> results = [{"params": {"a": 1, "b": 2}, "score": 1.0}]
        >>> df = prepare_sensitivity_data(results, param_names=["a"])
        >>> list(df.columns)
        ['score', 'a']
        >>> # score_key can be customized
        >>> results = [{"params": {"x": 1}, "sharpe": 1.5}]
        >>> df = prepare_sensitivity_data(results, score_key="sharpe")
        >>> df["score"].iloc[0]
        np.float64(1.5)
    """
    if not all_results:
        return cast(pd.DataFrame, pd.DataFrame())

    rows: list[dict[str, Any]] = []
    for result in all_results:
        if not isinstance(result, dict):
            raise TypeError(f"each result must be a dict, got {type(result).__name__}")
        if "params" not in result:
            continue
        params = result["params"]
        if not isinstance(params, dict):
            raise TypeError(f"params must be a dict, got {type(params).__name__}")
        score = result.get(score_key, np.nan)
        row: dict[str, Any] = {"score": score}
        if param_names is None:
            for k, v in params.items():
                row[k] = v
        else:
            for k in param_names:
                row[k] = params.get(k, np.nan)
        rows.append(row)

    return cast(pd.DataFrame, pd.DataFrame(rows))


def create_2d_sensitivity_heatmap(
    df: pd.DataFrame,
    param_x: str,
    param_y: str,
    score_col: str = "score",
    config: SensitivityConfig | None = None,
) -> str:
    """Create a 2D sensitivity heatmap for two parameters.

    Args:
        df: DataFrame with parameter columns and score column.
        param_x: Parameter name for x-axis.
        param_y: Parameter name for y-axis.
        score_col: Column name for the score values.
        config: Optional SensitivityConfig for customization.

    Returns:
        Base64-encoded PNG string of the heatmap.

    Raises:
        ValueError: If required columns are missing or insufficient data.

    Examples:
        >>> try:
        ...     import matplotlib  # noqa
        ... except Exception:
        ...     import pytest
        ...     _ = pytest.importorskip("matplotlib")
        >>> import pandas as pd
        >>> import base64
        >>> df = pd.DataFrame({
        ...     "fast": [5, 5, 10, 10],
        ...     "slow": [20, 30, 20, 30],
        ...     "score": [1.0, 2.0, 3.0, 4.0],
        ... })
        >>> png = create_2d_sensitivity_heatmap(df, "fast", "slow")
        >>> isinstance(png, str)
        True
        >>> len(png) > 0
        True
        >>> len(base64.b64decode(png)) > 0
        True
        >>> create_2d_sensitivity_heatmap(df, "fast", "missing")  # doctest: +IGNORE_EXCEPTION_DETAIL
        Traceback (most recent call last):
        ...
        ValueError
    """
    _check_matplotlib()
    if config is None:
        config = SensitivityConfig()

    if param_x not in df.columns or param_y not in df.columns or score_col not in df.columns:
        raise ValueError(f"Required columns not found: {param_x}, {param_y}, {score_col}")

    # Pivot to create 2D grid
    pivot = df.pivot_table(index=param_y, columns=param_x, values=score_col, aggfunc="mean")
    pivot = pivot.sort_index(ascending=False)  # y-axis ascending from bottom

    fig, ax = plt.subplots(
        figsize=config.figure_size,
        dpi=config.dpi,
        facecolor="white",
        constrained_layout=True,
    )
    ax.set_facecolor("white")

    # Create heatmap
    im = ax.imshow(
        pivot.values,
        cmap=config.colormap,
        aspect="auto",
        origin="lower",
    )

    # Set ticks and labels
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels([str(c) for c in pivot.columns], rotation=45, ha="right")
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels([str(r) for r in pivot.index])

    # Add text annotations
    for i in range(len(pivot.index)):
        for j in range(len(pivot.columns)):
            val = pivot.iloc[i, j]
            if not pd.isna(val):
                value = cast(float, val)
                text_color = (
                    "white" if abs(value) > (np.nanmax(np.abs(pivot.values)) * 0.5) else "black"
                )
                ax.text(
                    j,
                    i,
                    f"{value:.3f}",
                    ha="center",
                    va="center",
                    color=text_color,
                    fontsize=8,
                    fontweight="bold",
                )

    ax.set_xlabel(param_x, fontsize=12)
    ax.set_ylabel(param_y, fontsize=12)
    ax.set_title(f"Sensitivity: {param_x} vs {param_y}", fontsize=14, fontweight="bold")

    # Colorbar
    cbar = fig.colorbar(im, ax=ax, shrink=0.8)
    cbar.set_label(score_col, fontsize=10)

    return _fig_to_base64(fig, config.dpi)


def create_1d_sensitivity_plot(
    df: pd.DataFrame,
    param: str,
    score_col: str = "score",
    config: SensitivityConfig | None = None,
) -> str:
    """Create a 1D sensitivity line plot for a single parameter.

    Shows the mean score for each parameter value, with error bars
    representing the standard deviation across other parameters.

    Args:
        df: DataFrame with parameter columns and score column.
        param: Parameter name for x-axis.
        score_col: Column name for the score values.
        config: Optional SensitivityConfig for customization.

    Returns:
        Base64-encoded PNG string of the line plot.

    Raises:
        ValueError: If required columns are missing or insufficient data.

    Examples:
        >>> try:
        ...     import matplotlib  # noqa
        ... except Exception:
        ...     import pytest
        ...     _ = pytest.importorskip("matplotlib")
        >>> import pandas as pd
        >>> import base64
        >>> df = pd.DataFrame({
        ...     "fast": [5, 5, 10, 10],
        ...     "score": [1.0, 2.0, 3.0, 4.0],
        ... })
        >>> png = create_1d_sensitivity_plot(df, "fast")
        >>> isinstance(png, str)
        True
        >>> len(png) > 0
        True
        >>> len(base64.b64decode(png)) > 0
        True
        >>> create_1d_sensitivity_plot(df, "missing")  # doctest: +IGNORE_EXCEPTION_DETAIL
        Traceback (most recent call last):
        ...
        ValueError
    """
    _check_matplotlib()
    if config is None:
        config = SensitivityConfig()

    if param not in df.columns or score_col not in df.columns:
        raise ValueError(f"Required columns not found: {param}, {score_col}")

    # Group by parameter value and compute statistics
    grouped = df.groupby(param)[score_col].agg(["mean", "std", "count"]).reset_index()
    grouped = grouped.sort_values(param)

    fig, ax = plt.subplots(
        figsize=config.figure_size,
        dpi=config.dpi,
        facecolor="white",
        constrained_layout=True,
    )
    ax.set_facecolor("white")

    x = np.asarray(grouped[param], dtype=float)
    y_mean = cast(np.ndarray, grouped["mean"].values)
    y_std = cast(np.ndarray, grouped["std"].values)

    ax.plot(x, y_mean, "o-", color="#1565c0", linewidth=2, markersize=6, label="Mean Score")
    ax.fill_between(
        x,
        y_mean - y_std,
        y_mean + y_std,
        color="#1565c0",
        alpha=0.2,
        label="±1 Std Dev",
    )

    ax.set_xlabel(param, fontsize=12)
    ax.set_ylabel(score_col, fontsize=12)
    ax.set_title(f"1D Sensitivity: {param}", fontsize=14, fontweight="bold")
    ax.grid(True, alpha=0.3)
    ax.legend()

    return _fig_to_base64(fig, config.dpi)


def create_parameter_interaction_heatmap(
    df: pd.DataFrame,
    param_names: list[str],
    score_col: str = "score",
    config: SensitivityConfig | None = None,
) -> str:
    """Create a heatmap showing all pairwise parameter interactions.

    Args:
        df: DataFrame with parameter columns and score column.
        param_names: List of parameter names to include.
        score_col: Column name for the score values.
        config: Optional SensitivityConfig for customization.

    Returns:
        Base64-encoded PNG string of the interaction heatmap.

    Raises:
        ValueError: If fewer than 2 parameters are provided, if a required
            column is missing, or if there is insufficient data.

    Examples:
        >>> try:
        ...     import matplotlib  # noqa
        ... except Exception:
        ...     import pytest
        ...     _ = pytest.importorskip("matplotlib")
        >>> import pandas as pd
        >>> import base64
        >>> df = pd.DataFrame({
        ...     "fast": [5, 5, 10, 10],
        ...     "slow": [20, 30, 20, 30],
        ...     "score": [1.0, 2.0, 3.0, 4.0],
        ... })
        >>> png = create_parameter_interaction_heatmap(df, ["fast", "slow"])
        >>> isinstance(png, str)
        True
        >>> len(png) > 0
        True
        >>> len(base64.b64decode(png)) > 0
        True
        >>> create_parameter_interaction_heatmap(df, ["fast"])  # doctest: +IGNORE_EXCEPTION_DETAIL
        Traceback (most recent call last):
        ...
        ValueError
    """
    _check_matplotlib()
    if config is None:
        config = SensitivityConfig()

    if len(param_names) < 2:
        raise ValueError("At least 2 parameters required for interaction heatmap")

    missing = [name for name in param_names if name not in df.columns]
    if score_col not in df.columns:
        missing.append(score_col)
    if missing:
        raise ValueError(f"Required columns not found: {', '.join(missing)}")

    n = len(param_names)
    interaction_matrix = np.zeros((n, n))
    interaction_matrix[:] = np.nan

    for i, param_i in enumerate(param_names):
        for j, param_j in enumerate(param_names):
            if i == j:
                # Diagonal: variance of score when varying this parameter
                grouped = df.groupby(param_i)[score_col].mean()
                interaction_matrix[i, j] = grouped.std() if len(grouped) > 1 else 0
            else:
                # Off-diagonal: interaction effect
                # Compute 2D pivot and measure how much the score varies
                # when both parameters change together vs independently
                try:
                    pivot = df.pivot_table(
                        index=param_i, columns=param_j, values=score_col, aggfunc="mean"
                    )
                    if not pivot.empty:
                        # Interaction strength = std of row means - mean of row stds
                        # (captures how much the effect of one param depends on the other)
                        row_means = pivot.mean(axis=1)
                        row_stds = pivot.std(axis=1)
                        interaction_matrix[i, j] = row_means.std() - row_stds.mean()
                except (ValueError, KeyError, IndexError):
                    interaction_matrix[i, j] = np.nan

    fig, ax = plt.subplots(
        figsize=(max(8, n * 0.8), max(6, n * 0.6)),
        dpi=config.dpi,
        facecolor="white",
        constrained_layout=True,
    )
    ax.set_facecolor("white")

    # Mask NaN values
    mask = np.isnan(interaction_matrix)
    plot_matrix: np.ndarray = np.ma.masked_array(interaction_matrix, mask=mask)

    im = ax.imshow(
        plot_matrix,
        cmap=config.colormap,
        aspect="auto",
        origin="lower",
    )

    ax.set_xticks(range(n))
    ax.set_xticklabels(param_names, rotation=45, ha="right")
    ax.set_yticks(range(n))
    ax.set_yticklabels(param_names)

    # Add text annotations
    for i in range(n):
        for j in range(n):
            val = interaction_matrix[i, j]
            if not np.isnan(val):
                text_color = (
                    "white" if abs(val) > (np.nanmax(np.abs(interaction_matrix)) * 0.5) else "black"
                )
                ax.text(
                    j,
                    i,
                    f"{val:.3f}",
                    ha="center",
                    va="center",
                    color=text_color,
                    fontsize=8,
                    fontweight="bold",
                )

    ax.set_title("Parameter Interaction Strength", fontsize=14, fontweight="bold")
    cbar = fig.colorbar(im, ax=ax, shrink=0.8)
    cbar.set_label("Interaction Effect (std of conditional means)", fontsize=10)

    return _fig_to_base64(fig, config.dpi)


def generate_sensitivity_report_html(
    all_results: list[dict[str, Any]],
    param_names: list[str] | None = None,
    score_key: str = "score",
    config: SensitivityConfig | None = None,
    output_path: str | None = None,
) -> str:
    """Generate an HTML report for parameter sensitivity analysis.

    Args:
        all_results: List of result dicts from grid search.
        param_names: List of parameter names to analyze. If None, all parameters found in results.
        score_key: Key in result dict to use as the score.
        config: Optional SensitivityConfig for customization.
        output_path: Optional path to write the HTML file.

    Returns:
        HTML string of the report.

    Examples:
        >>> from quant_trading.optimization.sensitivity import generate_sensitivity_report_html, SensitivityConfig
        >>> # Empty results
        >>> html = generate_sensitivity_report_html([])
        >>> "No data for sensitivity analysis" in html
        True
        >>> # Results with charts disabled
        >>> results = [{"params": {"fast": 5, "slow": 20}, "score": 1.5}]
        >>> config = SensitivityConfig(include_charts=False)
        >>> html = generate_sensitivity_report_html(results, config=config)
        >>> "Parameter Sensitivity Analysis" in html
        True
        >>> "Summary Statistics" in html
        True
        >>> "fast" in html
        True
        >>> # Results with param_names specified
        >>> html = generate_sensitivity_report_html(results, param_names=["fast"])
        >>> "1D Sensitivity: fast" in html
        True
        >>> # Charts enabled (matplotlib available) embed base64 PNG images
        >>> try:
        ...     import matplotlib  # noqa
        ... except Exception:
        ...     import pytest
        ...     _ = pytest.importorskip("matplotlib")
        >>> html = generate_sensitivity_report_html(results)
        >>> "1D Sensitivity: fast" in html
        True
        >>> "data:image/png;base64," in html
        True
    """
    if config is None:
        config = SensitivityConfig()

    df = prepare_sensitivity_data(all_results, param_names, score_key)

    if df.empty:
        return "<html><body><h1>No data for sensitivity analysis</h1></body></html>"

    # prepare_sensitivity_data always stores the score under the literal column
    # name "score" regardless of the caller's score_key, so downstream
    # operations must reference that column name rather than score_key.
    score_col = "score"

    if param_names is None:
        param_names = [c for c in df.columns if c != score_col]

    # Document every analysis section the report covers, independent of whether
    # matplotlib is available to render a chart for it.
    sections: list[str] = [f"1D Sensitivity: {param}" for param in param_names]
    for i, param_x in enumerate(param_names):
        for param_y in param_names[i + 1 :]:
            sections.append(f"2D Sensitivity: {param_x} vs {param_y}")
    if len(param_names) >= 2:
        sections.append("Parameter Interactions")

    # Generate charts when matplotlib is available; a missing chart degrades
    # gracefully (the section heading is still documented).
    charts: dict[str, str] = {}
    if config.include_charts and MATPLOTLIB_AVAILABLE:
        for param in param_names:
            try:
                charts[f"1D Sensitivity: {param}"] = create_1d_sensitivity_plot(
                    df, param, score_col, config
                )
            except (ValueError, KeyError, IndexError):
                pass
        for i, param_x in enumerate(param_names):
            for param_y in param_names[i + 1 :]:
                try:
                    charts[f"2D Sensitivity: {param_x} vs {param_y}"] = (
                        create_2d_sensitivity_heatmap(df, param_x, param_y, score_col, config)
                    )
                except (ValueError, KeyError, IndexError):
                    pass
        if len(param_names) >= 2:
            try:
                charts["Parameter Interactions"] = create_parameter_interaction_heatmap(
                    df, param_names, score_col, config
                )
            except (ValueError, KeyError, IndexError):
                pass

    # Build summary table
    summary_rows = []
    for param in param_names:
        grouped = df.groupby(param)[score_col].agg(["mean", "std", "min", "max"]).reset_index()
        sensitivity_range = grouped["mean"].max() - grouped["mean"].min()
        summary_rows.append(
            {
                "parameter": param,
                "mean_score": grouped["mean"].mean(),
                "score_std": grouped["mean"].std(),
                "sensitivity_range": sensitivity_range,
                "n_values": len(grouped),
            }
        )

    summary_df = pd.DataFrame(summary_rows)

    # Build HTML
    html_parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="UTF-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        "<title>Parameter Sensitivity Analysis</title>",
        "<style>",
        "body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 0; padding: 20px; background: #f5f5f5; }",
        ".container { max-width: 1200px; margin: 0 auto; background: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }",
        "h1 { color: #333; border-bottom: 2px solid #1565c0; padding-bottom: 10px; }",
        "h2 { color: #555; margin-top: 30px; }",
        "h3 { color: #666; }",
        "table { width: 100%; border-collapse: collapse; margin: 20px 0; }",
        "th, td { padding: 12px; text-align: left; border: 1px solid #ddd; }",
        "th { background: #1565c0; color: white; }",
        "tr:nth-child(even) { background: #fafafa; }",
        ".chart { margin: 20px 0; text-align: center; }",
        ".chart img { max-width: 100%; height: auto; border: 1px solid #ddd; border-radius: 4px; }",
        ".chart h3 { margin-bottom: 10px; }",
        "</style>",
        "</head>",
        "<body>",
        '<div class="container">',
        "<h1>Parameter Sensitivity Analysis</h1>",
        f"<p>Generated from {len(all_results)} optimization results</p>",
        "<h2>Summary Statistics</h2>",
        summary_df.to_html(index=False, float_format=lambda x: f"{x:.4f}"),
        "<h2>Charts</h2>",
    ]

    for title in sections:
        chart = charts.get(title)
        if chart is not None:
            html_parts.append(
                f'<div class="chart"><h3>{title}</h3><img src="data:image/png;base64,{chart}" alt="{title}"></div>'
            )
        else:
            html_parts.append(f'<div class="chart"><h3>{title}</h3></div>')

    html_parts.extend(
        [
            "</div>",
            "</body>",
            "</html>",
        ]
    )

    html = "\n".join(html_parts)

    if output_path:
        from pathlib import Path

        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        Path(output_path).write_text(html, encoding="utf-8")

    return html


__all__ = [
    "SensitivityConfig",
    "create_1d_sensitivity_plot",
    "create_2d_sensitivity_heatmap",
    "create_parameter_interaction_heatmap",
    "generate_sensitivity_report_html",
    "prepare_sensitivity_data",
]
