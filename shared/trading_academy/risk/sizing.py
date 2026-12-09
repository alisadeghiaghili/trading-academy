"""Risk management and position sizing."""

import numpy as np
import pandas as pd
from statistics import NormalDist
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from enum import Enum


class SizingMethod(str, Enum):
    """Position sizing methods."""

    FIXED_FRACTIONAL = "fixed_fractional"
    KELLY = "kelly"
    VOLATILITY_BASED = "volatility_based"
    FIXED_RISK = "fixed_risk"
    OPTIMAL_F = "optimal_f"
    CONSTANT_LEVERAGE = "constant_leverage"


@dataclass
class PositionSizeResult:
    """Position sizing calculation result."""

    size: float  # Position size in base currency
    size_pct: float  # As percentage of equity
    risk_amount: float  # Risk in base currency
    risk_pct: float  # Risk as percentage of equity
    shares: float  # Number of shares/contracts
    method: SizingMethod


def fixed_fractional_size(
    equity: float,
    risk_pct: float,
    entry_price: float,
    stop_price: float,
    contract_multiplier: float = 1.0,
) -> PositionSizeResult:
    """Fixed fractional position sizing.

    Args:
        equity: Total account equity.
        risk_pct: Risk per trade as percentage (e.g., 0.02 for 2%).
        entry_price: Entry price.
        stop_price: Stop loss price.
        contract_multiplier: Contract multiplier (for futures).

    Returns:
        PositionSizeResult with calculated size.
    """
    risk_per_share = abs(entry_price - stop_price)
    if risk_per_share == 0:
        return PositionSizeResult(0, 0, 0, 0, 0, SizingMethod.FIXED_FRACTIONAL)

    risk_amount = equity * risk_pct
    shares = risk_amount / risk_per_share
    size = shares * entry_price * contract_multiplier
    size_pct = size / equity

    return PositionSizeResult(
        size=size,
        size_pct=size_pct,
        risk_amount=risk_amount,
        risk_pct=risk_pct,
        shares=shares,
        method=SizingMethod.FIXED_FRACTIONAL,
    )


def kelly_wager_fraction(
    win_rate: float,
    avg_win: float,
    avg_loss: float,
    max_fraction: float = 1.0,
) -> float:
    """Kelly criterion as a WAGER fraction.

    The Kelly fraction f* is the share of equity to wager on a trade — i.e.
    the amount LOST if the position is stopped out. For a bet with win
    probability p and payoff ratio b = avg_win / avg_loss (q = 1 - p):

        f* = (b * p - q) / b

    The result is clamped to [0, max_fraction] and 0.0 is returned for
    invalid inputs or non-positive edge. This is the fraction to wager —
    NOT the position notional; convert it with :func:`kelly_position_size`
    (or :func:`kelly_size`) using the stop distance.
    """
    if avg_loss <= 0 or win_rate <= 0 or win_rate >= 1:
        return 0.0

    b = avg_win / avg_loss
    p = win_rate
    q = 1 - win_rate

    kelly_fraction = (b * p - q) / b
    return float(max(0.0, min(kelly_fraction, max_fraction)))


def kelly_position_size(
    equity: float,
    wager_fraction: float,
    entry_price: float,
    stop_price: float,
    contract_multiplier: float = 1.0,
) -> PositionSizeResult:
    """Convert a Kelly wager fraction and stop distance into a position size.

    ``wager_fraction`` is the share of equity risked on the trade (the
    amount lost at the stop), e.g. the output of :func:`kelly_wager_fraction`
    or :func:`kelly_criterion`. Then:

        risk_amount = equity * wager_fraction
        shares      = risk_amount / |entry_price - stop_price|
        size        = shares * entry_price * contract_multiplier

    With a tight stop the notional can legitimately exceed equity
    (leverage); with a wide stop it is smaller. Documented to keep the
    Kelly WAGER fraction distinct from the position notional.
    """
    method = SizingMethod.KELLY
    if equity <= 0 or wager_fraction <= 0:
        return PositionSizeResult(0, 0, 0, 0, 0, method)

    risk_amount = equity * wager_fraction
    risk_per_share = abs(entry_price - stop_price)

    if risk_per_share == 0:
        return PositionSizeResult(0, 0, 0, 0, 0, method)

    shares = risk_amount / risk_per_share
    size = shares * entry_price * contract_multiplier
    size_pct = size / equity

    return PositionSizeResult(
        size=size,
        size_pct=size_pct,
        risk_amount=risk_amount,
        risk_pct=wager_fraction,
        shares=shares,
        method=method,
    )


