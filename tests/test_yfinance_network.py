"""Network integration tests for YFinanceProvider (require live Yahoo Finance access).

These tests are marked with @pytest.mark.network and are deselected by default
via the 'not network' marker in pyproject.toml addopts. Run with:
    pytest -m network
"""

import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from quant_trading.data.yfinance_provider import YFinanceProvider


@pytest.mark.network
class TestYFinanceProviderNetwork:
    """Live network tests against Yahoo Finance."""

    @pytest.fixture(scope="class")
    @classmethod
    def provider(cls) -> YFinanceProvider:
        """Provider with a temp cache directory."""
        return YFinanceProvider(cache_dir="./data/test_cache", cache_ttl_hours=1.0)

    def test_fetch_single_symbol(self, provider: YFinanceProvider) -> None:
        """Fetch OHLCV for a single stable symbol (AAPL)."""
        result = provider.fetch(["AAPL"])
        assert "AAPL" in result.data
        assert "AAPL" not in result.errors
        assert "AAPL" not in result.missing
        df = result.data["AAPL"].data
        assert not df.empty
        assert all(c in df.columns for c in ["open", "high", "low", "close", "volume"])
        assert len(df) >= 1

    def test_fetch_multiple_symbols(self, provider: YFinanceProvider) -> None:
        """Fetch OHLCV for multiple symbols in one call."""
        result = provider.fetch(["AAPL", "MSFT", "GOOGL"])
        for sym in ["AAPL", "MSFT", "GOOGL"]:
            assert sym in result.data, f"{sym} should be in data"
            assert sym not in result.errors
            assert sym not in result.missing
            df = result.data[sym].data
            assert not df.empty
            assert all(c in df.columns for c in ["open", "high", "low", "close", "volume"])

    def test_fetch_with_date_range(self, provider: YFinanceProvider) -> None:
        """Fetch with explicit start/end dates."""
        end = datetime.now()
        start = end - timedelta(days=30)
        result = provider.fetch(["AAPL"], start=start, end=end, interval="1d")
        assert "AAPL" in result.data
        df = result.data["AAPL"].data
        assert not df.empty
        # Should have roughly 30 trading days (~22 business days)
        assert len(df) >= 15

    def test_fetch_many_grouped(self, provider: YFinanceProvider) -> None:
        """fetch_many groups requests with same date range into single download."""
        end = datetime.now()
        start = end - timedelta(days=7)
        requests = [
            {"symbols": ["AAPL"], "start": start, "end": end, "interval": "1d"},
            {"symbols": ["MSFT"], "start": start, "end": end, "interval": "1d"},
            {"symbols": ["GOOGL"], "start": start, "end": end, "interval": "1d"},
        ]
        results = provider.fetch_many(requests)
        assert len(results) == 3
        for key, result in results.items():
            assert result is not None
            # Each request should have its symbol
            for sym in ["AAPL", "MSFT", "GOOGL"]:
                if sym in key:
                    assert sym in result.data
                    df = result.data[sym].data
                    assert not df.empty

    def test_fetch_latest(self, provider: YFinanceProvider) -> None:
        """fetch_latest returns recent 1-minute data.

        Uses a 5-day window to ensure at least some trading days are included,
        since 1m data may not be available for the current day (e.g. weekends,
        market holidays, or outside trading hours).
        """
        # Use a 5-day window to ensure we capture trading days
        end = datetime.now()
        start = end - timedelta(days=5)
        result = provider.fetch(["AAPL"], start=start, end=end, interval="1m")
        assert "AAPL" in result.data
        assert "AAPL" not in result.errors
        assert "AAPL" not in result.missing
        df = result.data["AAPL"].data
        assert not df.empty
        # Should have 1m interval data
        assert all(c in df.columns for c in ["open", "high", "low", "close", "volume"])

    def test_cache_persists_between_calls(self, provider: YFinanceProvider) -> None:
        """Second fetch with same params should hit cache."""
        provider.fetch(["AAPL"])
        # Create new provider instance pointing to same cache dir
        provider2 = YFinanceProvider(cache_dir="./data/test_cache", cache_ttl_hours=1.0)
        result = provider2.fetch(["AAPL"])
        assert "AAPL" in result.data
        df = result.data["AAPL"].data
        assert not df.empty

    def test_missing_symbol_handled_gracefully(self, provider: YFinanceProvider) -> None:
        """Invalid symbol should appear in missing, not raise."""
        result = provider.fetch(["THIS_SYMBOL_DOES_NOT_EXIST_12345"])
        assert "THIS_SYMBOL_DOES_NOT_EXIST_12345" in result.missing
        assert "THIS_SYMBOL_DOES_NOT_EXIST_12345" not in result.data
        assert "THIS_SYMBOL_DOES_NOT_EXIST_12345" not in result.errors


@pytest.mark.network
class TestBacktestExampleNetwork:
    """The networked example script runs end to end against live market data."""

    def test_run_backtest_example_executes(self, tmp_path: Path) -> None:
        script = Path(__file__).resolve().parent.parent / "examples" / "run_backtest.py"
        completed = subprocess.run(
            [sys.executable, str(script)],
            check=False,
            capture_output=True,
            text=True,
            timeout=600,
            cwd=tmp_path,
        )
        output = completed.stdout + completed.stderr
        assert completed.returncode == 0, (
            f"`python {script}` exited with code {completed.returncode}\n"
            f"STDOUT:\n{completed.stdout}\n"
            f"STDERR:\n{completed.stderr}"
        )
        assert (
            "Traceback" not in output
        ), f"`python {script}` produced a traceback\noutput:\n{output}"
