"""
HYP-F-001 full event study pipeline.

Runs:
1.  Event detection (OI expansion >= 0.3% AND price ROC >= ±1.5%)
2.  Gross event study (horizons 4, 8, 16, 32)
3.  Baseline A (unconditional)
4.  Bootstrap CIs
5.  Multiple-testing correction (Bonferroni + Holm)
6.  Net proxy (cost-adjusted)
7.  Walk-forward (event study per window)
8.  Cost robustness (1x, 1.25x, 1.5x, 2x)
9.  Edge evaluation
10. Stores all results in ResultsStore
"""
from __future__ import annotations
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from trading_engine.research.event_study import EventStudyEngine
from trading_engine.research.holdout import HoldoutLock
from trading_engine.research.models import (
    DataSplit, EdgeEvaluation, EdgeVerdict, ExperimentRun,
    RunStatus, SplitType, _compute_hash,
)
from trading_engine.research.registry import HypothesisRegistry
from trading_engine.research.results import ResultsStore
from trading_engine.research.statistics import (
    StatisticsEngine, MultipleTestingTracker, MultipleTestingRecord,
)
from trading_engine.research.validation import EdgeEvaluator
from trading_engine.data.models import CandleRecord

from .hyp_f_001 import (
    HYP_F_001_ID, HORIZONS, NET_COST_RATE, CODE_VERSION,
    WARMUP_BARS, MIN_EVENT_COUNT,
    OIExpansionEvent,
    detect_oi_expansion_events,
    generate_unconditional_baseline_times,
    make_parameter_snapshot,
)


# ── Walk-forward containers ───────────────────────────────────────────────────

@dataclass(frozen=True)
class HypFWalkForwardWindow:
    window_id: str
    test_start: datetime
    test_end: datetime
    test_candle_count: int
    long_event_count: int
    short_event_count: int
    long_mean_returns: dict
    short_mean_returns: dict
    status: str
    error: Optional[str]


@dataclass(frozen=True)
class HypFWalkForwardResult:
    hypothesis_id: str
    total_windows: int
    completed_windows: int
    skipped_windows: int
    failed_windows: int
    windows: tuple


# ── Main report ───────────────────────────────────────────────────────────────

@dataclass
class HypFStudyReport:
    hypothesis_id: str = HYP_F_001_ID
    dataset_id: str = ""
    dataset_hash: str = ""
    code_version: str = ""
    parameter_hash: str = ""
    symbols: tuple = ()
    timeframe: str = ""
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None
    oi_coverage_pct: float = 0.0       # % candles with OI data

    long_event_count: int = 0
    short_event_count: int = 0
    total_event_count: int = 0

    long_gross: dict = field(default_factory=dict)
    short_gross: dict = field(default_factory=dict)
    all_gross: dict = field(default_factory=dict)
    baseline_a: dict = field(default_factory=dict)

    bootstrap_cis: dict = field(default_factory=dict)
    walk_forward_result: Optional[HypFWalkForwardResult] = None
    cost_stress_summary: dict = field(default_factory=dict)

    multiple_testing_tracker: Optional[MultipleTestingTracker] = None
    bonferroni_threshold: Optional[float] = None
    holm_results: Optional[list] = None

    edge_evaluation: Optional[EdgeEvaluation] = None
    final_verdict: Optional[EdgeVerdict] = None

    status: str = "PENDING"
    error: Optional[str] = None


# ── Runner ────────────────────────────────────────────────────────────────────

