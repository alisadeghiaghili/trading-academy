"""Paper trading endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from uuid import UUID
from datetime import datetime, timezone
from typing import Optional

from app.db.session import get_db
from app.db.models import PaperTrade, User, TradeSide, OrderStatus
from app.schemas import (
    PaperTradeCreate,
    PaperTradeUpdate,
    PaperTradeResponse,
    PaginatedResponse,
    PageParams,
    WalletResponse,
)
from app.api.v1.auth import get_current_user_dependency
from app.core.trading import get_trading_engine
from app.core.gamification import get_gamification_service

router = APIRouter(prefix="/trades", tags=["paper-trading"])


@router.get("/wallet", response_model=WalletResponse)
async def get_wallet(
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Get the user's paper-trading wallet (balance, P&L, open positions)."""
    engine = get_trading_engine()
    return await engine.wallet_summary(db, current_user)


@router.post("", response_model=PaperTradeResponse, status_code=status.HTTP_201_CREATED)
async def create_trade(
    trade_data: PaperTradeCreate,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> PaperTradeResponse:
    """Create a new paper trade.

    Market orders fill immediately at the latest market price; limit orders
    are queued and filled when market data updates cross the limit price.
    """
    engine = get_trading_engine()
    trade = await engine.create_order(
        db,
        user=current_user,
        symbol=trade_data.symbol,
        side=trade_data.side,
        order_type=trade_data.order_type,
        quantity=trade_data.quantity,
        price=trade_data.price,
        stop_price=trade_data.stop_price,
        trail_amount=trade_data.trail_amount,
        strategy_name=trade_data.strategy_name,
        notes=trade_data.notes,
        tags=trade_data.tags,
    )

    if trade.status == OrderStatus.FILLED:
        # Gamification hooks: XP + counters + daily challenge.
        service = get_gamification_service()
        await service.award_xp(
            current_user.id, 20, "trade", f"{trade.side.value} {trade.symbol}"
        )
        await service.record_trade_completion(current_user.id)

    return PaperTradeResponse.model_validate(trade)


@router.get("", response_model=PaginatedResponse[PaperTradeResponse])
async def list_trades(
    params: PageParams = Depends(),
    symbol: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None),
    side: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[PaperTradeResponse]:
    """List user's paper trades."""
    query = select(PaperTrade).where(PaperTrade.user_id == current_user.id)

    if symbol:
        query = query.where(PaperTrade.symbol.ilike(f"%{symbol}%"))
    if status_filter:
        query = query.where(PaperTrade.status == status_filter)
    if side:
        query = query.where(PaperTrade.side == side)

    query = query.order_by(PaperTrade.created_at.desc())

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)

    # Paginate
    query = query.offset((params.page - 1) * params.page_size).limit(params.page_size)
    result = await db.execute(query)
    trades = result.scalars().all()

    return PaginatedResponse.create(
        items=[PaperTradeResponse.model_validate(t) for t in trades],
        total=total,
        params=params,
    )


