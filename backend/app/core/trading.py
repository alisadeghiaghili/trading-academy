"""Paper-trading engine: wallets, order execution, positions and P&L.

Execution model (documented, deliberately simple and honest):

* Market orders fill immediately at the latest available market price
  (most recent ``MarketData`` close, preferring the 1h timeframe). If no
  market data exists for the symbol the order is rejected with HTTP 400.
* Limit orders are stored as PENDING and filled by
  :func:`match_pending_orders` whenever newer market data arrives (a Celery
  task calls it after each market-data update):
    - buy limit fills when ``latest_price <= limit_price`` (fill at latest),
    - sell limit fills when ``latest_price >= limit_price`` (fill at latest).
* ``stop_limit`` and ``trailing_stop`` order types are accepted by the schema
  but rejected at execution time until implemented (HTTP 400).
* Long-only: selling more than the current net position is rejected.
* A fixed commission rate is charged on every fill.
* Realized P&L is computed against the average entry cost of the position
  and stored on the closing (sell) trade; buy trades carry ``pnl = 0``
  until closed.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    PAPER_STARTING_BALANCE,
    MarketData,
    OrderStatus,
    OrderType,
    PaperTrade,
    TradeSide,
    User,
    Wallet,
)

# Commission charged on every fill (0.1%).
COMMISSION_RATE = 0.001


class TradingEngine:
    """Executes paper trades against simulated wallets and market data."""

    async def get_wallet(self, db: AsyncSession, user_id: UUID) -> Wallet:
        """Get the user's wallet, creating it with the starting balance."""
        result = await db.execute(select(Wallet).where(Wallet.user_id == user_id))
        wallet = result.scalar_one_or_none()
        if wallet is None:
            wallet = Wallet(
                user_id=user_id,
                balance=PAPER_STARTING_BALANCE,
                starting_balance=PAPER_STARTING_BALANCE,
            )
            db.add(wallet)
            await db.flush()
        return wallet

    async def latest_price(self, db: AsyncSession, symbol: str) -> Optional[float]:
        """Latest known close price for a symbol (1h preferred, any timeframe fallback)."""
        for timeframe in ("1h", None):
            query = select(MarketData).where(MarketData.symbol == symbol)
            if timeframe:
                query = query.where(MarketData.timeframe == timeframe)
            query = query.order_by(MarketData.timestamp.desc()).limit(1)
            row = (await db.execute(query)).scalar_one_or_none()
            if row is not None:
                return float(row.close)
        return None

    async def compute_positions(self, db: AsyncSession, user_id: UUID) -> dict[str, dict]:
        """Recompute net open positions from filled trades (chronological).

        Returns ``{symbol: {"quantity": float, "avg_price": float}}`` for
        symbols with a non-zero net quantity.
        """
        result = await db.execute(
            select(PaperTrade)
            .where(
                (PaperTrade.user_id == user_id)
                & (PaperTrade.status == OrderStatus.FILLED)
            )
            .order_by(PaperTrade.created_at.asc(), PaperTrade.id.asc())
        )
        positions: dict[str, dict] = {}
        for trade in result.scalars().all():
            pos = positions.setdefault(trade.symbol, {"quantity": 0.0, "avg_price": 0.0})
            qty = float(trade.filled_quantity or 0.0)
            price = float(trade.filled_price or 0.0)
            if trade.side == TradeSide.BUY:
                total_cost = pos["avg_price"] * pos["quantity"] + price * qty
                pos["quantity"] += qty
                pos["avg_price"] = total_cost / pos["quantity"] if pos["quantity"] else 0.0
            else:
                pos["quantity"] -= qty  # avg cost basis is unchanged by sells
        return {s: p for s, p in positions.items() if abs(p["quantity"]) > 1e-12}

    async def create_order(
        self, db: AsyncSession, user: User, symbol: str, side: TradeSide,
        order_type: OrderType, quantity: float, price: Optional[float],
        stop_price: Optional[float], trail_amount: Optional[float],
        strategy_name: Optional[str], notes: Optional[str], tags: list,
    ) -> PaperTrade:
        """Create a paper trade, filling market orders immediately."""
        trade = PaperTrade(
            user_id=user.id,
            symbol=symbol.upper(),
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            trail_amount=trail_amount,
            strategy_name=strategy_name,
            notes=notes,
            tags=tags or [],
            status=OrderStatus.PENDING,
        )

        if order_type in (OrderType.STOP_LIMIT, OrderType.TRAILING_STOP):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Order type '{order_type.value}' is not supported yet. "
                       "Use 'market' or 'limit'.",
            )

        db.add(trade)
        await db.flush()

        if order_type == OrderType.MARKET:
            fill_price = await self.latest_price(db, trade.symbol)
            if fill_price is None:
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"No market data for {trade.symbol}. Market data must be "
                        "ingested first (see the market-data update task)."
                    ),
                )
            await self._fill(db, trade, fill_price)
        # Limit orders stay PENDING until match_pending_orders() fills them.

        await db.commit()
        await db.refresh(trade)
        return trade

    async def _fill(self, db: AsyncSession, trade: PaperTrade, fill_price: float) -> None:
        """Fill a trade at ``fill_price``, updating wallet and realized P&L."""
        wallet = await self.get_wallet(db, trade.user_id)
        gross = fill_price * trade.quantity
        commission = round(gross * COMMISSION_RATE, 2)

        if trade.side == TradeSide.BUY:
            total_cost = gross + commission
            if total_cost > wallet.balance + 1e-9:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient funds: order needs {total_cost:.2f} "
                        f"but wallet balance is {wallet.balance:.2f}."
                    ),
                )
            wallet.balance = round(wallet.balance - total_cost, 2)
            trade.status = OrderStatus.FILLED
            trade.filled_quantity = trade.quantity
            trade.filled_price = fill_price
            trade.commission = commission
            trade.pnl = 0.0  # realized when the position is closed
        else:
            positions = await self.compute_positions(db, trade.user_id)
            held = positions.get(trade.symbol, {"quantity": 0.0})["quantity"]
            if trade.quantity > held + 1e-12:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient position: trying to sell {trade.quantity} "
                        f"{trade.symbol} but only {held} held (long-only paper trading)."
                    ),
                )
            # Average entry cost for realized P&L.
            pos = positions.get(trade.symbol, {"avg_price": 0.0})
            realized = (fill_price - pos["avg_price"]) * trade.quantity - commission
            wallet.balance = round(wallet.balance + gross - commission, 2)
            trade.status = OrderStatus.FILLED
            trade.filled_quantity = trade.quantity
            trade.filled_price = fill_price
            trade.commission = commission
            trade.pnl = round(realized, 2)
            trade.closed_at = datetime.now(timezone.utc)

        wallet.updated_at = datetime.now(timezone.utc)
        db.add(wallet)
        await db.flush()

    async def match_pending_orders(self, db: AsyncSession, symbol: str, price: float) -> int:
        """Fill pending limit orders for ``symbol`` at ``price``. Returns fills count."""
        result = await db.execute(
            select(PaperTrade).where(
                (PaperTrade.symbol == symbol.upper())
                & (PaperTrade.status == OrderStatus.PENDING)
                & (PaperTrade.order_type == OrderType.LIMIT)
                & (PaperTrade.price.isnot(None))
            )
        )
        pending = result.scalars().all()
        filled = 0
        for trade in pending:
            limit_price = float(trade.price)
            should_fill = (
                trade.side == TradeSide.BUY and price <= limit_price
            ) or (
                trade.side == TradeSide.SELL and price >= limit_price
            )
            if not should_fill:
                continue
            try:
                await self._fill(db, trade, price)
                filled += 1
            except HTTPException:
                # e.g. insufficient funds/position — leave the order pending.
                continue
        if filled:
            await db.commit()
        return filled

    async def wallet_summary(self, db: AsyncSession, user: User) -> dict:
        """Build the wallet summary payload (camelCase for the API response)."""
        wallet = await self.get_wallet(db, user.id)
        positions = await self.compute_positions(db, user.id)

        pnl_result = await db.execute(
            select(PaperTrade.pnl).where(
                (PaperTrade.user_id == user.id)
                & (PaperTrade.status == OrderStatus.FILLED)
            )
        )
        total_pnl = sum(float(p) for p in pnl_result.scalars().all())

        return {
            "balance": round(float(wallet.balance), 2),
            "starting_balance": round(float(wallet.starting_balance), 2),
            "total_pnl": round(total_pnl, 2),
            "positions": [
                {
                    "symbol": symbol,
                    "quantity": round(pos["quantity"], 8),
                    "avg_price": round(pos["avg_price"], 4),
                }
                for symbol, pos in sorted(positions.items())
            ],
        }


_engine: Optional[TradingEngine] = None


def get_trading_engine() -> TradingEngine:
    """Get the global trading engine instance."""
    global _engine
    if _engine is None:
        _engine = TradingEngine()
    return _engine