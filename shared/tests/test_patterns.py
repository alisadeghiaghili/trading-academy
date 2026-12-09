"""Tests for chart pattern detectors (shared/trading_academy/analysis/technical/patterns.py)."""

import numpy as np
import pandas as pd
import pytest

from trading_academy.analysis.technical.patterns import (
    PatternDirection,
    PatternType,
    detect_cup_and_handle,
    detect_flags_pennants,
    detect_triangles,
    find_peaks,
)


def _frames_from_close(close: np.ndarray) -> tuple:
    """Derive simple high/low/close frames from a close path."""
    index = pd.date_range("2024-01-01", periods=len(close), freq="h", tz="UTC")
    high = pd.Series(close + 1.0, index=index)
    low = pd.Series(close - 1.0, index=index)
    close_s = pd.Series(close, index=index)
    return high, low, close_s


class TestCupAndHandle:
    def _synthetic_cup_and_handle(self):
        """Rise to a left rim, rounded decline, right rim, handle, breakout."""
        n = 80
        close = np.empty(n)
        # 0..10: rise 90 -> 110 (left rim at 10)
        close[0:11] = np.linspace(90.0, 110.0, 11)
        # 10..30: decline 110 -> 90 (cup bottom at 30)
        close[10:31] = np.linspace(110.0, 90.0, 21)
        # 30..50: rise 90 -> 110.5 (right rim at 50)
        close[30:51] = np.linspace(90.0, 110.5, 21)
        # 50..58: handle pullback 110.5 -> 105
        close[50:59] = np.linspace(110.5, 105.0, 9)
        # 58..70: slow recovery 105 -> 110 (stays below the right rim)
        close[58:71] = np.linspace(105.0, 110.0, 13)
        # 70..79: breakout 110 -> 115 (closes above the right rim ~73+)
        close[70:80] = np.linspace(110.0, 115.0, 10)
        return _frames_from_close(close)

    def test_detects_cup_and_handle_with_swing_high_rims(self):
        high, low, close = self._synthetic_cup_and_handle()
        signals = detect_cup_and_handle(high, low, close)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.pattern_type == PatternType.CUP_AND_HANDLE
        assert signal.direction == PatternDirection.BULLISH
        assert 0.0 <= signal.confidence <= 1.0

        # Rims must be swing HIGHS: the rim levels equal the local maxima of
        # the high series at start_idx, not troughs.
        assert signal.key_levels["left_rim"] == pytest.approx(high.iloc[signal.start_idx])
        assert signal.key_levels["right_rim"] == pytest.approx(high.iloc[50])
        left = signal.start_idx
        assert high.iloc[left - 3:left + 4].max() == high.iloc[left]
        # The cup bottom is the lowest low between the rims.
        assert signal.key_levels["cup_bottom"] == pytest.approx(
            low.iloc[left + 1:50].min()
        )
        # Confidence is data-derived: rim symmetry is high here.
        assert signal.confidence > 0.5

    def test_no_signal_without_breakout(self):
        high, low, close = self._synthetic_cup_and_handle()
        # Truncate before the breakout segment completes above the right rim.
        high_c = high.iloc[:60]
        low_c = low.iloc[:60]
        close_c = close.iloc[:60]
        signals = detect_cup_and_handle(high_c, low_c, close_c)
        assert signals == []


