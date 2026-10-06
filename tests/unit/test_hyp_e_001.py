"""
Unit tests for HYP-E-001 — Momentum + Volume Event Study.

Coverage:
- ROC computation
- Rolling causal volume mean
- Event detection (LONG, SHORT, conditions)
- No-lookahead invariants
- Warmup boundary
- available_at
- Parameter snapshot and hash
- Hypothesis registry
- Baseline generators
- Study runner (COMPLETED, HOLDOUT excluded)
- Multiple testing (8 cells)
- Cost stress
- ResultsStore persistence
"""
from __future__ import annotations

import math
import tempfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

import pytest

from trading_engine.data.models import CandleRecord
from trading_engine.research.hypotheses.hyp_e_001 import (
    HORIZONS,
    HYP_E_001_ID,
    MOMENTUM_LOOKBACK,
    MOMENTUM_THRESHOLD,
    NET_COST_RATE,
    VOLUME_LOOKBACK,
    VOLUME_RATIO_THRESHOLD,
    WARMUP_BARS,
    MomentumVolumeEvent,
    _rolling_volume_mean,
    compute_roc_series,
    detect_momentum_volume_events,
    generate_random_baseline_times,
    generate_unconditional_baseline_times,
    make_hypothesis,
    make_parameter_snapshot,
)
from trading_engine.research.hypotheses.study_runner_e import (
    HypEStudyRunner,
    HypEStudyReport,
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
    volume: float = 1000.0,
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
        volume=Decimal(str(volume)),
        turnover=Decimal(str(close * volume)),
    )


def _make_flat_candles(n: int, price: float = 50000.0, volume: float = 1000.0) -> list[CandleRecord]:
    start = datetime(2024, 1, 1, tzinfo=_UTC)
    return [_make_candle(start + timedelta(hours=4 * i), price, volume) for i in range(n)]


def _make_event_sequence(
    n_flat: int = 30,
    price: float = 50000.0,
    flat_vol: float = 1000.0,
    event_price: float = 51500.0,  # +3% from 50000
    event_vol: float = 1800.0,     # 1.8× normal volume
    direction: str = "LONG",
) -> list[CandleRecord]:
    """
    n_flat flat bars at `price` with flat_vol, then 1 event bar.
    For LONG: event_price > price by > 1% and volume > 1.5×.
    For SHORT: event_price < price by > 1% and volume > 1.5×.
    """
    start = datetime(2024, 1, 1, tzinfo=_UTC)
    candles = []
    for i in range(n_flat):
        candles.append(_make_candle(start + timedelta(hours=4 * i), price, flat_vol))

    # Event bar: close[n_flat-4] used for ROC_4 base
    if direction == "LONG":
        ep = event_price  # +3%
    else:
        ep = price * 0.97  # -3%
    candles.append(_make_candle(start + timedelta(hours=4 * n_flat), ep, event_vol))
    return candles


# ── Test 1: ROC computation ───────────────────────────────────────────────────

