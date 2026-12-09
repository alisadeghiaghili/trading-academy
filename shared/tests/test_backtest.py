"""Tests for the backtesting engine (shared/trading_academy/backtest/engine.py)."""

import numpy as np
import pandas as pd
import pytest

from trading_academy.backtest.engine import (
    BacktestEngine,
    BacktestResult,
    Order,
    OrderSide,
    OrderType,
    optimize_parameters,
    run_walk_forward,
)


def make_ohlcv(n: int = 300, seed: int = 42, start_price: float = 100.0) -> pd.DataFrame:
    """Synthetic hourly OHLCV DataFrame (random walk with slight drift)."""
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0005, 0.02, n)
    close = start_price * np.exp(np.cumsum(returns))
    open_ = np.concatenate([[start_price], close[:-1]])
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0.0, 0.005, n)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0.0, 0.005, n)))
    volume = rng.uniform(100.0, 1000.0, n)
    index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=index,
    )


def buy_hold_strategy(data, current_idx, engine):
    """Buy at bar 10 (when 10 prior bars are visible), sell at bar 200."""
    orders = []
    closes = data["BTC/USDT"]["close"]
    if len(closes) == 10:
        orders.append(
            Order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=10.0,
                  order_type=OrderType.MARKET, tag="entry")
        )
    elif len(closes) == 200:
        orders.append(
            Order(symbol="BTC/USDT", side=OrderSide.SELL, quantity=10.0,
                  order_type=OrderType.MARKET, tag="exit")
        )
    return orders


def make_ma_strategy(fast: int, slow: int):
    """Moving-average crossover strategy factory for walk-forward tests."""

    def strategy(data, current_idx, engine):
        closes = data["BTC/USDT"]["close"]
        if len(closes) < slow + 1:
            return []
        fast_ma = closes.iloc[-fast:].mean()
        slow_ma = closes.iloc[-slow:].mean()
        prev_fast_ma = closes.iloc[-fast - 1:-1].mean()
        prev_slow_ma = closes.iloc[-slow - 1:-1].mean()

        position = engine.positions.get("BTC/USDT")
        orders = []
        if position is None and fast_ma > slow_ma and prev_fast_ma <= prev_slow_ma:
            orders.append(Order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=5.0))
        elif position is not None and fast_ma < slow_ma and prev_fast_ma >= prev_slow_ma:
            orders.append(Order(symbol="BTC/USDT", side=OrderSide.SELL, quantity=5.0))
        return orders

    return strategy


class TestEngineRun:
    def test_runs_end_to_end_without_crash(self):
        df = make_ohlcv(300)
        engine = BacktestEngine(bar_minutes=60)
        result = engine.run({"BTC/USDT": df}, buy_hold_strategy)

        assert isinstance(result, BacktestResult)
        assert result.initial_capital == 100000
        assert result.final_capital > 0

    def test_equity_curve_length_matches_timestamps(self):
        df = make_ohlcv(300)
        engine = BacktestEngine(bar_minutes=60)
        result = engine.run({"BTC/USDT": df}, buy_hold_strategy)

        # One equity point per bar — the old N+1 vs N crash is fixed.
        assert len(result.equity_curve) == len(df)
        assert len(result.drawdown_curve) == len(df)
        assert list(result.equity_curve.index) == list(df.index)

    def test_no_lookahead_orders_fill_at_current_bar_open(self):
        df = make_ohlcv(300)
        slippage = 0.0005
        engine = BacktestEngine(slippage=slippage, bar_minutes=60)
        result = engine.run({"BTC/USDT": df}, buy_hold_strategy)

        assert len(result.trades) == 1
        trade = result.trades[0]

        # Entry executed at bar 10's OPEN (the bar after the signal), not close.
        assert trade.entry_time == df.index[10]
        assert trade.entry_price == pytest.approx(df["open"].iloc[10] * (1 + slippage))
        # Exit executed at bar 200's open.
        assert trade.exit_time == df.index[200]
        assert trade.exit_price == pytest.approx(df["open"].iloc[200] * (1 - slippage))
        # Actual side from the closing order, and real durations.
        assert trade.side == OrderSide.SELL
        assert trade.exit_time > trade.entry_time

    def test_slippage_applied_once_and_commission_in_pnl(self):
        df = make_ohlcv(300)
        engine = BacktestEngine(commission=0.001, slippage=0.0005, bar_minutes=60)
        result = engine.run({"BTC/USDT": df}, buy_hold_strategy)

        trade = result.trades[0]
        gross = (trade.exit_price - trade.entry_price) * trade.quantity
        # Slippage is baked into the fill prices; commission is charged once
        # per leg and subtracted from pnl (no double counting).
        assert trade.commission > 0
        assert trade.pnl == pytest.approx(gross - trade.commission)

    def test_stop_order_arms_after_placement_and_triggers_later(self):
        # Strongly rising series so a buy stop placed at bar 5 triggers later.
        n = 60
        close = 100.0 * np.exp(np.cumsum(np.full(n, 0.01)))
        index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
        df = pd.DataFrame(
            {
                "open": close * 0.999,
                "high": close * 1.002,
                "low": close * 0.998,
                "close": close,
                "volume": np.full(n, 500.0),
            },
            index=index,
        )

        stop_price = float(close[6]) * 1.001

        def stop_strategy(data, current_idx, engine):
            if len(data["BTC/USDT"]["close"]) == 5:
                return [
                    Order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=1.0,
                          order_type=OrderType.STOP, stop_price=stop_price)
                ]
            return []

        engine = BacktestEngine(slippage=0.001, bar_minutes=60)
        result = engine.run({"BTC/USDT": df}, stop_strategy)

        # The stop did NOT fill on its placement bar; it armed and filled on a
        # later bar at that bar's open.
        assert len(result.trades) == 1
        trade = result.trades[0]
        assert trade.tag == "forced_close"
        assert trade.entry_time > df.index[5]
        assert trade.entry_time != df.index[5]

    def test_metrics_annualization_uses_bar_minutes(self):
        df = make_ohlcv(300)

        hourly = BacktestEngine(bar_minutes=60).run({"BTC/USDT": df}, buy_hold_strategy)
        daily = BacktestEngine(bar_minutes=1440).run({"BTC/USDT": df}, buy_hold_strategy)

        ppy_hourly = hourly.periods_per_year  # 365*24 = 8760
        ppy_daily = daily.periods_per_year    # 365
        assert ppy_hourly == pytest.approx(365.0 * 24.0)
        assert ppy_daily == pytest.approx(365.0)

        # Same trade path, different annualization -> different annualized returns.
        assert hourly.metrics["annualized_return"] != pytest.approx(
            daily.metrics["annualized_return"]
        )

        # Explicit formula check: (1 + total_return_pct) ** (ppy / n_bars) - 1.
        n_bars = len(hourly.equity_curve)
        expected = (1 + hourly.total_return_pct) ** (ppy_hourly / n_bars) - 1
        assert hourly.metrics["annualized_return"] == pytest.approx(expected)

    def test_engine_is_reusable(self):
        df = make_ohlcv(300)
        engine = BacktestEngine(bar_minutes=60)
        first = engine.run({"BTC/USDT": df}, buy_hold_strategy)
        second = engine.run({"BTC/USDT": df}, buy_hold_strategy)
        assert first.final_capital == pytest.approx(second.final_capital)
        assert len(first.trades) == len(second.trades)


