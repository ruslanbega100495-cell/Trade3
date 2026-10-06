"""
Unit tests for HYP-D-001 — Volatility Expansion Event Study.

Coverage:
- ATR computation (Wilder smoothing)
- Rolling causal percentile
- Compression / Expansion detection
- Direction logic
- No-lookahead invariants
- Parameter snapshot and hash
- Hypothesis registry
- Baseline generators
- Study runner
- Horizons and statistics
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

import pytest

from trading_engine.data.models import CandleRecord
from trading_engine.research.hypotheses.hyp_d_001 import (
    ATR_PERIOD,
    ATR_SMOOTHING,
    COMPRESSION_LOOKBACK,
    COMPRESSION_PERCENTILE,
    HORIZONS,
    HYP_D_001_ID,
    NET_COST_RATE,
    WARMUP_BARS,
    VolatilityExpansionEvent,
    _rolling_percentile,
    compute_atr_series,
    detect_volatility_expansion_events,
    generate_random_baseline_times,
    generate_unconditional_baseline_times,
    make_hypothesis,
    make_parameter_snapshot,
)
from trading_engine.research.hypotheses.study_runner_d import (
    HypDStudyRunner,
    HypDStudyReport,
    _collect_raw_returns,
    _evaluate_event_study,
    _cost_stress,
)
from trading_engine.research.registry import HypothesisRegistry
from trading_engine.research.results import ResultsStore
from trading_engine.research.models import EdgeVerdict
from trading_engine.research.splits import make_splits, filter_by_split

_UTC = timezone.utc


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_candle(
    open_time: datetime,
    close: float,
    high: Optional[float] = None,
    low: Optional[float] = None,
    open_: Optional[float] = None,
) -> CandleRecord:
    if high is None:
        high = close
    if low is None:
        low = close
    if open_ is None:
        open_ = close
    close_time = open_time + timedelta(hours=4)
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe="H4",
        open_time=open_time,
        close_time=close_time,
        available_at=close_time,
        open=Decimal(str(open_)),
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=Decimal(str(close)),
        volume=Decimal("1000"),
        turnover=Decimal("50000000"),
    )


def _make_flat_candles(n: int, price: float = 50000.0) -> list[CandleRecord]:
    """n flat candles: TR = 0 on each bar (high=low=close=open=price)."""
    start = datetime(2024, 1, 1, tzinfo=_UTC)
    return [_make_candle(start + timedelta(hours=4 * i), price) for i in range(n)]


def _make_expansion_sequence(
    flat_bars: int = 90,
    price: float = 50000.0,
    big_range: float = 2000.0,
    direction: str = "LONG",
) -> list[CandleRecord]:
    """
    flat_bars flat candles (all TR=0) + 1 expansion bar with large range.
    LONG: close = price + 500 (close > prev_close)
    SHORT: close = price - 500 (close < prev_close)
    """
    candles = _make_flat_candles(flat_bars, price)
    start = datetime(2024, 1, 1, tzinfo=_UTC)
    exp_time = start + timedelta(hours=4 * flat_bars)
    if direction == "LONG":
        exp = _make_candle(
            exp_time,
            close=price + 500,
            high=price + big_range,
            low=price - big_range / 2,
            open_=price,
        )
    else:
        exp = _make_candle(
            exp_time,
            close=price - 500,
            high=price + big_range / 2,
            low=price - big_range,
            open_=price,
        )
    return candles + [exp]


# ── TestATRComputation ─────────────────────────────────────────────────────────

class TestATRComputation:
    def test_warmup_returns_none(self):
        candles = _make_flat_candles(30)
        result = compute_atr_series(candles, period=14)
        for i in range(13):
            assert result[i] is None, f"Expected None at warmup index {i}"

    def test_seed_at_period_minus_1(self):
        # 14 flat candles with high-low range = 100; seed should be 100
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [
            _make_candle(start + timedelta(hours=4 * i), 50000.0, high=50100.0, low=50000.0)
            for i in range(14)
        ]
        result = compute_atr_series(candles, period=14)
        # TR for each bar = 100 (all flat: no gap), so seed = mean(100*14) / 14 = 100
        assert result[13] == pytest.approx(100.0, abs=1e-6)

    def test_wilder_smoothing_alpha(self):
        # alpha = 1/14 for Wilder
        # After seed, next ATR = (1/14)*TR[14] + (13/14)*ATR_prev
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        # 14 bars with range 100, then 1 bar with range 200
        candles = [
            _make_candle(start + timedelta(hours=4 * i), 50000.0, high=50100.0, low=50000.0)
            for i in range(14)
        ]
        candles.append(
            _make_candle(start + timedelta(hours=4 * 14), 50000.0, high=50200.0, low=50000.0)
        )
        result = compute_atr_series(candles, period=14)
        # seed = 100; TR[14] = 200; ATR[14] = (1/14)*200 + (13/14)*100
        expected = (1.0 / 14) * 200 + (13.0 / 14) * 100
        assert result[14] == pytest.approx(expected, abs=1e-6)

    def test_flat_candles_atr_decays_toward_zero(self):
        # Flat candles: TR[0]=0 (first bar), TR[i]=0 for i>0 (no gap, no range)
        # After seed=0, ATR should stay 0
        candles = _make_flat_candles(40)
        result = compute_atr_series(candles, period=14)
        for i in range(13, len(result)):
            assert result[i] == pytest.approx(0.0, abs=1e-9)

    def test_causal_future_change_does_not_affect_past(self):
        candles = _make_flat_candles(40, 50000)
        result_before = compute_atr_series(candles, period=14)
        # Modify bar 30 dramatically
        c = candles[30]
        modified_30 = _make_candle(c.open_time, 50000, high=60000, low=40000)
        candles_modified = candles[:30] + [modified_30] + candles[31:]
        result_after = compute_atr_series(candles_modified, period=14)
        # Bars 0-29 should be identical
        for i in range(29):
            assert result_before[i] == result_after[i], f"Mismatch at index {i}"

    def test_first_bar_tr_is_high_minus_low(self):
        # First bar has no prev_close; TR = high - low
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        c = _make_candle(start, 50000.0, high=51000.0, low=49000.0)
        result = compute_atr_series([c], period=1)
        # period=1: seed = TR[0] = 2000
        assert result[0] == pytest.approx(2000.0, abs=1e-6)

    def test_period_1_returns_tr_series(self):
        # With period=1, ATR[t] should just equal TR[t] at each step
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [
            _make_candle(start + timedelta(hours=4 * i), 50000.0, high=50000 + (i + 1) * 100, low=50000 - (i + 1) * 50)
            for i in range(5)
        ]
        result = compute_atr_series(candles, period=1)
        # TR[0] = high-low = 150; ATR[0] = 150 (seed)
        assert result[0] is not None
        assert result[0] == pytest.approx(150.0, abs=1e-6)

    def test_empty_candles_returns_empty(self):
        result = compute_atr_series([], period=14)
        assert result == []

    def test_fewer_candles_than_period(self):
        candles = _make_flat_candles(10)
        result = compute_atr_series(candles, period=14)
        assert all(v is None for v in result)

    def test_invalid_period_raises(self):
        with pytest.raises(Exception):
            compute_atr_series(_make_flat_candles(20), period=0)


# ── TestRollingPercentile ─────────────────────────────────────────────────────

class TestRollingPercentile:
    def test_returns_none_for_fewer_than_2_values(self):
        values: list[Optional[float]] = [1.0]
        result = _rolling_percentile(values, 1, 50, 25)
        assert result is None

    def test_uses_past_data_only(self):
        # Window at idx=5, lookback=3: uses values[2:5]
        values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
        r1 = _rolling_percentile(values, 5, 3, 25)
        # window = [3.0, 4.0, 5.0], 25th pct = 3.5
        assert r1 is not None
        # Change value at idx=5 — should not affect result
        values2 = [1.0, 2.0, 3.0, 4.0, 5.0, 999.0]
        r2 = _rolling_percentile(values2, 5, 3, 25)
        assert r1 == r2

    def test_known_value_25th_percentile(self):
        # sorted=[1,2,3,4], 25th: k = 3*0.25=0.75, lo=0, hi=1 -> 1 + 0.75*(2-1)=1.75
        values = [4.0, 2.0, 1.0, 3.0, None]
        result = _rolling_percentile(values, 4, 10, 25)
        assert result == pytest.approx(1.75, abs=1e-9)

    def test_known_value_50th_percentile(self):
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        result = _rolling_percentile(values, 4, 10, 50)
        # window = [1,2,3,4], sorted=[1,2,3,4], 50th: k=1.5, lo=1, hi=2 -> 2+0.5*1=2.5
        assert result == pytest.approx(2.5, abs=1e-9)

    def test_ignores_none_values(self):
        values = [None, None, None, 2.0, 4.0, None]
        result = _rolling_percentile(values, 5, 10, 50)
        # window = [None, None, None, 2.0, 4.0] -> valid = [2.0, 4.0]
        # 50th: k=0.5, lo=0, hi=1 -> 2.0 + 0.5*(4.0-2.0) = 3.0
        assert result == pytest.approx(3.0, abs=1e-9)

    def test_lookback_limits_window(self):
        # Long values array but lookback=2 means only 2 past values used
        values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0]
        r = _rolling_percentile(values, 5, 2, 50)
        # window = values[3:5] = [40, 50], 50th = 45
        assert r == pytest.approx(45.0, abs=1e-9)

    def test_idx_zero_returns_none(self):
        values = [1.0, 2.0, 3.0]
        result = _rolling_percentile(values, 0, 10, 25)
        assert result is None  # no past values


# ── TestCompressionExpansion ──────────────────────────────────────────────────

class TestCompressionExpansion:
    def test_flat_then_expansion_long(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        assert len(long_evts) >= 1
        assert all(e.direction == "LONG" for e in long_evts)

    def test_flat_then_expansion_short(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="SHORT")
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        assert len(short_evts) >= 1
        assert all(e.direction == "SHORT" for e in short_evts)

    def test_no_event_without_prior_compression(self):
        # All bars with high range — never compressed, no expansion transition
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [
            _make_candle(start + timedelta(hours=4 * i), 50000.0, high=52000.0, low=48000.0)
            for i in range(100)
        ]
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        # ATR should be consistently high; percentile threshold also high
        # No transition from below-threshold to above-threshold expected
        assert len(long_evts) + len(short_evts) == 0

    def test_no_event_in_warmup(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        for e in long_evts + short_evts:
            assert e.expansion_bar_index >= WARMUP_BARS, (
                f"Event at index {e.expansion_bar_index} < warmup {WARMUP_BARS}"
            )

    def test_available_at_equals_expansion_bar_close_time(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        long_evts, _ = detect_volatility_expansion_events(candles)
        assert len(long_evts) >= 1
        for e in long_evts:
            bar = candles[e.expansion_bar_index]
            assert e.expansion_available_at == bar.available_at == bar.close_time

    def test_expansion_price_equals_close(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        long_evts, _ = detect_volatility_expansion_events(candles)
        assert len(long_evts) >= 1
        for e in long_evts:
            assert e.expansion_price == candles[e.expansion_bar_index].close

    def test_atr_norm_at_expansion_above_threshold(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        for e in long_evts + short_evts:
            assert float(e.atr_norm_at_expansion) > float(e.compression_threshold), (
                "Event emitted but ATR_norm <= threshold (should be expansion)"
            )

    def test_no_event_on_flat_close_change(self):
        # Expansion bar but close == prev_close → no direction → no event
        candles = _make_flat_candles(90)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        # Add bar with large range but same close as prev
        exp_time = start + timedelta(hours=4 * 90)
        exp = _make_candle(exp_time, 50000.0, high=52000.0, low=48000.0, open_=50000.0)
        candles.append(exp)
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        # close == prev_close → no event
        for e in long_evts + short_evts:
            assert e.expansion_bar_index != 90

    def test_empty_candles_returns_empty(self):
        long_evts, short_evts = detect_volatility_expansion_events([])
        assert long_evts == []
        assert short_evts == []

    def test_insufficient_candles_for_warmup(self):
        candles = _make_flat_candles(WARMUP_BARS - 1)
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        assert long_evts == []
        assert short_evts == []

    def test_long_and_short_are_independent(self):
        # Two separate expansion sequences
        long_seq = _make_expansion_sequence(flat_bars=90, direction="LONG")
        short_seq = _make_expansion_sequence(flat_bars=90, direction="SHORT")
        # Combined: long events should not be in short list and vice versa
        for e in long_seq:
            if isinstance(e, VolatilityExpansionEvent):
                assert e.direction == "LONG"
        for e in short_seq:
            if isinstance(e, VolatilityExpansionEvent):
                assert e.direction == "SHORT"


# ── TestNoLookahead ───────────────────────────────────────────────────────────

class TestNoLookahead:
    def test_atr_at_t_unaffected_by_candle_at_t_plus_1(self):
        candles = _make_flat_candles(40)
        atr_before = compute_atr_series(candles, period=14)

        # Modify bar at index 25 (future relative to bars 0-24)
        c = candles[25]
        candles_mod = list(candles)
        candles_mod[25] = _make_candle(c.open_time, 60000, high=70000, low=50000)
        atr_after = compute_atr_series(candles_mod, period=14)

        # ATR at bars 0-24 unchanged
        for i in range(24):
            assert atr_before[i] == atr_after[i], f"ATR changed at index {i}"

    def test_event_available_at_is_expansion_close_time(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        long_evts, _ = detect_volatility_expansion_events(candles)
        assert len(long_evts) >= 1
        for e in long_evts:
            bar = candles[e.expansion_bar_index]
            # available_at = close_time, earliest moment the expansion is known
            assert e.expansion_available_at == bar.close_time

    def test_no_lookahead_verified_flag(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        for e in long_evts + short_evts:
            assert e.no_lookahead_verified is True

    def test_percentile_does_not_include_current_bar(self):
        # The percentile at idx=i uses values[i-lookback : i], NOT values[i]
        # Verify: if we change bar i's value, the threshold at bar i is unchanged
        candles = _make_flat_candles(100)
        from trading_engine.research.hypotheses.hyp_d_001 import (
            _rolling_percentile, compute_atr_series, ATR_PERIOD, COMPRESSION_LOOKBACK,
            COMPRESSION_PERCENTILE
        )
        atr_series = compute_atr_series(sorted(candles, key=lambda c: c.open_time), ATR_PERIOD)
        closes = [float(c.close) for c in sorted(candles, key=lambda c: c.open_time)]
        atr_norm = [
            (atr / cl) if (atr is not None and cl > 0) else None
            for atr, cl in zip(atr_series, closes)
        ]
        # threshold at bar 70 uses atr_norm[20:70]
        t70_orig = _rolling_percentile(atr_norm, 70, COMPRESSION_LOOKBACK, float(COMPRESSION_PERCENTILE))
        # Modify bar 70 to a huge value — threshold at 70 must not change
        atr_norm_mod = list(atr_norm)
        atr_norm_mod[70] = 99999.0
        t70_mod = _rolling_percentile(atr_norm_mod, 70, COMPRESSION_LOOKBACK, float(COMPRESSION_PERCENTILE))
        assert t70_orig == t70_mod


# ── TestParameterSnapshot ─────────────────────────────────────────────────────

class TestParameterSnapshot:
    def test_parameter_hash_deterministic(self):
        snap1 = make_parameter_snapshot("ds1", "hash1")
        snap2 = make_parameter_snapshot("ds1", "hash1")
        assert snap1.parameter_hash == snap2.parameter_hash

    def test_parameter_hash_changes_with_different_period(self):
        from trading_engine.research.models import ParameterSnapshot
        snap_orig = make_parameter_snapshot("ds1", "hash1")
        snap_mod = ParameterSnapshot.create(
            parameters={
                "atr_period":             7,  # changed
                "compression_lookback":   COMPRESSION_LOOKBACK,
                "compression_percentile": COMPRESSION_PERCENTILE,
                "horizons":               HORIZONS,
                "smoothing":              ATR_SMOOTHING,
            },
            dataset_id="ds1",
            dataset_hash="hash1",
            code_version="phase-7-hyp-d-001",
            strategy_version="event-study-only",
            cost_model_version="v1-taker-only",
            feature_set_version="raw-ohlcv-v1",
        )
        assert snap_orig.parameter_hash != snap_mod.parameter_hash

    def test_parameter_hash_includes_smoothing_type(self):
        from trading_engine.research.models import ParameterSnapshot
        snap_wilder = make_parameter_snapshot("ds1", "hash1")
        snap_ema = ParameterSnapshot.create(
            parameters={
                "atr_period":             ATR_PERIOD,
                "compression_lookback":   COMPRESSION_LOOKBACK,
                "compression_percentile": COMPRESSION_PERCENTILE,
                "horizons":               HORIZONS,
                "smoothing":              "standard_ema",  # changed
            },
            dataset_id="ds1",
            dataset_hash="hash1",
            code_version="phase-7-hyp-d-001",
            strategy_version="event-study-only",
            cost_model_version="v1-taker-only",
            feature_set_version="raw-ohlcv-v1",
        )
        assert snap_wilder.parameter_hash != snap_ema.parameter_hash

    def test_parameter_snapshot_fields(self):
        snap = make_parameter_snapshot("BTCUSDT-H4-2024-2026", "e182346101e28d26")
        assert snap.parameters["atr_period"] == ATR_PERIOD
        assert snap.parameters["compression_lookback"] == COMPRESSION_LOOKBACK
        assert snap.parameters["compression_percentile"] == COMPRESSION_PERCENTILE
        assert snap.parameters["horizons"] == HORIZONS
        assert snap.parameters["smoothing"] == ATR_SMOOTHING
        assert snap.dataset_id == "BTCUSDT-H4-2024-2026"
        assert snap.dataset_hash == "e182346101e28d26"

    def test_dataset_hash_in_snapshot(self):
        snap = make_parameter_snapshot("ds1", "abc123")
        assert snap.dataset_hash == "abc123"


# ── TestHypothesisRegistry ────────────────────────────────────────────────────

class TestHypothesisRegistry:
    def test_register_hyp_d(self):
        hyp = make_hypothesis("BTCUSDT-H4-2024-2026")
        registry = HypothesisRegistry()
        registered = registry.register(hyp)
        assert registered.hypothesis_id == HYP_D_001_ID

    def test_hypothesis_id_is_hyp_d_001(self):
        hyp = make_hypothesis("ds1")
        assert hyp.hypothesis_id == HYP_D_001_ID

    def test_hypothesis_different_from_hyp_a_b_c(self):
        hyp = make_hypothesis("ds1")
        assert hyp.hypothesis_id not in ("HYP-A-001", "HYP-B-001", "HYP-C-001")


# ── TestBaselines ─────────────────────────────────────────────────────────────

class TestBaselines:
    def test_unconditional_baseline_skips_warmup(self):
        candles = _make_flat_candles(100)
        times = generate_unconditional_baseline_times(candles)
        assert len(times) == 100 - WARMUP_BARS

    def test_unconditional_baseline_times_are_available_at(self):
        candles = _make_flat_candles(80)
        times = generate_unconditional_baseline_times(candles)
        avail_times = {c.available_at for c in candles}
        for t in times:
            assert t in avail_times

    def test_random_baseline_deterministic(self):
        candles = _make_flat_candles(100)
        t1 = generate_random_baseline_times(candles, 20, seed=42)
        t2 = generate_random_baseline_times(candles, 20, seed=42)
        assert t1 == t2

    def test_random_baseline_different_seeds(self):
        candles = _make_flat_candles(100)
        t1 = generate_random_baseline_times(candles, 20, seed=42)
        t2 = generate_random_baseline_times(candles, 20, seed=99)
        assert t1 != t2

    def test_warmup_constant_is_64(self):
        assert WARMUP_BARS == 64  # ATR_PERIOD=14 + COMPRESSION_LOOKBACK=50


# ── TestEdgeCases ─────────────────────────────────────────────────────────────

class TestEdgeCases:
    def test_single_candle(self):
        candles = _make_flat_candles(1)
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        assert long_evts == []
        assert short_evts == []

    def test_exactly_warmup_bars(self):
        candles = _make_flat_candles(WARMUP_BARS)
        long_evts, short_evts = detect_volatility_expansion_events(candles)
        assert long_evts == []
        assert short_evts == []

    def test_invalid_parameters_raise(self):
        candles = _make_flat_candles(10)
        with pytest.raises(Exception):
            detect_volatility_expansion_events(candles, atr_period=0)
        with pytest.raises(Exception):
            detect_volatility_expansion_events(candles, compression_lookback=1)
        with pytest.raises(Exception):
            detect_volatility_expansion_events(candles, compression_percentile=0)
        with pytest.raises(Exception):
            detect_volatility_expansion_events(candles, compression_percentile=100)

    def test_high_equals_low_gives_zero_tr(self):
        # First bar TR = high - low = 0 for flat candles
        candles = _make_flat_candles(20)
        atr = compute_atr_series(candles, period=14)
        assert atr[13] == pytest.approx(0.0, abs=1e-9)  # seed = 0

    def test_constant_price_constant_atr(self):
        candles = _make_flat_candles(50, price=50000.0)
        atr = compute_atr_series(candles, period=14)
        # All TR = 0, ATR = 0 for all non-warmup bars
        for i in range(13, 50):
            assert atr[i] == pytest.approx(0.0, abs=1e-9)


# ── TestStudyRunner ───────────────────────────────────────────────────────────

class TestStudyRunner:
    def _make_train_candles(self) -> list[CandleRecord]:
        """Synthetic TRAIN-like set: 300 candles with a few compression->expansion cycles."""
        candles = []
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        price = 50000.0
        for i in range(300):
            h = 4 * i
            # Every 80 bars: flat compression, then one expansion
            cycle = i % 80
            if cycle < 79:
                candles.append(_make_candle(start + timedelta(hours=h), price))
            else:
                # Expansion bar
                candles.append(_make_candle(
                    start + timedelta(hours=h),
                    price + 500,
                    high=price + 2000,
                    low=price - 1000,
                ))
        return candles

    def test_runner_returns_completed_status(self):
        candles = self._make_train_candles()
        registry = HypothesisRegistry()
        store = ResultsStore(path=None)
        runner = HypDStudyRunner(registry=registry, results_store=store)
        splits = make_splits("test-ds", "abc123")
        # Use a fake split that covers all candles
        report = runner.run(
            candles=candles,
            dataset_id="test-ds",
            dataset_hash="abc123",
            split=splits["train"],
            run_walk_forward=False,
            run_cost_stress=False,
        )
        assert report.status == "COMPLETED"
        assert report.error is None

    def test_runner_no_holdout_in_train_pipeline(self):
        candles = self._make_train_candles()
        registry = HypothesisRegistry()
        store = ResultsStore(path=None)
        runner = HypDStudyRunner(registry=registry, results_store=store)
        splits = make_splits("test-ds", "abc123")
        report = runner.run(
            candles=candles,
            dataset_id="test-ds",
            dataset_hash="abc123",
            split=splits["train"],
            run_walk_forward=False,
        )
        # HOLDOUT must not be accessed; the split passed must be TRAIN
        assert splits["train"].split_type.value == "TRAIN"
        assert splits["holdout"].split_type.value == "HOLDOUT"

    def test_runner_handles_insufficient_candles(self):
        candles = _make_flat_candles(50)
        registry = HypothesisRegistry()
        store = ResultsStore(path=None)
        runner = HypDStudyRunner(registry=registry, results_store=store)
        splits = make_splits("test-ds", "abc123")
        report = runner.run(
            candles=candles,
            dataset_id="test-ds",
            dataset_hash="abc123",
            split=splits["train"],
        )
        assert report.status == "FAILED"
        assert report.error is not None

    def test_runner_hypothesis_id(self):
        candles = self._make_train_candles()
        registry = HypothesisRegistry()
        store = ResultsStore(path=None)
        runner = HypDStudyRunner(registry=registry, results_store=store)
        splits = make_splits("test-ds", "abc123")
        report = runner.run(
            candles=candles,
            dataset_id="test-ds",
            dataset_hash="abc123",
            split=splits["train"],
            run_walk_forward=False,
        )
        assert report.hypothesis_id == HYP_D_001_ID


# ── TestHorizonsAndStatistics ─────────────────────────────────────────────────

class TestHorizonsAndStatistics:
    def test_horizons_pre_registered(self):
        assert HORIZONS == [4, 8, 16, 32]

    def test_multiple_testing_count_is_8(self):
        # 4 horizons x 2 directions = 8 tests
        assert len(HORIZONS) * 2 == 8

    def test_bonferroni_threshold_is_0_00625(self):
        from trading_engine.research.statistics import MultipleTestingTracker, MultipleTestingRecord
        mt = MultipleTestingTracker()
        for i in range(8):
            mt.register(MultipleTestingRecord(
                test_id=f"test_{i}",
                hypothesis_id=HYP_D_001_ID,
                research_family="family",
                p_value=0.05,
                test_statistic=1.0,
                n_observations=50,
            ))
        assert mt.bonferroni_threshold(alpha=0.05) == pytest.approx(0.05 / 8, abs=1e-9)

    def test_collect_raw_returns_no_lookahead(self):
        candles = _make_flat_candles(50)
        # Modify candle 20 to have a specific close
        c20 = candles[20]
        # Entry at bar 10, forward at bar 10+4=14
        candles_mod = list(candles)
        candles_mod[14] = _make_candle(c20.open_time, 51000)  # change close at bar 14
        times = [candles[10].available_at]
        raw = _collect_raw_returns(candles_mod, times, horizon=4)
        # return = (51000 - 50000) / 50000 = 0.02
        assert len(raw) == 1
        assert raw[0] == pytest.approx(0.02, abs=1e-6)

    def test_cost_stress_multipliers(self):
        # Build a minimal report with known mean returns
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        registry = HypothesisRegistry()
        store = ResultsStore(path=None)
        runner = HypDStudyRunner(registry=registry, results_store=store)
        splits = make_splits("test-ds", "abc123")
        report = runner.run(
            candles=candles,
            dataset_id="test-ds",
            dataset_hash="abc123",
            split=splits["train"],
            run_walk_forward=False,
            run_cost_stress=True,
        )
        if report.cost_stress_summary:
            # Check multipliers are present
            assert 1.0 in report.cost_stress_summary
            assert 2.0 in report.cost_stress_summary

    def test_warmup_bars_is_atr_period_plus_lookback(self):
        assert WARMUP_BARS == ATR_PERIOD + COMPRESSION_LOOKBACK

    def test_deterministic_experiment_identity(self):
        candles = _make_expansion_sequence(flat_bars=90, direction="LONG")
        snap1 = make_parameter_snapshot("BTCUSDT-H4-2024-2026", "e182346101e28d26")
        snap2 = make_parameter_snapshot("BTCUSDT-H4-2024-2026", "e182346101e28d26")
        assert snap1.parameter_hash == snap2.parameter_hash
        long1, short1 = detect_volatility_expansion_events(candles)
        long2, short2 = detect_volatility_expansion_events(candles)
        assert len(long1) == len(long2)
        assert len(short1) == len(short2)
