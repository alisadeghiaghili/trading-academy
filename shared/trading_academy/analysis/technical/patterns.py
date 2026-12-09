"""Chart pattern recognition.

HEURISTIC DETECTORS FOR EDUCATION — NOT PRODUCTION SIGNALS.

Every detector in this module is a documented, simplified heuristic meant
to teach pattern concepts inside the Trading Academy. Confidences are
computed from measurable quality signals (trendline fit quality, pattern
symmetry, breakout depth, ...) and clamped to [0, 1]; they are NOT
calibrated probabilities. Do not trade them live without independent
validation.
"""

import numpy as np
import pandas as pd
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass
from enum import Enum


def _clip01(value: float) -> float:
    """Clamp a confidence/heuristic score into [0, 1]."""
    return float(min(1.0, max(0.0, value)))


def _find_local_peaks_fallback(values: np.ndarray, distance: int) -> List[int]:
    """Pure-numpy local-maximum detector (used when scipy is unavailable).

    A bar is a peak when its value strictly exceeds every value within
    +/- ``distance`` bars; peaks closer than ``distance`` to a stronger
    peak are dropped (higher peaks win), mirroring scipy's ``distance``
    behavior loosely.
    """
    n = len(values)
    candidates: List[int] = []
    for i in range(1, n - 1):
        v = values[i]
        if np.isnan(v):
            continue
        lo = max(0, i - distance)
        hi = min(n, i + distance + 1)
        neighbors = np.concatenate([values[lo:i], values[i + 1:hi]])
        if len(neighbors) and np.nanmax(neighbors) < v:
            candidates.append(i)

    kept: List[int] = []
    for j in sorted(candidates, key=lambda idx: -values[idx]):
        if all(abs(j - k) >= distance for k in kept):
            kept.append(j)
    return sorted(kept)


def _linear_fit(x: np.ndarray, y: np.ndarray) -> Tuple[float, float, float]:
    """Least-squares line fit returning (slope, intercept, correlation r).

    Uses scipy.stats.linregress when available, otherwise numpy.polyfit
    with the correlation computed manually. Returns r = 0.0 when the y
    values have no variance (a perfectly flat line).
    """
    try:
        from scipy.stats import linregress
        res = linregress(x, y)
        r = float(res.rvalue)
        if np.isnan(r):
            r = 0.0  # zero-variance (perfectly flat) line: no explanatory power
        return float(res.slope), float(res.intercept), r
    except ImportError:
        slope, intercept = np.polyfit(x, y, 1)
        y_hat = slope * x + intercept
        ss_res = float(np.sum((y - y_hat) ** 2))
        ss_tot = float(np.sum((y - y.mean()) ** 2))
        if ss_tot <= 0:
            return float(slope), float(intercept), 0.0
        r = np.sqrt(max(0.0, 1.0 - ss_res / ss_tot))
        return float(slope), float(intercept), float(np.sign(slope) * r)


class PatternType(str, Enum):
    """Chart pattern types."""

    # Reversal patterns
    HEAD_AND_SHOULDERS = "head_and_shoulders"
    INVERSE_HEAD_AND_SHOULDERS = "inverse_head_and_shoulders"
    DOUBLE_TOP = "double_top"
    DOUBLE_BOTTOM = "double_bottom"
    TRIPLE_TOP = "triple_top"
    TRIPLE_BOTTOM = "triple_bottom"
    ROUNDING_TOP = "rounding_top"
    ROUNDING_BOTTOM = "rounding_bottom"

    # Continuation patterns
    ASCENDING_TRIANGLE = "ascending_triangle"
    DESCENDING_TRIANGLE = "descending_triangle"
    SYMMETRICAL_TRIANGLE = "symmetrical_triangle"
    BULLISH_FLAG = "bullish_flag"
    BEARISH_FLAG = "bearish_flag"
    BULLISH_PENNANT = "bullish_pennant"
    BEARISH_PENNANT = "bearish_pennant"
    RECTANGLE = "rectangle"
    CUP_AND_HANDLE = "cup_and_handle"

    # Candlestick patterns
    DOJI = "doji"
    HAMMER = "hammer"
    INVERTED_HAMMER = "inverted_hammer"
    SHOOTING_STAR = "shooting_star"
    HANGING_MAN = "hanging_man"
    BULLISH_ENGULFING = "bullish_engulfing"
    BEARISH_ENGULFING = "bearish_engulfing"
    MORNING_STAR = "morning_star"
    EVENING_STAR = "evening_star"
    THREE_WHITE_SOLDIERS = "three_white_soldiers"
    THREE_BLACK_CROWS = "three_black_crows"
    PIERCING_LINE = "piercing_line"
    DARK_CLOUD_COVER = "dark_cloud_cover"


