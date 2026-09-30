"""
ExperimentRunner: executes one experiment (hypothesis + params + split + strategy).

Pipeline:
    REGISTER → FREEZE → RUN → STORE RESULT → VALIDATE

No optimization. Single parameter set only.
"""
from __future__ import annotations
import platform, sys, uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Optional

from trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from trading_engine.backtest.models import BacktestOrder
from trading_engine.data.models import CandleRecord, FundingRecord
from trading_engine.journal.store import InMemoryJournalStore, JournalStats

from .holdout import HoldoutLock
from .models import (
    DataSplit, EdgeEvaluation, EdgeVerdict, ExperimentMetrics,
    ExperimentRun, Hypothesis, HypothesisStatus, ParameterSnapshot,
    ResearchError, RunStatus, SplitType, _compute_hash,
)
from .registry import HypothesisRegistry
from .results import ResultsStore


StrategyFn = Callable  # same signature as backtest StrategyFn

def _get_python_version() -> str:
    return sys.version.split()[0]

def _get_dependency_hash() -> str:
    """Stable hash of installed package versions."""
    try:
        import importlib.metadata as meta
        pkgs = sorted(
            f"{d.metadata['Name']}=={d.version}"
            for d in meta.distributions()
        )
        return _compute_hash(pkgs)
    except Exception:
        return "unknown"


class ExperimentRunner:
    """
    Runs a single experiment (one hypothesis, one parameter set, one data split).

    Usage:
        runner = ExperimentRunner(registry, results_store, holdout_lock=None)
        run = runner.run(
            hypothesis=hyp,
            candles=candles,
            split=train_split,
            strategy=my_strategy_fn,
            parameters={"sl_pct": 0.02, "tp_pct": 0.04},
            backtest_config=BacktestConfig(...),
            dataset_hash="abc123",
            code_version="abc1234",
            funding_records=...,
        )
    """

    def __init__(
        self,
        registry: HypothesisRegistry,
        results_store: ResultsStore,
        holdout_lock: Optional[HoldoutLock] = None,
    ):
        self._registry = registry
        self._results = results_store
        self._holdout = holdout_lock

    def run(
        self,
        hypothesis: Hypothesis,
        candles: list[CandleRecord],
        split: DataSplit,
        strategy: StrategyFn,
        parameters: dict,
        backtest_config: BacktestConfig,
        dataset_hash: str,
        code_version: str,
        funding_records: Optional[list[FundingRecord]] = None,
    ) -> ExperimentRun:
        """
        Execute one experiment run.

        Steps:
        1. Validate holdout protection.
        2. Validate dataset hash matches split.
        3. Freeze parameters.
        4. Transition hypothesis to RUNNING.
        5. Run backtest.
        6. Store result (success or failure).
        7. Return ExperimentRun.
        """

        # 1. Holdout protection
        if split.split_type == SplitType.HOLDOUT:
            if self._holdout is None:
                raise ResearchError(
                    "Cannot run against HOLDOUT split: no HoldoutLock provided."
                )
            self._holdout.request_use("TUNING")  # will raise — holdout not for tuning

        # 2. Validate dataset hash
        if split.dataset_hash != dataset_hash:
            raise ResearchError(
                f"Dataset hash mismatch: split expects {split.dataset_hash!r}, "
                f"got {dataset_hash!r}. If dataset changed, create a new experiment."
            )

        if split.dataset_id != hypothesis.dataset_id:
            raise ResearchError(
                f"Dataset ID mismatch: hypothesis uses {hypothesis.dataset_id!r}, "
                f"split uses {split.dataset_id!r}."
            )

        # 3. Freeze parameters
        param_snap = ParameterSnapshot.create(
            parameters=parameters,
            dataset_id=split.dataset_id,
            dataset_hash=dataset_hash,
            code_version=code_version,
            strategy_version=hypothesis.strategy_version,
            cost_model_version=hypothesis.cost_model_version,
            feature_set_version=hypothesis.feature_set_version,
        )

        run_id = str(uuid.uuid4())
        started_at = datetime.now(timezone.utc)

        # 4. Transition hypothesis to RUNNING (only if REGISTERED or INCONCLUSIVE)
        current = self._registry.get(hypothesis.hypothesis_id)
        if current.status in (HypothesisStatus.REGISTERED, HypothesisStatus.INCONCLUSIVE):
            self._registry.transition(hypothesis.hypothesis_id, HypothesisStatus.RUNNING)

        # 5. Run backtest (catch all errors)
        metrics = None
        status = RunStatus.COMPLETED
        error_type = None
        error_message = None
        completed_at = None

        try:
            engine = BacktestEngine(
                candles=candles,
                strategy=strategy,
                funding_records=funding_records,
                config=backtest_config,
            )
            result = engine.run()
            trades = engine.journal.list_trades()
            j_stats = JournalStats.from_trades(trades)
            metrics = ExperimentMetrics.from_journal_stats(j_stats, trades)
            completed_at = datetime.now(timezone.utc)
        except Exception as exc:
            status = RunStatus.FAILED
            error_type = type(exc).__name__
            error_message = str(exc)
            completed_at = datetime.now(timezone.utc)

        # 6. Store result (always, even on failure)
        run = ExperimentRun(
            run_id=run_id,
            hypothesis_id=hypothesis.hypothesis_id,
            parameter_snapshot=param_snap,
            split=split,
            started_at=started_at,
            completed_at=completed_at,
            status=status,
            metrics=metrics,
            error_type=error_type,
            error_message=error_message,
            python_version=_get_python_version(),
            dependency_hash=_get_dependency_hash(),
        )
        self._results.save(run)

        return run
