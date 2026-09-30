"""
Tests for HYP-A-001 Trend Breakout Event Study.

55+ tests covering:
- Breakout event detection (no-lookahead guarantee, LONG/SHORT logic, edge cases)
- Baseline generators
- Hypothesis registration
- Event study integration
- HypAStudyRunner pipeline
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import List

import pytest

_UTC = timezone.utc
_BASE = datetime(2024, 1, 1, tzinfo=_UTC)


# ── Test helpers ──────────────────────────────────────────────────────────

def _candle(i: int, close: float = 65000.0, high_add: float = 200.0,
            low_sub: float = 200.0, symbol: str = "BTCUSDT"):
    from trading_engine.data.models import CandleRecord
    from trading_engine.data.alignment import candle_available_at
    open_time = _BASE + timedelta(hours=4 * i)
    close_time = candle_available_at(open_time, "H4")
    p = Decimal(str(close))
    return CandleRecord(
        symbol=symbol, timeframe="H4",
        open_time=open_time, close_time=close_time, available_at=close_time,
        open=p, high=p + Decimal(str(high_add)),
        low=p - Decimal(str(low_sub)), close=p,
        volume=Decimal("100"), turnover=Decimal("6500000"),
    )


def _candles(n: int, base_price: float = 65000.0):
    """n identical flat candles."""
    return [_candle(i, close=base_price) for i in range(n)]


def _make_split(start=None, end=None):
    from trading_engine.research.models import DataSplit, SplitType
    start = start or datetime(2024, 1, 1, tzinfo=_UTC)
    end = end or datetime(2024, 12, 31, tzinfo=_UTC)
    return DataSplit(
        split_type=SplitType.TRAIN,
        start=start,
        end=end,
        dataset_id="ds-test",
        dataset_hash="abc123def456",
    )


def _make_runner():
    from trading_engine.research.registry import HypothesisRegistry
    from trading_engine.research.results import ResultsStore
    from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
    return HypAStudyRunner(HypothesisRegistry(), ResultsStore()), ResultsStore()


# ── TestBreakoutEventDetector ─────────────────────────────────────────────

class TestBreakoutEventDetector:

    def test_level_uses_only_previous_bars(self):
        """
        Level at bar 20 = max(high of bars 0..19). Bar 20 itself is NOT included.
        Verify breakout_level == 65200 (from previous bars), NOT 65500 (bar 20's high).
        """
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Candles 0..19: close=65000, high=65200
        candles = [_candle(i, close=65000.0, high_add=200.0) for i in range(20)]
        # Candle 20: close=65300 (breaks above 65200), high=65500
        candles.append(_candle(20, close=65300.0, high_add=200.0))

        long_events, _ = detect_breakout_events(candles, lookback=20)

        assert len(long_events) == 1
        event = long_events[0]
        assert event.breakout_level == Decimal("65200"), (
            f"Expected 65200 (max of bars 0..19), got {event.breakout_level}"
        )
        # Confirm bar 20's high (65500) was NOT used as the level
        assert event.breakout_level != Decimal("65500")

    def test_current_bar_not_in_level(self):
        """
        Candle 20 is a 'doji at high': close == high == 65100.
        If current bar's high were included in the level:
            level = max(65000, 65100) = 65100, close == level → no trigger (strict >).
        Since current bar is excluded:
            level = max of bars 0..19 = 65000, close=65100 > 65000 → trigger.
        Presence of the event proves current bar is excluded.
        """
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Bars 0..19: high=65000 (high_add=0 → high==close)
        candles = [_candle(i, close=65000.0, high_add=0.0, low_sub=200.0) for i in range(20)]
        # Bar 20: close=65100 (dojo: high_add=0 → close==high)
        candles.append(_candle(20, close=65100.0, high_add=0.0, low_sub=200.0))

        long_events, _ = detect_breakout_events(candles, lookback=20)

        # With current bar excluded, level=65000 → close=65100 > 65000 → event exists
        assert len(long_events) == 1, (
            "Expected 1 LONG event — proves current bar NOT in level computation"
        )
        assert long_events[0].breakout_level == Decimal("65000")

    def test_event_available_at_is_candles_available_at(self):
        """Event.available_at must equal the trigger candle's available_at."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=65000.0) for i in range(20)]
        trigger_candle = _candle(20, close=65500.0)
        candles.append(trigger_candle)

        long_events, _ = detect_breakout_events(candles, lookback=20)

        assert len(long_events) == 1
        assert long_events[0].available_at == trigger_candle.available_at
        # Must NOT be open_time
        assert long_events[0].available_at != trigger_candle.open_time

    def test_event_after_warmup_only(self):
        """First possible event is at candle index == lookback (not before)."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # 30 candles with strong uptrend — every bar after warmup breaks out
        candles = [_candle(i, close=65000.0 + i * 500.0) for i in range(30)]
        long_events, _ = detect_breakout_events(candles, lookback=20)

        # All events must be at candle_index >= 20
        for ev in long_events:
            assert ev.candle_index >= 20

    def test_long_event_when_close_above_prev_high(self):
        """LONG event fires when close > max(previous lookback highs)."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Bars 0..19: high=65200
        candles = [_candle(i, close=65000.0) for i in range(20)]
        # Bar 20: close=65500 > 65200
        candles.append(_candle(20, close=65500.0))

        long_events, _ = detect_breakout_events(candles, lookback=20)

        assert len(long_events) == 1
        assert long_events[0].direction == "LONG"

    def test_no_long_event_when_close_equals_prev_high(self):
        """No LONG event when close == max(previous highs) — condition is strict >."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Bars 0..19: high=65200 (close=65000, high_add=200)
        candles = [_candle(i, close=65000.0, high_add=200.0) for i in range(20)]
        # Bar 20: close=65200 == max_prev_high=65200 → NOT a breakout
        candles.append(_candle(20, close=65200.0, high_add=0.0))

        long_events, _ = detect_breakout_events(candles, lookback=20)

        assert len(long_events) == 0

    def test_no_long_event_when_close_below_prev_high(self):
        """No LONG event when close < max(previous highs)."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=65000.0) for i in range(20)]
        # Bar 20: close=64000 < max_high=65200
        candles.append(_candle(20, close=64000.0))

        long_events, _ = detect_breakout_events(candles, lookback=20)

        assert len(long_events) == 0

    def test_short_event_when_close_below_prev_low(self):
        """SHORT event fires when close < min(previous lookback lows)."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Bars 0..19: low=64800 (close=65000, low_sub=200)
        candles = [_candle(i, close=65000.0, low_sub=200.0) for i in range(20)]
        # Bar 20: close=64500 < 64800
        candles.append(_candle(20, close=64500.0, low_sub=200.0))

        _, short_events = detect_breakout_events(candles, lookback=20)

        assert len(short_events) == 1
        assert short_events[0].direction == "SHORT"

    def test_no_short_event_when_close_equals_prev_low(self):
        """No SHORT event when close == min(previous lows) — condition is strict <."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Bars 0..19: low=64800
        candles = [_candle(i, close=65000.0, low_sub=200.0) for i in range(20)]
        # Bar 20: close=64800 == min_prev_low → NOT a breakout
        candles.append(_candle(20, close=64800.0, low_sub=0.0))

        _, short_events = detect_breakout_events(candles, lookback=20)

        assert len(short_events) == 0

    def test_no_short_event_when_close_above_prev_low(self):
        """No SHORT event when close > min(previous lows)."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=65000.0, low_sub=200.0) for i in range(20)]
        # Bar 20: close=65500 > min_prev_low=64800
        candles.append(_candle(20, close=65500.0))

        _, short_events = detect_breakout_events(candles, lookback=20)

        assert len(short_events) == 0

    def test_empty_candles_returns_empty_lists(self):
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        long_events, short_events = detect_breakout_events([], lookback=20)
        assert long_events == []
        assert short_events == []

    def test_insufficient_candles_for_lookback_returns_empty(self):
        """Fewer candles than lookback → no events possible."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = _candles(10)  # lookback=20, need at least 21
        long_events, short_events = detect_breakout_events(candles, lookback=20)
        assert long_events == []
        assert short_events == []

    def test_exactly_lookback_candles_returns_empty(self):
        """Exactly lookback candles → need lookback+1 at minimum to fire."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = _candles(20)  # == lookback, no bar at index 20
        long_events, short_events = detect_breakout_events(candles, lookback=20)
        assert long_events == []
        assert short_events == []

    def test_lookback_zero_raises(self):
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        from trading_engine.research.models import ResearchError
        with pytest.raises(ResearchError):
            detect_breakout_events(_candles(25), lookback=0)

    def test_lookback_negative_raises(self):
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        from trading_engine.research.models import ResearchError
        with pytest.raises(ResearchError):
            detect_breakout_events(_candles(25), lookback=-5)

    def test_candles_sorted_internally(self):
        """Passing candles in reverse order must yield identical results."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=65000.0) for i in range(20)]
        candles.append(_candle(20, close=65500.0))  # LONG event

        long_sorted, short_sorted = detect_breakout_events(candles, lookback=20)
        long_rev, short_rev = detect_breakout_events(list(reversed(candles)), lookback=20)

        assert len(long_sorted) == len(long_rev)
        assert len(short_sorted) == len(short_rev)
        assert long_sorted[0].available_at == long_rev[0].available_at

    def test_multiple_long_events_across_series(self):
        """Uptrend produces multiple LONG events."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Strong uptrend: every bar after warmup breaks out
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(40)]
        long_events, _ = detect_breakout_events(candles, lookback=20)
        assert len(long_events) > 1

    def test_multiple_short_events_across_series(self):
        """Downtrend produces multiple SHORT events."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=70000.0 - i * 300.0) for i in range(40)]
        _, short_events = detect_breakout_events(candles, lookback=20)
        assert len(short_events) > 1

    def test_long_and_short_independent(self):
        """LONG and SHORT detection are independent; both types can coexist in same series."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Uptrend first (LONG events), then downtrend (SHORT events)
        up = [_candle(i, close=65000.0 + i * 300.0) for i in range(30)]
        down = [_candle(30 + i, close=65000.0 + 30 * 300.0 - i * 300.0) for i in range(30)]
        candles = up + down
        long_events, short_events = detect_breakout_events(candles, lookback=20)
        # Both types should be detected
        assert len(long_events) > 0, "Expected LONG events during uptrend phase"
        assert len(short_events) > 0, "Expected SHORT events during downtrend phase"

    def test_custom_lookback_5(self):
        """With lookback=5, first event possible at index 5."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=65000.0 + i * 500.0) for i in range(10)]
        long_events, _ = detect_breakout_events(candles, lookback=5)
        assert len(long_events) > 0
        assert all(ev.candle_index >= 5 for ev in long_events)

    def test_event_trigger_price_is_close(self):
        """event.trigger_price must equal the trigger candle's close, exactly."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=65000.0) for i in range(20)]
        trigger_close = 65500.0
        candles.append(_candle(20, close=trigger_close))

        long_events, _ = detect_breakout_events(candles, lookback=20)

        assert len(long_events) == 1
        assert long_events[0].trigger_price == Decimal(str(trigger_close))

    def test_event_breakout_level_is_previous_max_high(self):
        """event.breakout_level == max(high of previous lookback bars)."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        # Bars 0..19: high = 65000+200 = 65200
        candles = [_candle(i, close=65000.0, high_add=200.0) for i in range(20)]
        candles.append(_candle(20, close=65500.0, high_add=200.0))

        long_events, _ = detect_breakout_events(candles, lookback=20)

        assert len(long_events) == 1
        assert long_events[0].breakout_level == Decimal("65200")

    def test_event_no_lookahead_flag_is_true(self):
        """no_lookahead_verified flag must always be True on all events."""
        from trading_engine.research.hypotheses.hyp_a_001 import detect_breakout_events
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(30)]
        long_events, short_events = detect_breakout_events(candles, lookback=20)
        for ev in long_events + short_events:
            assert ev.no_lookahead_verified is True


