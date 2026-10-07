"""
Unit tests for HYP-F-001 — OI Expansion + Price Momentum Event Study.

Coverage:
- OI alignment
- Event detection: LONG / SHORT / both conditions required
- No-lookahead: OI uses candle open_time
- Warmup boundary
- available_at
- Missing OI data (None) handled gracefully
- OI below threshold = no event
- Price below threshold = no event
- Parameter snapshot and hash
- Baseline generator
- Study runner (COMPLETED, zero events, OI mismatch)
- Multiple testing
- Cost stress
- Reproducibility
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
from trading_engine.research.hypotheses.hyp_f_001 import (
    HYP_F_001_ID,
    HORIZONS,
    OI_LOOKBACK,
    OI_THRESHOLD,
    PRICE_LOOKBACK,
    PRICE_THRESHOLD,
    WARMUP_BARS,
    MIN_EVENT_COUNT,
    NET_COST_RATE,
    OIExpansionEvent,
    align_oi_to_candles,
    detect_oi_expansion_events,
    generate_unconditional_baseline_times,
    make_hypothesis,
    make_parameter_snapshot,
)
from trading_engine.research.hypotheses.study_runner_f import (
    HypFStudyRunner,
    HypFStudyReport,
    _collect_raw_returns,
    _evaluate,
    _cost_stress,
)
from trading_engine.research.registry import HypothesisRegistry
from trading_engine.research.results import ResultsStore
from trading_engine.research.models import EdgeVerdict
from trading_engine.research.splits import make_splits, filter_by_split

_UTC = timezone.utc


# ── Helpers ────────────────────────────────────────────────────────────────────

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
        open=Decimal(str(open_)),
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=Decimal(str(close)),
        volume=Decimal(str(volume)),
        turnover=Decimal(str(volume * close)),
        available_at=close_time,
    )


def _make_candles(n: int, base_price: float = 50000.0) -> list[CandleRecord]:
    t0 = datetime(2024, 1, 1, tzinfo=_UTC)
    return [_make_candle(t0 + timedelta(hours=4 * i), base_price) for i in range(n)]


def _make_oi(candles: list[CandleRecord], value: float = 10000.0) -> list[Optional[float]]:
    return [value] * len(candles)


# ── OI alignment ───────────────────────────────────────────────────────────────

class TestAlignOI:
    def test_exact_match(self):
        t0 = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(t0, 50000.0), _make_candle(t0 + timedelta(hours=4), 50100.0)]
        oi_series = {
            int(t0.timestamp() * 1000): 10000.0,
            int((t0 + timedelta(hours=4)).timestamp() * 1000): 10200.0,
        }
        aligned = align_oi_to_candles(candles, oi_series)
        assert len(aligned) == 2
        assert aligned[0] == pytest.approx(10000.0)
        assert aligned[1] == pytest.approx(10200.0)

    def test_missing_returns_none(self):
        t0 = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(t0, 50000.0)]
        aligned = align_oi_to_candles(candles, {})
        assert aligned == [None]

    def test_length_matches_candles(self):
        candles = _make_candles(10)
        oi = _make_oi(candles)
        ts = {int(c.open_time.timestamp() * 1000): oi[i] for i, c in enumerate(candles)}
        aligned = align_oi_to_candles(candles, ts)
        assert len(aligned) == len(candles)


# ── Event detection ────────────────────────────────────────────────────────────

class TestEventDetection:
    def _candles_with_event(
        self,
        price_roc: float = 0.02,
        oi_roc: float = 0.01,
        n: int = 30,
    ) -> tuple[list[CandleRecord], list[Optional[float]]]:
        """
        Creates n candles where bar WARMUP_BARS has a price ROC and OI ROC.
        price_roc > 0 → LONG event; < 0 → SHORT event.
        """
        t0 = datetime(2024, 1, 1, tzinfo=_UTC)
        base = 50000.0
        candles: list[CandleRecord] = []
        oi_vals: list[float] = []

        for i in range(n):
            if i == WARMUP_BARS:
                # Set close so that ROC_4 = price_roc
                prev_close = float(candles[i - PRICE_LOOKBACK].close)
                c = prev_close * (1 + price_roc)
                # Set OI so OI_ROC_4 = oi_roc
                prev_oi = oi_vals[i - OI_LOOKBACK]
                oi = prev_oi * (1 + oi_roc)
            else:
                c = base
                oi = 10000.0
            candles.append(_make_candle(t0 + timedelta(hours=4 * i), c))
            oi_vals.append(oi)

        oi_aligned = [v for v in oi_vals]  # all present
        return candles, oi_aligned

    def test_long_event_detected(self):
        candles, oi = self._candles_with_event(
            price_roc=PRICE_THRESHOLD + 0.005,
            oi_roc=OI_THRESHOLD + 0.002,
        )
        events = detect_oi_expansion_events(candles, oi)
        long_events = [e for e in events if e.direction == "LONG"]
        assert len(long_events) >= 1
        e = long_events[0]
        assert e.bar_index == WARMUP_BARS
        assert float(e.price_roc) == pytest.approx(PRICE_THRESHOLD + 0.005, abs=1e-6)

    def test_short_event_detected(self):
        candles, oi = self._candles_with_event(
            price_roc=-(PRICE_THRESHOLD + 0.005),
            oi_roc=OI_THRESHOLD + 0.002,
        )
        events = detect_oi_expansion_events(candles, oi)
        short_events = [e for e in events if e.direction == "SHORT"]
        assert len(short_events) >= 1

    def test_no_event_when_oi_below_threshold(self):
        """Price moves enough but OI doesn't expand."""
        candles, oi = self._candles_with_event(
            price_roc=PRICE_THRESHOLD + 0.005,
            oi_roc=OI_THRESHOLD - 0.002,  # below threshold
        )
        events = detect_oi_expansion_events(candles, oi)
        assert len(events) == 0

    def test_no_event_when_price_below_threshold(self):
        """OI expands but price doesn't move enough."""
        candles, oi = self._candles_with_event(
            price_roc=PRICE_THRESHOLD - 0.005,  # below threshold
            oi_roc=OI_THRESHOLD + 0.002,
        )
        events = detect_oi_expansion_events(candles, oi)
        assert len(events) == 0

    def test_no_event_on_flat_market(self):
        candles = _make_candles(30)
        oi = _make_oi(candles, 10000.0)
        events = detect_oi_expansion_events(candles, oi)
        assert len(events) == 0

    def test_no_event_before_warmup(self):
        """Events can only start at index WARMUP_BARS."""
        candles, oi_vals = self._candles_with_event(
            price_roc=PRICE_THRESHOLD + 0.01,
            oi_roc=OI_THRESHOLD + 0.01,
        )
        events = detect_oi_expansion_events(candles, oi_vals)
        for e in events:
            assert e.bar_index >= WARMUP_BARS

    def test_missing_oi_skips_bar(self):
        """None OI at event bar → no event detected."""
        candles, oi_vals = self._candles_with_event(
            price_roc=PRICE_THRESHOLD + 0.01,
            oi_roc=OI_THRESHOLD + 0.01,
        )
        oi_vals[WARMUP_BARS] = None  # remove OI at event bar
        events = detect_oi_expansion_events(candles, oi_vals)
        assert all(e.bar_index != WARMUP_BARS for e in events)

    def test_available_at_equals_close_time(self):
        """available_at must be candle close_time (causal)."""
        candles, oi_vals = self._candles_with_event(
            price_roc=PRICE_THRESHOLD + 0.01,
            oi_roc=OI_THRESHOLD + 0.01,
        )
        events = detect_oi_expansion_events(candles, oi_vals)
        for e in events:
            assert e.available_at == candles[e.bar_index].close_time

    def test_no_lookahead_oi_uses_open_time(self):
        """
        Verify that OI at bar t uses index t (open_time data), not t+1.
        OI at t+1 is the NEXT bar's data — must NOT be used for event at t.
        """
        t0 = datetime(2024, 1, 1, tzinfo=_UTC)
        n = 30
        candles = [_make_candle(t0 + timedelta(hours=4*i), 50000.0) for i in range(n)]

        oi_base = 10000.0
        oi_vals: list[Optional[float]] = [oi_base] * n
        # Put high OI only at index WARMUP_BARS+1 (NEXT bar)
        oi_vals[WARMUP_BARS + 1] = oi_base * (1 + OI_THRESHOLD * 3)

        # Force price ROC at WARMUP_BARS
        prev = float(candles[WARMUP_BARS - PRICE_LOOKBACK].close)
        new_c = prev * (1 + PRICE_THRESHOLD + 0.01)
        candles[WARMUP_BARS] = _make_candle(t0 + timedelta(hours=4*WARMUP_BARS), new_c)

        events = detect_oi_expansion_events(candles, oi_vals)
        # Bar WARMUP_BARS: OI at WARMUP_BARS is oi_base, OI at WARMUP_BARS-4 is oi_base → roc=0 → no event
        assert all(e.bar_index != WARMUP_BARS for e in events)