class HypFStudyRunner:
    """Runs the full HYP-F-001 event study pipeline."""

    def __init__(
        self,
        registry: HypothesisRegistry,
        results_store: ResultsStore,
    ):
        self._registry = registry
        self._results = results_store
        self._stats = StatisticsEngine(seed=42)

    def run(
        self,
        candles: list[CandleRecord],
        oi_aligned: list[Optional[float]],
        dataset_id: str,
        dataset_hash: str,
        split: DataSplit,
        run_walk_forward: bool = True,
        run_cost_stress: bool = True,
        wf_train_bars: int = 300,
        wf_test_bars: int = 100,
    ) -> HypFStudyReport:
        report = HypFStudyReport(
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
            code_version=CODE_VERSION,
            symbols=("BTCUSDT",),
            timeframe="H4",
        )

        if not candles:
            report.status = "FAILED"
            report.error = "No candles provided"
            self._store(report, dataset_id, dataset_hash, split)
            return report

        sorted_candles = sorted(candles, key=lambda c: c.open_time)
        if len(oi_aligned) != len(sorted_candles):
            report.status = "FAILED"
            report.error = (
                f"OI alignment mismatch: {len(oi_aligned)} OI vs "
                f"{len(sorted_candles)} candles"
            )
            self._store(report, dataset_id, dataset_hash, split)
            return report

        report.period_start = sorted_candles[0].open_time
        report.period_end   = sorted_candles[-1].close_time

        oi_present = sum(1 for v in oi_aligned if v is not None)
        report.oi_coverage_pct = 100.0 * oi_present / max(len(oi_aligned), 1)

        min_candles = WARMUP_BARS + max(HORIZONS) + 5
        if len(sorted_candles) < min_candles:
            report.status = "FAILED"
            report.error = (
                f"Insufficient candles: {len(sorted_candles)} "
                f"(need >= {min_candles})"
            )
            self._store(report, dataset_id, dataset_hash, split)
            return report

        try:
            # 1. Detect OI expansion events
            events = detect_oi_expansion_events(sorted_candles, oi_aligned)
            long_events  = [e for e in events if e.direction == "LONG"]
            short_events = [e for e in events if e.direction == "SHORT"]
            report.long_event_count  = len(long_events)
            report.short_event_count = len(short_events)
            report.total_event_count = len(events)

            # 2. Build time lists
            long_times  = [e.available_at for e in long_events]
            short_times = [e.available_at for e in short_events]
            all_times   = long_times + short_times
            baseline_a_times = generate_unconditional_baseline_times(sorted_candles)

            for times, attr in [
                (long_times,  "long_gross"),
                (short_times, "short_gross"),
                (all_times,   "all_gross"),
                (baseline_a_times, "baseline_a"),
            ]:
                if times:
                    engine = EventStudyEngine(
                        event_times=times,
                        candles=sorted_candles,
                        horizons=HORIZONS,
                        hypothesis_id=HYP_F_001_ID,
                    )
                    result = engine.run()
                    getattr(report, attr).update(result)
                else:
                    for h in HORIZONS:
                        getattr(report, attr)[h] = None

            # 3. Multiple testing
            mt = MultipleTestingTracker()
            for direction, key in [("LONG", "long_gross"), ("SHORT", "short_gross")]:
                for h in HORIZONS:
                    res = getattr(report, key).get(h)
                    if res is None or res.valid_count < 2 or res.p_value is None:
                        continue
                    mt.register(MultipleTestingRecord(
                        test_id=f"HYP-F-001-{direction}-H{h}",
                        hypothesis_id=HYP_F_001_ID,
                        research_family="HYP-F-oi-expansion-BTCUSDT-H4",
                        p_value=res.p_value,
                        test_statistic=res.t_statistic,
                        n_observations=res.valid_count,
                    ))
            report.multiple_testing_tracker = mt
            report.bonferroni_threshold = mt.bonferroni_threshold(alpha=0.05)
            report.holm_results = mt.holm_sorted(alpha=0.05)

            # 4. Bootstrap CIs
            cis: dict = {}
            for direction, times, key in [
                ("LONG",  long_times,  "long_gross"),
                ("SHORT", short_times, "short_gross"),
            ]:
                cis[direction] = {}
                if len(times) < 2:
                    continue
                for h in HORIZONS:
                    res = getattr(report, key).get(h)
                    if res is None or res.valid_count < 2:
                        continue
                    raw = _collect_raw_returns(sorted_candles, times, h)
                    if len(raw) >= 2:
                        try:
                            ci = self._stats.bootstrap_ci(
                                raw, statistic="mean", confidence=0.95, n_bootstrap=500
                            )
                            cis[direction][h] = ci
                        except Exception:
                            pass
            report.bootstrap_cis = cis

            # 5. Parameter snapshot
            param_snap = make_parameter_snapshot(dataset_id, dataset_hash)
            report.parameter_hash = param_snap.parameter_hash

            # 6. Walk-forward
            if run_walk_forward and len(sorted_candles) >= wf_train_bars + wf_test_bars:
                report.walk_forward_result = _walk_forward(
                    candles=sorted_candles,
                    oi_aligned=oi_aligned,
                    train_bars=wf_train_bars,
                    test_bars=wf_test_bars,
                )

            # 7. Cost stress
            if run_cost_stress and report.total_event_count > 0:
                report.cost_stress_summary = _cost_stress(report)

            # 8. Edge evaluation
            verdict, reasoning = _evaluate(report)
            report.final_verdict = verdict
            report.edge_evaluation = EdgeEvaluation(
                run_id=str(uuid.uuid4()),
                hypothesis_id=HYP_F_001_ID,
                verdict=verdict,
                reasoning=reasoning,
                evaluated_at=datetime.now(timezone.utc),
                splits_evaluated=(split.split_type,),
                is_final_evaluation=False,
            )
            report.status = "COMPLETED"

        except Exception as exc:
            report.status = "FAILED"
            report.error = f"{type(exc).__name__}: {exc}"
            import traceback; traceback.print_exc()

        self._store(report, dataset_id, dataset_hash, split)
        return report

    def _store(
        self, report: HypFStudyReport, dataset_id: str, dataset_hash: str, split: DataSplit
    ) -> None:
        param_snap = make_parameter_snapshot(dataset_id, dataset_hash)
        error_type = report.error.split(":")[0] if report.error else None
        run = ExperimentRun(
            run_id=str(uuid.uuid4()),
            hypothesis_id=HYP_F_001_ID,
            parameter_snapshot=param_snap,
            split=split,
            started_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
            status=RunStatus.COMPLETED if report.status == "COMPLETED" else RunStatus.FAILED,
            metrics=None,
            error_type=error_type,
            error_message=report.error,
            python_version=sys.version.split()[0],
            dependency_hash="n/a",
        )
        try:
            self._results.save(run)
        except Exception:
            pass