class TestTriangles:
    def _ascending_triangle(self, scale: float = 1.0):
        """Flat resistance at 110, rising lows 100->106 (scaled by `scale`)."""
        n = 70
        high = (106.0 + 0.001 * np.arange(n)) * scale
        low = (108.0 - 0.001 * np.arange(n)) * scale
        close = (107.0 + 0.0005 * np.arange(n)) * scale

        for i in (10, 25, 40, 55):  # flat swing highs
            high[i] = 110.0 * scale
        for i, v in zip((17, 32, 47, 62), (100.0, 102.0, 104.0, 106.0)):  # rising lows
            low[i] = v * scale

        index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
        return (
            pd.Series(high, index=index),
            pd.Series(low, index=index),
            pd.Series(close, index=index),
        )

    def test_detects_ascending_triangle(self):
        high, low, close = self._ascending_triangle()
        signals = detect_triangles(high, low, close)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.pattern_type == PatternType.ASCENDING_TRIANGLE
        assert signal.direction == PatternDirection.BULLISH
        assert 0.0 <= signal.confidence <= 1.0

    def test_relative_slope_is_scale_invariant(self):
        """The same pattern priced x1000 must give identical detections."""
        base_high, base_low, base_close = self._ascending_triangle(scale=1.0)
        big_high, big_low, big_close = self._ascending_triangle(scale=1000.0)

        base_signals = detect_triangles(base_high, base_low, base_close)
        big_signals = detect_triangles(big_high, big_low, big_close)

        assert len(base_signals) == len(big_signals) == 1
        b, g = base_signals[0], big_signals[0]
        assert b.pattern_type == g.pattern_type
        assert b.direction == g.direction
        assert b.start_idx == g.start_idx
        assert b.end_idx == g.end_idx
        # Confidence is computed from relative slopes / R^2 -> scale invariant.
        assert b.confidence == pytest.approx(g.confidence)
        # Relative slopes identical; absolute prices scale by 1000.
        assert b.key_levels["resistance_slope"] == pytest.approx(g.key_levels["resistance_slope"])
        assert b.key_levels["support_slope"] == pytest.approx(g.key_levels["support_slope"])
        assert g.key_levels["apex_high"] == pytest.approx(b.key_levels["apex_high"] * 1000)

    def test_flat_threshold_is_relative_not_price_units(self):
        """A tiny-priced asset and a huge-priced asset with the same shape
        must classify identically (raw-price thresholds could not)."""
        for scale in (0.001, 1.0, 50000.0):
            high, low, close = self._ascending_triangle(scale=scale)
            signals = detect_triangles(high, low, close)
            assert len(signals) == 1, f"failed at scale {scale}"
            assert signals[0].pattern_type == PatternType.ASCENDING_TRIANGLE


class TestFlagsPennants:
    def _impulse_plus_consolidation(self, consolidation: str) -> tuple:
        n = 40
        close = np.empty(n)
        # Impulse: 20 bars rising 100 -> 110 (+10%)
        close[0:20] = np.linspace(100.0, 110.0, 20)
        # Consolidation: 10 bars around 110
        if consolidation == "flag":  # tight rectangle
            close[20:30] = np.array([110.2, 109.8, 110.4, 109.6, 110.1,
                                     109.9, 110.3, 109.7, 110.0, 110.2])
        else:  # pennant: contracting range
            close[20:25] = np.array([111.5, 108.5, 111.8, 108.2, 111.2])
            close[25:30] = np.array([110.4, 109.8, 110.6, 109.6, 110.3])
        close[30:] = 110.0
        return _frames_from_close(close)

    def test_detects_bullish_flag(self):
        high, low, close = self._impulse_plus_consolidation("flag")
        volume = pd.Series(np.full(len(close), 1000.0), index=close.index)
        signals = detect_flags_pennants(high, low, close, volume)

        assert len(signals) >= 1
        signal = signals[0]
        assert signal.pattern_type == PatternType.BULLISH_FLAG
        assert signal.direction == PatternDirection.BULLISH
        assert 0.0 <= signal.confidence <= 1.0
        assert signal.key_levels["consolidation_high"] > signal.key_levels["consolidation_low"]

    def test_detects_bullish_pennant(self):
        high, low, close = self._impulse_plus_consolidation("pennant")
        volume = pd.Series(np.full(len(close), 1000.0), index=close.index)
        signals = detect_flags_pennants(high, low, close, volume)

        assert len(signals) >= 1
        assert signals[0].pattern_type == PatternType.BULLISH_PENNANT

    def test_no_signal_without_impulse(self):
        n = 40
        close = np.full(n, 100.0)  # flat: no impulse leg
        close[20:30] = np.linspace(99.5, 100.5, 10)
        high, low, close_s = _frames_from_close(close)
        volume = pd.Series(np.full(n, 1000.0), index=close_s.index)
        assert detect_flags_pennants(high, low, close_s, volume) == []


class TestFindPeaks:
    def test_find_peaks_finds_swing_highs(self):
        values = np.array([1, 2, 3, 2, 1, 2, 3, 4, 3, 2, 1, 1, 2, 3, 2, 1] * 2, dtype=float)
        index = pd.date_range("2024-01-01", periods=len(values), freq="h", tz="UTC")
        peaks = find_peaks(pd.Series(values, index=index), distance=3)
        # Peak near index 7 (value 4) must be found; troughs must not.
        assert 7 in peaks
        assert values[peaks].max() == values.max()