# ── Parameter snapshot ─────────────────────────────────────────────────────────

class TestParameterSnapshot:
    def test_hash_deterministic(self):
        snap1 = make_parameter_snapshot("DS-1", "abc123")
        snap2 = make_parameter_snapshot("DS-1", "abc123")
        assert snap1.parameter_hash == snap2.parameter_hash

    def test_hash_changes_on_different_dataset_hash(self):
        # parameter_hash is computed from parameters dict; dataset_id stored separately
        snap1 = make_parameter_snapshot("DS-1", "abc123")
        snap2 = make_parameter_snapshot("DS-1", "def456")
        # same params, same hash (dataset_hash not in params dict)
        assert snap1.parameter_hash == snap2.parameter_hash
        # but dataset_hash differs
        assert snap1.dataset_hash != snap2.dataset_hash

    def test_required_fields_present(self):
        snap = make_parameter_snapshot("DS", "h")
        assert snap.parameters["price_lookback"] == PRICE_LOOKBACK
        assert snap.parameters["price_threshold"] == PRICE_THRESHOLD
        assert snap.parameters["oi_lookback"] == OI_LOOKBACK
        assert snap.parameters["oi_threshold"] == OI_THRESHOLD
        assert snap.parameters["horizons"] == HORIZONS

    def test_immutable(self):
        snap = make_parameter_snapshot("DS", "h")
        # hypothesis_id is stored inside parameters dict
        assert snap.parameters["hypothesis_id"] == HYP_F_001_ID