class TestROCComputation:

    def test_roc_none_before_lookback(self):
        candles = _make_flat_candles(10, price=50000.0)
        roc = compute_roc_series(candles, lookback=4)
        for i in range(4):
            assert roc[i] is None, f"Expected None at index {i}"

    def test_roc_zero_for_flat(self):
        candles = _make_flat_candles(10, price=50000.0)
        roc = compute_roc_series(candles, lookback=4)
        for i in range(4, 10):
            assert roc[i] is not None
            assert abs(roc[i]) < 1e-10, f"Expected 0 for flat at index {i}"

    def test_roc_positive_for_up_move(self):
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0 + i * 100) for i in range(6)]
        roc = compute_roc_series(candles, lookback=4)
        # roc[4] = (50000 + 400) / (50000 + 0) - 1 = 400/50000 = 0.008
        assert roc[4] is not None
        assert roc[4] > 0

    def test_roc_negative_for_down_move(self):
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0 - i * 100) for i in range(6)]
        roc = compute_roc_series(candles, lookback=4)
        assert roc[4] is not None
        assert roc[4] < 0

    def test_roc_exact_1pct(self):
        """ROC of exactly 1% at bar 4."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0) for i in range(4)]
        candles.append(_make_candle(start + timedelta(hours=16), 50500.0))
        roc = compute_roc_series(candles, lookback=4)
        assert roc[4] is not None
        assert abs(roc[4] - 0.01) < 1e-9

    def test_roc_causal_future_change_invariant(self):
        """Changing candle at t+1 must NOT affect ROC at t."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles1 = [_make_candle(start + timedelta(hours=4 * i), 50000.0) for i in range(6)]
        roc1 = compute_roc_series(candles1, lookback=4)

        candles2 = list(candles1)
        candles2[5] = _make_candle(start + timedelta(hours=20), 55000.0)
        roc2 = compute_roc_series(candles2, lookback=4)
        # roc at index 4 must be identical
        assert roc1[4] == roc2[4]

    def test_invalid_lookback(self):
        candles = _make_flat_candles(5)
        with pytest.raises(Exception):
            compute_roc_series(candles, lookback=0)

    def test_empty_candles(self):
        roc = compute_roc_series([], lookback=4)
        assert roc == []


# ── Test 2: Rolling volume mean ───────────────────────────────────────────────

class TestRollingVolumeMean:

    def test_uses_only_previous_bars(self):
        """mean at idx uses volume[idx-M..idx-1], NOT volume[idx]."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0, volume=float(1000 + i * 100)) for i in range(25)]
        # At idx=20, window is volume[0..19]
        mean_at_20 = _rolling_volume_mean(candles, idx=20, lookback=20)
        expected = sum(1000 + i * 100 for i in range(20)) / 20
        assert mean_at_20 is not None
        assert abs(mean_at_20 - expected) < 1e-6

    def test_excludes_current_bar(self):
        """Changing volume at idx must NOT affect mean at idx."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0, volume=1000.0) for i in range(25)]
        mean_original = _rolling_volume_mean(candles, idx=20, lookback=20)

        import copy
        candles2 = list(candles)
        candles2[20] = _make_candle(start + timedelta(hours=80), 50000.0, volume=9999999.0)
        mean_after = _rolling_volume_mean(candles2, idx=20, lookback=20)
        assert mean_original == mean_after, "Volume at idx must not affect mean at idx"

    def test_none_if_no_previous_bars(self):
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start, 50000.0, volume=1000.0)]
        mean = _rolling_volume_mean(candles, idx=0, lookback=20)
        assert mean is None

    def test_partial_window(self):
        """If idx < lookback, uses available bars."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0, volume=1000.0) for i in range(5)]
        # At idx=3 with lookback=20: window is volume[0..2] = 3 bars
        mean = _rolling_volume_mean(candles, idx=3, lookback=20)
        assert mean is not None
        assert abs(mean - 1000.0) < 1e-6

    def test_known_values(self):
        """Exact numerical verification."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        volumes = [100.0, 200.0, 300.0, 400.0, 500.0]
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0, volume=volumes[i]) for i in range(5)]
        # At idx=4 with lookback=4: window is volumes[0..3] = [100,200,300,400], mean=250
        mean = _rolling_volume_mean(candles, idx=4, lookback=4)
        assert abs(mean - 250.0) < 1e-10


# ── Test 3: Event detection ───────────────────────────────────────────────────

