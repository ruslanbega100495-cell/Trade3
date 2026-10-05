"""
HYP-A-001 full event study pipeline.

Runs:
1. Event detection
2. Gross event study (horizons 4, 8, 16, 32)
3. Baseline A (unconditional) + Baseline B (random)
4. Bootstrap CIs
5. Net proxy (cost-adjusted approximation)
6. Walk-forward (optional)
7. Cost robustness (optional)
8. Edge evaluation
9. Stores all results in ResultsStore
"""
from __future__ import annotations
import sys
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from trading_engine.backtest.engine import BacktestConfig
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
from trading_engine.research.walk_forward import WalkForwardEngine, WalkForwardResult
from trading_engine.research.robustness import RobustnessChecker, CostStressReport
from trading_engine.data.models import CandleRecord

from .hyp_a_001 import (
    HYP_A_001_ID, LOOKBACK, HORIZONS, NET_COST_RATE,
    BreakoutEvent, detect_breakout_events,
    generate_unconditional_baseline_times,
    generate_random_baseline_times,
    make_parameter_snapshot,
)


# ── Result container ──────────────────────────────────────────────────────

from dataclasses import dataclass, field


@dataclass
class HypAStudyReport:
    """Full result of HYP-A-001 event study."""
    hypothesis_id: str = HYP_A_001_ID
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

    # Long gross event study: horizon → EventStudyResult
    long_gross: dict = field(default_factory=dict)
    # Short gross event study
    short_gross: dict = field(default_factory=dict)
    # All events combined
    all_gross: dict = field(default_factory=dict)

    # Baseline A (unconditional)
    baseline_a: dict = field(default_factory=dict)
    # Baseline B (random)
    baseline_b: dict = field(default_factory=dict)

    # Bootstrap CIs per horizon per direction
    bootstrap_cis: dict = field(default_factory=dict)

    # Walk-forward (optional)
    walk_forward_result: Optional[WalkForwardResult] = None

    # Cost robustness (optional)
    cost_stress_report: Optional[CostStressReport] = None

    # Multiple-testing correction
    multiple_testing_tracker: Optional[MultipleTestingTracker] = None
    bonferroni_threshold: Optional[float] = None
    holm_results: Optional[list] = None  # list[tuple[MultipleTestingRecord, bool]]

    # Final edge evaluation
    edge_evaluation: Optional[EdgeEvaluation] = None
    final_verdict: Optional[EdgeVerdict] = None

    # Pipeline status
    status: str = "PENDING"
    error: Optional[str] = None

    # Note about data
    data_note: str = ""


