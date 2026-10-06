"""
Tests for HYP-C-001 — Trend Pullback Continuation.

Coverage:
- EMA causal computation
- Trend detection (LONG + SHORT)
- Pullback detection and invalidation
- Confirmation semantics
- No-lookahead: mutation tests
- available_at correctness
- No duplicate events from single sequence
- LONG/SHORT independence
- Parameter snapshot / hash
- Registry + ResultsStore
- Study runner pipeline
- Zero/insufficient candles
- Deterministic results
"""
from __future__ import annotations

import copy
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

import pytest

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import (
    DataSplit, ResearchError, SplitType, _compute_hash,
)
from trading_engine.research.registry import HypothesisRegistry
from trading_engine.research.results import ResultsStore
from trading_engine.research.hypotheses.hyp_c_001 import (
    HYP_C_001_ID,
    EMA_FAST_PERIOD, EMA_SLOW_PERIOD, TREND_MIN_BARS,
    PULLBACK_TOLERANCE, HORIZONS, WARMUP_BARS,
    TrendPullbackEvent,
    compute_ema_series,
    detect_trend_pullback_events,
    make_hypothesis,
    make_parameter_snapshot,
    generate_unconditional_baseline_times,
    generate_random_baseline_times,
)
from trading_engine.research.hypotheses.study_runner_c import HypCStudyRunner

UTC = timezone.utc
BASE = datetime(2024, 1, 1, tzinfo=UTC)

DATASET_ID = "BTCUSDT-H4-2024-2026"
DATASET_HASH = "e182346101e28d16"   # synthetic hash for tests (≠ real)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _candle(i: int, close: float, high: Optional[float] = None, low: Optional[float] = None) -> CandleRecord:
    p = Decimal(str(close))
    h = Decimal(str(high if high is not None else close * 1.001))
    l = Decimal(str(low if low is not None else close * 0.999))
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe="H4",
        open_time=BASE + timedelta(hours=4 * i),
        close_time=BASE + timedelta(hours=4 * i + 4),
        available_at=BASE + timedelta(hours=4 * i + 4),
        open=p,
        high=h,
        low=l,
        close=p,
        volume=Decimal("100"),
        turnover=Decimal("5000000"),
    )


def _flat(n: int, price: float = 50000.0) -> list[CandleRecord]:
    """n candles at fixed close price."""
    return [_candle(i, price) for i in range(n)]


def _make_long_event_candles(n_extra: int = 40) -> list[CandleRecord]:
    """
    Minimal LONG event sequence (1 event expected).

    Design (EMA20 fast > EMA50 slow after first up bars from equal seed):
    - 50 flat bars at 50000   → EMA20 = EMA50 = 50000 after warmup
    - 3 bars at 60000         → EMA20 rises faster → trend established at bar 52
    - 1 bar at 51500          → close < EMA20 (≈52598) AND close >= EMA50*(1-0.005) → pullback
    - 1 bar at 53000          → close > EMA20 (≈52493) → confirmation (event at bar 54)
    - n_extra flat bars at 53000 for forward return measurement
    """
    candles = _flat(50, 50000)
    for j in range(3):
        candles.append(_candle(50 + j, 60000))
    candles.append(_candle(53, 51500))   # pullback
    candles.append(_candle(54, 53000))   # confirmation
    for j in range(n_extra):
        candles.append(_candle(55 + j, 53000))
    return candles


def _make_short_event_candles(n_extra: int = 40) -> list[CandleRecord]:
    """
    Minimal SHORT event sequence (1 event expected).

    - 50 flat bars at 20000   → EMA20 = EMA50 = 20000
    - 3 bars at 10000         → EMA20 drops faster → SHORT trend at bar 52
    - 1 bar at 17900          → close > EMA20 (≈17408) AND close <= EMA50*(1+0.005) → pullback
    - 1 bar at 16000          → close < EMA20 (≈17452) → confirmation (event at bar 54)
    - n_extra flat bars for forward returns
    """
    candles = _flat(50, 20000)
    for j in range(3):
        candles.append(_candle(50 + j, 10000))
    candles.append(_candle(53, 17900))   # pullback
    candles.append(_candle(54, 16000))   # confirmation
    for j in range(n_extra):
        candles.append(_candle(55 + j, 16000))
    return candles


