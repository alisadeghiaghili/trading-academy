"""Backtesting engine.

Fill model (post-audit, no lookahead):
-------------------------------------
* The strategy is called once per bar and receives market data containing
  ONLY bars strictly BEFORE the current bar; the orders it returns are
  executed at the CURRENT bar's open.
* MARKET orders fill at the current bar's open, adjusted by slippage
  (buy: open * (1 + slippage); sell: open * (1 - slippage)). Slippage is
  applied exactly once, at fill time, and is baked into the fill price.
* LIMIT orders: a buy limit fills at min(bar_open, limit_price) when the
  bar's low <= limit; a sell limit fills at max(bar_open, limit) when the
  bar's high >= limit. Limit fills execute at the limit price (or a more
  favorable open) and carry no slippage.
* STOP orders arm on the bar AFTER placement and trigger on any later bar
  where price crosses the stop (buy stop: bar high >= stop_price; sell
  stop: bar low <= stop_price), filling at that bar's open with slippage.
  Untriggered stops expire when the run ends.
* STOP_LIMIT orders are not supported and are never filled.
* Commission is charged separately on both legs (entry and exit) and is
  included in Trade.pnl; slippage is never re-applied to costs.

Annualization:
--------------
Metrics are annualized from ``bar_minutes`` (minutes per bar; callers pass
e.g. 60 for '1h', 1440 for '1d', 15 for '15m'):

    periods_per_year = 365 * 24 * 60 / bar_minutes

periods_per_year is used for the annualized return, Sharpe (per-bar std *
sqrt(periods_per_year)), Sortino and Calmar ratios.

This is an educational backtesting engine; results are not investment advice.
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Optional, Callable, Any, Tuple
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime, timezone


class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


@dataclass
class Order:
    """Order representation."""

    symbol: str
    side: OrderSide
    quantity: float
    order_type: OrderType = OrderType.MARKET
    price: Optional[float] = None
    stop_price: Optional[float] = None
    timestamp: Optional[datetime] = None
    tag: str = ""


@dataclass
class Position:
    """Position representation."""

    symbol: str
    quantity: float = 0.0
    entry_price: float = 0.0
    current_price: float = 0.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    entry_time: Optional[datetime] = None
    fees_paid: float = 0.0

    def update_price(self, price: float) -> None:
        """Update current price and unrealized PnL."""
        self.current_price = price
        self.unrealized_pnl = (price - self.entry_price) * self.quantity


@dataclass
class Trade:
    """Completed trade record.

    ``side`` is the side of the order that CLOSED the position (SELL for a
    normal or forced close of a long position). ``entry_time`` / ``exit_time``
    are the actual timestamps of the entry and exit fills, so durations are
    meaningful. ``entry_price`` / ``exit_price`` already include slippage
    (applied once, at fill time); ``commission`` covers both legs.
    """

    symbol: str
    side: OrderSide
    entry_price: float
    exit_price: float
    quantity: float
    entry_time: datetime
    exit_time: datetime
    pnl: float
    pnl_pct: float
    commission: float
    tag: str = ""


@dataclass
class BacktestResult:
    """Backtest results."""

    initial_capital: float
    final_capital: float
    total_return: float
    total_return_pct: float
    trades: List[Trade] = field(default_factory=list)
    equity_curve: pd.Series = field(default_factory=pd.Series)
    drawdown_curve: pd.Series = field(default_factory=pd.Series)
    metrics: Dict[str, float] = field(default_factory=dict)
    bar_minutes: float = 60.0

    @property
    def periods_per_year(self) -> float:
        """Bars per year implied by ``bar_minutes`` (365*24*60/bar_minutes)."""
        if self.bar_minutes <= 0:
            return float("nan")
        return 365.0 * 24.0 * 60.0 / self.bar_minutes

    def __post_init__(self):
        if isinstance(self.equity_curve, pd.Series) and len(self.equity_curve) > 0:
            self._calculate_metrics()

    def _calculate_metrics(self) -> None:
        """Calculate performance metrics.

        Annualization uses ``periods_per_year`` derived from ``bar_minutes``
        (see module docstring) instead of assuming every bar is a day.
        """
        returns = self.equity_curve.pct_change().dropna()

        if len(returns) == 0:
            return

        periods_per_year = self.periods_per_year

        # Basic metrics
        self.metrics["total_trades"] = len(self.trades)
        self.metrics["winning_trades"] = len([t for t in self.trades if t.pnl > 0])
        self.metrics["losing_trades"] = len([t for t in self.trades if t.pnl < 0])
        self.metrics["win_rate"] = self.metrics["winning_trades"] / self.metrics["total_trades"] if self.metrics["total_trades"] > 0 else 0

        # PnL metrics
        wins = [t.pnl for t in self.trades if t.pnl > 0]
        losses = [t.pnl for t in self.trades if t.pnl < 0]
        self.metrics["avg_win"] = np.mean(wins) if wins else 0
        self.metrics["avg_loss"] = np.mean(losses) if losses else 0
        self.metrics["profit_factor"] = abs(np.sum(wins) / np.sum(losses)) if losses else float('inf')
        self.metrics["expectancy"] = (self.metrics["win_rate"] * self.metrics["avg_win"]) + ((1 - self.metrics["win_rate"]) * self.metrics["avg_loss"])

        # Return metrics
        self.metrics["total_return"] = self.total_return_pct
        self.metrics["annualized_return"] = (1 + self.total_return_pct) ** (periods_per_year / len(self.equity_curve)) - 1 if len(self.equity_curve) > 0 else 0

        # Risk metrics
        volatility = returns.std() * np.sqrt(periods_per_year)
        downside_returns = returns[returns < 0]
        downside_vol = downside_returns.std() * np.sqrt(periods_per_year) if len(downside_returns) > 0 else 0

        excess_returns = returns - 0.02 / periods_per_year
        self.metrics["sharpe_ratio"] = excess_returns.mean() / returns.std() * np.sqrt(periods_per_year) if returns.std() > 0 else 0
        self.metrics["sortino_ratio"] = excess_returns.mean() / downside_returns.std() * np.sqrt(periods_per_year) if len(downside_returns) > 0 and downside_returns.std() > 0 else 0

        # Drawdown
        cumulative = (1 + returns).cumprod()
        running_max = cumulative.expanding().max()
        drawdown = (cumulative - running_max) / running_max
        self.metrics["max_drawdown"] = drawdown.min()
        self.metrics["calmar_ratio"] = (self.metrics["annualized_return"] / abs(self.metrics["max_drawdown"])) if self.metrics["max_drawdown"] != 0 else 0

        # Streaks
        current_streak = 0
        max_win_streak = 0
        max_loss_streak = 0
        for t in self.trades:
            if t.pnl > 0:
                current_streak = max(0, current_streak) + 1
                max_win_streak = max(max_win_streak, current_streak)
            else:
                current_streak = min(0, current_streak) - 1
                max_loss_streak = max(max_loss_streak, abs(current_streak))

        self.metrics["max_win_streak"] = max_win_streak
        self.metrics["max_loss_streak"] = max_loss_streak

        # Trade duration
        if self.trades:
            durations = [(t.exit_time - t.entry_time).total_seconds() / 3600 for t in self.trades]
            self.metrics["avg_trade_duration_hours"] = np.mean(durations)


class BacktestEngine:
    """Event-driven backtesting engine with a documented, lookahead-free fill model."""

    def __init__(
        self,
        initial_capital: float = 100000,
        commission: float = 0.001,
        slippage: float = 0.0005,
        margin_requirement: float = 1.0,
        bar_minutes: int = 60,
    ):
        """Initialize backtest engine.

        Args:
            initial_capital: Starting capital.
            commission: Commission rate (e.g., 0.001 for 0.1%).
            slippage: Slippage rate (applied once, at fill time).
            margin_requirement: Margin requirement (1.0 = no leverage).
            bar_minutes: Minutes per bar, used to annualize metrics
                (e.g. 60 for '1h', 1440 for '1d', 15 for '15m').
        """
        self.initial_capital = initial_capital
        self.commission = commission
        self.slippage = slippage
        self.margin_requirement = margin_requirement
        self.bar_minutes = bar_minutes

        self._reset_state()

    def _reset_state(self) -> None:
        """Reset per-run state (engine is reusable across runs)."""
        self.capital = self.initial_capital
        self.positions: Dict[str, Position] = {}
        self.trades: List[Trade] = []
        self._equity_points: List[Tuple[datetime, float]] = []
        self._pending_stops: List[Tuple[Order, int]] = []

    @property
    def equity_curve(self) -> List[float]:
        """Equity values recorded once per bar (read-only view of run state)."""
        return [equity for _, equity in self._equity_points]

    @property
    def timestamps(self) -> List[datetime]:
        """Bar timestamps matching ``equity_curve`` (read-only view)."""
        return [timestamp for timestamp, _ in self._equity_points]

    def run(
        self,
        data: Dict[str, pd.DataFrame],
        strategy: Callable[[Dict[str, pd.DataFrame], int, "BacktestEngine"], List[Order]],
        start_idx: int = 0,
        end_idx: Optional[int] = None,
    ) -> BacktestResult:
        """Run backtest.

        The strategy receives, for every bar, market data containing only
        bars STRICTLY BEFORE the current bar (no lookahead); orders it
        returns execute at the current bar's open (see module docstring).

        Args:
            data: Dict of symbol -> OHLCV DataFrame with DatetimeIndex and
                open/high/low/close/volume columns (no duplicate timestamps).
            strategy: Function(data, current_idx, engine) -> List[Order].
            start_idx: Start index.
            end_idx: End index (None for all).

        Returns:
            BacktestResult.
        """
        # Align all data to common index
        common_index = None
        for df in data.values():
            if common_index is None:
                common_index = df.index
            else:
                common_index = common_index.intersection(df.index)

        if len(common_index) == 0:
            raise ValueError("No common timestamps in data")

        common_index = common_index[start_idx:end_idx]

        if len(common_index) == 0:
            raise ValueError("Empty backtest window")

        self._reset_state()

        for i, timestamp in enumerate(common_index):
            current_idx = start_idx + i

            # 1) Pending stop orders may trigger on bars AFTER placement.
            self._check_pending_stops(timestamp, i, data)

            # 2) Strategy sees only bars strictly before the current bar.
            if i == 0:
                current_data = {symbol: df.iloc[:0] for symbol, df in data.items()}
            else:
                prev_ts = common_index[i - 1]
                current_data = {symbol: df.loc[:prev_ts] for symbol, df in data.items()}

            # 3) Generate orders and execute them at the current bar's open.
            orders = strategy(current_data, current_idx, self)
            for order in orders:
                self._execute_order(order, timestamp, i, data)

            # 4) Mark positions to market at the close and record the equity
            #    point for this bar (first point is seeded at the first bar).
            for symbol, position in self.positions.items():
                if symbol in data:
                    position.update_price(data[symbol].loc[timestamp, "close"])

            equity = self.capital + sum(p.unrealized_pnl for p in self.positions.values())
            self._equity_points.append((timestamp, equity))

        # Close all positions at the final bar's close
        final_timestamp = common_index[-1]
        for symbol, position in list(self.positions.items()):
            if position.quantity != 0:
                price = data[symbol].loc[final_timestamp, "close"]
                self._close_position(symbol, price, final_timestamp)

        # Final equity reflects closed positions
        if self._equity_points:
            final_equity = self.capital + sum(p.unrealized_pnl for p in self.positions.values())
            last_ts, _ = self._equity_points[-1]
            self._equity_points[-1] = (last_ts, final_equity)

        return self._create_result()

    def _execute_order(self, order: Order, timestamp: datetime, bar_position: int, data: Dict[str, pd.DataFrame]) -> None:
        """Execute an order at the current bar's open (stops are armed instead)."""
        if order.symbol not in data:
            return

        if order.order_type == OrderType.STOP:
            # Stop orders arm now and may trigger only on later bars.
            self._pending_stops.append((order, bar_position))
            return

        if order.order_type == OrderType.STOP_LIMIT:
            return  # Not supported by this engine

        current_bar = data[order.symbol].loc[timestamp]
        price = self._get_fill_price(order, current_bar)

        if price is None:
            return

        self._apply_fill(order, price, timestamp)

    def _check_pending_stops(self, timestamp: datetime, bar_position: int, data: Dict[str, pd.DataFrame]) -> None:
        """Trigger pending stop orders on bars after placement, at the bar's open."""
        if not self._pending_stops:
            return

        still_pending: List[Tuple[Order, int]] = []
        for order, placed_at in self._pending_stops:
            if placed_at >= bar_position:
                still_pending.append((order, placed_at))
                continue
            if order.symbol not in data:
                continue
            bar = data[order.symbol].loc[timestamp]
            fill = None
            if order.side == OrderSide.BUY and order.stop_price is not None and bar["high"] >= order.stop_price:
                fill = bar["open"] * (1.0 + self.slippage)
            elif order.side == OrderSide.SELL and order.stop_price is not None and bar["low"] <= order.stop_price:
                fill = bar["open"] * (1.0 - self.slippage)
            if fill is None:
                still_pending.append((order, placed_at))
            else:
                self._apply_fill(order, fill, timestamp)
        self._pending_stops = still_pending

    def _get_fill_price(self, order: Order, bar: pd.Series) -> Optional[float]:
        """Get fill price based on order type (market/limit fill at the bar's open)."""
        if order.order_type == OrderType.MARKET:
            if order.side == OrderSide.BUY:
                return bar["open"] * (1.0 + self.slippage)
            return bar["open"] * (1.0 - self.slippage)

        elif order.order_type == OrderType.LIMIT:
            if order.price is None:
                return None
            if order.side == OrderSide.BUY and bar["low"] <= order.price:
                return min(bar["open"], order.price)
            elif order.side == OrderSide.SELL and bar["high"] >= order.price:
                return max(bar["open"], order.price)
            return None

        return None

    def _apply_fill(self, order: Order, fill_price: float, timestamp: datetime) -> None:
        """Apply a fill: slippage is already baked into ``fill_price``."""
        quantity = order.quantity
        if quantity <= 0:
            return

        if order.side == OrderSide.BUY:
            cost = quantity * fill_price * (1.0 + self.commission)
            if cost > self.capital * self.margin_requirement:
                return  # Insufficient capital

            fee = quantity * fill_price * self.commission
            self.capital -= cost

            if order.symbol in self.positions:
                pos = self.positions[order.symbol]
                total_qty = pos.quantity + quantity
                pos.entry_price = (pos.entry_price * pos.quantity + fill_price * quantity) / total_qty
                pos.quantity = total_qty
                pos.fees_paid += fee
                if pos.entry_time is None:
                    pos.entry_time = timestamp
            else:
                self.positions[order.symbol] = Position(
                    symbol=order.symbol,
                    quantity=quantity,
                    entry_price=fill_price,
                    current_price=fill_price,
                    entry_time=timestamp,
                    fees_paid=fee,
                )

        elif order.side == OrderSide.SELL:
            if order.symbol not in self.positions:
                return  # No position to sell

            pos = self.positions[order.symbol]
            sell_qty = min(quantity, pos.quantity)

            if sell_qty <= 0:
                return

            proceeds = sell_qty * fill_price * (1.0 - self.commission)
            self.capital += proceeds

            # Commission on both legs; slippage is already in the fill prices.
            exit_fee = sell_qty * fill_price * self.commission
            entry_fee_per_unit = pos.fees_paid / pos.quantity if pos.quantity > 0 else 0.0
            allocated_entry_fee = entry_fee_per_unit * sell_qty
            total_commission = exit_fee + allocated_entry_fee
            pos.fees_paid -= allocated_entry_fee

            realized_pnl = (fill_price - pos.entry_price) * sell_qty - total_commission
            pos.realized_pnl += realized_pnl

            # Record trade with ACTUAL entry/exit times and the closing order's side.
            self.trades.append(Trade(
                symbol=order.symbol,
                side=order.side,
                entry_price=pos.entry_price,
                exit_price=fill_price,
                quantity=sell_qty,
                entry_time=pos.entry_time if pos.entry_time is not None else timestamp,
                exit_time=timestamp,
                pnl=realized_pnl,
                pnl_pct=(fill_price - pos.entry_price) / pos.entry_price if pos.entry_price else 0.0,
                commission=total_commission,
                tag=order.tag,
            ))

            pos.quantity -= sell_qty
            if pos.quantity <= 0:
                del self.positions[order.symbol]

    def _close_position(self, symbol: str, price: float, timestamp: datetime) -> None:
        """Close a position completely at the end of the run (forced sell)."""
        if symbol not in self.positions:
            return

        pos = self.positions[symbol]
        if pos.quantity == 0:
            return

        fill_price = price * (1.0 - self.slippage)  # Forced close is a sell
        proceeds = pos.quantity * fill_price * (1.0 - self.commission)
        self.capital += proceeds

        exit_fee = pos.quantity * fill_price * self.commission
        entry_fee_per_unit = pos.fees_paid / pos.quantity if pos.quantity > 0 else 0.0
        allocated_entry_fee = entry_fee_per_unit * pos.quantity
        total_commission = exit_fee + allocated_entry_fee

        realized_pnl = (fill_price - pos.entry_price) * pos.quantity - total_commission
        pos.realized_pnl += realized_pnl

        self.trades.append(Trade(
            symbol=symbol,
            side=OrderSide.SELL,
            entry_price=pos.entry_price,
            exit_price=fill_price,
            quantity=pos.quantity,
            entry_time=pos.entry_time if pos.entry_time is not None else timestamp,
            exit_time=timestamp,
            pnl=realized_pnl,
            pnl_pct=(fill_price - pos.entry_price) / pos.entry_price if pos.entry_price else 0.0,
            commission=total_commission,
            tag="forced_close",
        ))

        del self.positions[symbol]

    def _create_result(self) -> "BacktestResult":
        """Create backtest result object from recorded (timestamp, equity) pairs."""
        timestamps = [ts for ts, _ in self._equity_points]
        values = [equity for _, equity in self._equity_points]

        if timestamps:
            equity_series = pd.Series(values, index=timestamps, dtype=float)
            final_capital = values[-1]
        else:
            equity_series = pd.Series(dtype=float)
            final_capital = self.initial_capital

        return BacktestResult(
            initial_capital=self.initial_capital,
            final_capital=final_capital,
            total_return=final_capital - self.initial_capital,
            total_return_pct=(final_capital - self.initial_capital) / self.initial_capital if self.initial_capital else 0.0,
            trades=self.trades,
            equity_curve=equity_series,
            drawdown_curve=self._calculate_drawdown(equity_series),
            bar_minutes=self.bar_minutes,
        )

    def _calculate_drawdown(self, equity: pd.Series) -> pd.Series:
        """Calculate drawdown series."""
        if len(equity) == 0:
            return pd.Series(dtype=float)
        running_max = equity.expanding().max()
        return (equity - running_max) / running_max