# ── Walk-forward ──────────────────────────────────────────────────────────────

def _walk_forward(
    candles: list[CandleRecord],
    oi_aligned: list[Optional[float]],
    train_bars: int,
    test_bars: int,
) -> HypFWalkForwardResult:
    total = len(candles)
    windows: list[HypFWalkForwardWindow] = []
    pos = 0
    wnum = 0

    while pos + train_bars + test_bars <= total:
        wnum += 1
        wid = f"WF-{wnum:02d}"
        ctx_c  = candles[pos: pos + train_bars + test_bars]
        ctx_oi = oi_aligned[pos: pos + train_bars + test_bars]
        test_c = candles[pos + train_bars: pos + train_bars + test_bars]

        if not test_c:
            break

        test_start = test_c[0].open_time
        test_end   = test_c[-1].close_time
        test_avail = {c.available_at for c in test_c}

        status = "COMPLETED"
        error = None
        long_cnt = short_cnt = 0
        long_means:  dict = {h: None for h in HORIZONS}
        short_means: dict = {h: None for h in HORIZONS}

        try:
            events = detect_oi_expansion_events(ctx_c, ctx_oi)
            long_in  = [e for e in events if e.direction == "LONG"  and e.available_at in test_avail]
            short_in = [e for e in events if e.direction == "SHORT" and e.available_at in test_avail]
            long_cnt  = len(long_in)
            short_cnt = len(short_in)

            if long_cnt == 0 and short_cnt == 0:
                status = "SKIPPED"
            else:
                for dir_times, means in [
                    ([e.available_at for e in long_in],  long_means),
                    ([e.available_at for e in short_in], short_means),
                ]:
                    if not dir_times:
                        continue
                    for h in HORIZONS:
                        raw = _collect_raw_returns(ctx_c, dir_times, h)
                        if raw:
                            import statistics as _st
                            means[h] = _st.mean(raw)
        except Exception as exc:
            status = "FAILED"
            error = str(exc)

        windows.append(HypFWalkForwardWindow(
            window_id=wid,
            test_start=test_start,
            test_end=test_end,
            test_candle_count=len(test_c),
            long_event_count=long_cnt,
            short_event_count=short_cnt,
            long_mean_returns=long_means,
            short_mean_returns=short_means,
            status=status,
            error=error,
        ))
        pos += test_bars

    completed = sum(1 for w in windows if w.status == "COMPLETED")
    skipped   = sum(1 for w in windows if w.status == "SKIPPED")
    failed    = sum(1 for w in windows if w.status == "FAILED")
    return HypFWalkForwardResult(
        hypothesis_id=HYP_F_001_ID,
        total_windows=len(windows),
        completed_windows=completed,
        skipped_windows=skipped,
        failed_windows=failed,
        windows=tuple(windows),
    )