def kelly_size(
    equity: float,
    win_rate: float,
    avg_win: float,
    avg_loss: float,
    max_fraction: float = 0.25,
    entry_price: float = 1.0,
    stop_price: float = 0.98,
) -> PositionSizeResult:
    """Kelly Criterion position sizing.

    Semantics (fixed after audit): the Kelly fraction is a WAGER fraction —
    the share of equity risked on the trade (lost if the stop is hit), NOT
    the position notional. This function:

      1. computes the Kelly wager fraction f* (capped at ``max_fraction``),
      2. treats ``equity * f*`` as the risk amount,
      3. converts (wager, stop distance) into a position size:
         ``shares = wager / |entry - stop|``, ``size = shares * entry``.

    See :func:`kelly_wager_fraction` and :func:`kelly_position_size` for
    the underlying pieces.

    Args:
        equity: Total account equity.
        win_rate: Historical win rate (0-1).
        avg_win: Average winning trade return.
        avg_loss: Average losing trade return (positive).
        max_fraction: Maximum Kelly wager fraction (safety cap).
        entry_price: Entry price.
        stop_price: Stop loss price.

    Returns:
        PositionSizeResult with calculated size.
    """
    kelly_fraction = kelly_wager_fraction(
        win_rate, avg_win, avg_loss, max_fraction=max_fraction
    )
    if kelly_fraction <= 0:
        return PositionSizeResult(0, 0, 0, 0, 0, SizingMethod.KELLY)

    return kelly_position_size(
        equity=equity,
        wager_fraction=kelly_fraction,
        entry_price=entry_price,
        stop_price=stop_price,
    )


def volatility_based_size(
    equity: float,
    atr: float,
    entry_price: float,
    atr_multiplier: float = 2.0,
    risk_pct: float = 0.02,
    contract_multiplier: float = 1.0,
) -> PositionSizeResult:
    """Volatility-based (ATR) position sizing.

    Args:
        equity: Total account equity.
        atr: Average True Range.
        entry_price: Entry price.
        atr_multiplier: ATR multiplier for stop distance.
        risk_pct: Risk per trade as percentage.
        contract_multiplier: Contract multiplier.

    Returns:
        PositionSizeResult with calculated size.
    """
    stop_distance = atr * atr_multiplier
    stop_price = entry_price - stop_distance  # For long positions

    return fixed_fractional_size(
        equity=equity,
        risk_pct=risk_pct,
        entry_price=entry_price,
        stop_price=stop_price,
        contract_multiplier=contract_multiplier,
    )


def fixed_risk_size(
    equity: float,
    risk_amount: float,
    entry_price: float,
    stop_price: float,
    contract_multiplier: float = 1.0,
) -> PositionSizeResult:
    """Fixed risk amount position sizing.

    Args:
        equity: Total account equity.
        risk_amount: Fixed risk amount per trade.
        entry_price: Entry price.
        stop_price: Stop loss price.
        contract_multiplier: Contract multiplier.

    Returns:
        PositionSizeResult with calculated size.
    """
    risk_per_share = abs(entry_price - stop_price)
    if risk_per_share == 0:
        return PositionSizeResult(0, 0, 0, 0, 0, SizingMethod.FIXED_RISK)

    shares = risk_amount / risk_per_share
    size = shares * entry_price * contract_multiplier
    size_pct = size / equity
    risk_pct = risk_amount / equity

    return PositionSizeResult(
        size=size,
        size_pct=size_pct,
        risk_amount=risk_amount,
        risk_pct=risk_pct,
        shares=shares,
        method=SizingMethod.FIXED_RISK,
    )