def _aggregate_fold_metrics(folds: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate metrics across walk-forward folds."""
    if not folds:
        return {}

    results = [fold["result"] for fold in folds]
    total_trades = sum(len(r.trades) for r in results)
    wins = sum(1 for r in results for t in r.trades if t.pnl > 0)

    return {
        "num_folds": len(folds),
        "total_trades": total_trades,
        "win_rate": wins / total_trades if total_trades else 0.0,
        "mean_total_return_pct": float(np.mean([r.total_return_pct for r in results])),
        "mean_annualized_return": float(np.mean([r.metrics.get("annualized_return", 0.0) for r in results])),
        "mean_sharpe_ratio": float(np.mean([r.metrics.get("sharpe_ratio", 0.0) for r in results])),
        "mean_max_drawdown": float(np.mean([r.metrics.get("max_drawdown", 0.0) for r in results])),
    }


def run_walk_forward(
    data: Dict[str, pd.DataFrame],
    strategy: Optional[Callable] = None,
    train_window: int = 252,
    test_window: int = 63,
    step: int = 21,
    strategy_factory: Optional[Callable[[Dict], Callable]] = None,
    param_grid: Optional[Dict[str, List]] = None,
    metric: str = "sharpe_ratio",
    train_fraction: Optional[float] = None,
    test_fraction: Optional[float] = None,
    **engine_kwargs,
) -> Dict[str, Any]:
    """Run walk-forward backtest with per-fold parameter optimization.

    On each fold, when ``strategy_factory`` and ``param_grid`` are given,
    ``optimize_parameters`` is run RESTRICTED TO THE TRAIN WINDOW to pick
    the best parameters; the strategy built from those parameters is then
    run on the TEST window. Without a factory, the provided ``strategy``
    is run directly on each test window (backwards-compatible behavior).

    Window resolution: ``train_window``/``test_window`` are absolute bar
    counts; alternatively pass ``train_fraction``/``test_fraction`` (share
    of the total bars, e.g. 0.7/0.3) and the windows are derived from the
    data length. Fractions take precedence when given.

    Args:
        data: Market data.
        strategy: Strategy function (used when no strategy_factory is given).
        train_window: Training window size in bars.
        test_window: Test window size in bars.
        step: Step size between folds in bars.
        strategy_factory: Function(params dict) -> strategy function.
        param_grid: Dict of parameter name -> list of values (optimization).
        metric: Metric optimized on the train window.
        train_fraction: Optional train-window fraction of total bars.
        test_fraction: Optional test-window fraction of total bars.
        **engine_kwargs: Arguments for BacktestEngine (e.g. bar_minutes).

    Returns:
        Dict with:
          - "folds": list of per-fold dicts with keys "train_window"
            (start, end), "test_window" (start, end), "best_params",
            "best_score" and "result" (BacktestResult of the test window).
          - "aggregate": aggregated metrics across folds.
    """
    common_len = min(len(df) for df in data.values())

    if train_fraction is not None:
        train_len = max(1, int(common_len * train_fraction))
    else:
        train_len = train_window

    if test_fraction is not None:
        test_len = max(1, int(common_len * test_fraction))
    else:
        test_len = test_window

    if strategy_factory is None and strategy is None:
        raise ValueError("run_walk_forward requires either strategy or (strategy_factory and param_grid)")

    folds: List[Dict[str, Any]] = []
    start = 0
    while start + train_len + test_len <= common_len:
        train_end = start + train_len
        test_end = train_end + test_len

        train_data = {symbol: df.iloc[start:train_end] for symbol, df in data.items()}
        test_data = {symbol: df.iloc[train_end:test_end] for symbol, df in data.items()}

        best_params: Optional[Dict[str, Any]] = None
        best_score: Optional[float] = None
        if strategy_factory is not None and param_grid:
            optimization = optimize_parameters(
                train_data, strategy_factory, param_grid, metric=metric, **engine_kwargs
            )
            best_params = optimization["best_params"]
            best_score = optimization["best_score"]
            fold_strategy = strategy_factory(best_params)
        else:
            fold_strategy = strategy

        engine = BacktestEngine(**engine_kwargs)
        result = engine.run(test_data, fold_strategy)

        folds.append({
            "train_window": (start, train_end),
            "test_window": (train_end, test_end),
            "best_params": best_params,
            "best_score": best_score,
            "result": result,
        })

        start += step

    return {"folds": folds, "aggregate": _aggregate_fold_metrics(folds)}


def optimize_parameters(
    data: Dict[str, pd.DataFrame],
    strategy_factory: Callable[[Dict], Callable],
    param_grid: Dict[str, List],
    metric: str = "sharpe_ratio",
    **engine_kwargs
) -> Dict[str, Any]:
    """Optimize strategy parameters.

    Args:
        data: Market data.
        strategy_factory: Function that takes params dict and returns strategy function.
        param_grid: Dict of parameter name -> list of values.
        metric: Metric to optimize.
        **engine_kwargs: Arguments for BacktestEngine.

    Returns:
        Dict with best parameters and results.
    """
    from itertools import product

    param_names = list(param_grid.keys())
    param_values = list(param_grid.values())

    best_score = -np.inf
    best_params = None
    best_result = None
    all_results = []

    for combo in product(*param_values):
        params = dict(zip(param_names, combo))
        strategy = strategy_factory(params)

        engine = BacktestEngine(**engine_kwargs)
        result = engine.run(data, strategy)

        score = result.metrics.get(metric, -np.inf)

        all_results.append({
            "params": params,
            "score": score,
            "metrics": result.metrics,
        })

        if score > best_score:
            best_score = score
            best_params = params
            best_result = result

    return {
        "best_params": best_params,
        "best_score": best_score,
        "best_result": best_result,
        "all_results": all_results,
    }