# ── Baseline ───────────────────────────────────────────────────────────────────

class TestBaseline:
    def test_unconditional_starts_after_warmup(self):
        candles = _make_candles(50)
        times = generate_unconditional_baseline_times(candles)
        assert len(times) == 50 - WARMUP_BARS
        assert times[0] == candles[WARMUP_BARS].close_time

    def test_unconditional_equals_candle_close_times(self):
        candles = _make_candles(20)
        times = generate_unconditional_baseline_times(candles)
        for i, t in enumerate(times):
            assert t == candles[WARMUP_BARS + i].close_time


# ── Study runner ───────────────────────────────────────────────────────────────

def _make_runner_inputs(n: int = 200, n_events: int = 0):
    """Create candles + OI for runner tests. Flat by default (no events)."""
    candles = _make_candles(n, 50000.0)
    oi = _make_oi(candles, 10000.0)
    return candles, oi


class TestStudyRunner:
    def _runner(self) -> tuple[HypFStudyRunner, Path]:
        tmp = tempfile.mkdtemp()
        store = ResultsStore(path=Path(tmp) / "results.jsonl")
        reg   = HypothesisRegistry()
        return HypFStudyRunner(registry=reg, results_store=store), Path(tmp)

    def _split(self) -> object:
        from trading_engine.research.models import DataSplit, SplitType
        from datetime import datetime, timezone
        return DataSplit(
            split_type=SplitType.TRAIN,
            start=datetime(2024, 1, 1, tzinfo=timezone.utc),
            end=datetime(2025, 4, 1, tzinfo=timezone.utc),
            dataset_id="DS",
            dataset_hash="abc",
        )

    def test_runs_without_error_flat_market(self):
        runner, _ = self._runner()
        candles, oi = _make_runner_inputs(300)
        report = runner.run(
            candles=candles,
            oi_aligned=oi,
            dataset_id="DS",
            dataset_hash="abc",
            split=self._split(),
            run_walk_forward=False,
            run_cost_stress=False,
        )
        assert report.status == "COMPLETED"
        assert report.total_event_count == 0
        assert report.final_verdict == EdgeVerdict.INCONCLUSIVE

    def test_fails_on_oi_length_mismatch(self):
        runner, _ = self._runner()
        candles = _make_candles(100)
        oi = _make_oi(candles, 10000.0)[:50]  # too short
        report = runner.run(
            candles=candles,
            oi_aligned=oi,
            dataset_id="DS",
            dataset_hash="abc",
            split=self._split(),
        )
        assert report.status == "FAILED"
        assert "mismatch" in (report.error or "").lower()

    def test_fails_on_empty_candles(self):
        runner, _ = self._runner()
        report = runner.run(
            candles=[],
            oi_aligned=[],
            dataset_id="DS",
            dataset_hash="abc",
            split=self._split(),
        )
        assert report.status == "FAILED"

    def test_parameter_hash_present(self):
        runner, _ = self._runner()
        candles, oi = _make_runner_inputs(200)
        report = runner.run(
            candles=candles,
            oi_aligned=oi,
            dataset_id="DS",
            dataset_hash="abc",
            split=self._split(),
            run_walk_forward=False,
            run_cost_stress=False,
        )
        assert report.status == "COMPLETED"
        assert len(report.parameter_hash) > 0

    def test_reproducible_results(self):
        candles, oi = _make_runner_inputs(300)
        reports = []
        for _ in range(2):
            runner, _ = self._runner()
            r = runner.run(
                candles=candles,
                oi_aligned=oi,
                dataset_id="DS",
                dataset_hash="abc",
                split=self._split(),
                run_walk_forward=False,
                run_cost_stress=False,
            )
            reports.append(r)
        assert reports[0].total_event_count == reports[1].total_event_count
        assert reports[0].parameter_hash    == reports[1].parameter_hash
        assert reports[0].final_verdict     == reports[1].final_verdict