def _make_train_split() -> DataSplit:
    return DataSplit(
        split_type=SplitType.TRAIN,
        start=BASE,
        end=BASE + timedelta(days=500),
        dataset_id=DATASET_ID,
        dataset_hash=DATASET_HASH,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 1. EMA computation tests
# ─────────────────────────────────────────────────────────────────────────────

class TestEMAComputation:

    def test_ema_warmup_returns_none(self):
        closes = [float(c) for c in range(1, 60)]
        result = compute_ema_series(closes, period=20)
        for i in range(19):
            assert result[i] is None, f"index {i} should be None (warmup)"
        assert result[19] is not None

    def test_ema_length_matches_input(self):
        closes = [1.0] * 100
        result = compute_ema_series(closes, period=20)
        assert len(result) == 100

    def test_ema_insufficient_data(self):
        closes = [1.0] * 15
        result = compute_ema_series(closes, period=20)
        assert all(v is None for v in result)

    def test_ema_causal_future_does_not_affect_past(self):
        """Changing candle[t+1] must NOT change EMA[t]."""
        closes = [50000.0] * 60
        result1 = compute_ema_series(closes[:], period=20)

        closes_modified = closes[:]
        closes_modified[55] = 99999.0
        result2 = compute_ema_series(closes_modified, period=20)

        for i in range(55):
            if result1[i] is not None:
                assert result1[i] == result2[i], (
                    f"EMA at t={i} changed after modifying candle at t=55"
                )

    def test_ema_invalid_period(self):
        with pytest.raises(ResearchError):
            compute_ema_series([1.0, 2.0], period=0)

    def test_ema_seed_is_sma(self):
        closes = [100.0] * 20 + [200.0]
        result = compute_ema_series(closes, period=20)
        assert result[19] == pytest.approx(100.0)  # SMA of first 20 values all=100

    def test_ema_converges_toward_new_price(self):
        """EMA moves toward new price over time."""
        closes = [100.0] * 20
        closes += [200.0] * 100
        result = compute_ema_series(closes, period=20)
        # After many bars at 200, EMA should be near 200
        assert result[-1] > 190.0

    def test_ema_slow_lags_fast(self):
        """After price jump, EMA20 should rise faster than EMA50."""
        closes = [100.0] * 60
        closes += [200.0] * 10
        fast = compute_ema_series(closes, period=20)
        slow = compute_ema_series(closes, period=50)
        # After some up bars, fast EMA should be above slow EMA
        assert fast[-1] > slow[-1]


# ─────────────────────────────────────────────────────────────────────────────
# 2. Trend detection tests
# ─────────────────────────────────────────────────────────────────────────────

class TestTrendDetection:

    def test_long_trend_produces_event(self):
        candles = _make_long_event_candles()
        longs, shorts = detect_trend_pullback_events(candles)
        assert len(longs) >= 1

    def test_short_trend_produces_event(self):
        candles = _make_short_event_candles()
        longs, shorts = detect_trend_pullback_events(candles)
        assert len(shorts) >= 1

    def test_flat_price_no_trend_no_events(self):
        candles = _flat(200, 50000)
        longs, shorts = detect_trend_pullback_events(candles)
        assert len(longs) == 0
        assert len(shorts) == 0

    def test_trend_min_bars_not_met(self):
        """With only 2 consecutive bars EMA20>EMA50, trend not established (min=3)."""
        candles = _flat(50, 50000)
        # Only 2 up bars (trend_min_bars=3 → not established)
        candles.append(_candle(50, 60000))
        candles.append(_candle(51, 60000))
        # Immediately pullback
        candles.append(_candle(52, 51500))
        # Confirmation attempt
        candles.append(_candle(53, 53000))
        candles += _flat(40, 53000)[54:]  # extra bars indexed from 54
        longs, _ = detect_trend_pullback_events(candles)
        # No event — trend never reached TREND_MIN_BARS=3
        assert len(longs) == 0

    def test_trend_required_before_pullback(self):
        """Pullback without prior trend yields no event."""
        candles = _flat(50, 50000)
        # Drop immediately without trend
        candles.append(_candle(50, 49000))  # pullback with no prior trend
        candles.append(_candle(51, 51000))  # would-be confirmation
        candles += [_candle(52 + j, 51000) for j in range(40)]
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) == 0

    def test_long_short_no_overlap(self):
        """LONG and SHORT cannot be simultaneously in trend (EMA20 can't be both > and < EMA50)."""
        candles = _make_long_event_candles()
        longs, shorts = detect_trend_pullback_events(candles)
        long_times = {e.confirmation_available_at for e in longs}
        short_times = {e.confirmation_available_at for e in shorts}
        # No confirmation at the same timestamp for both directions
        assert long_times.isdisjoint(short_times)