def optimal_f_size(
    equity: float,
    trades: List[float],
    entry_price: float,
    stop_price: float,
    contract_multiplier: float = 1.0,
) -> PositionSizeResult:
    """Optimal f position sizing (Ralph Vince).

    Args:
        equity: Total account equity.
        trades: List of trade returns (as fractions, e.g., 0.05 for 5%).
        entry_price: Entry price.
        stop_price: Stop loss price.
        contract_multiplier: Contract multiplier.

    Returns:
        PositionSizeResult with calculated size.
    """
    if not trades:
        return PositionSizeResult(0, 0, 0, 0, 0, SizingMethod.OPTIMAL_F)

    trades_arr = np.array(trades)
    worst_loss = abs(min(trades_arr))  # Worst trade as fraction

    if worst_loss == 0:
        return PositionSizeResult(0, 0, 0, 0, 0, SizingMethod.OPTIMAL_F)

    # Find optimal f by maximizing geometric mean
    best_f = 0
    best_gmean = 1

    for f in np.linspace(0.01, 1.0, 100):
        hpr = 1 + f * (trades_arr / worst_loss)
        if np.any(hpr <= 0):
            continue
        gmean = np.prod(hpr) ** (1 / len(hpr))
        if gmean > best_gmean:
            best_gmean = gmean
            best_f = f

    risk_amount = equity * best_f
    return fixed_risk_size(
        equity=equity,
        risk_amount=risk_amount,
        entry_price=entry_price,
        stop_price=stop_price,
        contract_multiplier=contract_multiplier,
    )


@dataclass
class RiskMetrics:
    """Portfolio risk metrics."""

    var_95: float  # Value at Risk 95%
    var_99: float  # Value at Risk 99%
    expected_shortfall_95: float  # Conditional VaR
    max_drawdown: float
    max_drawdown_duration: int
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    volatility: float
    downside_volatility: float
    skew: float
    kurtosis: float
    beta: float
    correlation_matrix: Optional[pd.DataFrame] = None


def calculate_risk_metrics(
    returns: pd.Series,
    benchmark_returns: Optional[pd.Series] = None,
    risk_free_rate: float = 0.02,
) -> RiskMetrics:
    """Calculate comprehensive risk metrics.

    Args:
        returns: Portfolio returns series.
        benchmark_returns: Benchmark returns for beta calculation.
        risk_free_rate: Annual risk-free rate.

    Returns:
        RiskMetrics object.
    """
    returns = returns.dropna()

    if len(returns) < 2:
        return RiskMetrics(
            var_95=0, var_99=0, expected_shortfall_95=0,
            max_drawdown=0, max_drawdown_duration=0,
            sharpe_ratio=0, sortino_ratio=0, calmar_ratio=0,
            volatility=0, downside_volatility=0,
            skew=0, kurtosis=0, beta=0,
        )

    # VaR
    var_95 = np.percentile(returns, 5)
    var_99 = np.percentile(returns, 1)

    # Expected Shortfall (CVaR)
    es_95 = returns[returns <= var_95].mean()

    # Drawdown
    cumulative = (1 + returns).cumprod()
    running_max = cumulative.expanding().max()
    drawdown = (cumulative - running_max) / running_max
    max_dd = drawdown.min()

    # Drawdown duration
    dd_duration = 0
    max_dd_duration = 0
    for dd in drawdown:
        if dd < 0:
            dd_duration += 1
            max_dd_duration = max(max_dd_duration, dd_duration)
        else:
            dd_duration = 0

    # Ratios
    excess_returns = returns - risk_free_rate / 252
    sharpe = excess_returns.mean() / returns.std() * np.sqrt(252) if returns.std() > 0 else 0

    downside_returns = returns[returns < 0]
    downside_vol = downside_returns.std() * np.sqrt(252) if len(downside_returns) > 0 else 0
    sortino = excess_returns.mean() / downside_vol * np.sqrt(252) if downside_vol > 0 else 0

    calmar = (returns.mean() * 252) / abs(max_dd) if max_dd != 0 else 0

    # Moments
    skew = returns.skew()
    kurt = returns.kurtosis()

    # Beta
    beta = 0
    if benchmark_returns is not None:
        aligned = pd.concat([returns, benchmark_returns], axis=1).dropna()
        if len(aligned) > 1:
            cov = aligned.iloc[:, 0].cov(aligned.iloc[:, 1])
            bench_var = aligned.iloc[:, 1].var()
            beta = cov / bench_var if bench_var > 0 else 0

    return RiskMetrics(
        var_95=var_95,
        var_99=var_99,
        expected_shortfall_95=es_95,
        max_drawdown=max_dd,
        max_drawdown_duration=max_dd_duration,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        calmar_ratio=calmar,
        volatility=returns.std() * np.sqrt(252),
        downside_volatility=downside_vol,
        skew=skew,
        kurtosis=kurt,
        beta=beta,
    )


