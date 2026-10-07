"""
MarketRegimeDetector — causal regime classification for H4 BTCUSDT candles.

Regimes (mutually exclusive, ordered by priority):
    HIGH_VOL    — ATR/close > ATR_HIGH_THRESH
    TREND_UP    — EMA_fast > EMA_slow by TREND_THRESH and not HIGH_VOL
    TREND_DOWN  — EMA_fast < EMA_slow by TREND_THRESH and not HIGH_VOL
    LOW_VOL     — ATR/close < ATR_LOW_THRESH and not TREND
    RANGE       — BBW < BBW_RANGE_THRESH and not any above
    UNKNOWN     — insufficient history (warmup not satisfied)

No-lookahead guarantee:
    All features at bar t use only close[0..t], OHLC[0..t].
    available_at = candle[t].close_time (same as event study convention).

NOT circular:
    Regime is defined purely from price structure (EMA, ATR, BB).
    No strategy target variable is used.

TRADING_DISABLED = True. Research only.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Optional

from trading_engine.data.models import CandleRecord


# ── Regime enum ───────────────────────────────────────────────────────────────

class MarketRegime(str, Enum):
    TREND_UP   = "TREND_UP"
    TREND_DOWN = "TREND_DOWN"
    RANGE      = "RANGE"
    HIGH_VOL   = "HIGH_VOL"
    LOW_VOL    = "LOW_VOL"
    UNKNOWN    = "UNKNOWN"


# ── Parameters (pre-registered, immutable after first run) ────────────────────

EMA_FAST_PERIOD: int   = 20
EMA_SLOW_PERIOD: int   = 50    # warmup = this
ATR_PERIOD: int        = 14
BB_PERIOD: int         = 20
BB_STD_MULTIPLIER: float = 2.0

TREND_THRESH: float  = 0.010   # 1.0% gap between EMA_fast and EMA_slow / EMA_slow
ATR_HIGH_THRESH: float = 0.030  # ATR/close > 3% → HIGH_VOL
ATR_LOW_THRESH: float  = 0.008  # ATR/close < 0.8% → LOW_VOL
BBW_RANGE_THRESH: float = 0.040  # (BB_upper - BB_lower) / BB_mid < 4% → RANGE

WARMUP_BARS: int = max(EMA_SLOW_PERIOD, ATR_PERIOD, BB_PERIOD) - 1  # 49


# ── Intermediate features ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class RegimeFeatures:
    """Causal features computed at bar t. All derived from data available at close_time[t]."""
    ema_fast: float
    ema_slow: float
    atr: float
    bb_width: float      # (upper - lower) / middle
    close: float

    @property
    def trend_gap(self) -> float:
        """Signed (EMA_fast - EMA_slow) / EMA_slow."""
        return (self.ema_fast - self.ema_slow) / self.ema_slow if self.ema_slow != 0 else 0.0

    @property
    def atr_ratio(self) -> float:
        return self.atr / self.close if self.close != 0 else 0.0


# ── EMA helper (wilder / standard, no lookahead) ─────────────────────────────

def _ema_series(values: list[float], period: int) -> list[Optional[float]]:
    """
    Compute EMA for each index. Returns None for the first (period-1) values.
    Uses simple-average seed for the first EMA value.
    """
    if period <= 0:
        raise ValueError("EMA period must be > 0")
    k = 2.0 / (period + 1)
    result: list[Optional[float]] = []
    ema: Optional[float] = None
    for i, v in enumerate(values):
        if ema is None:
            if i < period - 1:
                result.append(None)
                continue
            # seed: SMA of first `period` values
            ema = sum(values[i - period + 1: i + 1]) / period
        else:
            ema = v * k + ema * (1 - k)
        result.append(ema)
    return result


# ── ATR helper ────────────────────────────────────────────────────────────────

def _atr_series(candles: list[CandleRecord], period: int) -> list[Optional[float]]:
    """Wilder-smoothed ATR. None for the first period bars."""
    tr_values: list[float] = []
    for i, c in enumerate(candles):
        high = float(c.high)
        low  = float(c.low)
        if i == 0:
            tr = high - low
        else:
            prev_close = float(candles[i - 1].close)
            tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        tr_values.append(tr)

    result: list[Optional[float]] = []
    atr: Optional[float] = None
    for i, tr in enumerate(tr_values):
        if atr is None:
            if i < period - 1:
                result.append(None)
                continue
            atr = sum(tr_values[i - period + 1: i + 1]) / period
        else:
            atr = (atr * (period - 1) + tr) / period
        result.append(atr)
    return result


# ── Bollinger Band width helper ────────────────────────────────────────────────

def _bbw_series(
    closes: list[float],
    period: int,
    std_mult: float,
) -> list[Optional[float]]:
    """
    Bollinger Band Width = (upper - lower) / middle.
    Returns None for first (period-1) values.
    """
    result: list[Optional[float]] = []
    for i in range(len(closes)):
        if i < period - 1:
            result.append(None)
            continue
        window = closes[i - period + 1: i + 1]
        mean = sum(window) / period
        var = sum((x - mean) ** 2 for x in window) / period
        std = var ** 0.5
        upper = mean + std_mult * std
        lower = mean - std_mult * std
        bbw = (upper - lower) / mean if mean != 0 else 0.0
        result.append(bbw)
    return result


# ── Main detector ─────────────────────────────────────────────────────────────

class MarketRegimeDetector:
    """
    Causal per-bar regime classifier.

    Usage:
        detector = MarketRegimeDetector()
        labels = detector.label_series(candles)
    """

    def __init__(
        self,
        ema_fast_period: int = EMA_FAST_PERIOD,
        ema_slow_period: int = EMA_SLOW_PERIOD,
        atr_period: int = ATR_PERIOD,
        bb_period: int = BB_PERIOD,
        bb_std_multiplier: float = BB_STD_MULTIPLIER,
        trend_thresh: float = TREND_THRESH,
        atr_high_thresh: float = ATR_HIGH_THRESH,
        atr_low_thresh: float = ATR_LOW_THRESH,
        bbw_range_thresh: float = BBW_RANGE_THRESH,
    ) -> None:
        self.ema_fast_period = ema_fast_period
        self.ema_slow_period = ema_slow_period
        self.atr_period = atr_period
        self.bb_period = bb_period
        self.bb_std_multiplier = bb_std_multiplier
        self.trend_thresh = trend_thresh
        self.atr_high_thresh = atr_high_thresh
        self.atr_low_thresh = atr_low_thresh
        self.bbw_range_thresh = bbw_range_thresh
        self.warmup = max(ema_slow_period, atr_period, bb_period) - 1

    def compute_features(
        self, candles: list[CandleRecord]
    ) -> list[Optional[RegimeFeatures]]:
        """
        Compute RegimeFeatures for each candle.
        Returns None for bars within warmup window.
        """
        closes = [float(c.close) for c in candles]

        ema_fast = _ema_series(closes, self.ema_fast_period)
        ema_slow = _ema_series(closes, self.ema_slow_period)
        atr = _atr_series(candles, self.atr_period)
        bbw = _bbw_series(closes, self.bb_period, self.bb_std_multiplier)

        result: list[Optional[RegimeFeatures]] = []
        for i in range(len(candles)):
            if (
                ema_fast[i] is None
                or ema_slow[i] is None
                or atr[i] is None
                or bbw[i] is None
            ):
                result.append(None)
            else:
                result.append(RegimeFeatures(
                    ema_fast=ema_fast[i],   # type: ignore[arg-type]
                    ema_slow=ema_slow[i],   # type: ignore[arg-type]
                    atr=atr[i],             # type: ignore[arg-type]
                    bb_width=bbw[i],        # type: ignore[arg-type]
                    close=closes[i],
                ))
        return result

    def classify(self, features: RegimeFeatures) -> MarketRegime:
        """
        Classify a single bar's features into a MarketRegime.

        Priority order (prevents double-counting):
          1. HIGH_VOL  (dominant: high vol overrides trend direction)
          2. TREND_UP / TREND_DOWN
          3. LOW_VOL   (quiet market, no trend)
          4. RANGE     (tight Bollinger Bands)
          5. UNKNOWN   (should not occur if features is not None)
        """
        gap = features.trend_gap
        atr_r = features.atr_ratio
        bbw = features.bb_width

        if atr_r > self.atr_high_thresh:
            return MarketRegime.HIGH_VOL

        if gap >= self.trend_thresh:
            return MarketRegime.TREND_UP

        if gap <= -self.trend_thresh:
            return MarketRegime.TREND_DOWN

        if atr_r < self.atr_low_thresh:
            return MarketRegime.LOW_VOL

        if bbw < self.bbw_range_thresh:
            return MarketRegime.RANGE

        return MarketRegime.UNKNOWN

    def label_series(
        self, candles: list[CandleRecord]
    ) -> list[MarketRegime]:
        """
        Label each candle with a MarketRegime.
        Bars within warmup → UNKNOWN.
        Returns list of same length as candles.
        """
        features_list = self.compute_features(candles)
        return [
            self.classify(f) if f is not None else MarketRegime.UNKNOWN
            for f in features_list
        ]
