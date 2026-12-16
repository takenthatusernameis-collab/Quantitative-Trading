"""Focused tests for remaining coverage gaps in data providers.

Covers reachable uncovered branches in TiingoProvider:

* the defensive else-branch for an unknown asset class in ``fetch``
  (quant_trading/data/tiingo_provider.py:625) -- ``_resolve_symbol`` only ever
  returns "stock", "crypto", or "forex", so this is exercised by monkeypatch;
* the cache-read failure branch in ``_load_cache`` (tiingo_provider.py:364-365);
* the cache-write failure branch in ``_save_cache`` (tiingo_provider.py:393-394).

The remaining uncovered statements (finnhub 401, polygon 415, tiingo 502/561,
file_provider 135/192-220/342/346, detector 120-121/256/262/265/556/560/563-564/569,
strategies/base.py 723, strategies/examples.py 9924/9951/11056) are provably
unreachable through any callable path: each is guarded by an earlier condition
that already returns, requires an optional dependency (pyarrow) that is not
installed, is the abstract base ``FileReader.read`` body (``...``), or requires
a value to be simultaneously an int and a non-int Real. They cannot be covered
by tests without source changes and are documented in HANDOFF_NEXT_AGENT.md.
"""

from unittest.mock import patch

from quant_trading.data.providers import FetchResult
from quant_trading.data.tiingo_provider import TiingoProvider


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_fetch_unknown_asset_class(mock_get) -> None:
    """fetch records an error when _resolve_symbol reports an unknown asset class.

    Exercises the defensive else-branch at tiingo_provider.py:625.
    """
    provider = TiingoProvider(api_key="test_key", cache_dir="")
    with patch.object(provider, "_resolve_symbol", return_value=("btcusd", "unknown_asset")):
        result = provider.fetch(["BTC/USD"])

    assert "BTC/USD" in result.errors
    assert isinstance(result.errors["BTC/USD"], ValueError)
    assert "Unknown asset class" in str(result.errors["BTC/USD"])
    assert not result.data
    assert not result.missing
    assert isinstance(result, FetchResult)
    # No API call should be made for an unknown asset class.
    mock_get.assert_not_called()


def test_tiingo_load_cache_corrupt_pickle(tmp_path) -> None:
    """_load_cache returns None when the cache file is a corrupt pickle.

    Exercises the except-branch at tiingo_provider.py:364-365.
    """
    provider = TiingoProvider(cache_dir=str(tmp_path))
    cache_path = tmp_path / "corrupt.pkl"
    cache_path.write_bytes(b"not a valid pickle")
    assert provider._load_cache(str(cache_path)) is None


def test_tiingo_save_cache_unwritable_path(tmp_path) -> None:
    """_save_cache does not raise when the cache path is unwritable.

    Exercises the except-branch at tiingo_provider.py:393-394.
    """
    provider = TiingoProvider(cache_dir=str(tmp_path))
    unwritable = tmp_path / "nonexistent_dir" / "cache.pkl"
    provider._save_cache(str(unwritable), FetchResult())
    assert not unwritable.exists()