class PatternDirection(str, Enum):
    """Pattern expected direction."""

    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


@dataclass
class PatternSignal:
    """Detected pattern signal."""

    pattern_type: PatternType
    direction: PatternDirection
    confidence: float  # 0-1
    start_idx: int
    end_idx: int
    key_levels: Dict[str, float]
    target_price: Optional[float] = None
    stop_loss: Optional[float] = None
    description: str = ""


def find_peaks(series: pd.Series, distance: int = 5) -> List[int]:
    """Find local peaks (swing highs) in series.

    Uses scipy.signal.find_peaks when available; falls back to a simple
    pure-numpy local-maximum detector otherwise (see
    ``_find_local_peaks_fallback``).
    """
    values = series.to_numpy(dtype=float)
    try:
        from scipy.signal import find_peaks as sp_find_peaks
        peaks, _ = sp_find_peaks(values, distance=distance)
        return peaks.tolist()
    except ImportError:
        return _find_local_peaks_fallback(values, distance)


def find_troughs(series: pd.Series, distance: int = 5) -> List[int]:
    """Find local troughs (swing lows) in series.

    Mirror of :func:`find_peaks` on the negated series.
    """
    values = series.to_numpy(dtype=float)
    try:
        from scipy.signal import find_peaks as sp_find_peaks
        troughs, _ = sp_find_peaks((-values), distance=distance)
        return troughs.tolist()
    except ImportError:
        return _find_local_peaks_fallback(-values, distance)


def detect_head_and_shoulders(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    distance: int = 5,
    tolerance: float = 0.03
) -> List[PatternSignal]:
    """Detect Head and Shoulders pattern."""
    signals = []
    peaks = find_peaks(high, distance)

    if len(peaks) < 3:
        return signals

    for i in range(len(peaks) - 2):
        left_shoulder = peaks[i]
        head = peaks[i + 1]
        right_shoulder = peaks[i + 2]

        # Check head is higher than shoulders
        head_high = high.iloc[head]
        ls_high = high.iloc[left_shoulder]
        rs_high = high.iloc[right_shoulder]

        if head_high <= ls_high or head_high <= rs_high:
            continue

        # Check shoulders roughly equal
        shoulder_diff = abs(ls_high - rs_high) / ls_high
        if shoulder_diff > tolerance:
            continue

        # Find neckline (support between shoulders)
        neckline_start = left_shoulder
        neckline_end = right_shoulder
        neckline_region = low.iloc[neckline_start:neckline_end]
        neckline = neckline_region.min()

        # Check break below neckline
        break_idx = None
        for j in range(right_shoulder + 1, min(right_shoulder + 20, len(close))):
            if close.iloc[j] < neckline:
                break_idx = j
                break

        if break_idx is not None:
            # Calculate target (head to neckline distance projected down)
            target = neckline - (head_high - neckline)
            stop = head_high

            # Confidence heuristic (documented, clamped to [0, 1]): shoulder
            # symmetry + head prominence (saturating at 5%) + neckline break
            # depth (saturating at 2%).
            symmetry = 1.0 - min(shoulder_diff / tolerance, 1.0)
            prominence = (head_high - max(ls_high, rs_high)) / head_high
            prominence_score = min(prominence / 0.05, 1.0)
            break_depth = (neckline - close.iloc[break_idx]) / neckline
            break_score = min(break_depth / 0.02, 1.0)
            confidence = _clip01(0.4 + 0.3 * symmetry + 0.2 * prominence_score + 0.1 * break_score)

            signals.append(PatternSignal(
                pattern_type=PatternType.HEAD_AND_SHOULDERS,
                direction=PatternDirection.BEARISH,
                confidence=confidence,
                start_idx=left_shoulder,
                end_idx=break_idx,
                key_levels={
                    "left_shoulder": ls_high,
                    "head": head_high,
                    "right_shoulder": rs_high,
                    "neckline": neckline,
                },
                target_price=target,
                stop_loss=stop,
                description="Head and Shoulders reversal pattern detected",
            ))

    return signals