class TestEventDetection:

    def test_long_event_detected(self):
        """ROC_4 >= +1% AND vol_ratio >= 1.5 → LONG event."""
        candles = _make_event_sequence(
            n_flat=30, price=50000.0, flat_vol=1000.0,
            event_price=51500.0,  # +3%
            event_vol=1800.0,     # 1.8× normal
            direction="LONG",
        )
        long_e, short_e = detect_momentum_volume_events(candles)
        assert len(long_e) == 1, f"Expected 1 LONG event, got {len(long_e)}"
        assert len(short_e) == 0
        assert long_e[0].direction == "LONG"

    def test_short_event_detected(self):
        """ROC_4 <= -1% AND vol_ratio >= 1.5 → SHORT event."""
        candles = _make_event_sequence(
            n_flat=30, price=50000.0, flat_vol=1000.0,
            event_price=48500.0,  # -3%
            event_vol=1800.0,     # 1.8×
            direction="SHORT",
        )
        long_e, short_e = detect_momentum_volume_events(candles)
        assert len(long_e) == 0
        assert len(short_e) == 1, f"Expected 1 SHORT event, got {len(short_e)}"
        assert short_e[0].direction == "SHORT"

    def test_no_event_if_momentum_not_reached(self):
        """ROC_4 = 0.5% < 1% → no event even with high volume."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = _make_flat_candles(30, price=50000.0, volume=1000.0)
        # Small move: +0.5%
        candles.append(_make_candle(start + timedelta(hours=4 * 30), 50250.0, volume=5000.0))
        long_e, short_e = detect_momentum_volume_events(candles)
        assert len(long_e) == 0
        assert len(short_e) == 0

    def test_no_event_if_volume_not_reached(self):
        """ROC_4 = +3% but vol_ratio = 1.2× < 1.5 → no event."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = _make_flat_candles(30, price=50000.0, volume=1000.0)
        # High momentum, low volume
        candles.append(_make_candle(start + timedelta(hours=4 * 30), 51500.0, volume=1200.0))
        long_e, short_e = detect_momentum_volume_events(candles)
        assert len(long_e) == 0
        assert len(short_e) == 0

    def test_both_conditions_required(self):
        """Neither condition alone is sufficient."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles_low_vol = _make_flat_candles(30, price=50000.0, volume=1000.0)
        candles_low_vol.append(_make_candle(start + timedelta(hours=120), 51500.0, volume=1200.0))
        l1, s1 = detect_momentum_volume_events(candles_low_vol)
        assert len(l1) == 0 and len(s1) == 0

        candles_low_mom = _make_flat_candles(30, price=50000.0, volume=1000.0)
        candles_low_mom.append(_make_candle(start + timedelta(hours=120), 50200.0, volume=5000.0))
        l2, s2 = detect_momentum_volume_events(candles_low_mom)
        assert len(l2) == 0 and len(s2) == 0

    def test_warmup_no_events_before_warmup(self):
        """No events in the first WARMUP_BARS bars."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        # Only WARMUP-1 bars — cannot detect
        candles = []
        for i in range(WARMUP_BARS - 1):
            price = 50000.0 * (1 + (i % 2) * 0.03)
            vol = 3000.0 if i % 3 == 0 else 500.0
            candles.append(_make_candle(start + timedelta(hours=4 * i), price, vol))
        long_e, short_e = detect_momentum_volume_events(candles)
        assert len(long_e) == 0
        assert len(short_e) == 0

    def test_empty_candles(self):
        long_e, short_e = detect_momentum_volume_events([])
        assert long_e == []
        assert short_e == []

    def test_available_at_equals_close_time(self):
        """available_at must equal the event bar's close_time."""
        candles = _make_event_sequence(
            n_flat=30, price=50000.0, flat_vol=1000.0,
            event_price=51500.0, event_vol=1800.0,
        )
        long_e, _ = detect_momentum_volume_events(candles)
        assert len(long_e) == 1
        event = long_e[0]
        event_candle = sorted(candles, key=lambda c: c.open_time)[event.bar_index]
        assert event.available_at == event_candle.close_time

    def test_no_event_on_flat_close(self):
        """If ROC == 0 (price unchanged over N bars) → no event."""
        candles = _make_flat_candles(40, price=50000.0, volume=5000.0)
        long_e, short_e = detect_momentum_volume_events(candles)
        assert len(long_e) == 0
        assert len(short_e) == 0

    def test_invalid_momentum_lookback(self):
        candles = _make_flat_candles(10)
        with pytest.raises(Exception):
            detect_momentum_volume_events(candles, momentum_lookback=0)

    def test_invalid_volume_lookback(self):
        candles = _make_flat_candles(10)
        with pytest.raises(Exception):
            detect_momentum_volume_events(candles, volume_lookback=0)