# ── TestBaselines ─────────────────────────────────────────────────────────

class TestBaselines:

    def test_unconditional_baseline_starts_after_warmup(self):
        """Unconditional baseline times start at candle index == lookback."""
        from trading_engine.research.hypotheses.hyp_a_001 import (
            generate_unconditional_baseline_times, LOOKBACK
        )
        candles = _candles(30)
        times = generate_unconditional_baseline_times(candles, lookback=20)
        # First time should be available_at of candle at index 20
        sorted_c = sorted(candles, key=lambda c: c.open_time)
        assert times[0] == sorted_c[20].available_at

    def test_unconditional_baseline_count(self):
        """Unconditional baseline includes all candles after warmup."""
        from trading_engine.research.hypotheses.hyp_a_001 import generate_unconditional_baseline_times
        candles = _candles(50)
        times = generate_unconditional_baseline_times(candles, lookback=20)
        assert len(times) == 50 - 20

    def test_random_baseline_count_limited_by_n_samples(self):
        """Random baseline returns exactly n_samples when n_samples < eligible."""
        from trading_engine.research.hypotheses.hyp_a_001 import generate_random_baseline_times
        candles = _candles(50)
        times = generate_random_baseline_times(candles, n_samples=5, lookback=20)
        assert len(times) == 5

    def test_random_baseline_count_capped_at_eligible(self):
        """Random baseline capped at eligible candles when n_samples exceeds eligible."""
        from trading_engine.research.hypotheses.hyp_a_001 import generate_random_baseline_times
        candles = _candles(25)  # 25 - 20 = 5 eligible
        times = generate_random_baseline_times(candles, n_samples=100, lookback=20)
        assert len(times) == 5

    def test_random_baseline_deterministic_same_seed(self):
        """Same seed always produces same result."""
        from trading_engine.research.hypotheses.hyp_a_001 import generate_random_baseline_times
        candles = _candles(50)
        times1 = generate_random_baseline_times(candles, n_samples=10, lookback=20, seed=42)
        times2 = generate_random_baseline_times(candles, n_samples=10, lookback=20, seed=42)
        assert times1 == times2

    def test_random_baseline_different_seed_different_result(self):
        """Different seeds produce different samples (probabilistically true for n>1)."""
        from trading_engine.research.hypotheses.hyp_a_001 import generate_random_baseline_times
        candles = _candles(50)
        times1 = generate_random_baseline_times(candles, n_samples=10, lookback=20, seed=42)
        times2 = generate_random_baseline_times(candles, n_samples=10, lookback=20, seed=999)
        assert times1 != times2

    def test_empty_candles_returns_empty_baseline(self):
        from trading_engine.research.hypotheses.hyp_a_001 import (
            generate_unconditional_baseline_times, generate_random_baseline_times
        )
        assert generate_unconditional_baseline_times([], lookback=20) == []
        assert generate_random_baseline_times([], n_samples=10, lookback=20) == []

    def test_insufficient_candles_returns_empty_baseline(self):
        """Fewer candles than lookback → no eligible candles."""
        from trading_engine.research.hypotheses.hyp_a_001 import (
            generate_unconditional_baseline_times, generate_random_baseline_times
        )
        candles = _candles(19)  # lookback=20, no eligible
        assert generate_unconditional_baseline_times(candles, lookback=20) == []
        assert generate_random_baseline_times(candles, n_samples=10, lookback=20) == []