def detect_inverse_head_and_shoulders(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    distance: int = 5,
    tolerance: float = 0.03
) -> List[PatternSignal]:
    """Detect Inverse Head and Shoulders pattern."""
    signals = []
    troughs = find_troughs(low, distance)

    if len(troughs) < 3:
        return signals

    for i in range(len(troughs) - 2):
        left_shoulder = troughs[i]
        head = troughs[i + 1]
        right_shoulder = troughs[i + 2]

        # Check head is lower than shoulders
        head_low = low.iloc[head]
        ls_low = low.iloc[left_shoulder]
        rs_low = low.iloc[right_shoulder]

        if head_low >= ls_low or head_low >= rs_low:
            continue

        # Check shoulders roughly equal
        shoulder_diff = abs(ls_low - rs_low) / ls_low
        if shoulder_diff > tolerance:
            continue

        # Find neckline (resistance between shoulders)
        neckline_start = left_shoulder
        neckline_end = right_shoulder
        neckline_region = high.iloc[neckline_start:neckline_end]
        neckline = neckline_region.max()

        # Check break above neckline
        break_idx = None
        for j in range(right_shoulder + 1, min(right_shoulder + 20, len(close))):
            if close.iloc[j] > neckline:
                break_idx = j
                break

        if break_idx is not None:
            target = neckline + (neckline - head_low)
            stop = head_low

            # Confidence heuristic (mirror of detect_head_and_shoulders):
            # shoulder symmetry + head prominence + neckline break depth.
            symmetry = 1.0 - min(shoulder_diff / tolerance, 1.0)
            prominence = (min(ls_low, rs_low) - head_low) / min(ls_low, rs_low)
            prominence_score = min(prominence / 0.05, 1.0)
            break_depth = (close.iloc[break_idx] - neckline) / neckline
            break_score = min(break_depth / 0.02, 1.0)
            confidence = _clip01(0.4 + 0.3 * symmetry + 0.2 * prominence_score + 0.1 * break_score)

            signals.append(PatternSignal(
                pattern_type=PatternType.INVERSE_HEAD_AND_SHOULDERS,
                direction=PatternDirection.BULLISH,
                confidence=confidence,
                start_idx=left_shoulder,
                end_idx=break_idx,
                key_levels={
                    "left_shoulder": ls_low,
                    "head": head_low,
                    "right_shoulder": rs_low,
                    "neckline": neckline,
                },
                target_price=target,
                stop_loss=stop,
                description="Inverse Head and Shoulders reversal pattern detected",
            ))

    return signals


def detect_double_top(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    distance: int = 10,
    tolerance: float = 0.02
) -> List[PatternSignal]:
    """Detect Double Top pattern."""
    signals = []
    peaks = find_peaks(high, distance)

    if len(peaks) < 2:
        return signals

    for i in range(len(peaks) - 1):
        p1, p2 = peaks[i], peaks[i + 1]
        h1, h2 = high.iloc[p1], high.iloc[p2]

        # Check tops roughly equal
        if abs(h1 - h2) / h1 > tolerance:
            continue

        # Find valley between peaks
        valley_region = low.iloc[p1:p2]
        valley_idx = valley_region.idxmin()
        valley_low = valley_region.min()

        # Check break below valley
        break_idx = None
        for j in range(p2 + 1, min(p2 + 15, len(close))):
            if close.iloc[j] < valley_low:
                break_idx = j
                break

        if break_idx is not None:
            target = valley_low - (h1 - valley_low)
            stop = h1

            # Confidence heuristic (documented, clamped to [0, 1]): top
            # symmetry + valley depth relative to the tops + break depth.
            top_symmetry = 1.0 - min(abs(h1 - h2) / h1 / tolerance, 1.0)
            valley_depth = (h1 - valley_low) / h1
            depth_score = min(valley_depth / 0.10, 1.0)  # saturates at 10%
            break_depth = (valley_low - close.iloc[break_idx]) / valley_low
            break_score = min(break_depth / 0.02, 1.0)
            confidence = _clip01(0.4 + 0.3 * top_symmetry + 0.2 * depth_score + 0.1 * break_score)

            signals.append(PatternSignal(
                pattern_type=PatternType.DOUBLE_TOP,
                direction=PatternDirection.BEARISH,
                confidence=confidence,
                start_idx=p1,
                end_idx=break_idx,
                key_levels={"top1": h1, "top2": h2, "neckline": valley_low},
                target_price=target,
                stop_loss=stop,
                description="Double Top reversal pattern detected",
            ))

    return signals