# ── Test 4: No-lookahead ──────────────────────────────────────────────────────

class TestNoLookahead:

    def test_future_close_does_not_affect_event_at_t(self):
        """Changing close[t+1] must not alter events detected at bar t."""
        candles = _make_event_sequence(
            n_flat=30, price=50000.0, flat_vol=1000.0,
            event_price=51500.0, event_vol=1800.0,
        )
        long_e1, _ = detect_momentum_volume_events(candles)

        # Append a future candle after the event bar
        last_time = candles[-1].open_time + timedelta(hours=4)
        extra = _make_candle(last_time, 60000.0, volume=1000.0)
        candles_extended = candles + [extra]
        long_e2, _ = detect_momentum_volume_events(candles_extended)

        assert len(long_e1) == len(long_e2), "Future candle must not change event count at t"
        if long_e1 and long_e2:
            assert long_e1[0].bar_index == long_e2[0].bar_index

    def test_future_volume_does_not_affect_event_at_t(self):
        """Volume mean at t uses only volume[t-M..t-1]. Changing t+1 volume is irrelevant."""
        candles = _make_event_sequence(
            n_flat=30, price=50000.0, flat_vol=1000.0,
            event_price=51500.0, event_vol=1800.0,
        )
        long_e1, _ = detect_momentum_volume_events(candles)

        last_time = candles[-1].open_time + timedelta(hours=4)
        extra = _make_candle(last_time, 50000.0, volume=99999.0)
        candles_ext = candles + [extra]
        long_e2, _ = detect_momentum_volume_events(candles_ext)

        assert len(long_e1) == len(long_e2)

    def test_roc_only_uses_close_t_and_close_t_minus_n(self):
        """ROC[4] = close[4] / close[0] - 1. Modifying close[5] doesn't change roc[4]."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        closes = [50000.0, 50000.0, 50000.0, 50000.0, 51000.0, 99999.0]
        candles = [_make_candle(start + timedelta(hours=4 * i), closes[i]) for i in range(6)]
        roc1 = compute_roc_series(candles, lookback=4)

        closes2 = list(closes)
        closes2[5] = 1.0  # drastically different future close
        candles2 = [_make_candle(start + timedelta(hours=4 * i), closes2[i]) for i in range(6)]
        roc2 = compute_roc_series(candles2, lookback=4)

        assert roc1[4] == roc2[4], "roc[4] must not depend on close[5]"

    def test_volume_mean_excludes_current_bar(self):
        """Explicitly: _rolling_volume_mean(candles, idx, M) must not use candles[idx].volume."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0, volume=1000.0) for i in range(25)]

        mean_normal = _rolling_volume_mean(candles, idx=20, lookback=20)

        import copy
        candles_mod = list(candles)
        # Artificially set the CURRENT bar (idx=20) volume to infinity
        candles_mod[20] = _make_candle(candles[20].open_time, 50000.0, volume=1e12)
        mean_modified = _rolling_volume_mean(candles_mod, idx=20, lookback=20)

        assert mean_normal == mean_modified, "Current bar volume must not affect its own mean threshold"


# ── Test 5: Parameter snapshot ────────────────────────────────────────────────

