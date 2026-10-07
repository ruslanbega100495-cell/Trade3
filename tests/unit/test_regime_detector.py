"""
Unit tests for MarketRegimeDetector.

Critical properties:
  - No lookahead: regime at bar t uses only data up to close_time[t]
  - Warmup: first WARMUP_BARS bars → UNKNOWN
  - Regime classification correctness
  - Feature computation (EMA, ATR, BBW)
  - Priority order: HIGH_VOL > TREND > LOW_VOL > RANGE > UNKNOWN
"""
from __future__ import annotations

import math
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional

import pytest

from trading_engine.data.models import CandleRecord
from trading_engine.research.regime.detector import (
    MarketRegime,
    MarketRegimeDetector,
    RegimeFeatures,
    WARMUP_BARS,
    EMA_FAST_PERIOD,
    EMA_SLOW_PERIOD,
    ATR_PERIOD,
    BB_PERIOD,
    _ema_series,
    _atr_series,
    _bbw_series,
)

_UTC = timezone.utc
_BASE = datetime(2024, 1, 1, tzinfo=_UTC)


def _candle(
    i: int,
    close: float,
    high: Optional[float] = None,
    low: Optional[float] = None,
    open_: Optional[float] = None,
) -> CandleRecord:
    open_time = _BASE + timedelta(hours=4 * i)
    close_time = open_time + timedelta(hours=4)
    c = close
    h = high if high is not None else c * 1.005
    l = low if low is not None else c * 0.995
    o = open_ if open_ is not None else c
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe="H4",
        open_time=open_time,
        close_time=close_time,
        available_at=close_time,
        open=Decimal(str(o)),
        high=Decimal(str(h)),
        low=Decimal(str(l)),
        close=Decimal(str(c)),
        volume=Decimal("100"),
        turnover=Decimal(str(100 * c)),
    )


def _make_flat_candles(n: int, price: float = 50000.0) -> list[CandleRecord]:
    """Flat price — no trend, low vol."""
    return [_candle(i, price) for i in range(n)]


def _make_trending_candles(
    n: int,
    start_price: float = 50000.0,
    step: float = 200.0,
) -> list[CandleRecord]:
    """Linearly rising candles → TREND_UP after warmup."""
    return [_candle(i, start_price + i * step) for i in range(n)]


def _make_high_vol_candles(n: int, base: float = 50000.0) -> list[CandleRecord]:
    """Large H-L range → HIGH_VOL."""
    candles = []
    for i in range(n):
        c = base
        h = c * 1.08   # 8% range → ATR/close > 3%
        l = c * 0.92
        candles.append(_candle(i, c, high=h, low=l))
    return candles


# ── EMA helper tests ──────────────────────────────────────────────────────────

class TestEMASeries:
    def test_returns_none_for_warmup(self):
        vals = list(range(1, 11))
        result = _ema_series(vals, period=5)
        assert result[:4] == [None] * 4
        assert result[4] is not None

    def test_length_matches_input(self):
        vals = [1.0] * 20
        result = _ema_series(vals, period=5)
        assert len(result) == 20

    def test_constant_series_equals_constant(self):
        vals = [100.0] * 30
        result = _ema_series(vals, period=10)
        for v in result:
            if v is not None:
                assert abs(v - 100.0) < 1e-9

    def test_seed_is_sma(self):
        vals = [10.0, 20.0, 30.0, 40.0, 50.0] + [50.0] * 5
        result = _ema_series(vals, period=5)
        # First non-None should be SMA of first 5
        assert result[4] == pytest.approx((10 + 20 + 30 + 40 + 50) / 5)


# ── ATR helper tests ──────────────────────────────────────────────────────────