@router.get("/stats/summary")
async def get_trade_summary(
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Get trading statistics (camelCase keys — the frontend contract)."""
    user_id = current_user.id

    total_trades = await db.scalar(
        select(func.count(PaperTrade.id)).where(PaperTrade.user_id == user_id)
    ) or 0

    # Closed = filled sells (positions actually closed); open = pending orders.
    closed_trades = await db.scalar(
        select(func.count(PaperTrade.id)).where(
            (PaperTrade.user_id == user_id)
            & (PaperTrade.status == OrderStatus.FILLED)
            & (PaperTrade.side == TradeSide.SELL)
        )
    ) or 0

    open_trades = await db.scalar(
        select(func.count(PaperTrade.id)).where(
            (PaperTrade.user_id == user_id)
            & (PaperTrade.status.in_([OrderStatus.PENDING, OrderStatus.PARTIALLY_FILLED]))
        )
    ) or 0

    total_pnl = await db.scalar(
        select(func.sum(PaperTrade.pnl)).where(
            (PaperTrade.user_id == user_id) & (PaperTrade.status == OrderStatus.FILLED)
        )
    ) or 0

    winning_trades = await db.scalar(
        select(func.count(PaperTrade.id)).where(
            (PaperTrade.user_id == user_id)
            & (PaperTrade.status == OrderStatus.FILLED)
            & (PaperTrade.pnl > 0)
        )
    ) or 0

    losing_trades = await db.scalar(
        select(func.count(PaperTrade.id)).where(
            (PaperTrade.user_id == user_id)
            & (PaperTrade.status == OrderStatus.FILLED)
            & (PaperTrade.pnl < 0)
        )
    ) or 0

    # Win rate over closed (sell) trades.
    closed_pnl_trades = await db.scalar(
        select(func.count(PaperTrade.id)).where(
            (PaperTrade.user_id == user_id)
            & (PaperTrade.status == OrderStatus.FILLED)
            & (PaperTrade.side == TradeSide.SELL)
        )
    ) or 0
    win_rate = (winning_trades / closed_pnl_trades * 100) if closed_pnl_trades > 0 else 0

    best_trade = await db.scalar(
        select(func.max(PaperTrade.pnl)).where(
            (PaperTrade.user_id == user_id) & (PaperTrade.status == OrderStatus.FILLED)
        )
    ) or 0

    worst_trade = await db.scalar(
        select(func.min(PaperTrade.pnl)).where(
            (PaperTrade.user_id == user_id) & (PaperTrade.status == OrderStatus.FILLED)
        )
    ) or 0

    # By symbol
    result = await db.execute(
        select(PaperTrade.symbol, func.count(PaperTrade.id), func.sum(PaperTrade.pnl))
        .where(
            (PaperTrade.user_id == user_id) & (PaperTrade.status == OrderStatus.FILLED)
        )
        .group_by(PaperTrade.symbol)
    )
    by_symbol = {
        symbol: {"trades": count, "pnl": float(pnl or 0)}
        for symbol, count, pnl in result.all()
    }

    return {
        "totalTrades": total_trades,
        "closedTrades": closed_trades,
        "openTrades": open_trades,
        "totalPnl": float(total_pnl),
        "winRate": round(win_rate, 2),
        "winningTrades": winning_trades,
        "losingTrades": losing_trades,
        "bestTrade": float(best_trade),
        "worstTrade": float(worst_trade),
        "bySymbol": by_symbol,
    }


@router.get("/{trade_id}", response_model=PaperTradeResponse)
async def get_trade(
    trade_id: UUID,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> PaperTradeResponse:
    """Get a specific trade."""
    result = await db.execute(
        select(PaperTrade).where(
            (PaperTrade.id == trade_id) &
            (PaperTrade.user_id == current_user.id)
        )
    )
    trade = result.scalar_one_or_none()

    if not trade:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trade not found",
        )

    return PaperTradeResponse.model_validate(trade)


@router.patch("/{trade_id}", response_model=PaperTradeResponse)
async def update_trade(
    trade_id: UUID,
    trade_update: PaperTradeUpdate,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> PaperTradeResponse:
    """Update trade notes/tags."""
    result = await db.execute(
        select(PaperTrade).where(
            (PaperTrade.id == trade_id) &
            (PaperTrade.user_id == current_user.id)
        )
    )
    trade = result.scalar_one_or_none()

    if not trade:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trade not found",
        )

    update_data = trade_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(trade, field, value)

    trade.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(trade)

    return PaperTradeResponse.model_validate(trade)


@router.post("/{trade_id}/cancel", response_model=PaperTradeResponse)
async def cancel_trade(
    trade_id: UUID,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> PaperTradeResponse:
    """Cancel a pending trade."""
    result = await db.execute(
        select(PaperTrade).where(
            (PaperTrade.id == trade_id) &
            (PaperTrade.user_id == current_user.id)
        )
    )
    trade = result.scalar_one_or_none()

    if not trade:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trade not found",
        )

    if trade.status not in [OrderStatus.PENDING, OrderStatus.PARTIALLY_FILLED]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only pending or partially filled trades can be cancelled",
        )

    trade.status = OrderStatus.CANCELLED
    trade.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(trade)

    return PaperTradeResponse.model_validate(trade)