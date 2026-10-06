"""
HYP-B-001 full event study pipeline.

Runs:
1. Event detection (breakout + retest + confirmation)
2. Gross event study (horizons 4, 8, 16, 32)
3. Baseline A (unconditional) + Baseline B (random)
4. Bootstrap CIs
5. Multiple-testing correction
6. Net proxy (cost-adjusted approximation)
7. Walk-forward (event study per window, NOT no-trade placeholder)
8. Cost robustness
9. Edge evaluation
10. Stores all results in ResultsStore
"""
from __future__ import annotations
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from trading_engine.research.event_study import EventStudyEngine, EventStudyResult
from trading_engine.research.holdout import HoldoutLock
from trading_engine.research.models import (
    DataSplit, EdgeEvaluation, EdgeVerdict, ExperimentRun,
    RunStatus, SplitType, _compute_hash,
)
from trading_engine.research.registry import HypothesisRegistry
from trading_engine.research.results import ResultsStore
from trading_engine.research.statistics import (
    StatisticsEngine, ConfidenceInterval,
    MultipleTestingTracker, MultipleTestingRecord,
)
from trading_engine.research.validation import EdgeEvaluator
from trading_engine.data.models import CandleRecord

from .hyp_b_001 import (
    HYP_B_001_ID, BREAKOUT_LOOKBACK, HORIZONS, NET_COST_RATE,
    TAKER_FEE_RATE, SLIPPAGE_RATE,
    BreakoutRetestEvent, detect_breakout_retest_events,
    generate_unconditional_baseline_times,
    generate_random_baseline_times,
    make_parameter_snapshot,
)


# ── Walk-forward containers ───────────────────────────────────────────────────

@dataclass(frozen=True)
class HypBWalkForwardWindow:
    window_id: str
    test_start: datetime
    test_end: datetime
    test_candle_count: int
    long_event_count: int
    short_event_count: int
    # per-horizon mean return (LONG)
    long_mean_returns: dict  # horizon → Optional[float]
    # per-horizon mean return (SHORT)
    short_mean_returns: dict
    status: str   # "COMPLETED" | "SKIPPED" | "FAILED"
    error: Optional[str]


@dataclass(frozen=True)
class HypBWalkForwardResult:
    hypothesis_id: str
    total_windows: int
    completed_windows: int
    skipped_windows: int
    failed_windows: int
    windows: tuple


# ── Main report container ─────────────────────────────────────────────────────

@dataclass
class HypBStudyReport:
    """Full result of HYP-B-001 event study."""
    hypothesis_id: str = HYP_B_001_ID
    dataset_id: str = ""
    dataset_hash: str = ""
    code_version: str = ""
    parameter_hash: str = ""
    symbols: tuple = ()
    timeframe: str = ""
    period_start: Optional[datetime] = None
    period_end: Optional[datetime] = None

    # Event counts
    long_event_count: int = 0
    short_event_count: int = 0
    total_event_count: int = 0

    # Event study results: horizon → EventStudyResult
    long_gross: dict = field(default_factory=dict)
    short_gross: dict = field(default_factory=dict)
    all_gross: dict = field(default_factory=dict)
    baseline_a: dict = field(default_factory=dict)
    baseline_b: dict = field(default_factory=dict)

    # Bootstrap CIs per direction per horizon
    bootstrap_cis: dict = field(default_factory=dict)

    # Walk-forward
    walk_forward_result: Optional[HypBWalkForwardResult] = None

    # Cost robustness: multiplier → {horizon: {direction: net_return}}
    cost_stress_summary: dict = field(default_factory=dict)

    # Multiple-testing correction
    multiple_testing_tracker: Optional[MultipleTestingTracker] = None
    bonferroni_threshold: Optional[float] = None
    holm_results: Optional[list] = None

    # Final edge evaluation
    edge_evaluation: Optional[EdgeEvaluation] = None
    final_verdict: Optional[EdgeVerdict] = None

    # Pipeline status
    status: str = "PENDING"
    error: Optional[str] = None
    data_note: str = ""


# ── Runner ────────────────────────────────────────────────────────────────────