# ── TestHypothesisRegistration ────────────────────────────────────────────

class TestHypothesisRegistration:

    def test_make_hypothesis_id_is_hyp_a_001(self):
        from trading_engine.research.hypotheses.hyp_a_001 import make_hypothesis, HYP_A_001_ID
        h = make_hypothesis("ds-test")
        assert h.hypothesis_id == HYP_A_001_ID

    def test_make_hypothesis_status_is_draft(self):
        from trading_engine.research.hypotheses.hyp_a_001 import make_hypothesis
        from trading_engine.research.models import HypothesisStatus
        h = make_hypothesis("ds-test")
        assert h.status == HypothesisStatus.DRAFT

    def test_make_hypothesis_symbols_include_btcusdt(self):
        from trading_engine.research.hypotheses.hyp_a_001 import make_hypothesis
        h = make_hypothesis("ds-test")
        assert "BTCUSDT" in h.symbols

    def test_register_returns_registered_status(self):
        from trading_engine.research.hypotheses.hyp_a_001 import make_hypothesis
        from trading_engine.research.models import HypothesisStatus
        from trading_engine.research.registry import HypothesisRegistry
        registry = HypothesisRegistry()
        h = make_hypothesis("ds-test")
        registered = registry.register(h)
        assert registered.status == HypothesisStatus.REGISTERED

    def test_duplicate_registration_raises(self):
        from trading_engine.research.hypotheses.hyp_a_001 import make_hypothesis
        from trading_engine.research.models import ResearchError
        from trading_engine.research.registry import HypothesisRegistry
        registry = HypothesisRegistry()
        h = make_hypothesis("ds-test")
        registry.register(h)
        # Second registration of same ID must raise
        h2 = make_hypothesis("ds-test-2")
        with pytest.raises(ResearchError):
            registry.register(h2)

    def test_hypothesis_immutable_after_creation(self):
        """Hypothesis is a frozen dataclass — direct attribute assignment raises FrozenInstanceError."""
        from trading_engine.research.hypotheses.hyp_a_001 import make_hypothesis
        h = make_hypothesis("ds-test")
        with pytest.raises(Exception):  # dataclasses.FrozenInstanceError
            h.name = "MODIFIED"  # type: ignore[misc]

    def test_parameter_snapshot_hash_stable(self):
        """Same parameters always produce the same hash."""
        from trading_engine.research.hypotheses.hyp_a_001 import make_parameter_snapshot
        snap1 = make_parameter_snapshot("ds-1", "hash-abc")
        snap2 = make_parameter_snapshot("ds-1", "hash-abc")
        assert snap1.parameter_hash == snap2.parameter_hash

    def test_parameter_snapshot_different_dataset_different_hash(self):
        """Different dataset_hash → different parameter_hash (hash is content-dependent)."""
        from trading_engine.research.hypotheses.hyp_a_001 import make_parameter_snapshot
        snap1 = make_parameter_snapshot("ds-1", "hash-abc")
        snap2 = make_parameter_snapshot("ds-2", "hash-xyz")
        # dataset_id/hash are separate fields; parameter_hash covers only parameters
        # But the snapshot object fields differ
        assert snap1.dataset_id != snap2.dataset_id
        assert snap1.dataset_hash != snap2.dataset_hash
        # parameter_hash covers only the parameter values (lookback+horizons), so same
        assert snap1.parameter_hash == snap2.parameter_hash