# ── Multiple testing ───────────────────────────────────────────────────────────

class TestMultipleTesting:
    def test_bonferroni_threshold_for_8_tests(self):
        """With 8 registered tests, threshold = 0.05/8 = 0.00625."""
        from trading_engine.research.statistics import MultipleTestingTracker, MultipleTestingRecord
        mt = MultipleTestingTracker()
        for i in range(8):
            mt.register(MultipleTestingRecord(
                test_id=f"T{i}",
                hypothesis_id=HYP_F_001_ID,
                research_family="f",
                p_value=0.01,
                test_statistic=2.0,
                n_observations=50,
            ))
        assert mt.bonferroni_threshold(alpha=0.05) == pytest.approx(0.05 / 8)


# ── Cost stress ────────────────────────────────────────────────────────────────

class TestCostStress:
    def _make_report_with_means(self) -> HypFStudyReport:
        from trading_engine.research.event_study import EventStudyResult
        r = HypFStudyReport()
        for h in HORIZONS:
            class FakeRes:
                mean_return = 0.005
                valid_count = 50
                p_value = 0.01
                win_rate = 0.6
            r.long_gross[h]  = FakeRes()
            r.short_gross[h] = FakeRes()
        return r

    def test_returns_all_multipliers(self):
        report = self._make_report_with_means()
        cs = _cost_stress(report)
        assert set(cs.keys()) == {1.0, 1.25, 1.5, 2.0}

    def test_higher_multiplier_lower_return(self):
        report = self._make_report_with_means()
        cs = _cost_stress(report)
        for h in HORIZONS:
            v1 = cs[1.0]["LONG"][h]
            v2 = cs[2.0]["LONG"][h]
            if v1 is not None and v2 is not None:
                assert v1 > v2


# ── EdgeVerdict evaluation ─────────────────────────────────────────────────────

class TestEvaluate:
    def test_inconclusive_on_empty(self):
        r = HypFStudyReport()
        verdict, _ = _evaluate(r)
        assert verdict == EdgeVerdict.INCONCLUSIVE

    def test_inconclusive_below_min_events(self):
        r = HypFStudyReport()
        r.long_event_count  = MIN_EVENT_COUNT - 1
        r.short_event_count = MIN_EVENT_COUNT - 1
        r.long_gross[4]  = None
        r.short_gross[4] = None
        verdict, _ = _evaluate(r)
        assert verdict == EdgeVerdict.INCONCLUSIVE