def detect_double_bottom(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    distance: int = 10,
    tolerance: float = 0.02
) -> List[PatternSignal]:
    """Detect Double Bottom pattern."""
    signals = []
    troughs = find_troughs(low, distance)

    if len(troughs) < 2:
        return signals

    for i in range(len(troughs) - 1):
        t1, t2 = troughs[i], troughs[i + 1]
        l1, l2 = low.iloc[t1], low.iloc[t2]

        # Check bottoms roughly equal
        if abs(l1 - l2) / l1 > tolerance:
            continue

        # Find peak between troughs
        peak_region = high.iloc[t1:t2]
        peak_idx = peak_region.idxmax()
        peak_high = peak_region.max()

        # Check break above peak
        break_idx = None
        for j in range(t2 + 1, min(t2 + 15, len(close))):
            if close.iloc[j] > peak_high:
                break_idx = j
                break

        if break_idx is not None:
            target = peak_high + (peak_high - l1)
            stop = l1

            # Confidence heuristic (mirror of detect_double_top): bottom
            # symmetry + peak height + breakout depth.
            bottom_symmetry = 1.0 - min(abs(l1 - l2) / l1 / tolerance, 1.0)
            peak_height = (peak_high - l1) / l1
            height_score = min(peak_height / 0.10, 1.0)
            break_depth = (close.iloc[break_idx] - peak_high) / peak_high
            break_score = min(break_depth / 0.02, 1.0)
            confidence = _clip01(0.4 + 0.3 * bottom_symmetry + 0.2 * height_score + 0.1 * break_score)

            signals.append(PatternSignal(
                pattern_type=PatternType.DOUBLE_BOTTOM,
                direction=PatternDirection.BULLISH,
                confidence=confidence,
                start_idx=t1,
                end_idx=break_idx,
                key_levels={"bottom1": l1, "bottom2": l2, "neckline": peak_high},
                target_price=target,
                stop_loss=stop,
                description="Double Bottom reversal pattern detected",
            ))

    return signals