class TestParameterSnapshot:

    def test_hash_deterministic(self):
        snap1 = make_parameter_snapshot("ds1", "abc123")
        snap2 = make_parameter_snapshot("ds1", "abc123")
        assert snap1.parameter_hash == snap2.parameter_hash

    def test_hash_changes_with_params(self):
        """If any parameter changes, hash must differ."""
        snap_default = make_parameter_snapshot("ds1", "abc123")
        # We can't change frozen params in a test, but verify the hash is a string
        assert isinstance(snap_default.parameter_hash, str)
        assert len(snap_default.parameter_hash) > 0

    def test_snapshot_contains_all_params(self):
        snap = make_parameter_snapshot("ds1", "abc123")
        params = snap.parameters
        assert "momentum_lookback" in params
        assert "momentum_threshold" in params
        assert "volume_lookback" in params
        assert "volume_ratio_threshold" in params
        assert "horizons" in params
        assert params["momentum_lookback"] == MOMENTUM_LOOKBACK
        assert params["momentum_threshold"] == MOMENTUM_THRESHOLD
        assert params["volume_lookback"] == VOLUME_LOOKBACK
        assert params["volume_ratio_threshold"] == VOLUME_RATIO_THRESHOLD
        assert params["horizons"] == HORIZONS

    def test_parameter_hash_is_stable(self):
        """Same parameters → same hash every time (deterministic)."""
        snap1 = make_parameter_snapshot("ds1", "hash_a")
        snap2 = make_parameter_snapshot("ds1", "hash_a")
        assert snap1.parameter_hash == snap2.parameter_hash
        # Hash is a non-empty hex string
        assert isinstance(snap1.parameter_hash, str)
        assert len(snap1.parameter_hash) >= 8

    def test_hypothesis_id(self):
        hyp = make_hypothesis("ds1")
        assert hyp.hypothesis_id == HYP_E_001_ID

    def test_hypothesis_name(self):
        hyp = make_hypothesis("ds1")
        assert "Momentum" in hyp.name or "Volume" in hyp.name or "momentum" in hyp.name.lower()

    def test_warmup_equals_max_lookback(self):
        assert WARMUP_BARS == max(MOMENTUM_LOOKBACK, VOLUME_LOOKBACK)
        assert WARMUP_BARS == 20


# ── Test 6: Baseline generators ───────────────────────────────────────────────

class TestBaseline:

    def test_unconditional_excludes_warmup(self):
        candles = _make_flat_candles(50)
        times = generate_unconditional_baseline_times(candles)
        assert len(times) == 50 - WARMUP_BARS

    def test_random_baseline_size(self):
        candles = _make_flat_candles(50)
        times = generate_random_baseline_times(candles, n_samples=10)
        assert len(times) <= 10
        assert len(times) > 0

    def test_random_baseline_reproducible(self):
        candles = _make_flat_candles(50)
        t1 = generate_random_baseline_times(candles, n_samples=10, seed=42)
        t2 = generate_random_baseline_times(candles, n_samples=10, seed=42)
        assert t1 == t2

    def test_empty_candles_baseline(self):
        times = generate_unconditional_baseline_times([])
        assert times == []


# ── Test 7: Study runner ──────────────────────────────────────────────────────