class HypBStudyRunner:
    """
    Runs the full HYP-B-001 event study pipeline.

    Usage:
        runner = HypBStudyRunner(registry, results_store)
        report = runner.run(
            candles=train_candles,
            dataset_id="...",
            dataset_hash="...",
            split=train_split,
        )
    """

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
        dataset_id: str,
        dataset_hash: str,
        split: DataSplit,
        run_walk_forward: bool = True,
        run_cost_stress: bool = True,
        wf_train_bars: int = 200,
        wf_test_bars: int = 50,
    ) -> HypBStudyReport:
        report = HypBStudyReport(
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
            code_version="phase-7-hyp-b-001",
            symbols=("BTCUSDT",),
            timeframe="H4",
        )

        if not candles:
            report.status = "FAILED"
            report.error = "No candles provided"
            self._store_run(report, dataset_id, dataset_hash, split)
            return report

        sorted_candles = sorted(candles, key=lambda c: c.open_time)
        report.period_start = sorted_candles[0].open_time
        report.period_end = sorted_candles[-1].close_time

        if len(sorted_candles) <= BREAKOUT_LOOKBACK:
            report.status = "FAILED"
            report.error = f"Insufficient candles: {len(sorted_candles)} <= lookback {BREAKOUT_LOOKBACK}"
            self._store_run(report, dataset_id, dataset_hash, split)
            return report

        try:
            # 1. Detect breakout+retest events
            long_events, short_events = detect_breakout_retest_events(sorted_candles)
            report.long_event_count = len(long_events)
            report.short_event_count = len(short_events)
            report.total_event_count = len(long_events) + len(short_events)

            # 2. Build event time lists (use confirmation_available_at as entry time)
            long_times = [e.confirmation_available_at for e in long_events]
            short_times = [e.confirmation_available_at for e in short_events]
            all_times = long_times + short_times

            # Baselines use the same candles (unconditional and random)
            baseline_a_times = generate_unconditional_baseline_times(sorted_candles)
            baseline_b_times = generate_random_baseline_times(
                sorted_candles, max(len(all_times), 1)
            )

            for direction, times, key in [
                ("LONG", long_times, "long_gross"),
                ("SHORT", short_times, "short_gross"),
                ("ALL", all_times, "all_gross"),
                ("BASELINE_A", baseline_a_times, "baseline_a"),
                ("BASELINE_B", baseline_b_times, "baseline_b"),
            ]:
                if times:
                    engine = EventStudyEngine(
                        event_times=times,
                        candles=sorted_candles,
                        horizons=HORIZONS,
                        hypothesis_id=HYP_B_001_ID,
                    )
                    result = engine.run()
                    getattr(report, key).update(result)
                else:
                    for h in HORIZONS:
                        getattr(report, key)[h] = None

            # 3. Multiple-testing correction
            mt_tracker = MultipleTestingTracker()
            for direction, gross_key in [("LONG", "long_gross"), ("SHORT", "short_gross")]:
                dir_results = getattr(report, gross_key)
                for h in HORIZONS:
                    res = dir_results.get(h)
                    if res is None or res.valid_count < 2 or res.p_value is None:
                        continue
                    mt_tracker.register(MultipleTestingRecord(
                        test_id=f"HYP-B-001-{direction}-H{h}",
                        hypothesis_id=HYP_B_001_ID,
                        research_family="HYP-B-breakout-retest-BTCUSDT-H4",
                        p_value=res.p_value,
                        test_statistic=res.t_statistic,
                        n_observations=res.valid_count,
                    ))
            report.multiple_testing_tracker = mt_tracker
            report.bonferroni_threshold = mt_tracker.bonferroni_threshold(alpha=0.05)
            report.holm_results = mt_tracker.holm_sorted(alpha=0.05)

            # 4. Bootstrap CIs for gross mean return
            cis: dict = {}
            for direction, times, key in [("LONG", long_times, "long_gross"), ("SHORT", short_times, "short_gross")]:
                cis[direction] = {}
                if len(times) < 2:
                    continue
                for h in HORIZONS:
                    res = getattr(report, key).get(h)
                    if res is None or res.valid_count < 2 or res.mean_return is None:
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

            # 6. Walk-forward (event study per window, NOT backtest placeholder)
            if run_walk_forward and len(sorted_candles) >= wf_train_bars + wf_test_bars:
                report.walk_forward_result = _event_study_walk_forward(
                    candles=sorted_candles,
                    train_bars=wf_train_bars,
                    test_bars=wf_test_bars,
                )

            # 7. Cost stress
            if run_cost_stress and report.total_event_count > 0:
                report.cost_stress_summary = _cost_stress(report)

            # 8. Edge evaluation
            verdict, reasoning = _evaluate_event_study(report)
            report.final_verdict = verdict
            report.edge_evaluation = EdgeEvaluation(
                run_id=str(uuid.uuid4()),
                hypothesis_id=HYP_B_001_ID,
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

        self._store_run(report, dataset_id, dataset_hash, split)
        return report

    def _store_run(
        self, report: HypBStudyReport, dataset_id: str, dataset_hash: str, split: DataSplit
    ) -> None:
        param_snap = make_parameter_snapshot(dataset_id, dataset_hash)
        error_type = report.error.split(":")[0] if report.error else None
        run = ExperimentRun(
            run_id=str(uuid.uuid4()),
            hypothesis_id=HYP_B_001_ID,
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


# ── Walk-forward (event study version) ───────────────────────────────────────

def _event_study_walk_forward(
    candles: list[CandleRecord],
    train_bars: int,
    test_bars: int,
) -> HypBWalkForwardResult:
    """
    Walk-forward using real HYP-B event detection on each test window.

    For each window:
    - train portion provides lookback context (level calculation);
    - detect events across (train + test), filter to those in test window;
    - compute mean forward returns per horizon.

    This is NOT a backtest. It measures forward-return distributions per window.
    """
    total = len(candles)
    windows: list[HypBWalkForwardWindow] = []
    pos = 0
    window_num = 0

    while pos + train_bars + test_bars <= total:
        window_num += 1
        wid = f"WF-{window_num:02d}"
        context_slice = candles[pos: pos + train_bars + test_bars]
        test_slice = candles[pos + train_bars: pos + train_bars + test_bars]

        if not test_slice:
            break

        test_start = test_slice[0].open_time
        test_end = test_slice[-1].close_time
        test_avail = {c.available_at for c in test_slice}

        status = "COMPLETED"
        error = None
        long_counts = 0
        short_counts = 0
        long_means: dict = {h: None for h in HORIZONS}
        short_means: dict = {h: None for h in HORIZONS}

        try:
            long_events, short_events = detect_breakout_retest_events(context_slice)

            # Filter: only events whose confirmation falls in test window
            long_in_test = [e for e in long_events if e.confirmation_available_at in test_avail]
            short_in_test = [e for e in short_events if e.confirmation_available_at in test_avail]

            long_counts = len(long_in_test)
            short_counts = len(short_in_test)

            if long_counts == 0 and short_counts == 0:
                status = "SKIPPED"
            else:
                long_times = [e.confirmation_available_at for e in long_in_test]
                short_times = [e.confirmation_available_at for e in short_in_test]

                for direction_times, means in [(long_times, long_means), (short_times, short_means)]:
                    if len(direction_times) < 1:
                        continue
                    for h in HORIZONS:
                        raw = _collect_raw_returns(context_slice, direction_times, h)
                        if raw:
                            import statistics as _st
                            means[h] = _st.mean(raw)

        except Exception as exc:
            status = "FAILED"
            error = str(exc)

        windows.append(HypBWalkForwardWindow(
            window_id=wid,
            test_start=test_start,
            test_end=test_end,
            test_candle_count=len(test_slice),
            long_event_count=long_counts,
            short_event_count=short_counts,
            long_mean_returns=long_means,
            short_mean_returns=short_means,
            status=status,
            error=error,
        ))
        pos += test_bars  # rolling, step = test_bars

    completed = sum(1 for w in windows if w.status == "COMPLETED")
    skipped = sum(1 for w in windows if w.status == "SKIPPED")
    failed = sum(1 for w in windows if w.status == "FAILED")

    return HypBWalkForwardResult(
        hypothesis_id=HYP_B_001_ID,
        total_windows=len(windows),
        completed_windows=completed,
        skipped_windows=skipped,
        failed_windows=failed,
        windows=tuple(windows),
    )


# ── Cost stress ───────────────────────────────────────────────────────────────

def _cost_stress(report: HypBStudyReport) -> dict:
    """
    Apply cost multipliers to the event study means.

    Returns {multiplier: {direction: {horizon: net_return}}}
    Purely analytical — no backtest needed.
    """
    multipliers = [1.0, 1.25, 1.5, 2.0]
    summary: dict = {}

    for mult in multipliers:
        adjusted_cost = float(NET_COST_RATE) * mult * 2  # round-trip
        per_dir: dict = {}
        for direction, key in [("LONG", "long_gross"), ("SHORT", "short_gross")]:
            dir_results = getattr(report, key)
            per_h: dict = {}
            for h in HORIZONS:
                res = dir_results.get(h)
                if res is None or res.mean_return is None:
                    per_h[h] = None
                else:
                    net = float(res.mean_return) - adjusted_cost
                    per_h[h] = round(net, 8)
            per_dir[direction] = per_h
        summary[mult] = per_dir

    return summary


# ── Helpers ───────────────────────────────────────────────────────────────────

def _collect_raw_returns(
    candles: list[CandleRecord],
    event_times: list[datetime],
    horizon: int,
) -> list[float]:
    """Collect forward returns from confirmation_available_at timestamps."""
    avail_index: dict[datetime, int] = {c.available_at: i for i, c in enumerate(candles)}
    raw: list[float] = []
    for et in event_times:
        idx = avail_index.get(et)
        if idx is None:
            continue
        fwd_idx = idx + horizon
        if fwd_idx < len(candles):
            trigger = candles[idx].close
            fwd = candles[fwd_idx].close
            if trigger != Decimal("0"):
                raw.append(float((fwd - trigger) / trigger))
    return raw


def _evaluate_event_study(report: HypBStudyReport) -> tuple[EdgeVerdict, str]:
    """
    Classify HYP-B event study result.

    SUPPORTED: majority positive AND survives Bonferroni correction.
    WEAK: mixed or p-value positive but not Bonferroni-significant.
    REJECTED: majority negative.
    INCONCLUSIVE: insufficient data.
    """
    if not report.long_gross and not report.short_gross:
        return EdgeVerdict.INCONCLUSIVE, "No event study results available."

    signals: list[str] = []
    positive_horizons = 0
    total_checked = 0
    bonferroni_significant = 0

    threshold = report.bonferroni_threshold or 0.05

    for h in HORIZONS:
        for direction, key, label in [
            ("LONG", "long_gross", f"H{h}L"),
            ("SHORT", "short_gross", f"H{h}S"),
        ]:
            res = getattr(report, key).get(h)
            if res is None or res.valid_count < 5:
                signals.append(f"{label}: insufficient data (valid={res.valid_count if res else 0})")
                continue
            total_checked += 1
            mean_r = float(res.mean_return or 0)
            win_r = res.win_rate or 0.0
            net_mean = mean_r - float(NET_COST_RATE) * 2
            is_positive = net_mean > 0 and win_r > 0.5

            # Check Bonferroni significance
            p = res.p_value
            is_significant = p is not None and p < threshold

            if is_positive:
                positive_horizons += 1
            if is_significant and is_positive:
                bonferroni_significant += 1

            p_str = f"{p:.4f}" if p is not None else "N/A"
            signals.append(
                f"{label}: mean={mean_r:.4f} win_rate={win_r:.2f} "
                f"net_proxy={net_mean:.4f} p={p_str} "
                f"{'POSITIVE' if is_positive else 'NEGATIVE'}"
                f"{'*' if is_significant else ''}"
            )

    if total_checked == 0:
        return EdgeVerdict.INCONCLUSIVE, "Insufficient data across all horizons."

    ratio = positive_horizons / total_checked
    summary = "; ".join(signals)

    if bonferroni_significant >= 2 and ratio >= 0.75:
        return EdgeVerdict.SUPPORTED, f"Strong positive ({positive_horizons}/{total_checked}), Bonferroni-significant={bonferroni_significant}. {summary}"
    elif ratio >= 0.75:
        return EdgeVerdict.WEAK, f"Majority positive ({positive_horizons}/{total_checked}) but not Bonferroni-significant. {summary}"
    elif ratio >= 0.5:
        return EdgeVerdict.WEAK, f"Mixed ({positive_horizons}/{total_checked}). {summary}"
    else:
        return EdgeVerdict.REJECTED, f"Majority negative ({positive_horizons}/{total_checked}). {summary}"