def calculate_position_correlation(
    positions: Dict[str, pd.Series],
    method: str = "pearson"
) -> pd.DataFrame:
    """Calculate correlation matrix for positions.

    Args:
        positions: Dict of symbol -> returns series.
        method: Correlation method.

    Returns:
        Correlation matrix DataFrame.
    """
    df = pd.DataFrame(positions)
    return df.corr(method=method)


def _portfolio_returns(
    positions: Dict[str, float],
    returns: Dict[str, pd.Series],
) -> Optional[pd.Series]:
    """Weighted portfolio return series from position values and per-symbol returns."""
    if not positions or not returns:
        return None

    total_value = sum(positions.values())
    if total_value <= 0:
        return None

    weights = {k: v / total_value for k, v in positions.items()}

    index = next(iter(returns.values())).index
    portfolio_returns = pd.Series(0.0, index=index)
    for symbol, weight in weights.items():
        if symbol in returns:
            portfolio_returns = portfolio_returns + returns[symbol] * weight

    return portfolio_returns


def portfolio_var(
    positions: Dict[str, float],
    returns: Dict[str, pd.Series],
    confidence: float = 0.95,
    method: str = "historical",
    seed: Optional[int] = None,
    n_simulations: int = 10000,
) -> float:
    """Calculate portfolio VaR (negative number = loss at the given confidence).

    All methods use the weighted portfolio return series built from
    ``positions`` (symbol -> position value) and ``returns`` (symbol ->
    return series). Sign convention: a negative result is a loss.

    Methods:
      - ``historical``: empirical (1 - confidence) percentile of the
        portfolio returns.
      - ``parametric``: Gaussian assumption — VaR = mu + z * sigma with
        z = Phi^-1(1 - confidence) (stdlib ``NormalDist``).
      - ``monte_carlo``: draws ``n_simulations`` samples from the fitted
        normal distribution (mean/std of portfolio returns) and takes the
        empirical percentile; pass ``seed`` for reproducible results.

    Raises:
        ValueError: for an unknown ``method`` (previously returned 0.0
        silently for parametric/monte_carlo, which is now implemented).
    """
    portfolio_returns = _portfolio_returns(positions, returns)
    if portfolio_returns is None:
        return 0.0

    pr = portfolio_returns.dropna()
    if len(pr) == 0:
        return 0.0

    if method == "historical":
        return float(np.percentile(pr, (1 - confidence) * 100))

    if method == "parametric":
        mu = float(pr.mean())
        sigma = float(pr.std())
        z = NormalDist().inv_cdf(1 - confidence)  # negative, e.g. -1.645
        return float(mu + z * sigma)

    if method == "monte_carlo":
        rng = np.random.default_rng(seed)
        mu = float(pr.mean())
        sigma = float(pr.std())
        samples = mu + sigma * rng.standard_normal(n_simulations)
        return float(np.percentile(samples, (1 - confidence) * 100))

    raise ValueError(
        f"Unknown VaR method: {method!r} (expected 'historical', 'parametric' or 'monte_carlo')"
    )