class TestATRSeries:
    def test_warmup(self):
        candles = _make_flat_candles(20)
        result = _atr_series(candles, period=14)
        assert result[:13] == [None] * 13
        assert result[13] is not None

    def test_length(self):
        candles = _make_flat_candles(50)
        result = _atr_series(candles, period=14)
        assert len(result) == 50

    def test_flat_price_atr_equals_hl_range(self):
        """Flat price: no gap between close[t-1] and close[t], so TR = H - L."""
        candles = [_candle(i, 50000.0, high=50100.0, low=49900.0) for i in range(20)]
        result = _atr_series(candles, period=14)
        for v in result:
            if v is not None:
                assert abs(v - 200.0) < 0.1


# ── BBW helper tests ──────────────────────────────────────────────────────────

class TestBBWSeries:
    def test_warmup(self):
        closes = [50000.0] * 30
        result = _bbw_series(closes, period=20, std_mult=2.0)
        assert result[:19] == [None] * 19
        assert result[19] is not None

    def test_constant_series_bbw_is_zero(self):
        """Constant price → std=0 → BBW=0."""
        closes = [50000.0] * 30
        result = _bbw_series(closes, period=20, std_mult=2.0)
        for v in result:
            if v is not None:
                assert abs(v) < 1e-10

    def test_volatile_series_bbw_positive(self):
        closes = [50000.0 + (i % 2) * 1000 for i in range(30)]
        result = _bbw_series(closes, period=20, std_mult=2.0)
        for v in result:
            if v is not None:
                assert v > 0


# ── MarketRegimeDetector tests ────────────────────────────────────────────────