class HypAStudyRunner:
    """
    Runs the full HYP-A-001 event study pipeline.

    Usage:
        runner = HypAStudyRunner(registry, results_store)
        report = runner.run(
            candles=candles,
            dataset_id="ds-btc-h4-2021-2024",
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
        self._evaluator = EdgeEvaluator()

    def run(
        self,
        candles: list[CandleRecord],
        dataset_id: str,
        dataset_hash: str,
        split: DataSplit,
        run_walk_forward: bool = False,
        run_cost_stress: bool = False,
        wf_train_bars: int = 200,
        wf_test_bars: int = 50,
    ) -> HypAStudyReport:
        report = HypAStudyReport(
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
            code_version="phase-7-step-7.2",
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

        if len(sorted_candles) <= LOOKBACK:
            report.status = "FAILED"
            report.error = f"Insufficient candles: {len(sorted_candles)} <= lookback {LOOKBACK}"
            self._store_run(report, dataset_id, dataset_hash, split)
            return report

        try:
            # 1. Detect breakout events
            long_events, short_events = detect_breakout_events(sorted_candles, LOOKBACK)
            report.long_event_count = len(long_events)
            report.short_event_count = len(short_events)
            report.total_event_count = len(long_events) + len(short_events)

            # 2. Event study — gross forward returns for each group
            all_event_times = [e.available_at for e in long_events + short_events]
            long_times = [e.available_at for e in long_events]
            short_times = [e.available_at for e in short_events]
            baseline_a_times = generate_unconditional_baseline_times(sorted_candles, LOOKBACK)
            baseline_b_times = generate_random_baseline_times(
                sorted_candles, len(all_event_times), LOOKBACK
            )

            for direction, times, key in [
                ("LONG", long_times, "long_gross"),
                ("SHORT", short_times, "short_gross"),
                ("ALL", all_event_times, "all_gross"),
                ("BASELINE_A", baseline_a_times, "baseline_a"),
                ("BASELINE_B", baseline_b_times, "baseline_b"),
            ]:
                if times:
                    engine = EventStudyEngine(
                        event_times=times,
                        candles=sorted_candles,
                        horizons=HORIZONS,
                        hypothesis_id=HYP_A_001_ID,
                    )
                    result = engine.run()
                    getattr(report, key).update(result)
                else:
                    for h in HORIZONS:
                        getattr(report, key)[h] = None

            # 3. Multiple-testing correction across all horizon × direction combinations
            mt_tracker = MultipleTestingTracker()
            for direction, gross_key in [("LONG", "long_gross"), ("SHORT", "short_gross")]:
                dir_results = getattr(report, gross_key)
                for h in HORIZONS:
                    res = dir_results.get(h)
                    if res is None or res.valid_count < 2:
                        continue
                    mt_tracker.register(MultipleTestingRecord(
                        test_id=f"HYP-A-001-{direction}-H{h}",
                        hypothesis_id=HYP_A_001_ID,
                        research_family="HYP-A-breakout-BTCUSDT-H4",
                        p_value=res.p_value,
                        test_statistic=res.t_statistic,
                        n_observations=res.valid_count,
                    ))
            report.multiple_testing_tracker = mt_tracker
            report.bonferroni_threshold = mt_tracker.bonferroni_threshold(alpha=0.05)
            report.holm_results = mt_tracker.holm_sorted(alpha=0.05)

            # 5. Bootstrap CIs for gross mean return (LONG + SHORT per horizon)
            # Reuse already-computed results to avoid re-running the engine.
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

            # 6. Parameter snapshot
            param_snap = make_parameter_snapshot(dataset_id, dataset_hash)
            report.parameter_hash = param_snap.parameter_hash

            # 7. Walk-forward (optional, no-trade baseline)
            if run_walk_forward and len(sorted_candles) >= wf_train_bars + wf_test_bars:
                wf_engine = WalkForwardEngine(
                    candles=sorted_candles,
                    strategy=lambda c, s: None,
                    backtest_config=BacktestConfig(),
                    hypothesis_id=HYP_A_001_ID,
                    train_bars=wf_train_bars,
                    test_bars=wf_test_bars,
                )
                report.walk_forward_result = wf_engine.run()

            # 8. Cost robustness (optional, no-trade baseline)
            if run_cost_stress:
                checker = RobustnessChecker()
                report.cost_stress_report = checker.cost_stress(
                    candles=sorted_candles,
                    strategy=lambda c, s: None,
                    base_config=BacktestConfig(),
                    hypothesis_id=HYP_A_001_ID,
                )

            # 9. Edge evaluation based on event study results
            verdict, reasoning = _evaluate_event_study(report)
            report.final_verdict = verdict
            report.edge_evaluation = EdgeEvaluation(
                run_id=str(uuid.uuid4()),
                hypothesis_id=HYP_A_001_ID,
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
        self, report: HypAStudyReport, dataset_id: str, dataset_hash: str, split: DataSplit
    ) -> None:
        """Always store the run result, even on failure."""
        param_snap = make_parameter_snapshot(dataset_id, dataset_hash)
        error_type = report.error.split(":")[0] if report.error else None
        run = ExperimentRun(
            run_id=str(uuid.uuid4()),
            hypothesis_id=HYP_A_001_ID,
            parameter_snapshot=param_snap,
            split=split,
            started_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
            status=RunStatus.COMPLETED if report.status == "COMPLETED" else RunStatus.FAILED,
            metrics=None,  # event study doesn't produce trade metrics
            error_type=error_type,
            error_message=report.error,
            python_version=sys.version.split()[0],
            dependency_hash="n/a",
        )
        try:
            self._results.save(run)
        except Exception:
            pass  # prevent crash on duplicate run_id (shouldn't happen with uuid4)


def _collect_raw_returns(
    candles: list[CandleRecord],
    event_times: list[datetime],
    horizon: int,
) -> list[float]:
    """Re-collect raw return floats for bootstrap.

    candles must be sorted by open_time.
    event_times are available_at timestamps of trigger candles.
    Returns forward return = (close[idx+horizon] - close[idx]) / close[idx].
    No future candle means the event is excluded (no lookahead guarantee).
    """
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


def _evaluate_event_study(report: HypAStudyReport) -> tuple[EdgeVerdict, str]:
    """
    Simple classification of event study results.
    NOT a production gate — informational only.
    """
    if not report.long_gross and not report.short_gross:
        return EdgeVerdict.INCONCLUSIVE, "No event study results available."

    signals: list[str] = []
    positive_horizons = 0
    total_checked = 0

    for h in HORIZONS:
        long_res = report.long_gross.get(h)
        short_res = report.short_gross.get(h)
        for direction, res, label in [
            ("LONG", long_res, f"H{h}L"),
            ("SHORT", short_res, f"H{h}S"),
        ]:
            if res is None or res.valid_count < 10:
                signals.append(f"{label}: insufficient data (valid={getattr(res, 'valid_count', 0) if res else 0})")
                continue
            total_checked += 1
            mean_r = float(res.mean_return or 0)
            win_r = res.win_rate or 0.0
            # Net proxy: subtract round-trip cost estimate
            net_mean = mean_r - float(NET_COST_RATE) * 2
            tag = "POSITIVE" if (net_mean > 0 and win_r > 0.5) else "NEGATIVE"
            if tag == "POSITIVE":
                positive_horizons += 1
            signals.append(
                f"{label}: mean={mean_r:.4f} win_rate={win_r:.2f} "
                f"net_proxy={net_mean:.4f} {tag}"
            )

    if total_checked == 0:
        return EdgeVerdict.INCONCLUSIVE, "Insufficient data across all horizons."

    ratio = positive_horizons / total_checked
    summary = "; ".join(signals)

    if ratio >= 0.75:
        return EdgeVerdict.WEAK, f"Majority positive ({positive_horizons}/{total_checked}). {summary}"
    elif ratio >= 0.5:
        return EdgeVerdict.WEAK, f"Mixed ({positive_horizons}/{total_checked}). {summary}"
    else:
        return EdgeVerdict.REJECTED, f"Majority negative ({positive_horizons}/{total_checked}). {summary}"