def detect_triangles(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    min_points: int = 4,
    max_slope_diff: float = 0.001
) -> List[PatternSignal]:
    """Detect Triangle patterns (ascending, descending, symmetrical).

    Heuristic detector for education, not a production signal.

    Scale invariance: slopes are normalized by the mean price over the
    pattern window, so ``max_slope_diff`` is a RELATIVE slope per bar
    (slope / mean_price) and the detection is invariant to the price
    scale — the same pattern priced x1000 (BTC vs SHIB) gives identical
    detections. The previous threshold was in raw price units, which was
    meaningless across assets.

    Confidence heuristic (documented, clamped to [0, 1]): blend of the
    trendline fit quality (best R^2 of the two line fits) and geometry
    conformance (flatness of the flat side, or convergence strength for
    symmetrical triangles).
    """
    signals = []
    peaks = find_peaks(high, distance=5)
    troughs = find_troughs(low, distance=5)

    if len(peaks) < min_points or len(troughs) < min_points:
        return signals

    # Check recent points for triangle formation
    recent_peaks = peaks[-min_points:]
    recent_troughs = troughs[-min_points:]

    lo = min(recent_peaks[0], recent_troughs[0])
    hi = max(recent_peaks[-1], recent_troughs[-1])
    mean_price = float(close.iloc[lo:hi + 1].mean())
    if mean_price <= 0:
        return signals

    # Fit lines
    peak_slope, peak_intercept, peak_r = _linear_fit(
        np.arange(len(recent_peaks), dtype=float),
        high.iloc[recent_peaks].to_numpy(dtype=float),
    )
    trough_slope, trough_intercept, trough_r = _linear_fit(
        np.arange(len(recent_troughs), dtype=float),
        low.iloc[recent_troughs].to_numpy(dtype=float),
    )

    # Normalize slopes to relative slope per bar (scale invariant)
    peak_rel = peak_slope / mean_price
    trough_rel = trough_slope / mean_price

    # Classify triangle
    peak_flat = abs(peak_rel) < max_slope_diff
    trough_flat = abs(trough_rel) < max_slope_diff
    converging = peak_rel < -max_slope_diff and trough_rel > max_slope_diff

    if peak_flat and trough_rel > max_slope_diff:
        pattern = PatternType.ASCENDING_TRIANGLE
        direction = PatternDirection.BULLISH
        desc = "Ascending Triangle continuation pattern"
    elif trough_flat and peak_rel < -max_slope_diff:
        pattern = PatternType.DESCENDING_TRIANGLE
        direction = PatternDirection.BEARISH
        desc = "Descending Triangle continuation pattern"
    elif converging:
        pattern = PatternType.SYMMETRICAL_TRIANGLE
        direction = PatternDirection.NEUTRAL
        desc = "Symmetrical Triangle continuation pattern"
    else:
        return signals

    # Calculate target (height of triangle at widest point, price units)
    widest_high = high.iloc[recent_peaks].max()
    widest_low = low.iloc[recent_troughs].min()
    height = widest_high - widest_low
    apex_high = peak_intercept + peak_slope * (len(recent_peaks) - 1)
    apex_low = trough_intercept + trough_slope * (len(recent_troughs) - 1)

    if direction == PatternDirection.BULLISH:
        target = apex_high + height
        stop = apex_low
    elif direction == PatternDirection.BEARISH:
        target = apex_low - height
        stop = apex_high
    else:
        target = None
        stop = None

    # Confidence heuristic (documented): fit quality (best R^2) blended
    # with geometry conformance.
    fit_quality = max(peak_r ** 2, trough_r ** 2)
    if pattern == PatternType.ASCENDING_TRIANGLE:
        geometry = 1.0 - min(abs(peak_rel) / max(max_slope_diff, 1e-12), 1.0)
    elif pattern == PatternType.DESCENDING_TRIANGLE:
        geometry = 1.0 - min(abs(trough_rel) / max(max_slope_diff, 1e-12), 1.0)
    else:
        geometry = min(min(abs(peak_rel), abs(trough_rel)) / max(max_slope_diff, 1e-12), 1.0)
    confidence = _clip01(0.4 + 0.4 * fit_quality + 0.2 * geometry)

    signals.append(PatternSignal(
        pattern_type=pattern,
        direction=direction,
        confidence=confidence,
        start_idx=min(recent_peaks[0], recent_troughs[0]),
        end_idx=max(recent_peaks[-1], recent_troughs[-1]),
        key_levels={
            "resistance_slope": peak_rel,  # relative slope per bar
            "support_slope": trough_rel,    # relative slope per bar
            "apex_high": apex_high,
            "apex_low": apex_low,
        },
        target_price=target,
        stop_loss=stop,
        description=desc,
    ))

    return signals


