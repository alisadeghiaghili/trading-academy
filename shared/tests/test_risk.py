"""Tests for risk management / position sizing (shared/trading_academy/risk/sizing.py)."""

import numpy as np
import pandas as pd
import pytest

from trading_academy.risk.sizing import (
    kelly_criterion,
    kelly_position_size,
    kelly_size,
    kelly_wager_fraction,
    portfolio_var,
    risk_of_ruin,
)


class TestKelly:
    def test_kelly_wager_fraction_formula(self):
        # b = avg_win/avg_loss = 2, p = 0.6 -> f* = (2*0.6 - 0.4)/2 = 0.4
        assert kelly_wager_fraction(0.6, 2.0, 1.0) == pytest.approx(0.4)
        # No edge -> 0
        assert kelly_wager_fraction(0.4, 1.0, 1.0) == 0.0
        # Capped at max_fraction
        assert kelly_wager_fraction(0.9, 1.0, 1.0, max_fraction=0.25) == pytest.approx(0.25)
        # Invalid inputs -> 0
        assert kelly_wager_fraction(0.0, 2.0, 1.0) == 0.0
        assert kelly_wager_fraction(0.6, 2.0, 0.0) == 0.0

    def test_kelly_size_separates_wager_from_position(self):
        # Wager fraction 0.4 of 10k equity -> risk 4000; stop distance 2
        # -> shares = 2000; notional = 2000 * 100 = 200000 (20x, leverage).
        result = kelly_size(
            equity=10000,
            win_rate=0.6,
            avg_win=200,
            avg_loss=100,
            max_fraction=1.0,
            entry_price=100.0,
            stop_price=98.0,
        )
        assert result.risk_amount == pytest.approx(4000.0)
        assert result.shares == pytest.approx(2000.0)
        assert result.size == pytest.approx(200000.0)
        assert result.size_pct == pytest.approx(20.0)

    def test_kelly_position_size_helper(self):
        result = kelly_position_size(
            equity=10000,
            wager_fraction=0.02,
            entry_price=50.0,
            stop_price=48.0,
        )
        # risk = 200; shares = 200/2 = 100; size = 100 * 50 = 5000
        assert result.risk_amount == pytest.approx(200.0)
        assert result.shares == pytest.approx(100.0)
        assert result.size == pytest.approx(5000.0)

    def test_kelly_criterion_unchanged(self):
        # f* = (0.6*2 - 0.4)/2 = 0.4
        assert kelly_criterion(0.6, 2.0) == pytest.approx(0.4)
        assert kelly_criterion(0.4, 1.0) == 0.0


class TestRiskOfRuin:
    def test_favorable_game_is_finite(self):
        r = risk_of_ruin(win_prob=0.6, payoff_ratio=2.0, risk_per_trade=0.02)
        assert r is not None
        assert np.isfinite(r)
        assert 0.0 <= r <= 1.0

    def test_favorable_even_with_win_prob_below_half(self):
        # p = 0.4, b = 5 -> p*b = 2 > 1 is favorable. The old code returned
        # inf for every win_prob <= 0.5, which was wrong.
        r = risk_of_ruin(win_prob=0.4, payoff_ratio=5.0, risk_per_trade=0.02)
        assert r is not None
        assert np.isfinite(r)
        assert 0.0 <= r <= 1.0

    def test_unfavorable_game_returns_none_not_inf(self):
        assert risk_of_ruin(win_prob=0.4, payoff_ratio=1.0, risk_per_trade=0.02) is None
        assert risk_of_ruin(win_prob=0.5, payoff_ratio=2.0, risk_per_trade=0.02) is None  # p*b = 1
        assert risk_of_ruin(win_prob=0.3, payoff_ratio=3.0, risk_per_trade=0.02) is None  # p*b = 0.9

    def test_invalid_inputs_return_none(self):
        assert risk_of_ruin(0.0, 2.0, 0.02) is None
        assert risk_of_ruin(0.6, -1.0, 0.02) is None
        assert risk_of_ruin(0.6, 2.0, 0.0) is None


class TestPortfolioVaR:
    @pytest.fixture()
    def portfolio(self):
        rng = np.random.default_rng(0)
        idx = pd.date_range("2024-01-01", periods=500, freq="D", tz="UTC")
        ret_a = pd.Series(rng.normal(0.0005, 0.01, 500), index=idx)
        ret_b = pd.Series(rng.normal(0.0003, 0.02, 500), index=idx)
        positions = {"A": 60000.0, "B": 40000.0}
        returns = {"A": ret_a, "B": ret_b}
        return positions, returns

    def test_historical_var_non_zero(self, portfolio):
        positions, returns = portfolio
        var = portfolio_var(positions, returns, 0.95, "historical")
        assert var != 0.0
        assert np.isfinite(var)

    def test_parametric_var_non_zero_and_negative(self, portfolio):
        positions, returns = portfolio
        var = portfolio_var(positions, returns, 0.95, "parametric")
        assert var != 0.0
        assert var < 0  # loss quantile: negative under the documented sign convention

    def test_monte_carlo_var_non_zero_and_reproducible(self, portfolio):
        positions, returns = portfolio
        var1 = portfolio_var(positions, returns, 0.95, "monte_carlo", seed=42)
        var2 = portfolio_var(positions, returns, 0.95, "monte_carlo", seed=42)
        assert var1 != 0.0
        assert var1 == var2  # fixed seed -> reproducible

    def test_unknown_method_raises(self, portfolio):
        positions, returns = portfolio
        with pytest.raises(ValueError):
            portfolio_var(positions, returns, 0.95, "quantum")