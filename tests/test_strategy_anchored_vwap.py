"""Tests for Anchored VWAP (Volume Weighted Average Price) strategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import AnchoredVWAPStrategy


def create_anchored_vwap_data(
    symbol: str,
    closes: list[float],
    volumes: list[float],
) -> pd.DataFrame:
    """Create deterministic OHLCV data for Anchored VWAP tests.

    High, low and close all mirror the close so the typical price equals the
    close, keeping the VWAP math easy to reason about.
    """
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    typical = closes
    return pd.DataFrame(  # type: ignore[no-any-return]
        {"high": typical, "low": typical, "close": closes, "volume": volumes},
        index=dates,
    )


class TestAnchoredVWAPStrategy:
    """Tests for the Anchored VWAP strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = AnchoredVWAPStrategy(anchor_date="2023-01-15", name="Test_Anchored_VWAP")
        assert strategy.name == "Test_Anchored_VWAP"
        assert strategy.anchor_date == "2023-01-15"
        assert strategy.parameters == {"anchor_date": "2023-01-15"}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = AnchoredVWAPStrategy()
        assert strategy.anchor_date is None
        assert strategy.name == "Anchored_VWAP"
        assert strategy.parameters == {}

    def test_validate_parameters_accepts_valid_anchor_date(self) -> None:
        """Test that a valid ISO 8601 anchor date is accepted."""
        strategy = AnchoredVWAPStrategy(anchor_date="2024-06-01")
        assert strategy.anchor_date == "2024-06-01"

    def test_validate_parameters_rejects_bad_anchor_date(self) -> None:
        """Test that an unparseable anchor date raises ValueError."""
        with pytest.raises(ValueError, match="invalid anchor_date"):
            AnchoredVWAPStrategy(anchor_date="not-a-date")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="invalid anchor_date"):
            AnchoredVWAPStrategy(anchor_date="")  # type: ignore[arg-type]

    def test_validate_parameters_rejects_non_string_anchor_date(self) -> None:
        """Test that non-string anchor dates are rejected.

        ``None`` is the documented default (full-history VWAP) and is therefore
        valid, so it is intentionally excluded from the rejected values here.
        """
        for bad in (123, True, float("nan"), ["2023-01-01"]):
            with pytest.raises((ValueError, TypeError)):
                AnchoredVWAPStrategy(anchor_date=bad)  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer than two bars."""
        strategy = AnchoredVWAPStrategy()
        data = {"AAPL": create_anchored_vwap_data("AAPL", [100.0], [1000.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects price crossing above the VWAP (buy)."""
        strategy = AnchoredVWAPStrategy()
        # Long stable period establishes VWAP at ~100, then a jump above it.
        closes = [100.0] * 50 + [103.0]
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(103.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "price_above_anchored_vwap"
        assert "anchored_vwap" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects price crossing below the VWAP (sell)."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0] * 50 + [97.0]
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(97.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "price_below_anchored_vwap"
        assert "anchored_vwap" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no cross occurs."""
        strategy = AnchoredVWAPStrategy()
        # Slow uptrend stays at/around the VWAP without crossing.
        closes = [100.0 + i * 0.05 for i in range(30)]
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (price == VWAP)."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0] * 30
        volumes = [1000.0] * 30
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_anchored_restarts_at_anchor(self) -> None:
        """Test the anchored VWAP restarts cumulative sums at the anchor date."""
        strategy = AnchoredVWAPStrategy(anchor_date="2023-01-25")
        # 50 bars at 100 (before anchor), then 5 bars at 103 (on/after anchor).
        # The anchored VWAP over the last 5 bars is ~103, so the final bar does
        # not cross below it; no signal is expected.
        closes = [100.0] * 50 + [103.0] * 5
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_anchored_insufficient_after_anchor(self) -> None:
        """Test the anchored VWAP skips when fewer than two bars follow the anchor."""
        strategy = AnchoredVWAPStrategy(anchor_date="2023-01-31")
        # Only the final bar is on/after the anchor -> insufficient data.
        closes = [100.0] * 30
        volumes = [1000.0] * 30
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = AnchoredVWAPStrategy()
        closes_buy = [100.0] * 50 + [103.0]
        closes_sell = [100.0] * 50 + [97.0]
        volumes = [1000.0] * 51
        data = {
            "AAPL": create_anchored_vwap_data("AAPL", closes_buy, volumes),
            "MSFT": create_anchored_vwap_data("MSFT", closes_sell, volumes),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0] * 10 + [float("nan")]
        volumes = [1000.0] * 11
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_missing_columns(self) -> None:
        """Test generate_signals skips symbols missing required columns."""
        strategy = AnchoredVWAPStrategy()
        df = pd.DataFrame(
            {"close": [100.0] * 30}, index=pd.date_range("2023-01-01", periods=30, freq="D")
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_zero_volume_window(self) -> None:
        """Test generate_signals skips when total volume is zero."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0] * 30
        volumes = [0.0] * 30
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_bounded(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0] * 50 + [103.0]
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_default_parameters(self) -> None:
        """Test generate_signals with the default (no anchor) parameters."""
        strategy = AnchoredVWAPStrategy()
        closes = [100.0 + i * 0.05 for i in range(40)]
        volumes = [1000.0] * 40
        data = {"AAPL": create_anchored_vwap_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        # Slow uptrend within the VWAP band - no signal expected.
        assert signals == []

    def test_doctest_example(self) -> None:
        """The class docstring example runs without error."""
        strategy = AnchoredVWAPStrategy()
        assert strategy.name == "Anchored_VWAP"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
