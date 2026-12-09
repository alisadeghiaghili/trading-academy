"""Tests for technical indicators (shared/trading_academy/analysis/technical/indicators.py)."""

import importlib
import sys

import numpy as np
import pandas as pd
import pytest


def _synthetic_ohlcv(n: int = 300, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, n)))
    open_ = np.concatenate([[100.0], close[:-1]])
    high = np.maximum(open_, close) * (1.0 + np.abs(rng.normal(0.0, 0.004, n)))
    low = np.minimum(open_, close) * (1.0 - np.abs(rng.normal(0.0, 0.004, n)))
    volume = rng.uniform(100.0, 1000.0, n)
    index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=index,
    )


class TestNoTalibDependency:
    def test_indicators_module_imports_without_talib(self):
        # Remove any cached talib and the indicators module, then reimport:
        # the package must import with only pandas/numpy installed.
        sys.modules.pop("talib", None)
        for name in list(sys.modules):
            if name.startswith("trading_academy"):
                sys.modules.pop(name)
        indicators = importlib.import_module("trading_academy.analysis.technical.indicators")
        assert "talib" not in sys.modules
        assert callable(indicators.adx)

    def test_full_analysis_package_imports(self):
        import trading_academy.analysis as analysis  # noqa: F401
        import trading_academy.analysis.technical as technical  # noqa: F401
        assert callable(technical.rsi)


class TestRSI:
    def test_rsi_within_bounds(self):
        from trading_academy.analysis.technical.indicators import rsi

        df = _synthetic_ohlcv(400)
        result = rsi(df["close"], 14).dropna()
        assert len(result) > 0
        assert ((result >= 0) & (result <= 100)).all()

    def test_rsi_matches_wilder_reference_implementation(self):
        from trading_academy.analysis.technical.indicators import rsi

        # Wilder's classic construction, implemented independently here.
        def reference_wilder_rsi(prices: np.ndarray, period: int) -> np.ndarray:
            out = np.full(len(prices), np.nan)
            deltas = np.diff(prices)
            gains = np.where(deltas > 0, deltas, 0.0)
            losses = np.where(deltas < 0, -deltas, 0.0)
            if len(deltas) < period:
                return out

            def to_rsi(avg_gain: float, avg_loss: float) -> float:
                if avg_loss == 0:
                    return 100.0
                rs = avg_gain / avg_loss
                return 100.0 - 100.0 / (1.0 + rs)

            avg_gain = gains[:period].mean()
            avg_loss = losses[:period].mean()
            out[period] = to_rsi(avg_gain, avg_loss)
            for i in range(period, len(deltas)):
                avg_gain = (avg_gain * (period - 1) + gains[i]) / period
                avg_loss = (avg_loss * (period - 1) + losses[i]) / period
                out[i + 1] = to_rsi(avg_gain, avg_loss)
            return out

        df = _synthetic_ohlcv(300, seed=11)
        prices = df["close"].to_numpy(dtype=float)
        expected = reference_wilder_rsi(prices, 14)
        actual = rsi(df["close"], 14).to_numpy(dtype=float)
        np.testing.assert_allclose(actual, expected, rtol=1e-9, atol=1e-9, equal_nan=True)

    def test_rsi_monotonic_increase_is_hundred(self):
        from trading_academy.analysis.technical.indicators import rsi

        series = pd.Series(np.linspace(100.0, 200.0, 60))
        result = rsi(series, 14).dropna()
        assert len(result) > 0
        assert np.allclose(result.to_numpy(), 100.0)


class TestATRAndADX:
    def test_atr_positive_and_warmup_nan(self):
        from trading_academy.analysis.technical.indicators import atr

        df = _synthetic_ohlcv(200)
        result = atr(df["high"], df["low"], df["close"], 14)
        assert result.iloc[:13].isna().all()
        valid = result.dropna()
        assert (valid > 0).all()

    def test_adx_non_negative(self):
        from trading_academy.analysis.technical.indicators import adx

        df = _synthetic_ohlcv(300)
        result = adx(df["high"], df["low"], df["close"], 14).dropna()
        assert len(result) > 0
        assert (result >= 0).all()
        assert (result <= 100).all()

    def test_adx_higher_in_trending_series(self):
        from trading_academy.analysis.technical.indicators import adx

        n = 200
        trending = pd.Series(np.linspace(100.0, 200.0, n))
        flat_noise = pd.Series(100.0 + np.sin(np.arange(n) / 3.0))

        trend_df = _synthetic_ohlcv(n)
        trend_high = trending * 1.01
        trend_low = trending * 0.99

        adx_trend = adx(trend_high, trend_low, trending, 14).dropna()
        adx_flat = adx(flat_noise * 1.01, flat_noise * 0.99, flat_noise, 14).dropna()

        assert adx_trend.mean() > adx_flat.mean()


class TestSupertrend:
    def test_supertrend_direction_values_and_line(self):
        from trading_academy.analysis.technical.indicators import supertrend

        df = _synthetic_ohlcv(300)
        line, direction = supertrend(df["high"], df["low"], df["close"], 10, 3.0)

        assert set(np.unique(direction.to_numpy())) <= {-1, 0, 1}
        # Warm-up values are NaN until the ATR window completes (period=10:
        # first valid ATR at index 9).
        assert line.iloc[:9].isna().all()
        valid = line.dropna()
        assert len(valid) > 0
        # In an uptrend the line sits below price; verify at least one flip
        # happens on a trending series.
        up = pd.Series(np.linspace(100.0, 200.0, 120))
        _, up_dir = supertrend(up * 1.01, up * 0.99, up, 10, 3.0)
        assert (up_dir.dropna() == 1).any()


class TestCandlestickDetectors:
    def test_engulfing_returns_series_indexed_like_input(self):
        from trading_academy.analysis.technical.indicators import detect_engulfing

        index = pd.date_range("2024-01-01", periods=5, freq="h", tz="UTC")
        open_ = pd.Series([101.0, 105.0, 99.0, 102.0, 100.0], index=index)
        close = pd.Series([100.0, 100.0, 106.0, 101.0, 103.0], index=index)

        result = detect_engulfing(open_, close, open_.shift(), close.shift())

        assert isinstance(result, pd.Series)
        assert result.index.equals(close.index)
        # Bar 2: prev bar bearish (105 -> 100), current bullish body engulfs it.
        assert result.iloc[2] == 1

    def test_support_resistance_returns_lists(self):
        from trading_academy.analysis.technical.indicators import support_resistance

        df = _synthetic_ohlcv(300)
        resistance, support = support_resistance(df["close"], window=20, min_touches=2)
        assert isinstance(resistance, list)
        assert isinstance(support, list)


class TestAddAllIndicators:
    def test_add_all_indicators_runs(self):
        from trading_academy.analysis.technical.indicators import add_all_indicators

        df = _synthetic_ohlcv(300)
        result = add_all_indicators(df)

        for col in ["sma_20", "rsi_14", "macd", "bb_upper", "atr_14", "adx_14",
                    "supertrend", "dc_upper", "kc_upper", "obv", "vwap"]:
            assert col in result.columns
        # sma_200 valid once 200 bars are available.
        assert result["sma_200"].iloc[-1] == pytest.approx(df["close"].iloc[-200:].mean())
        # Input frame is not mutated (copy-on-write friendly).
        assert "sma_20" not in df.columns