def kelly_criterion(
    win_prob: float,
    win_loss_ratio: float,
    max_fraction: float = 1.0
) -> float:
    """Calculate Kelly Criterion fraction.

    Args:
        win_prob: Probability of winning (0-1).
        win_loss_ratio: Average win / average loss.
        max_fraction: Maximum fraction to return.

    Returns:
        Optimal fraction to bet.
    """
    if win_prob <= 0 or win_prob >= 1 or win_loss_ratio <= 0:
        return 0.0

    f = (win_prob * win_loss_ratio - (1 - win_prob)) / win_loss_ratio
    return max(0, min(f, max_fraction))


def risk_of_ruin(
    win_prob: float,
    payoff_ratio: float,
    risk_per_trade: float,
    target_ruin: float = 0.01
) -> Optional[float]:
    """Estimate the probability of ruin for a FAVORABLE game.

    Model: fixed-fractional betting — each trade risks ``risk_per_trade``
    (fraction f) of CURRENT equity; a win multiplies equity by
    (1 + f * b), a loss by (1 - f), where b = payoff_ratio = avg win /
    avg loss. "Ruin" means equity falling to ``target_ruin`` — a fraction
    of the initial equity (default 0.01 = losing 99% of capital).

    Favorable-game approximation (Brownian motion with drift / Wald's
    identity), with p = win_prob, q = 1 - p:

        drift   m  = p * ln(1 + f*b) + q * ln(1 - f)
        var     s2 = p * q * (ln((1 + f*b) / (1 - f)))^2
        ruin  ~= exp(-2 * m * L / s2),   L = ln(1 / target_ruin)

    valid when the log-drift m > 0 (positive-expectancy game with
    sensibly sized bets).

    Limits:
      - continuous-time approximation of a discrete random walk;
      - assumes independent trades and fixed-fractional sizing;
      - not meaningful for extreme per-trade risk.

    Returns:
      - ``None`` for unfavorable/fair games (p * b <= 1) — the previous
        implementation returned a misleading ``inf`` for every
        win_prob <= 0.5 even with a large payoff ratio (e.g. p=0.4,
        b=5 is favorable: p*b=2 > 1);
      - ``1.0`` when p * b > 1 but the bet is oversized (m <= 0), where
        ruin is certain in the limit;
      - ``None`` for invalid inputs.
    """
    if win_prob <= 0 or win_prob >= 1 or payoff_ratio <= 0 or risk_per_trade <= 0:
        return None
    if not (0 < target_ruin < 1):
        return None

    p = win_prob
    q = 1 - win_prob
    b = payoff_ratio
    f = risk_per_trade

    # Unfavorable or fair game: no favorable-game ruin approximation exists.
    if p * b <= 1.0:
        return None

    if f >= 1.0:
        return 1.0  # Wagering everything: ruin is certain

    up = np.log(1.0 + f * b)
    down = np.log(1.0 - f)

    # Log-drift per trade; <= 0 means equity drifts toward ruin with
    # probability 1 in the limit (oversized bets even in a favorable game).
    m = p * up + q * down
    if m <= 0:
        return 1.0

    s2 = p * q * (up - down) ** 2
    if s2 <= 0:
        return None

    L = float(np.log(1.0 / target_ruin))
    return float(np.exp(-2.0 * m * L / s2))