def detect_flags_pennants(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series,
    trend_period: int = 20,
    consolidation_period: int = 10,
    min_impulse: float = 0.05,
    max_range: float = 0.03,
) -> List[PatternSignal]:
    """Detect Flag and Pennant continuation patterns.

    Heuristic detector for education, not a production signal. Simple
    documented model:

    1. Impulse leg ("pole"): over ``trend_period`` bars price moves at
       least ``min_impulse`` (5% by default) — an up impulse implies a
       bullish pattern, a down impulse a bearish one.
    2. Consolidation: the next ``consolidation_period`` bars form a tight,
       optionally contracting range:
       - FLAG: rectangle with a roughly constant range — total range
         width <= ``max_range`` relative to the mean consolidation price.
       - PENNANT: contracting range — the second half's range is clearly
         smaller than the first half's (declining volatility).
    3. Confidence: impulse strength, range tightness and contraction
       quality, clamped to [0, 1].

    ``volume`` is accepted for API compatibility (flag/pennant volume
    dry-up is a natural refinement) but not used by this simple model.
    Targets use the classic measured move: consolidation boundary plus
    the pole height.
    """
    signals = []

    n = len(close)
    if n < trend_period + consolidation_period + 2:
        return signals

    closes = close.to_numpy(dtype=float)
    highs = high.to_numpy(dtype=float)
    lows = low.to_numpy(dtype=float)

    i = trend_period
    while i + consolidation_period + 1 < n:
        # Impulse leg: [i - trend_period, i)
        impulse_start = i - trend_period
        impulse_ret = (closes[i - 1] - closes[impulse_start]) / closes[impulse_start]
        if abs(impulse_ret) < min_impulse:
            i += 1
            continue
        impulse_direction = 1 if impulse_ret > 0 else -1

        # Consolidation: [i, i + consolidation_period)
        cons_start = i
        cons_end = i + consolidation_period
        cons_high = float(highs[cons_start:cons_end].max())
        cons_low = float(lows[cons_start:cons_end].min())
        mean_price = float(closes[cons_start:cons_end].mean())
        if mean_price <= 0:
            i += 1
            continue
        range_rel = (cons_high - cons_low) / mean_price

        half = consolidation_period // 2
        first_range = (
            float(highs[cons_start:cons_start + half].max())
            - float(lows[cons_start:cons_start + half].min())
        ) / mean_price
        second_range = (
            float(highs[cons_start + half:cons_end].max())
            - float(lows[cons_start + half:cons_end].min())
        ) / mean_price

        is_pennant = second_range < first_range * 0.7  # contracting range
        is_flag = (not is_pennant) and range_rel <= max_range  # flat rectangle

        if not (is_flag or is_pennant):
            i += 1
            continue

        if is_pennant:
            pattern = (
                PatternType.BULLISH_PENNANT if impulse_direction > 0
                else PatternType.BEARISH_PENNANT
            )
            direction = (
                PatternDirection.BULLISH if impulse_direction > 0
                else PatternDirection.BEARISH
            )
            desc = "Pennant continuation pattern (contracting consolidation after impulse)"
        else:
            pattern = (
                PatternType.BULLISH_FLAG if impulse_direction > 0
                else PatternType.BEARISH_FLAG
            )
            direction = (
                PatternDirection.BULLISH if impulse_direction > 0
                else PatternDirection.BEARISH
            )
            desc = "Flag continuation pattern (tight consolidation after impulse)"

        # Confidence heuristic (documented, clamped to [0, 1]):
        # impulse strength + range tightness/contraction quality.
        impulse_score = min(abs(impulse_ret) / (min_impulse * 4.0), 1.0)
        if is_flag:
            tightness = 1.0 - min(range_rel / max(max_range, 1e-12), 1.0)
        else:
            tightness = 1.0 - min(second_range / max(first_range, 1e-12), 1.0)
        confidence = _clip01(0.4 + 0.3 * impulse_score + 0.3 * tightness)

        # Measured-move target: consolidation boundary +/- pole height.
        pole_height = cons_high - cons_low
        if impulse_direction > 0:
            target = cons_high + pole_height
            stop = cons_low
        else:
            target = cons_low - pole_height
            stop = cons_high

        signals.append(PatternSignal(
            pattern_type=pattern,
            direction=direction,
            confidence=confidence,
            start_idx=impulse_start,
            end_idx=cons_end - 1,
            key_levels={
                "impulse_return": float(impulse_ret),
                "consolidation_high": cons_high,
                "consolidation_low": cons_low,
                "range_relative": float(range_rel),
            },
            target_price=target,
            stop_loss=stop,
            description=desc,
        ))

        # Move past this pattern to avoid overlapping signals
        i = cons_end

    return signals


