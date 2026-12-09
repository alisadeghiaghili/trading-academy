"""Paper-trading engine tests: wallet, fills, P&L, limits, validation."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db.models import MarketData, OrderStatus, OrderType, PaperTrade, TradeSide, Wallet
from app.db.session import async_session_maker


async def _seed_market_data(symbol: str, price: float, timeframe: str = "1h"):
    """Insert a single market-data candle at the given price."""
    async with async_session_maker() as session:
        session.add(
            MarketData(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=datetime.now(timezone.utc),
                open=price,
                high=price * 1.01,
                low=price * 0.99,
                close=price,
                volume=1000.0,
                source="test",
            )
        )
        await session.commit()


async def _wallet_of(client) -> dict:
    resp = await client.get("/api/v1/trades/wallet")
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_wallet_created_with_starting_balance(auth_client):
    wallet = await _wallet_of(auth_client)
    # camelCase contract
    assert set(wallet) >= {"balance", "startingBalance", "totalPnl", "positions"}
    assert wallet["balance"] == 10000.0
    assert wallet["startingBalance"] == 10000.0
    assert wallet["totalPnl"] == 0
    assert wallet["positions"] == []


def _error_text(resp) -> str:
    """Extract the error message from an API error response.

    The app's HTTPException handler serializes errors as {"error": ...}.
    """
    body = resp.json()
    return str(body.get("error") or body.get("detail") or body)


async def test_market_order_without_data_rejected(auth_client):
    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "BTC/USDT", "side": "buy", "orderType": "market", "quantity": 0.01},
    )
    assert resp.status_code == 400
    assert "market data" in _error_text(resp).lower()


async def test_market_buy_fills_and_debits_wallet(auth_client):
    await _seed_market_data("BTC/USDT", 50000.0)

    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "BTC/USDT", "side": "buy", "orderType": "market", "quantity": 0.02},
    )
    assert resp.status_code == 201, resp.text
    trade = resp.json()
    # camelCase response contract
    assert trade["status"] == "filled"
    assert trade["filledPrice"] == 50000.0
    assert trade["filledQuantity"] == 0.02
    assert trade["commission"] == pytest.approx(50000.0 * 0.02 * 0.001, abs=0.01)

    wallet = await _wallet_of(auth_client)
    cost = 50000.0 * 0.02
    commission = cost * 0.001
    assert wallet["balance"] == pytest.approx(10000.0 - cost - commission, abs=0.01)
    assert len(wallet["positions"]) == 1
    assert wallet["positions"][0]["symbol"] == "BTC/USDT"
    assert wallet["positions"][0]["quantity"] == pytest.approx(0.02)
    assert wallet["positions"][0]["avgPrice"] == pytest.approx(50000.0)


async def test_sell_realizes_pnl(auth_client):
    await _seed_market_data("ETH/USDT", 3000.0)

    # Buy 1 ETH at 3000
    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "ETH/USDT", "side": "buy", "orderType": "market", "quantity": 1.0},
    )
    assert resp.status_code == 201, resp.text

    # Price moves to 3300, sell 1 ETH
    await _seed_market_data("ETH/USDT", 3300.0)
    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "ETH/USDT", "side": "sell", "orderType": "market", "quantity": 1.0},
    )
    assert resp.status_code == 201, resp.text
    sell = resp.json()
    assert sell["status"] == "filled"
    gross = 3300.0
    commission = gross * 0.001
    expected_pnl = (3300.0 - 3000.0) * 1.0 - commission  # buy commission ignored in P&L formula
    assert sell["pnl"] == pytest.approx(expected_pnl, abs=0.01)
    assert sell["closedAt"] is not None

    wallet = await _wallet_of(auth_client)
    assert wallet["positions"] == []  # position closed
    assert wallet["totalPnl"] == pytest.approx(expected_pnl, abs=0.01)


async def test_oversell_rejected(auth_client):
    await _seed_market_data("SOL/USDT", 100.0)
    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "SOL/USDT", "side": "sell", "orderType": "market", "quantity": 1.0},
    )
    assert resp.status_code == 400
    assert "position" in _error_text(resp).lower()


async def test_insufficient_funds_rejected(auth_client):
    await _seed_market_data("BTC/USDT", 50000.0)
    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "BTC/USDT", "side": "buy", "orderType": "market", "quantity": 10.0},
    )
    assert resp.status_code == 400
    assert "funds" in _error_text(resp).lower()


async def test_limit_order_pending_then_filled(auth_client):
    await _seed_market_data("ADA/USDT", 1.0)

    # Buy limit at 0.90 — current price 1.00 → stays pending
    resp = await auth_client.post(
        "/api/v1/trades",
        json={
            "symbol": "ADA/USDT",
            "side": "buy",
            "orderType": "limit",
            "quantity": 100.0,
            "price": 0.90,
        },
    )
    assert resp.status_code == 201, resp.text
    trade_id = resp.json()["id"]
    assert resp.json()["status"] == "pending"

    # Price drops to 0.85 → matching fills the order
    from app.core.trading import get_trading_engine

    async with async_session_maker() as session:
        engine = get_trading_engine()
        filled = await engine.match_pending_orders(session, "ADA/USDT", 0.85)
        assert filled == 1

    resp = await auth_client.get(f"/api/v1/trades/{trade_id}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "filled"
    assert resp.json()["filledPrice"] == 0.85


async def test_limit_without_price_rejected(auth_client):
    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "BTC/USDT", "side": "buy", "orderType": "limit", "quantity": 0.01},
    )
    assert resp.status_code == 422  # model validator requires price for limit


async def test_unsupported_order_types_rejected(auth_client):
    await _seed_market_data("BTC/USDT", 50000.0)
    for order_type in ("stop_limit", "trailing_stop"):
        resp = await auth_client.post(
            "/api/v1/trades",
            json={
                "symbol": "BTC/USDT",
                "side": "buy",
                "orderType": order_type,
                "quantity": 0.01,
            },
        )
        assert resp.status_code == 400, order_type
        assert "not supported" in _error_text(resp)


async def test_invalid_enum_rejected(auth_client):
    resp = await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "BTC/USDT", "side": "hold", "orderType": "market", "quantity": 0.01},
    )
    assert resp.status_code == 422  # enum validation, not a 500


async def test_trade_stats_summary(auth_client):
    await _seed_market_data("DOT/USDT", 10.0)
    # Buy 10 DOT at 10, then price rises to 12 and sell 5 → realized profit
    await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "DOT/USDT", "side": "buy", "orderType": "market", "quantity": 10.0},
    )
    await _seed_market_data("DOT/USDT", 12.0)
    await auth_client.post(
        "/api/v1/trades",
        json={"symbol": "DOT/USDT", "side": "sell", "orderType": "market", "quantity": 5.0},
    )

    resp = await auth_client.get("/api/v1/trades/stats/summary")
    assert resp.status_code == 200
    stats = resp.json()
    # camelCase contract
    assert set(stats) >= {
        "totalTrades", "closedTrades", "openTrades", "totalPnl",
        "winRate", "winningTrades", "losingTrades", "bestTrade", "worstTrade", "bySymbol",
    }
    assert stats["totalTrades"] == 2
    assert stats["closedTrades"] == 1  # the filled sell
    assert stats["winningTrades"] == 1
    assert stats["totalPnl"] > 0
    assert stats["winRate"] == 100.0