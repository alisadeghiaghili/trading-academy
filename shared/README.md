# trading-academy-shared

Shared Python analysis library for the **Trading Academy** trading
education platform: technical indicators, chart-pattern detectors, a
backtesting engine, market-data fetchers, and risk/position-sizing
helpers.

> **Disclaimer:** every signal, indicator and pattern detector in this
> library is an **educational heuristic**. Nothing here is calibrated,
> production-grade investment advice, or a guarantee of future results.
> Confidence values are heuristic scores clamped to [0, 1], not
> probabilities. Do not trade live on these signals without independent
> validation.

## Installation

From this `shared/` directory (Python >= 3.11):

```bash
pip install -e .
```

Runtime dependencies: `pandas`, `numpy`, `scipy`, `httpx`. The library
imports with plain pandas/numpy — no TA-Lib C library required.

## Usage

```python
import pandas as pd
from trading_academy.analysis.technical import rsi, add_all_indicators
from trading_academy.backtest import BacktestEngine, Order, OrderSide, OrderType

# Indicators (RSI uses Wilder smoothing, matching reference platforms)
rsi_14 = rsi(df["close"], 14)

# Backtest: market data is a dict of symbol -> OHLCV DataFrame
# (columns: timestamp-indexed open/high/low/close/volume).
# bar_minutes tells the engine how to annualize metrics
# ('1h' -> 60, '1d' -> 1440, '15m' -> 15).
engine = BacktestEngine(initial_capital=100_000, bar_minutes=60)

def my_strategy(data, current_idx, engine):
    # `data` contains only bars STRICTLY BEFORE the current bar;
    # orders returned here execute at the current bar's OPEN.
    closes = data["BTC/USDT"]["close"]
    if len(closes) >= 20 and closes.iloc[-1] > closes.iloc[-20:].max():
        return [Order(symbol="BTC/USDT", side=OrderSide.BUY, quantity=1.0,
                      order_type=OrderType.MARKET)]
    return []

result = engine.run({"BTC/USDT": df}, my_strategy)
print(result.metrics["sharpe_ratio"], result.metrics["max_drawdown"])
```

Walk-forward analysis with per-fold parameter optimization:

```python
from trading_academy.backtest import run_walk_forward

wf = run_walk_forward(
    data,
    strategy_factory=lambda p: lambda d, i, e: [],  # your factory
    param_grid={"fast": [5, 10], "slow": [20, 50]},
    train_fraction=0.7,
    test_fraction=0.3,
    bar_minutes=60,
)
for fold in wf["folds"]:
    print(fold["best_params"], fold["result"].total_return_pct)
print(wf["aggregate"])
```

## Package layout

- `trading_academy.analysis.technical` — indicators & pattern detectors
- `trading_academy.backtest` — event-driven backtesting engine
- `trading_academy.data_fetchers` — Binance / CoinGecko fetchers
  (CoinGecko provides price-only data; it has no OHLCV candles)
- `trading_academy.risk` — position sizing, VaR, risk metrics