def detect_cup_and_handle(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    min_cup_depth: float = 0.15,
    max_handle_depth: float = 0.33
) -> List[PatternSignal]:
    """Detect Cup and Handle pattern.

    Heuristic detector for education, not a production signal.

    The cup is a rounded decline between two swing-HIGH rims; the handle
    is a shallow pullback after the right rim, followed by a breakout
    above the rim. Rims are located with a swing-HIGH (peak) finder — the
    previous implementation looked for rims among TROUGHS, which is wrong
    (rims are the highs on either side of the cup).

    Confidence heuristic (documented, clamped to [0, 1]):
      base 0.5
      + rim symmetry (rims closer together -> up to +0.2)
      + cup depth quality (deeper cup, saturating at 50% -> up to +0.15)
      + handle shallowness (shallower handle -> up to +0.15)
    """
    signals = []

    # Rims are swing HIGHS
    peaks = find_peaks(high, distance=20)

    if len(peaks) < 2:
        return signals

    for i in range(len(peaks) - 1):
        left_rim = peaks[i]
        right_rim = peaks[i + 1]

        # Cup bottom: lowest low between the rims
        segment = low.iloc[left_rim + 1:right_rim]
        if len(segment) < 5:
            continue
        cup_bottom = left_rim + 1 + int(segment.to_numpy(dtype=float).argmin())

        left_high = float(high.iloc[left_rim])
        right_high = float(high.iloc[right_rim])
        bottom_low = float(low.iloc[cup_bottom])

        # Check cup depth (relative to the lower rim)
        rim_ref = min(left_high, right_high)
        cup_depth = (rim_ref - bottom_low) / rim_ref
        if cup_depth < min_cup_depth:
            continue

        # Check rims roughly equal
        rim_diff = abs(left_high - right_high) / left_high
        if rim_diff > 0.05:
            continue

        # Look for handle (small pullback after right rim)
        handle_start = right_rim
        handle_region = close.iloc[handle_start:handle_start + 20]

        if len(handle_region) < 5:
            continue

        handle_low = float(handle_region.min())
        handle_depth = (right_high - handle_low) / right_high

        if handle_depth > max_handle_depth:
            continue

        # Breakout above right rim
        break_idx = None
        for j in range(handle_start + 5, min(handle_start + 30, len(close))):
            if close.iloc[j] > right_high:
                break_idx = j
                break

        if break_idx is not None:
            target = right_high + (right_high - bottom_low)
            stop = handle_low

            symmetry_score = 1.0 - min(rim_diff / 0.05, 1.0)
            depth_score = min(cup_depth / 0.5, 1.0)
            handle_score = 1.0 - min(handle_depth / max_handle_depth, 1.0)
            confidence = _clip01(0.5 + 0.2 * symmetry_score + 0.15 * depth_score + 0.15 * handle_score)

            signals.append(PatternSignal(
                pattern_type=PatternType.CUP_AND_HANDLE,
                direction=PatternDirection.BULLISH,
                confidence=confidence,
                start_idx=left_rim,
                end_idx=break_idx,
                key_levels={
                    "left_rim": left_high,
                    "cup_bottom": bottom_low,
                    "right_rim": right_high,
                    "handle_low": handle_low,
                },
                target_price=target,
                stop_loss=stop,
                description="Cup and Handle continuation pattern detected",
            ))

    return signals


def detect_all_patterns(
    df: pd.DataFrame,
    include_candlestick: bool = True
) -> List[PatternSignal]:
    """Detect all chart patterns in DataFrame."""
    signals = []

    high = df["high"]
    low = df["low"]
    close = df["close"]

    # Chart patterns
    signals.extend(detect_head_and_shoulders(high, low, close))
    signals.extend(detect_inverse_head_and_shoulders(high, low, close))
    signals.extend(detect_double_top(high, low, close))
    signals.extend(detect_double_bottom(high, low, close))
    signals.extend(detect_triangles(high, low, close))
    signals.extend(detect_cup_and_handle(high, low, close))
    if "volume" in df.columns:
        signals.extend(detect_flags_pennants(high, low, close, df["volume"]))

    # Candlestick patterns (if OHLC available)
    if include_candlestick and "open" in df.columns:
        signals.extend(detect_candlestick_patterns(df))

    # Sort by confidence
    signals.sort(key=lambda s: s.confidence, reverse=True)

    return signals