# ── Cost stress ───────────────────────────────────────────────────────────────

def _cost_stress(report: HypFStudyReport) -> dict:
    multipliers = [1.0, 1.25, 1.5, 2.0]
    summary: dict = {}
    for mult in multipliers:
        rt_cost = float(NET_COST_RATE) * mult * 2
        per_dir: dict = {}
        for direction, key in [("LONG", "long_gross"), ("SHORT", "short_gross")]:
            per_h: dict = {}
            for h in HORIZONS:
                res = getattr(report, key).get(h)
                if res is None or res.mean_return is None:
                    per_h[h] = None
                else:
                    per_h[h] = round(float(res.mean_return) - rt_cost, 8)
            per_dir[direction] = per_h
        summary[mult] = per_dir
    return summary


# ── Helpers ───────────────────────────────────────────────────────────────────

def _collect_raw_returns(
    candles: list[CandleRecord],
    event_times: list[datetime],
    horizon: int,
) -> list[float]:
    avail_index: dict[datetime, int] = {c.available_at: i for i, c in enumerate(candles)}
    raw: list[float] = []
    for et in event_times:
        idx = avail_index.get(et)
        if idx is None:
            continue
        fwd = idx + horizon
        if fwd < len(candles):
            trigger = candles[idx].close
            target  = candles[fwd].close
            if trigger != Decimal("0"):
                raw.append(float((target - trigger) / trigger))
    return raw


def _evaluate(report: HypFStudyReport) -> tuple[EdgeVerdict, str]:
    if not report.long_gross and not report.short_gross:
        return EdgeVerdict.INCONCLUSIVE, "No event study results available."

    # INCONCLUSIVE if fewer events than minimum
    if (report.long_event_count < MIN_EVENT_COUNT and
            report.short_event_count < MIN_EVENT_COUNT):
        return EdgeVerdict.INCONCLUSIVE, (
            f"Insufficient events: LONG={report.long_event_count}, "
            f"SHORT={report.short_event_count} (min={MIN_EVENT_COUNT} each)"
        )

    signals: list[str] = []
    positive = 0
    total    = 0
    bonf_sig = 0
    threshold = report.bonferroni_threshold or 0.05

    for h in HORIZONS:
        for direction, key, label in [
            ("LONG",  "long_gross",  f"H{h}L"),
            ("SHORT", "short_gross", f"H{h}S"),
        ]:
            res = getattr(report, key).get(h)
            if res is None or res.valid_count < 5:
                signals.append(f"{label}: insufficient ({res.valid_count if res else 0})")
                continue
            total += 1
            mean_r  = float(res.mean_return or 0)
            net     = mean_r - float(NET_COST_RATE) * 2
            win_r   = res.win_rate or 0.0
            p       = res.p_value
            is_pos  = net > 0 and win_r > 0.5
            is_sig  = p is not None and p < threshold
            if is_pos:
                positive += 1
            if is_sig and is_pos:
                bonf_sig += 1
            signals.append(
                f"{label}: mean={mean_r:.4f} net={net:.4f} wr={win_r:.2f} "
                f"p={p:.4f if p else 'N/A'} {'POS' if is_pos else 'NEG'}"
                f"{'*' if is_sig else ''}"
            )

    if total == 0:
        return EdgeVerdict.INCONCLUSIVE, "Insufficient data."

    ratio = positive / total
    summary = "; ".join(signals)

    if bonf_sig >= 2 and ratio >= 0.75:
        return EdgeVerdict.SUPPORTED, (
            f"Strong ({positive}/{total}), Bonferroni={bonf_sig}. {summary}"
        )
    elif ratio >= 0.75:
        return EdgeVerdict.WEAK, (
            f"Majority pos ({positive}/{total}), not Bonferroni. {summary}"
        )
    elif ratio >= 0.5:
        return EdgeVerdict.WEAK, (
            f"Marginal ({positive}/{total}). {summary}"
        )
    else:
        return EdgeVerdict.REJECTED, (
            f"Majority negative ({positive}/{total}). {summary}"
        )