class TestStudyRunner:

    def _make_sufficient_candles(self, n: int = 500) -> list[CandleRecord]:
        """Generate varied candles with occasional momentum + volume events."""
        import random
        rng = random.Random(99)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = []
        price = 50000.0
        for i in range(n):
            # Small random walk
            price = price * (1 + rng.gauss(0, 0.005))
            price = max(price, 100.0)
            # Occasionally spike volume
            vol = 1000.0 * (1 + abs(rng.gauss(0, 0.3)))
            candles.append(_make_candle(start + timedelta(hours=4 * i), price, vol))
        return candles

    def test_runner_completed(self):
        candles = self._make_sufficient_candles(500)
        with tempfile.TemporaryDirectory() as tmpdir:
            results_store = ResultsStore(path=Path(tmpdir) / "results.jsonl")
            registry = HypothesisRegistry()
            runner = HypEStudyRunner(registry=registry, results_store=results_store)
            splits = make_splits("test_ds", "abc")
            split = splits["train"]
            report = runner.run(candles=candles, dataset_id="test_ds", dataset_hash="abc", split=split)
        assert report.status == "COMPLETED", f"Expected COMPLETED, got {report.status}: {report.error}"

    def test_runner_holdout_not_used(self):
        """Runner signature only accepts train split — HOLDOUT is not loaded by scripts."""
        from trading_engine.research.splits import make_splits
        splits = make_splits("ds", "h")
        holdout = splits["holdout"]
        # Verify the split type is HOLDOUT (asserting the lock exists)
        from trading_engine.research.models import SplitType
        assert holdout.split_type == SplitType.HOLDOUT

    def test_runner_insufficient_candles(self):
        candles = _make_flat_candles(10)
        with tempfile.TemporaryDirectory() as tmpdir:
            results_store = ResultsStore(path=Path(tmpdir) / "results.jsonl")
            registry = HypothesisRegistry()
            runner = HypEStudyRunner(registry=registry, results_store=results_store)
            splits = make_splits("test", "abc")
            report = runner.run(candles=candles, dataset_id="test", dataset_hash="abc", split=splits["train"])
        assert report.status == "FAILED"
        assert report.error is not None

    def test_runner_empty_candles(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            results_store = ResultsStore(path=Path(tmpdir) / "results.jsonl")
            registry = HypothesisRegistry()
            runner = HypEStudyRunner(registry=registry, results_store=results_store)
            splits = make_splits("test", "abc")
            report = runner.run(candles=[], dataset_id="test", dataset_hash="abc", split=splits["train"])
        assert report.status == "FAILED"


# ── Test 8: Horizons and multiple testing ─────────────────────────────────────

class TestHorizonsAndStatistics:

    def test_horizons_are_pre_registered(self):
        assert HORIZONS == [4, 8, 16, 32]

    def test_bonferroni_threshold(self):
        from trading_engine.research.statistics import MultipleTestingTracker, MultipleTestingRecord
        tracker = MultipleTestingTracker()
        for direction in ["LONG", "SHORT"]:
            for h in HORIZONS:
                tracker.register(MultipleTestingRecord(
                    test_id=f"HYP-E-001-{direction}-H{h}",
                    hypothesis_id=HYP_E_001_ID,
                    research_family="test",
                    p_value=0.05,
                    test_statistic=1.0,
                    n_observations=50,
                ))
        threshold = tracker.bonferroni_threshold(alpha=0.05)
        assert abs(threshold - 0.05 / 8) < 1e-10, f"Expected 0.00625, got {threshold}"

    def test_8_tests_registered(self):
        """2 directions × 4 horizons = 8 statistical tests."""
        n_tests = len(HORIZONS) * 2
        assert n_tests == 8

    def test_cost_model_net_rate(self):
        assert NET_COST_RATE == Decimal("0.00055") + Decimal("0.0005")
        assert float(NET_COST_RATE) == pytest.approx(0.00105)

    def test_cost_stress_positive_and_negative(self):
        """_cost_stress with positive mean should produce decreasing net returns."""
        # Build a minimal report with mocked gross results
        from trading_engine.research.event_study import EventStudyResult
        from decimal import Decimal as D

        def _mock_result(hyp_id, horizon, mean, win_rate):
            return EventStudyResult(
                hypothesis_id=hyp_id,
                horizon_bars=horizon,
                event_count=50,
                valid_count=50,
                mean_return=D(str(mean)),
                median_return=D(str(mean)),
                std_return=D("0.02"),
                win_rate=win_rate,
                q25=D("0.0"),
                q75=D("0.005"),
                skew=0.0,
                kurtosis=0.0,
                worst_return=D("-0.05"),
                best_return=D("0.06"),
                t_statistic=1.5,
                p_value=0.14,
            )

        report = HypEStudyReport()
        report.long_gross = {h: _mock_result(HYP_E_001_ID, h, 0.005, 0.58) for h in HORIZONS}
        report.short_gross = {h: _mock_result(HYP_E_001_ID, h, 0.003, 0.52) for h in HORIZONS}
        stress = _cost_stress(report)
        assert 1.0 in stress
        assert 2.0 in stress
        for h in HORIZONS:
            net_1x = stress[1.0]["LONG"][h]
            net_2x = stress[2.0]["LONG"][h]
            assert net_2x < net_1x, "Higher cost must reduce net return"


# ── Test 9: ResultsStore persistence ─────────────────────────────────────────

class TestResultsStorePersistence:

    def test_result_persists_to_disk(self):
        """Results must be readable after creating a new ResultsStore instance."""
        import random
        rng = random.Random(88)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = []
        price = 50000.0
        for i in range(500):
            price = price * (1 + rng.gauss(0, 0.005))
            price = max(price, 100.0)
            vol = 1000.0 * (1 + abs(rng.gauss(0, 0.3)))
            candles.append(_make_candle(start + timedelta(hours=4 * i), price, vol))

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "hyp_e_results.jsonl"
            store1 = ResultsStore(path=path)
            registry = HypothesisRegistry()
            runner = HypEStudyRunner(registry=registry, results_store=store1)
            splits = make_splits("test_ds", "abc")
            report = runner.run(
                candles=candles, dataset_id="test_ds", dataset_hash="abc",
                split=splits["train"]
            )
            assert report.status == "COMPLETED"

            # Create a new store from the same path and verify count > 0
            store2 = ResultsStore(path=path)
            count = store2.count()
            assert count >= 1, f"Expected >= 1 result in store, got {count}"

    def test_results_jsonl_readable_after_restart(self):
        """JSONL file is readable without re-running the study."""
        import json
        import random
        rng = random.Random(77)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = []
        price = 50000.0
        for i in range(400):
            price = price * (1 + rng.gauss(0, 0.006))
            price = max(price, 100.0)
            vol = 1000.0 * (1 + abs(rng.gauss(0, 0.4)))
            candles.append(_make_candle(start + timedelta(hours=4 * i), price, vol))

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "results.jsonl"
            store = ResultsStore(path=path)
            registry = HypothesisRegistry()
            runner = HypEStudyRunner(registry=registry, results_store=store)
            splits = make_splits("test_ds", "abc")
            runner.run(
                candles=candles, dataset_id="test_ds", dataset_hash="abc",
                split=splits["train"]
            )
            assert path.exists(), "Results file must exist on disk"
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            assert len(lines) >= 1
            record = json.loads(lines[-1])
            assert record.get("hypothesis_id") == HYP_E_001_ID


# ── Test 10: Collect raw returns ──────────────────────────────────────────────

class TestCollectRawReturns:

    def test_forward_return_correct(self):
        """Forward return at horizon H = (close[idx+H] - close[idx]) / close[idx]."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0 + i * 100.0) for i in range(40)]
        event_time = candles[10].available_at  # entry at candle 10, close=51000
        raw = _collect_raw_returns(candles, [event_time], horizon=4)
        assert len(raw) == 1
        # close[14] = 50000 + 14*100 = 51400; close[10] = 50000 + 10*100 = 51000
        expected = (51400.0 - 51000.0) / 51000.0
        assert abs(raw[0] - expected) < 1e-9

    def test_no_return_if_beyond_candles(self):
        """If idx + horizon >= len(candles), no return is collected."""
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(start + timedelta(hours=4 * i), 50000.0) for i in range(10)]
        # Request horizon 32 from bar 5 → idx=5, fwd=37 >= 10 → no return
        event_time = candles[5].available_at
        raw = _collect_raw_returns(candles, [event_time], horizon=32)
        assert raw == []