def detect_candlestick_patterns(df: pd.DataFrame) -> List[PatternSignal]:
    """Detect candlestick patterns.

    Heuristic detector for education, not a production signal. Single-candle
    patterns carry fixed, documented confidence constants (doji 0.5,
    hammer/shooting-star family 0.6, engulfing 0.7) reflecting their
    relative standalone reliability; they are not calibrated probabilities.
    """
    signals = []

    open_ = df["open"]
    high = df["high"]
    low = df["low"]
    close = df["close"]

    for i in range(2, len(df)):
        # Doji
        body = abs(close.iloc[i] - open_.iloc[i])
        range_ = high.iloc[i] - low.iloc[i]
        if range_ > 0 and body / range_ < 0.1:
            signals.append(PatternSignal(
                pattern_type=PatternType.DOJI,
                direction=PatternDirection.NEUTRAL,
                confidence=0.5,
                start_idx=i,
                end_idx=i,
                key_levels={"price": close.iloc[i]},
                description="Doji - indecision candle",
            ))

        # Hammer / Hanging Man
        lower_shadow = min(open_.iloc[i], close.iloc[i]) - low.iloc[i]
        upper_shadow = high.iloc[i] - max(open_.iloc[i], close.iloc[i])
        body_size = abs(close.iloc[i] - open_.iloc[i])

        if body_size > 0 and lower_shadow > 2 * body_size and upper_shadow < body_size:
            if close.iloc[i] > open_.iloc[i]:  # Green hammer
                direction = PatternDirection.BULLISH
                pattern = PatternType.HAMMER
            else:  # Red hanging man
                direction = PatternDirection.BEARISH
                pattern = PatternType.HANGING_MAN

            signals.append(PatternSignal(
                pattern_type=pattern,
                direction=direction,
                confidence=0.6,
                start_idx=i,
                end_idx=i,
                key_levels={"price": close.iloc[i]},
                description=f"{pattern.value.replace('_', ' ').title()} detected",
            ))

        # Shooting Star / Inverted Hammer
        if body_size > 0 and upper_shadow > 2 * body_size and lower_shadow < body_size:
            if close.iloc[i] < open_.iloc[i]:  # Red shooting star
                direction = PatternDirection.BEARISH
                pattern = PatternType.SHOOTING_STAR
            else:  # Green inverted hammer
                direction = PatternDirection.BULLISH
                pattern = PatternType.INVERTED_HAMMER

            signals.append(PatternSignal(
                pattern_type=pattern,
                direction=direction,
                confidence=0.6,
                start_idx=i,
                end_idx=i,
                key_levels={"price": close.iloc[i]},
                description=f"{pattern.value.replace('_', ' ').title()} detected",
            ))

        # Engulfing
        if i >= 1:
            prev_open = open_.iloc[i-1]
            prev_close = close.iloc[i-1]
            curr_open = open_.iloc[i]
            curr_close = close.iloc[i]

            bullish = (prev_close < prev_open) and (curr_close > curr_open) and \
                      (curr_close > prev_open) and (curr_open < prev_close)
            bearish = (prev_close > prev_open) and (curr_close < curr_open) and \
                      (curr_close < prev_open) and (curr_open > prev_close)

            if bullish:
                signals.append(PatternSignal(
                    pattern_type=PatternType.BULLISH_ENGULFING,
                    direction=PatternDirection.BULLISH,
                    confidence=0.7,
                    start_idx=i-1,
                    end_idx=i,
                    key_levels={"price": curr_close},
                    description="Bullish Engulfing pattern",
                ))
            elif bearish:
                signals.append(PatternSignal(
                    pattern_type=PatternType.BEARISH_ENGULFING,
                    direction=PatternDirection.BEARISH,
                    confidence=0.7,
                    start_idx=i-1,
                    end_idx=i,
                    key_levels={"price": curr_close},
                    description="Bearish Engulfing pattern",
                ))

    return signals