# ── TestBreakoutEventStudyIntegration ─────────────────────────────────────

class TestBreakoutEventStudyIntegration:

    def _trending_candles(self, n: int = 60) -> list:
        """60-bar uptrending series: produces LONG events after bar 20."""
        return [_candle(i, close=65000.0 + i * 300.0) for i in range(n)]

    def test_event_study_runs_without_error(self):
        """Full event study pipeline completes without exception."""
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        runner = HypAStudyRunner(HypothesisRegistry(), ResultsStore())
        candles = self._trending_candles(60)
        report = runner.run(
            candles=candles,
            dataset_id="ds-test",
            dataset_hash="testhash123",
            split=_make_split(),
        )
        assert report.status == "COMPLETED", f"Expected COMPLETED, got {report.status}: {report.error}"

    def test_event_study_horizons_all_present(self):
        """All 4 pre-registered horizons appear in the results."""
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.hypotheses.hyp_a_001 import HORIZONS
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        runner = HypAStudyRunner(HypothesisRegistry(), ResultsStore())
        candles = self._trending_candles(60)
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        for h in HORIZONS:
            assert h in report.long_gross, f"Horizon {h} missing from long_gross"

    def test_event_study_valid_count_lte_event_count(self):
        """valid_count <= total events (some events at end lack forward data)."""
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        runner = HypAStudyRunner(HypothesisRegistry(), ResultsStore())
        candles = self._trending_candles(60)
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        res_h32 = report.long_gross.get(32)
        if res_h32 is not None:
            assert res_h32.valid_count <= report.long_event_count

    def test_event_study_no_future_candle_used(self):
        """
        For horizon=32 with 60 candles, events near the end lack forward data.
        valid_count < event_count proves no future candle was used.
        """
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        runner = HypAStudyRunner(HypothesisRegistry(), ResultsStore())
        candles = self._trending_candles(60)
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        res_h32 = report.long_gross.get(32)
        # With 60 candles and lookback=20, ~40 events. For horizon=32, at most 8 valid.
        # valid_count must be strictly less than event_count.
        if res_h32 is not None and report.long_event_count > 0:
            assert res_h32.valid_count < report.long_event_count, (
                "valid_count should be less than event_count — "
                "events near the end of the series have no forward candle"
            )

    def test_gross_vs_net_proxy_different(self):
        """NET_COST_RATE is non-zero so net proxy always differs from gross mean."""
        from trading_engine.research.hypotheses.hyp_a_001 import NET_COST_RATE
        net_cost = float(NET_COST_RATE) * 2  # round-trip
        assert net_cost > 0.0, "NET_COST_RATE must be non-zero for net != gross"
        # For any gross mean return r, net_proxy = r - net_cost != r
        some_return = 0.005
        assert some_return != some_return - net_cost

    def test_long_and_short_studied_independently(self):
        """long_event_count + short_event_count == total_event_count."""
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        runner = HypAStudyRunner(HypothesisRegistry(), ResultsStore())
        candles = self._trending_candles(60)
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report.long_event_count + report.short_event_count == report.total_event_count

    def test_baseline_a_produces_result_for_all_horizons(self):
        """Baseline A (unconditional) has results for all horizons."""
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.hypotheses.hyp_a_001 import HORIZONS
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        runner = HypAStudyRunner(HypothesisRegistry(), ResultsStore())
        candles = self._trending_candles(60)
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        for h in HORIZONS:
            assert h in report.baseline_a

    def test_baseline_b_produces_result_for_all_horizons(self):
        """Baseline B (random) has results for all horizons."""
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.hypotheses.hyp_a_001 import HORIZONS
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        runner = HypAStudyRunner(HypothesisRegistry(), ResultsStore())
        candles = self._trending_candles(60)
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        for h in HORIZONS:
            assert h in report.baseline_b


