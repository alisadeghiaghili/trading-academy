"""Tests for data fetchers (shared/trading_academy/data_fetchers/)."""

import asyncio

import pandas as pd
import pytest

from trading_academy.data_fetchers.binance import BinanceFetcher
from trading_academy.data_fetchers.coingecko import CoinGeckoFetcher

HOUR_MS = 3_600_000


def make_candles(start_ms: int, count: int, interval_ms: int = HOUR_MS):
    """Build fake Binance kline rows (open time, o, h, l, c, v, ...)."""
    return [
        [
            start_ms + i * interval_ms,  # open time
            "1", "2", "1.5", "1.8", "100",  # o, h, l, c, v
            start_ms + (i + 1) * interval_ms - 1,  # close time
            "180", 10, "5", "9", "0",
        ]
        for i in range(count)
    ]


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class FakeAsyncClient:
    """Scripted async HTTP client that records every request."""

    def __init__(self, pages):
        self.pages = list(pages)
        self.requests = []

    async def get(self, url, params=None):
        self.requests.append(dict(params or {}))
        page = self.pages.pop(0) if self.pages else []
        return FakeResponse(page)

    async def aclose(self):
        pass


class AlwaysFullClient:
    """Always returns a full 1000-candle page (for the request-cap test)."""

    def __init__(self):
        self.count = 0

    async def get(self, url, params=None):
        self.count += 1
        return FakeResponse(make_candles(self.count * 1000 * HOUR_MS, 1000))

    async def aclose(self):
        pass


class TestCoinGecko:
    def test_fetch_ohlcv_returns_empty_frame_without_network(self, tmp_path):
        fetcher = CoinGeckoFetcher(cache_dir=str(tmp_path / "cache"))
        df = asyncio.run(fetcher.fetch_ohlcv("BTC/USDT", "1d"))

        assert isinstance(df, pd.DataFrame)
        assert df.empty
        # No HTTP client was created: the method must not touch the network
        # (and must not fabricate candles).
        assert fetcher._client is None

    def test_fetch_ohlcv_async_alias_also_empty(self, tmp_path):
        fetcher = CoinGeckoFetcher(cache_dir=str(tmp_path / "cache"))
        df = asyncio.run(fetcher.fetch_ohlcv_async("BTC/USDT", "1h"))
        assert isinstance(df, pd.DataFrame)
        assert df.empty


class TestBinancePagination:
    def test_pagination_covers_requested_limit(self, tmp_path):
        fetcher = BinanceFetcher(cache_dir=str(tmp_path / "cache"))
        client = FakeAsyncClient([
            make_candles(0, 1000),
            make_candles(1000 * HOUR_MS, 1000),
            make_candles(2000 * HOUR_MS, 500),
        ])
        fetcher._client = client

        df = asyncio.run(fetcher.fetch_ohlcv("BTC/USDT", "1h", limit=2500))

        assert len(df) == 2500
        assert len(client.requests) == 3
        # Page sizes follow the remaining amount, capped at 1000.
        assert client.requests[0]["limit"] == 1000
        assert client.requests[1]["limit"] == 1000
        assert client.requests[2]["limit"] == 500
        # Each next request starts right after the previous page's last candle.
        assert client.requests[1]["startTime"] == 1000 * HOUR_MS
        assert client.requests[2]["startTime"] == 2000 * HOUR_MS
        # Timestamps are contiguous and correctly typed.
        assert df["timestamp"].is_monotonic_increasing
        assert len(df) == len(df["timestamp"].drop_duplicates())

    def test_stops_when_api_returns_fewer_than_requested(self, tmp_path):
        fetcher = BinanceFetcher(cache_dir=str(tmp_path / "cache"))
        client = FakeAsyncClient([
            make_candles(0, 1000),
            make_candles(1000 * HOUR_MS, 300),  # fewer than requested -> done
        ])
        fetcher._client = client

        df = asyncio.run(fetcher.fetch_ohlcv("BTC/USDT", "1h", limit=5000))

        assert len(df) == 1300
        assert len(client.requests) == 2

    def test_request_cap_limits_hammering(self, tmp_path):
        fetcher = BinanceFetcher(cache_dir=str(tmp_path / "cache"))
        client = AlwaysFullClient()
        fetcher._client = client

        df = asyncio.run(fetcher.fetch_ohlcv("BTC/USDT", "1h", limit=100_000))

        # Hard cap of 20 requests even though the server keeps returning
        # full pages.
        assert client.count == BinanceFetcher.MAX_KLINE_REQUESTS == 20
        assert len(df) == 20 * 1000

    def test_single_request_within_limit(self, tmp_path):
        fetcher = BinanceFetcher(cache_dir=str(tmp_path / "cache"))
        client = FakeAsyncClient([make_candles(0, 120)])
        fetcher._client = client

        df = asyncio.run(fetcher.fetch_ohlcv("BTC/USDT", "1h", limit=500))

        assert len(df) == 120
        assert len(client.requests) == 1
        assert "startTime" not in client.requests[0]