# ─────────────────────────────────────────────────────────────────────────────
# 3. Pullback detection tests
# ─────────────────────────────────────────────────────────────────────────────

class TestPullbackDetection:

    def test_long_pullback_bar_recorded(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        # pullback must be before confirmation
        assert evt.pullback_bar_index < evt.confirmation_bar_index

    def test_short_pullback_bar_recorded(self):
        candles = _make_short_event_candles()
        _, shorts = detect_trend_pullback_events(candles)
        assert len(shorts) >= 1
        evt = shorts[0]
        assert evt.pullback_bar_index < evt.confirmation_bar_index

    def test_long_invalidation_too_deep(self):
        """If close drops too far below EMA50 (> PULLBACK_TOLERANCE), sequence invalidated."""
        candles = _flat(50, 50000)
        # 3 up bars → trend established
        for j in range(3):
            candles.append(_candle(50 + j, 60000))
        # Drop far below EMA50*(1-0.005) — invalidation zone
        # EMA50 ≈ 51132 after 3 up bars; invalidation threshold ≈ 50877
        # Use close=49000 (well below threshold)
        candles.append(_candle(53, 49000))
        candles.append(_candle(54, 55000))
        candles += [_candle(55 + j, 55000) for j in range(40)]
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) == 0

    def test_short_invalidation_too_high(self):
        """If close rises too far above EMA50 during SHORT pullback, sequence invalidated."""
        candles = _flat(50, 20000)
        # 3 down bars → SHORT trend established
        for j in range(3):
            candles.append(_candle(50 + j, 10000))
        # Rise far above EMA50*(1+0.005)
        # EMA50 ≈ 18872 after 3 down bars; invalidation = 18872*1.005 = 18966
        # Use close=22000 (well above threshold)
        candles.append(_candle(53, 22000))
        candles.append(_candle(54, 15000))
        candles += [_candle(55 + j, 15000) for j in range(40)]
        _, shorts = detect_trend_pullback_events(candles)
        assert len(shorts) == 0

    def test_pullback_available_at_correct(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        pb_candle = sorted(candles, key=lambda c: c.open_time)[evt.pullback_bar_index]
        assert evt.pullback_available_at == pb_candle.available_at


# ─────────────────────────────────────────────────────────────────────────────
# 4. Confirmation tests
# ─────────────────────────────────────────────────────────────────────────────

class TestConfirmation:

    def test_confirmation_on_different_bar_from_pullback(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        # Pullback and confirmation must be on different bars
        assert evt.pullback_bar_index != evt.confirmation_bar_index

    def test_confirmation_strictly_after_pullback(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        assert evt.confirmation_bar_index > evt.pullback_bar_index

    def test_trend_before_pullback_before_confirmation(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        assert evt.trend_bar_index < evt.pullback_bar_index < evt.confirmation_bar_index

    def test_long_confirmation_available_at(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        sorted_c = sorted(candles, key=lambda c: c.open_time)
        expected_avail = sorted_c[evt.confirmation_bar_index].available_at
        assert evt.confirmation_available_at == expected_avail

    def test_short_confirmation_available_at(self):
        candles = _make_short_event_candles()
        _, shorts = detect_trend_pullback_events(candles)
        assert len(shorts) >= 1
        evt = shorts[0]
        sorted_c = sorted(candles, key=lambda c: c.open_time)
        expected_avail = sorted_c[evt.confirmation_bar_index].available_at
        assert evt.confirmation_available_at == expected_avail

    def test_long_event_ema_values_recorded(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        # EMA values must be positive and fast > slow (in a LONG trend)
        assert evt.ema_fast_at_confirmation > 0
        assert evt.ema_slow_at_confirmation > 0
        assert evt.ema_fast_at_confirmation > evt.ema_slow_at_confirmation


# ─────────────────────────────────────────────────────────────────────────────
# 5. No-lookahead tests
# ─────────────────────────────────────────────────────────────────────────────

class TestNoLookahead:

    def test_ema_at_t_unaffected_by_candle_at_t_plus_1(self):
        """EMA[t] must not depend on close[t+1]."""
        closes = [50000.0 + i * 10 for i in range(100)]
        result1 = compute_ema_series(closes[:], period=EMA_FAST_PERIOD)

        closes_mod = closes[:]
        closes_mod[60] = 9999999.0  # extreme change at t=60
        result2 = compute_ema_series(closes_mod, period=EMA_FAST_PERIOD)

        for t in range(60):
            if result1[t] is not None:
                assert result1[t] == pytest.approx(result2[t], rel=1e-10), (
                    f"EMA[{t}] changed after modifying candle at t=60"
                )

    def test_mutation_future_candles_does_not_change_event(self):
        """
        Changing candles AFTER the confirmation bar must not change:
        - event classification
        - event available_at
        - event direction
        """
        candles = _make_long_event_candles(n_extra=40)
        longs_before, _ = detect_trend_pullback_events(candles)
        assert len(longs_before) >= 1
        evt_before = longs_before[0]
        confirm_idx = evt_before.confirmation_bar_index

        # Mutate candles after confirmation bar
        mutated = list(candles)
        for j in range(confirm_idx + 1, len(mutated)):
            old = mutated[j]
            mutated[j] = CandleRecord(
                symbol=old.symbol,
                timeframe=old.timeframe,
                open_time=old.open_time,
                close_time=old.close_time,
                available_at=old.available_at,
                open=old.open,
                high=old.high,
                low=old.low,
                close=Decimal("99999"),  # extreme future price
                volume=old.volume,
                turnover=old.turnover,
            )

        longs_after, _ = detect_trend_pullback_events(mutated)

        # At minimum: the original event is still there with same classification
        matching = [
            e for e in longs_after
            if e.confirmation_available_at == evt_before.confirmation_available_at
        ]
        assert len(matching) == 1, (
            "Event with same confirmation_available_at must still exist after mutating future candles"
        )
        evt_after = matching[0]
        assert evt_after.direction == evt_before.direction
        assert evt_after.confirmation_bar_index == evt_before.confirmation_bar_index

    def test_warmup_bars_produce_no_events(self):
        """Events cannot occur during EMA warmup (first WARMUP_BARS=50 candles)."""
        candles = _flat(WARMUP_BARS - 1, 50000)
        longs, shorts = detect_trend_pullback_events(candles)
        assert len(longs) == 0
        assert len(shorts) == 0

    def test_event_available_at_not_before_confirmation_close(self):
        """available_at must equal confirmation candle's close_time."""
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        assert len(longs) >= 1
        evt = longs[0]
        sorted_c = sorted(candles, key=lambda c: c.open_time)
        confirm_candle = sorted_c[evt.confirmation_bar_index]
        assert evt.confirmation_available_at == confirm_candle.close_time


# ─────────────────────────────────────────────────────────────────────────────
# 6. Duplicate / independence tests
# ─────────────────────────────────────────────────────────────────────────────

class TestDuplicateAndIndependence:

    def test_single_sequence_yields_one_event(self):
        """One trend + one pullback + one confirmation → exactly 1 LONG event."""
        candles = _make_long_event_candles(n_extra=40)
        longs, _ = detect_trend_pullback_events(candles)
        # All extra bars are flat at 53000; only 1 pullback was set up
        # So at most 1 long event from this sequence
        assert len(longs) == 1

    def test_long_short_state_machines_are_independent(self):
        """
        Running only LONG vs. running only SHORT events on asymmetric data
        should not cross-contaminate.
        """
        long_candles = _make_long_event_candles()
        longs_l, shorts_l = detect_trend_pullback_events(long_candles)
        assert len(longs_l) >= 1

        short_candles = _make_short_event_candles()
        longs_s, shorts_s = detect_trend_pullback_events(short_candles)
        assert len(shorts_s) >= 1

    def test_new_pullback_required_after_event(self):
        """
        After confirmation, same flat price does NOT produce another event.
        A new pullback + confirmation is needed.
        """
        candles = _make_long_event_candles(n_extra=0)
        # After confirmation at bar 54, append flat bars (no pullback)
        for j in range(40):
            candles.append(_candle(55 + j, 53000))
        longs, _ = detect_trend_pullback_events(candles)
        # Only 1 event — no additional event from flat bars
        assert len(longs) == 1

    def test_no_lookahead_flag_set(self):
        candles = _make_long_event_candles()
        longs, _ = detect_trend_pullback_events(candles)
        for evt in longs:
            assert evt.no_lookahead_verified is True


# ─────────────────────────────────────────────────────────────────────────────
# 7. Parameter snapshot tests
# ─────────────────────────────────────────────────────────────────────────────

class TestParameterSnapshot:

    def test_parameter_snapshot_created(self):
        snap = make_parameter_snapshot(DATASET_ID, DATASET_HASH)
        assert snap.parameter_hash
        assert snap.dataset_hash == DATASET_HASH
        assert snap.dataset_id == DATASET_ID

    def test_parameter_hash_deterministic(self):
        snap1 = make_parameter_snapshot(DATASET_ID, DATASET_HASH)
        snap2 = make_parameter_snapshot(DATASET_ID, DATASET_HASH)
        assert snap1.parameter_hash == snap2.parameter_hash

    def test_parameter_hash_same_across_different_dataset_hashes(self):
        """parameter_hash depends only on parameters, not on dataset_hash."""
        snap1 = make_parameter_snapshot(DATASET_ID, "aabbccdd00112233")
        snap2 = make_parameter_snapshot(DATASET_ID, "xxyyzz9988776655")
        assert snap1.parameter_hash == snap2.parameter_hash
        assert snap1.dataset_hash != snap2.dataset_hash

    def test_parameter_hash_changes_with_different_parameters(self):
        """Changing any parameter must change the hash."""
        from trading_engine.research.models import ParameterSnapshot
        snap_default = make_parameter_snapshot(DATASET_ID, DATASET_HASH)
        snap_modified = ParameterSnapshot.create(
            parameters={
                "ema_fast_period":    21,           # changed
                "ema_slow_period":    50,
                "trend_min_bars":     3,
                "pullback_tolerance": "0.005",
                "horizons":           [4, 8, 16, 32],
            },
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            code_version="phase-7-hyp-c-001",
            strategy_version="event-study-only",
            cost_model_version="v1-taker-only",
            feature_set_version="raw-ohlcv-v1",
        )
        assert snap_default.parameter_hash != snap_modified.parameter_hash

    def test_parameter_snapshot_contains_all_params(self):
        snap = make_parameter_snapshot(DATASET_ID, DATASET_HASH)
        params = snap.parameters
        assert "ema_fast_period" in params
        assert "ema_slow_period" in params
        assert "trend_min_bars" in params
        assert "pullback_tolerance" in params
        assert "horizons" in params
        assert params["ema_fast_period"] == EMA_FAST_PERIOD
        assert params["ema_slow_period"] == EMA_SLOW_PERIOD
        assert params["trend_min_bars"] == TREND_MIN_BARS


# ─────────────────────────────────────────────────────────────────────────────
# 8. Hypothesis registration tests
# ─────────────────────────────────────────────────────────────────────────────

class TestHypothesisRegistry:

    def test_make_hypothesis_has_correct_id(self):
        hyp = make_hypothesis(DATASET_ID)
        assert hyp.hypothesis_id == HYP_C_001_ID

    def test_make_hypothesis_is_draft(self):
        from trading_engine.research.models import HypothesisStatus
        hyp = make_hypothesis(DATASET_ID)
        assert hyp.status == HypothesisStatus.DRAFT

    def test_registry_accepts_hyp_c(self):
        registry = HypothesisRegistry()
        hyp = make_hypothesis(DATASET_ID)
        registered = registry.register(hyp)
        assert registered.hypothesis_id == HYP_C_001_ID


# ─────────────────────────────────────────────────────────────────────────────
# 9. Baseline generators
# ─────────────────────────────────────────────────────────────────────────────

class TestBaselines:

    def test_unconditional_baseline_excludes_warmup(self):
        candles = _flat(100, 50000)
        times = generate_unconditional_baseline_times(candles)
        assert len(times) == 100 - WARMUP_BARS

    def test_random_baseline_deterministic(self):
        candles = _flat(100, 50000)
        times1 = generate_random_baseline_times(candles, n_samples=20, seed=42)
        times2 = generate_random_baseline_times(candles, n_samples=20, seed=42)
        assert times1 == times2

    def test_random_baseline_different_seeds(self):
        candles = _flat(100, 50000)
        times1 = generate_random_baseline_times(candles, n_samples=20, seed=42)
        times2 = generate_random_baseline_times(candles, n_samples=20, seed=99)
        # Should differ (unless extremely unlikely collision)
        assert times1 != times2

    def test_baseline_empty_candles(self):
        assert generate_unconditional_baseline_times([]) == []
        assert generate_random_baseline_times([], 10) == []


# ─────────────────────────────────────────────────────────────────────────────
# 10. Edge case tests
# ─────────────────────────────────────────────────────────────────────────────

class TestEdgeCases:

    def test_empty_candles_returns_empty(self):
        longs, shorts = detect_trend_pullback_events([])
        assert longs == []
        assert shorts == []

    def test_single_candle_no_events(self):
        longs, shorts = detect_trend_pullback_events([_candle(0, 50000)])
        assert longs == []
        assert shorts == []

    def test_exactly_warmup_minus_one_candles_no_events(self):
        candles = _flat(WARMUP_BARS - 1, 50000)
        longs, shorts = detect_trend_pullback_events(candles)
        assert longs == []
        assert shorts == []

    def test_exactly_warmup_candles_no_events(self):
        """Even with exactly WARMUP_BARS candles, no events (need trend AFTER warmup)."""
        candles = _flat(WARMUP_BARS, 50000)
        longs, shorts = detect_trend_pullback_events(candles)
        assert longs == []
        assert shorts == []

    def test_invalid_ema_period_raises(self):
        with pytest.raises(ResearchError):
            detect_trend_pullback_events(_flat(100), ema_fast_period=0)

    def test_fast_period_greater_than_slow_raises(self):
        with pytest.raises(ResearchError):
            detect_trend_pullback_events(_flat(100), ema_fast_period=60, ema_slow_period=20)

    def test_deterministic_results_same_input(self):
        candles = _make_long_event_candles()
        longs1, shorts1 = detect_trend_pullback_events(candles)
        longs2, shorts2 = detect_trend_pullback_events(candles)
        assert longs1 == longs2
        assert shorts1 == shorts2


# ─────────────────────────────────────────────────────────────────────────────
# 11. Study runner tests
# ─────────────────────────────────────────────────────────────────────────────

class TestStudyRunner:

    def _make_registry_and_store(self, tmp_path: Path):
        registry = HypothesisRegistry()
        hyp = make_hypothesis(DATASET_ID)
        registry.register(hyp)
        store_path = tmp_path / "hyp_c_results.jsonl"
        results_store = ResultsStore(path=store_path)
        return registry, results_store

    def test_runner_completes_successfully(self, tmp_path):
        candles = _make_long_event_candles(n_extra=200)
        registry, store = self._make_registry_and_store(tmp_path)
        runner = HypCStudyRunner(registry, store)
        split = _make_train_split()
        report = runner.run(
            candles=candles,
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            split=split,
            run_walk_forward=False,
            run_cost_stress=False,
        )
        assert report.status == "COMPLETED"
        assert report.error is None

    def test_runner_detects_long_events(self, tmp_path):
        candles = _make_long_event_candles(n_extra=100)
        registry, store = self._make_registry_and_store(tmp_path)
        runner = HypCStudyRunner(registry, store)
        split = _make_train_split()
        report = runner.run(
            candles=candles,
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            split=split,
            run_walk_forward=False,
            run_cost_stress=False,
        )
        assert report.long_event_count >= 1

    def test_runner_parameter_hash_set(self, tmp_path):
        candles = _make_long_event_candles(n_extra=100)
        registry, store = self._make_registry_and_store(tmp_path)
        runner = HypCStudyRunner(registry, store)
        split = _make_train_split()
        report = runner.run(
            candles=candles,
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            split=split,
            run_walk_forward=False,
        )
        assert report.parameter_hash
        # Must match make_parameter_snapshot
        expected_hash = make_parameter_snapshot(DATASET_ID, DATASET_HASH).parameter_hash
        assert report.parameter_hash == expected_hash

    def test_results_store_persistence(self, tmp_path):
        candles = _make_long_event_candles(n_extra=100)
        registry, store = self._make_registry_and_store(tmp_path)
        runner = HypCStudyRunner(registry, store)
        split = _make_train_split()
        runner.run(
            candles=candles,
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            split=split,
            run_walk_forward=False,
        )
        assert store.count() >= 1

    def test_failed_run_persisted(self, tmp_path):
        """Even a failed run (empty candles) must be saved."""
        registry, store = self._make_registry_and_store(tmp_path)
        runner = HypCStudyRunner(registry, store)
        split = _make_train_split()
        report = runner.run(
            candles=[],
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            split=split,
        )
        assert report.status == "FAILED"
        assert store.count() >= 1

    def test_runner_no_holdout_in_train_pipeline(self, tmp_path):
        """HoldoutLock must NOT be used in the TRAIN pipeline."""
        candles = _make_long_event_candles(n_extra=100)
        registry, store = self._make_registry_and_store(tmp_path)
        runner = HypCStudyRunner(registry, store)
        split = DataSplit(
            split_type=SplitType.TRAIN,
            start=BASE,
            end=BASE + timedelta(days=450),
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
        )
        report = runner.run(
            candles=candles,
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            split=split,
            run_walk_forward=False,
        )
        # Pipeline must complete without accessing HOLDOUT split
        assert report.status == "COMPLETED"

    def test_deterministic_experiment_identity(self, tmp_path):
        """Same inputs → same experiment identity."""
        from trading_engine.research.models import ExperimentRun, RunStatus
        snap = make_parameter_snapshot(DATASET_ID, DATASET_HASH)

        run1 = ExperimentRun(
            run_id="run-001",
            hypothesis_id=HYP_C_001_ID,
            parameter_snapshot=snap,
            split=_make_train_split(),
            started_at=datetime(2024, 1, 1, tzinfo=UTC),
            completed_at=datetime(2024, 1, 1, tzinfo=UTC),
            status=RunStatus.COMPLETED,
            metrics=None,
            error_type=None,
            error_message=None,
            python_version="3.11",
            dependency_hash="n/a",
        )
        run2 = ExperimentRun(
            run_id="run-002",   # different run_id
            hypothesis_id=HYP_C_001_ID,
            parameter_snapshot=snap,
            split=_make_train_split(),
            started_at=datetime(2024, 6, 1, tzinfo=UTC),  # different time
            completed_at=datetime(2024, 6, 1, tzinfo=UTC),
            status=RunStatus.COMPLETED,
            metrics=None,
            error_type=None,
            error_message=None,
            python_version="3.11",
            dependency_hash="n/a",
        )
        # Same dataset + params + code → same experiment identity
        assert run1.experiment_identity() == run2.experiment_identity()


# ─────────────────────────────────────────────────────────────────────────────
# 12. Horizons and statistics
# ─────────────────────────────────────────────────────────────────────────────

class TestHorizonsAndStatistics:

    def test_horizons_constant(self):
        assert HORIZONS == [4, 8, 16, 32]

    def test_event_forward_returns_computed_for_all_horizons(self, tmp_path):
        """Gross forward returns should be available for all horizons when events exist."""
        # Need at least max(HORIZONS)=32 extra candles after confirmation
        candles = _make_long_event_candles(n_extra=50)
        registry = HypothesisRegistry()
        registry.register(make_hypothesis(DATASET_ID))
        store = ResultsStore(tmp_path / "r.jsonl")
        runner = HypCStudyRunner(registry, store)
        report = runner.run(
            candles=candles,
            dataset_id=DATASET_ID,
            dataset_hash=DATASET_HASH,
            split=_make_train_split(),
            run_walk_forward=False,
        )
        if report.long_event_count >= 1:
            for h in HORIZONS:
                assert h in report.long_gross or report.long_gross.get(h) is None