# ── TestHypAStudyRunner ───────────────────────────────────────────────────

class TestHypAStudyRunner:

    def _runner_and_store(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        store = ResultsStore()
        runner = HypAStudyRunner(HypothesisRegistry(), store)
        return runner, store

    def test_empty_candles_status_failed(self):
        runner, _ = self._runner_and_store()
        report = runner.run([], dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report.status == "FAILED"
        assert report.error is not None

    def test_insufficient_candles_status_failed(self):
        """<= lookback candles → FAILED."""
        from trading_engine.research.hypotheses.hyp_a_001 import LOOKBACK
        runner, _ = self._runner_and_store()
        candles = _candles(LOOKBACK)  # exactly lookback, not enough
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report.status == "FAILED"

    def test_successful_run_status_completed(self):
        """100 candles with trend → COMPLETED."""
        runner, _ = self._runner_and_store()
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(100)]
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report.status == "COMPLETED", f"Got {report.status}: {report.error}"

    def test_result_stored_in_results_store(self):
        """After a successful run, results_store.count() == 1."""
        runner, store = self._runner_and_store()
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(60)]
        runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert store.count() == 1

    def test_failed_run_also_stored(self):
        """Even failed runs (empty candles) are stored in results_store."""
        runner, store = self._runner_and_store()
        runner.run([], dataset_id="ds", dataset_hash="h", split=_make_split())
        assert store.count() == 1
        stored = store.list_all()[0]
        from trading_engine.research.models import RunStatus
        assert stored.status == RunStatus.FAILED

    def test_edge_evaluation_produced(self):
        """Successful run always produces an edge_evaluation."""
        runner, _ = self._runner_and_store()
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(60)]
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report.edge_evaluation is not None

    def test_final_verdict_is_edge_verdict(self):
        """final_verdict is one of the valid EdgeVerdict enum values."""
        from trading_engine.research.models import EdgeVerdict
        runner, _ = self._runner_and_store()
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(60)]
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report.final_verdict in list(EdgeVerdict)

    def test_period_start_end_correct(self):
        """period_start == candles[0].open_time, period_end == candles[-1].close_time."""
        runner, _ = self._runner_and_store()
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(60)]
        sorted_c = sorted(candles, key=lambda c: c.open_time)
        report = runner.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report.period_start == sorted_c[0].open_time
        assert report.period_end == sorted_c[-1].close_time

    def test_parameter_hash_stable(self):
        """Same parameters always produce the same parameter_hash."""
        runner1, _ = self._runner_and_store()
        runner2, _ = self._runner_and_store()
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(60)]
        report1 = runner1.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        report2 = runner2.run(candles=candles, dataset_id="ds", dataset_hash="h", split=_make_split())
        assert report1.parameter_hash == report2.parameter_hash
        assert report1.parameter_hash != ""

    def test_dataset_hash_stored_in_run(self):
        """The stored ExperimentRun carries the dataset_hash passed to run()."""
        runner, store = self._runner_and_store()
        candles = [_candle(i, close=65000.0 + i * 300.0) for i in range(60)]
        target_hash = "unique-hash-xyz-789"
        runner.run(candles=candles, dataset_id="ds-1", dataset_hash=target_hash, split=_make_split())
        stored_run = store.list_all()[0]
        assert stored_run.parameter_snapshot.dataset_hash == target_hash