class TestWalkForward:
    def test_walk_forward_optimizes_on_train_and_tests_on_test(self):
        df = make_ohlcv(400)
        wf = run_walk_forward(
            {"BTC/USDT": df},
            strategy_factory=lambda p: make_ma_strategy(p["fast"], p["slow"]),
            param_grid={"fast": [5, 10], "slow": [30, 60]},
            train_window=200,
            test_window=80,
            step=40,
            metric="sharpe_ratio",
            bar_minutes=60,
        )

        assert "folds" in wf and "aggregate" in wf
        assert len(wf["folds"]) >= 2
        for fold in wf["folds"]:
            assert fold["best_params"] is not None
            assert set(fold["best_params"].keys()) == {"fast", "slow"}
            assert isinstance(fold["result"], BacktestResult)
            train_start, train_end = fold["train_window"]
            test_start, test_end = fold["test_window"]
            assert train_end == test_start  # train window immediately precedes test
            assert len(fold["result"].equity_curve) == test_end - test_start
        assert wf["aggregate"]["num_folds"] == len(wf["folds"])

    def test_walk_forward_fraction_windows(self):
        df = make_ohlcv(400)
        wf = run_walk_forward(
            {"BTC/USDT": df},
            strategy_factory=lambda p: make_ma_strategy(p["fast"], p["slow"]),
            param_grid={"fast": [5], "slow": [30]},
            train_fraction=0.7,
            test_fraction=0.3,
            step=40,
            bar_minutes=60,
        )
        assert len(wf["folds"]) >= 1
        fold = wf["folds"][0]
        train_len = fold["train_window"][1] - fold["train_window"][0]
        test_len = fold["test_window"][1] - fold["test_window"][0]
        assert train_len == int(400 * 0.7)
        assert test_len == int(400 * 0.3)

    def test_walk_forward_plain_strategy_backwards_compatible(self):
        df = make_ohlcv(400)
        wf = run_walk_forward(
            {"BTC/USDT": df},
            strategy=buy_hold_strategy,
            train_window=200,
            test_window=80,
            step=40,
        )
        assert len(wf["folds"]) >= 2
        for fold in wf["folds"]:
            assert fold["best_params"] is None  # no optimization requested
            assert isinstance(fold["result"], BacktestResult)


class TestOptimizeParameters:
    def test_optimize_returns_best_params(self):
        df = make_ohlcv(300)
        opt = optimize_parameters(
            {"BTC/USDT": df},
            strategy_factory=lambda p: make_ma_strategy(p["fast"], p["slow"]),
            param_grid={"fast": [5, 10], "slow": [30, 60]},
            metric="sharpe_ratio",
            bar_minutes=60,
        )
        assert opt["best_params"] is not None
        assert len(opt["all_results"]) == 4
        assert opt["best_score"] >= max(r["score"] for r in opt["all_results"]) - 1e-12