class TestMarketRegimeDetector:

    def test_warmup_bars_are_unknown(self):
        candles = _make_flat_candles(WARMUP_BARS + 20)
        detector = MarketRegimeDetector()
        labels = detector.label_series(candles)
        for i in range(WARMUP_BARS):
            assert labels[i] == MarketRegime.UNKNOWN, f"bar {i} should be UNKNOWN"

    def test_after_warmup_not_unknown_for_trending(self):
        candles = _make_trending_candles(WARMUP_BARS + 30)
        detector = MarketRegimeDetector()
        labels = detector.label_series(candles)
        # After warmup + EMA convergence, trend should be detected
        post_warmup = labels[WARMUP_BARS:]
        non_unknown = [l for l in post_warmup if l != MarketRegime.UNKNOWN]
        assert len(non_unknown) > 0

    def test_high_vol_overrides_trend(self):
        """HIGH_VOL must take priority even when trend gap is large."""
        detector = MarketRegimeDetector(
            atr_high_thresh=0.005,  # very low threshold → HIGH_VOL on any volatility
            trend_thresh=0.001,     # very low threshold → trend detected everywhere
        )
        candles = _make_high_vol_candles(WARMUP_BARS + 10)
        labels = detector.label_series(candles)
        post_warmup = labels[WARMUP_BARS:]
        assert all(l == MarketRegime.HIGH_VOL for l in post_warmup)

    def test_low_vol_detected_on_flat_price(self):
        """Very flat price → low ATR → LOW_VOL."""
        detector = MarketRegimeDetector(
            atr_low_thresh=10.0,   # always below ATR (forces LOW_VOL)
            atr_high_thresh=100.0, # never HIGH_VOL
            trend_thresh=10.0,     # never trend
            bbw_range_thresh=0.0,  # never RANGE
        )
        candles = _make_flat_candles(WARMUP_BARS + 10)
        labels = detector.label_series(candles)
        post_warmup = labels[WARMUP_BARS:]
        assert all(l == MarketRegime.LOW_VOL for l in post_warmup)

    def test_range_detected_on_flat_price_tight_bb(self):
        """Constant price → BBW=0 < threshold → RANGE."""
        detector = MarketRegimeDetector(
            atr_high_thresh=100.0,  # never HIGH_VOL
            trend_thresh=10.0,      # never trend
            atr_low_thresh=0.0,     # never LOW_VOL
            bbw_range_thresh=1.0,   # always RANGE (BBW < 1.0)
        )
        candles = _make_flat_candles(WARMUP_BARS + 10)
        labels = detector.label_series(candles)
        post_warmup = labels[WARMUP_BARS:]
        assert all(l == MarketRegime.RANGE for l in post_warmup)

    def test_trend_up_on_rising_prices(self):
        """Strong uptrend → TREND_UP after EMA convergence."""
        # Large step to force EMA_fast >> EMA_slow quickly
        detector = MarketRegimeDetector(trend_thresh=0.001)
        candles = _make_trending_candles(n=200, start_price=50000, step=500)
        labels = detector.label_series(candles)
        # Last 50 bars should all be TREND_UP
        tail = labels[-50:]
        assert all(l == MarketRegime.TREND_UP for l in tail)

    def test_trend_down_on_falling_prices(self):
        """Strong downtrend → TREND_DOWN. Use small step to keep price realistic."""
        detector = MarketRegimeDetector(trend_thresh=0.001)
        # 200 bars, step=-50: price 50000→40000 (only -20%, stays realistic)
        candles = _make_trending_candles(n=200, start_price=50000, step=-50)
        labels = detector.label_series(candles)
        tail = labels[-50:]
        assert all(l == MarketRegime.TREND_DOWN for l in tail)

    def test_output_length_matches_input(self):
        candles = _make_flat_candles(100)
        detector = MarketRegimeDetector()
        labels = detector.label_series(candles)
        assert len(labels) == 100

    def test_classify_feature_priority(self):
        """Unit test for classify(): priority order enforced."""
        detector = MarketRegimeDetector(
            trend_thresh=0.01,
            atr_high_thresh=0.03,
            atr_low_thresh=0.008,
            bbw_range_thresh=0.04,
        )
        # HIGH_VOL scenario
        f_high_vol = RegimeFeatures(
            ema_fast=51000, ema_slow=50000, atr=1600, bb_width=0.10, close=50000
        )
        assert detector.classify(f_high_vol) == MarketRegime.HIGH_VOL

        # TREND_UP scenario (not high vol)
        f_trend_up = RegimeFeatures(
            ema_fast=51000, ema_slow=50000, atr=200, bb_width=0.10, close=50000
        )
        # trend_gap = (51000 - 50000) / 50000 = 0.02 > 0.01
        assert detector.classify(f_trend_up) == MarketRegime.TREND_UP

        # TREND_DOWN scenario
        f_trend_down = RegimeFeatures(
            ema_fast=49000, ema_slow=50000, atr=200, bb_width=0.10, close=50000
        )
        assert detector.classify(f_trend_down) == MarketRegime.TREND_DOWN

        # LOW_VOL scenario
        f_low_vol = RegimeFeatures(
            ema_fast=50050, ema_slow=50000, atr=100, bb_width=0.10, close=50000
        )
        # atr_ratio = 100/50000 = 0.002 < 0.008
        assert detector.classify(f_low_vol) == MarketRegime.LOW_VOL

        # RANGE scenario
        f_range = RegimeFeatures(
            ema_fast=50050, ema_slow=50000, atr=500, bb_width=0.01, close=50000
        )
        # atr_ratio = 500/50000 = 0.01 > 0.008, so not LOW_VOL; bbw < 0.04 → RANGE
        assert detector.classify(f_range) == MarketRegime.RANGE


# ── No-lookahead property test ────────────────────────────────────────────────

class TestNoLookahead:
    """
    Critical: verify that appending a future candle does not change
    regime labels for all previous bars.
    """

    def test_labels_stable_after_appending_candle(self):
        """Adding one bar at the end must not change any previous regime label."""
        candles = _make_trending_candles(100)
        detector = MarketRegimeDetector()

        labels_100 = detector.label_series(candles)

        # Append one more candle with a very different price
        new_candle = _candle(100, close=99999.0)
        labels_101 = detector.label_series(candles + [new_candle])

        # All first 100 labels must be identical
        assert labels_101[:100] == labels_100

    def test_single_bar_removal_only_affects_tail(self):
        """Remove the last bar — only the last label changes."""
        candles = _make_trending_candles(80)
        detector = MarketRegimeDetector()

        labels_80 = detector.label_series(candles)
        labels_79 = detector.label_series(candles[:-1])

        assert labels_80[:79] == labels_79
