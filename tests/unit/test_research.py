"""
Unit tests for trading_engine.research — Phase 6.

Run:
    python -m pytest tests/unit/test_research.py -v
"""
from __future__ import annotations

import dataclasses
import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional

import pytest

_UTC = timezone.utc
_T0 = datetime(2024, 10, 1, tzinfo=_UTC)
_T1 = _T0 + timedelta(days=90)
_T2 = _T1 + timedelta(days=90)
_T3 = _T2 + timedelta(days=90)


# ── Helpers ───────────────────────────────────────────────────────────────

def _hyp(hid="HYP-A-001", status=None):
    from trading_engine.research.models import Hypothesis, HypothesisStatus
    h = Hypothesis(
        hypothesis_id=hid, name="Test", description="Test hyp",
        strategy_version="v1", dataset_id="ds-001",
        symbols=("BTCUSDT",), timeframe="H4",
        feature_set_version="v1", parameter_schema={},
        entry_definition="close > prev_close", exit_definition="SL/TP",
        cost_model_version="v1", created_at=_T0,
        status=status or HypothesisStatus.DRAFT,
    )
    return h


def _split(split_type, ds_hash="abc123"):
    from trading_engine.research.models import DataSplit, SplitType
    return DataSplit(
        split_type=split_type, start=_T0, end=_T1,
        dataset_id="ds-001", dataset_hash=ds_hash,
    )


def _param_snap(params=None, ds_hash="abc123"):
    from trading_engine.research.models import ParameterSnapshot
    return ParameterSnapshot.create(
        parameters=params or {"sl": 0.02},
        dataset_id="ds-001", dataset_hash=ds_hash,
        code_version="abc1234", strategy_version="v1",
        cost_model_version="v1", feature_set_version="v1",
    )


def _run(status=None, metrics=None, split_type=None, hyp_id="HYP-A-001"):
    from trading_engine.research.models import (
        ExperimentRun, RunStatus, SplitType
    )
    return ExperimentRun(
        run_id=str(uuid.uuid4()),
        hypothesis_id=hyp_id,
        parameter_snapshot=_param_snap(),
        split=_split(split_type or SplitType.TRAIN),
        started_at=_T0, completed_at=_T0 + timedelta(seconds=5),
        status=status or RunStatus.COMPLETED,
        metrics=metrics, error_type=None, error_message=None,
        python_version="3.11.0", dependency_hash="dep123",
    )


def _metrics(
    trade_count=50,
    win_rate=0.55,
    net_pnl=Decimal("500"),
    profit_factor=2.0,
):
    from trading_engine.research.models import ExperimentMetrics
    return ExperimentMetrics(
        trade_count=trade_count,
        win_rate=win_rate,
        gross_pnl=Decimal("600"),
        net_pnl=net_pnl,
        fees=Decimal("80"),
        funding=Decimal("20"),
        slippage_total=Decimal("10"),
        profit_factor=profit_factor,
        expectancy=net_pnl / trade_count if trade_count else Decimal(0),
        avg_win=Decimal("30"),
        avg_loss=Decimal("15"),
        max_drawdown=Decimal("0.10"),
        sharpe=1.5,
        sortino=2.0,
        recovery_factor=5.0,
        avg_r=Decimal("0.5"),
        median_r=Decimal("0.4"),
    )


def _candles():
    from trading_engine.data.models import CandleRecord
    delta = timedelta(hours=4)
    result = []
    for i in range(5):
        t = _T0 + delta * i
        result.append(CandleRecord(
            symbol="BTCUSDT", timeframe="H4",
            open_time=t, close_time=t + delta,
            available_at=t + delta,
            open=Decimal("50000"),
            high=Decimal("50500"),
            low=Decimal("49500"),
            close=Decimal("50200"),
            volume=Decimal("100"),
            turnover=Decimal("5000000"),
        ))
    return result


def _noop_strategy(candles, state):
    return None


def _error_strategy(candles, state):
    raise RuntimeError("deliberate test error")


def _make_runner(holdout_lock=None):
    from trading_engine.research.registry import HypothesisRegistry
    from trading_engine.research.results import ResultsStore
    from trading_engine.research.experiments import ExperimentRunner
    registry = HypothesisRegistry()
    store = ResultsStore()
    runner = ExperimentRunner(registry, store, holdout_lock=holdout_lock)
    return runner, registry, store


# ── TestHypothesisModel ───────────────────────────────────────────────────

class TestHypothesisModel:
    def test_draft_status_on_creation(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp()
        assert h.status == HypothesisStatus.DRAFT

    def test_empty_id_raises(self):
        from trading_engine.research.models import Hypothesis, HypothesisStatus
        with pytest.raises(ValueError, match="hypothesis_id cannot be empty"):
            Hypothesis(
                hypothesis_id="   ", name="Test", description="d",
                strategy_version="v1", dataset_id="ds-001",
                symbols=("BTCUSDT",), timeframe="H4",
                feature_set_version="v1", parameter_schema={},
                entry_definition="x", exit_definition="y",
                cost_model_version="v1", created_at=_T0,
            )

    def test_empty_name_raises(self):
        from trading_engine.research.models import Hypothesis
        with pytest.raises(ValueError, match="name cannot be empty"):
            Hypothesis(
                hypothesis_id="HYP-A-001", name="  ", description="d",
                strategy_version="v1", dataset_id="ds-001",
                symbols=("BTCUSDT",), timeframe="H4",
                feature_set_version="v1", parameter_schema={},
                entry_definition="x", exit_definition="y",
                cost_model_version="v1", created_at=_T0,
            )

    def test_naive_datetime_raises(self):
        from trading_engine.research.models import Hypothesis
        naive = datetime(2024, 1, 1)  # no tzinfo
        with pytest.raises(ValueError, match="timezone-aware"):
            Hypothesis(
                hypothesis_id="HYP-A-001", name="Test", description="d",
                strategy_version="v1", dataset_id="ds-001",
                symbols=("BTCUSDT",), timeframe="H4",
                feature_set_version="v1", parameter_schema={},
                entry_definition="x", exit_definition="y",
                cost_model_version="v1", created_at=naive,
            )

    def test_immutable(self):
        h = _hyp()
        with pytest.raises(dataclasses.FrozenInstanceError):
            h.name = "changed"  # type: ignore[misc]

    def test_with_status_returns_new_object(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp()
        h2 = h.with_status(HypothesisStatus.REGISTERED)
        assert h is not h2
        assert h.status == HypothesisStatus.DRAFT
        assert h2.status == HypothesisStatus.REGISTERED


# ── TestHypothesisStatusTransitions ──────────────────────────────────────

class TestHypothesisStatusTransitions:
    def test_draft_to_registered_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp()
        h2 = h.with_status(HypothesisStatus.REGISTERED)
        assert h2.status == HypothesisStatus.REGISTERED

    def test_registered_to_running_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp(status=HypothesisStatus.REGISTERED)
        h2 = h.with_status(HypothesisStatus.RUNNING)
        assert h2.status == HypothesisStatus.RUNNING

    def test_registered_to_rejected_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp(status=HypothesisStatus.REGISTERED)
        h2 = h.with_status(HypothesisStatus.REJECTED)
        assert h2.status == HypothesisStatus.REJECTED

    def test_draft_to_running_raises(self):
        from trading_engine.research.models import HypothesisStatus, ResearchError
        h = _hyp()
        with pytest.raises(ResearchError):
            h.with_status(HypothesisStatus.RUNNING)

    def test_draft_to_supported_raises(self):
        from trading_engine.research.models import HypothesisStatus, ResearchError
        h = _hyp()
        with pytest.raises(ResearchError):
            h.with_status(HypothesisStatus.SUPPORTED)

    def test_rejected_to_any_raises(self):
        from trading_engine.research.models import HypothesisStatus, ResearchError
        h = _hyp(status=HypothesisStatus.REJECTED)
        with pytest.raises(ResearchError):
            h.with_status(HypothesisStatus.REGISTERED)

    def test_frozen_to_any_raises(self):
        from trading_engine.research.models import HypothesisStatus, ResearchError
        h = _hyp(status=HypothesisStatus.FROZEN)
        with pytest.raises(ResearchError):
            h.with_status(HypothesisStatus.REJECTED)

    def test_running_to_validated_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp(status=HypothesisStatus.RUNNING)
        h2 = h.with_status(HypothesisStatus.VALIDATED)
        assert h2.status == HypothesisStatus.VALIDATED

    def test_validated_to_supported_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp(status=HypothesisStatus.VALIDATED)
        h2 = h.with_status(HypothesisStatus.SUPPORTED)
        assert h2.status == HypothesisStatus.SUPPORTED

    def test_validated_to_rejected_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp(status=HypothesisStatus.VALIDATED)
        h2 = h.with_status(HypothesisStatus.REJECTED)
        assert h2.status == HypothesisStatus.REJECTED

    def test_inconclusive_to_registered_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp(status=HypothesisStatus.INCONCLUSIVE)
        h2 = h.with_status(HypothesisStatus.REGISTERED)
        assert h2.status == HypothesisStatus.REGISTERED

    def test_inconclusive_to_rejected_ok(self):
        from trading_engine.research.models import HypothesisStatus
        h = _hyp(status=HypothesisStatus.INCONCLUSIVE)
        h2 = h.with_status(HypothesisStatus.REJECTED)
        assert h2.status == HypothesisStatus.REJECTED


# ── TestParameterSnapshot ─────────────────────────────────────────────────

class TestParameterSnapshot:
    def test_hash_is_16_hex(self):
        snap = _param_snap()
        assert len(snap.parameter_hash) == 16
        int(snap.parameter_hash, 16)  # must be valid hex

    def test_same_params_same_hash(self):
        s1 = _param_snap({"sl": 0.02, "tp": 0.04})
        s2 = _param_snap({"sl": 0.02, "tp": 0.04})
        assert s1.parameter_hash == s2.parameter_hash

    def test_different_params_different_hash(self):
        s1 = _param_snap({"sl": 0.02})
        s2 = _param_snap({"sl": 0.03})
        assert s1.parameter_hash != s2.parameter_hash

    def test_key_order_independent(self):
        from trading_engine.research.models import ParameterSnapshot
        s1 = ParameterSnapshot.create(
            parameters={"a": 1, "b": 2},
            dataset_id="ds-001", dataset_hash="abc123",
            code_version="v1", strategy_version="v1",
            cost_model_version="v1", feature_set_version="v1",
        )
        s2 = ParameterSnapshot.create(
            parameters={"b": 2, "a": 1},
            dataset_id="ds-001", dataset_hash="abc123",
            code_version="v1", strategy_version="v1",
            cost_model_version="v1", feature_set_version="v1",
        )
        assert s1.parameter_hash == s2.parameter_hash

    def test_immutable(self):
        snap = _param_snap()
        with pytest.raises(dataclasses.FrozenInstanceError):
            snap.dataset_id = "other"  # type: ignore[misc]


# ── TestDataSplit ─────────────────────────────────────────────────────────

class TestDataSplit:
    def test_start_before_end_ok(self):
        from trading_engine.research.models import DataSplit, SplitType
        s = DataSplit(
            split_type=SplitType.TRAIN, start=_T0, end=_T1,
            dataset_id="ds-001", dataset_hash="abc",
        )
        assert s.start < s.end

    def test_start_equals_end_raises(self):
        from trading_engine.research.models import DataSplit, SplitType
        with pytest.raises(ValueError, match="start must be before end"):
            DataSplit(
                split_type=SplitType.TRAIN, start=_T0, end=_T0,
                dataset_id="ds-001", dataset_hash="abc",
            )

    def test_start_after_end_raises(self):
        from trading_engine.research.models import DataSplit, SplitType
        with pytest.raises(ValueError, match="start must be before end"):
            DataSplit(
                split_type=SplitType.TRAIN, start=_T1, end=_T0,
                dataset_id="ds-001", dataset_hash="abc",
            )

    def test_naive_datetime_raises(self):
        from trading_engine.research.models import DataSplit, SplitType
        naive_start = datetime(2024, 1, 1)
        naive_end = datetime(2024, 4, 1)
        with pytest.raises(ValueError, match="timezone-aware"):
            DataSplit(
                split_type=SplitType.TRAIN, start=naive_start, end=naive_end,
                dataset_id="ds-001", dataset_hash="abc",
            )


# ── TestHypothesisRegistry ────────────────────────────────────────────────

class TestHypothesisRegistry:
    def test_register_returns_registered_status(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.models import HypothesisStatus
        reg = HypothesisRegistry()
        result = reg.register(_hyp())
        assert result.status == HypothesisStatus.REGISTERED

    def test_duplicate_id_raises(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.models import ResearchError
        reg = HypothesisRegistry()
        reg.register(_hyp())
        with pytest.raises(ResearchError, match="already exists"):
            reg.register(_hyp())

    def test_get_unknown_raises_keyerror(self):
        from trading_engine.research.registry import HypothesisRegistry
        reg = HypothesisRegistry()
        with pytest.raises(KeyError):
            reg.get("HYP-UNKNOWN")

    def test_list_all_sorted_by_created_at(self):
        from trading_engine.research.registry import HypothesisRegistry
        reg = HypothesisRegistry()
        h1 = _hyp("HYP-A-001")
        h2 = _hyp("HYP-A-002")
        # h2 with later created_at
        h2 = dataclasses.replace(h2, created_at=_T1)
        reg.register(h2)
        reg.register(h1)
        listed = reg.list_all()
        assert listed[0].hypothesis_id == "HYP-A-001"
        assert listed[1].hypothesis_id == "HYP-A-002"

    def test_list_by_status_filters(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.models import HypothesisStatus
        reg = HypothesisRegistry()
        reg.register(_hyp("HYP-A-001"))
        reg.register(_hyp("HYP-A-002"))
        reg.transition("HYP-A-001", HypothesisStatus.RUNNING)
        registered = reg.list_by_status(HypothesisStatus.REGISTERED)
        running = reg.list_by_status(HypothesisStatus.RUNNING)
        assert len(registered) == 1
        assert len(running) == 1
        assert registered[0].hypothesis_id == "HYP-A-002"
        assert running[0].hypothesis_id == "HYP-A-001"

    def test_transition_updates_stored_hypothesis(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.models import HypothesisStatus
        reg = HypothesisRegistry()
        reg.register(_hyp())
        reg.transition("HYP-A-001", HypothesisStatus.RUNNING)
        h = reg.get("HYP-A-001")
        assert h.status == HypothesisStatus.RUNNING

    def test_invalid_transition_raises(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.models import HypothesisStatus, ResearchError
        reg = HypothesisRegistry()
        reg.register(_hyp())
        with pytest.raises(ResearchError):
            reg.transition("HYP-A-001", HypothesisStatus.SUPPORTED)

    def test_status_history_recorded(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.models import HypothesisStatus
        reg = HypothesisRegistry()
        reg.register(_hyp())
        reg.transition("HYP-A-001", HypothesisStatus.RUNNING)
        history = reg.status_history("HYP-A-001")
        assert len(history) == 2
        assert history[0][1] == HypothesisStatus.REGISTERED
        assert history[1][1] == HypothesisStatus.RUNNING

    def test_original_hypothesis_unchanged_after_transition(self):
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.models import HypothesisStatus
        reg = HypothesisRegistry()
        original = _hyp()
        reg.register(original)
        reg.transition("HYP-A-001", HypothesisStatus.RUNNING)
        # original python object should still be DRAFT (it was created as DRAFT)
        assert original.status == HypothesisStatus.DRAFT


# ── TestHoldoutLock ───────────────────────────────────────────────────────

class TestHoldoutLock:
    def test_lock_non_holdout_raises(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import ResearchError, SplitType
        train_split = _split(SplitType.TRAIN)
        with pytest.raises(ResearchError, match="Only a HOLDOUT"):
            HoldoutLock.lock(train_split)

    def test_lock_holdout_ok(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import SplitType
        holdout_split = _split(SplitType.HOLDOUT)
        lock = HoldoutLock.lock(holdout_split)
        assert lock.split is holdout_split

    def test_is_locked_true(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import SplitType
        lock = HoldoutLock.lock(_split(SplitType.HOLDOUT))
        assert lock.is_locked is True

    def test_tuning_raises(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import ResearchError, SplitType
        lock = HoldoutLock.lock(_split(SplitType.HOLDOUT))
        with pytest.raises(ResearchError, match="TUNING"):
            lock.request_use("TUNING")

    def test_parameter_selection_raises(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import ResearchError, SplitType
        lock = HoldoutLock.lock(_split(SplitType.HOLDOUT))
        with pytest.raises(ResearchError, match="PARAMETER_SELECTION"):
            lock.request_use("PARAMETER_SELECTION")

    def test_strategy_selection_raises(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import ResearchError, SplitType
        lock = HoldoutLock.lock(_split(SplitType.HOLDOUT))
        with pytest.raises(ResearchError, match="STRATEGY_SELECTION"):
            lock.request_use("STRATEGY_SELECTION")

    def test_final_evaluation_ok(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import SplitType
        lock = HoldoutLock.lock(_split(SplitType.HOLDOUT))
        lock.request_use("FINAL_EVALUATION")  # must not raise
        assert lock.is_consumed is True

    def test_second_final_evaluation_raises(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import ResearchError, SplitType
        lock = HoldoutLock.lock(_split(SplitType.HOLDOUT))
        lock.request_use("FINAL_EVALUATION")
        with pytest.raises(ResearchError, match="already consumed"):
            lock.request_use("FINAL_EVALUATION")

    def test_unknown_purpose_raises(self):
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import ResearchError, SplitType
        lock = HoldoutLock.lock(_split(SplitType.HOLDOUT))
        with pytest.raises(ResearchError, match="Unknown holdout purpose"):
            lock.request_use("WHATEVER")


# ── TestResultsStore ──────────────────────────────────────────────────────

class TestResultsStore:
    def test_save_and_get_roundtrip(self):
        from trading_engine.research.results import ResultsStore
        store = ResultsStore()
        run = _run()
        store.save(run)
        assert store.get(run.run_id) is run

    def test_duplicate_run_id_raises(self):
        from trading_engine.research.results import ResultsStore
        from trading_engine.research.models import ResearchError
        store = ResultsStore()
        run = _run()
        store.save(run)
        with pytest.raises(ResearchError, match="already exists"):
            store.save(run)

    def test_get_unknown_raises_keyerror(self):
        from trading_engine.research.results import ResultsStore
        store = ResultsStore()
        with pytest.raises(KeyError):
            store.get("no-such-run")

    def test_list_by_hypothesis_filters(self):
        from trading_engine.research.results import ResultsStore
        store = ResultsStore()
        r1 = _run(hyp_id="HYP-A-001")
        r2 = _run(hyp_id="HYP-A-002")
        r3 = _run(hyp_id="HYP-A-001")
        for r in (r1, r2, r3):
            store.save(r)
        result = store.list_by_hypothesis("HYP-A-001")
        assert len(result) == 2
        assert all(r.hypothesis_id == "HYP-A-001" for r in result)

    def test_list_by_status_filters(self):
        from trading_engine.research.results import ResultsStore
        from trading_engine.research.models import RunStatus
        store = ResultsStore()
        r_ok = _run(status=RunStatus.COMPLETED)
        r_fail = _run(status=RunStatus.FAILED)
        store.save(r_ok)
        store.save(r_fail)
        completed = store.list_by_status(RunStatus.COMPLETED)
        failed = store.list_by_status(RunStatus.FAILED)
        assert len(completed) == 1
        assert len(failed) == 1

    def test_failed_run_stored_and_retrieved(self):
        from trading_engine.research.results import ResultsStore
        from trading_engine.research.models import RunStatus
        store = ResultsStore()
        run = _run(status=RunStatus.FAILED)
        store.save(run)
        retrieved = store.get(run.run_id)
        assert retrieved.status == RunStatus.FAILED

    def test_negative_pnl_run_stored(self):
        """Negative results must be preserved."""
        from trading_engine.research.results import ResultsStore
        store = ResultsStore()
        m = _metrics(net_pnl=Decimal("-200"))
        run = _run(metrics=m)
        store.save(run)
        retrieved = store.get(run.run_id)
        assert retrieved.metrics.net_pnl == Decimal("-200")

    def test_count_accurate(self):
        from trading_engine.research.results import ResultsStore
        store = ResultsStore()
        assert store.count() == 0
        store.save(_run())
        assert store.count() == 1
        store.save(_run())
        assert store.count() == 2


# ── TestExperimentIdentity ────────────────────────────────────────────────

class TestExperimentIdentity:
    def _make_run(self, ds_hash="h1", param_hash_override=None, code_version="c1",
                  strategy_version="v1", cost_model_version="v1"):
        from trading_engine.research.models import ExperimentRun, RunStatus, SplitType
        snap = _param_snap({"sl": 0.02} if param_hash_override is None else param_hash_override, ds_hash)
        # Override code_version, strategy_version, cost_model_version in snapshot
        snap = dataclasses.replace(
            snap,
            code_version=code_version,
            strategy_version=strategy_version,
            cost_model_version=cost_model_version,
        )
        return ExperimentRun(
            run_id=str(uuid.uuid4()),
            hypothesis_id="HYP-A-001",
            parameter_snapshot=snap,
            split=_split(SplitType.TRAIN, ds_hash),
            started_at=_T0, completed_at=_T0 + timedelta(seconds=5),
            status=RunStatus.COMPLETED,
            metrics=None, error_type=None, error_message=None,
            python_version="3.11.0", dependency_hash="dep123",
        )

    def test_same_everything_same_identity(self):
        r1 = self._make_run()
        r2 = self._make_run()
        assert r1.experiment_identity() == r2.experiment_identity()

    def test_different_dataset_hash_different_identity(self):
        r1 = self._make_run(ds_hash="h1")
        r2 = self._make_run(ds_hash="h2")
        assert r1.experiment_identity() != r2.experiment_identity()

    def test_different_param_hash_different_identity(self):
        r1 = self._make_run(param_hash_override={"sl": 0.02})
        r2 = self._make_run(param_hash_override={"sl": 0.05})
        assert r1.experiment_identity() != r2.experiment_identity()

    def test_different_code_version_different_identity(self):
        r1 = self._make_run(code_version="c1")
        r2 = self._make_run(code_version="c2")
        assert r1.experiment_identity() != r2.experiment_identity()

    def test_different_strategy_version_different_identity(self):
        r1 = self._make_run(strategy_version="v1")
        r2 = self._make_run(strategy_version="v2")
        assert r1.experiment_identity() != r2.experiment_identity()


# ── TestEdgeEvaluator ─────────────────────────────────────────────────────

class TestEdgeEvaluator:
    def test_failed_run_returns_inconclusive(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import EdgeVerdict, RunStatus
        evaluator = EdgeEvaluator()
        run = _run(status=RunStatus.FAILED)
        result = evaluator.evaluate(run)
        assert result.verdict == EdgeVerdict.INCONCLUSIVE
        assert "FAILED" in result.reasoning or "status" in result.reasoning.lower()

    def test_zero_trades_returns_inconclusive(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import EdgeVerdict, RunStatus
        evaluator = EdgeEvaluator()
        m = _metrics(trade_count=0, win_rate=0.0, net_pnl=Decimal(0), profit_factor=0.0)
        run = _run(metrics=m)
        result = evaluator.evaluate(run)
        assert result.verdict == EdgeVerdict.INCONCLUSIVE

    def test_negative_pnl_returns_rejected(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import EdgeVerdict
        evaluator = EdgeEvaluator()
        m = _metrics(trade_count=50, net_pnl=Decimal("-100"), profit_factor=0.8)
        run = _run(metrics=m)
        result = evaluator.evaluate(run)
        assert result.verdict == EdgeVerdict.REJECTED

    def test_insufficient_trades_returns_inconclusive(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import EdgeVerdict
        evaluator = EdgeEvaluator()
        m = _metrics(trade_count=5, net_pnl=Decimal("100"), profit_factor=2.0)
        run = _run(metrics=m)
        result = evaluator.evaluate(run)
        assert result.verdict == EdgeVerdict.INCONCLUSIVE

    def test_supported_verdict_on_good_metrics(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import EdgeVerdict
        evaluator = EdgeEvaluator()
        m = _metrics(trade_count=50, win_rate=0.55, net_pnl=Decimal("500"), profit_factor=2.0)
        run = _run(metrics=m)
        result = evaluator.evaluate(run)
        assert result.verdict == EdgeVerdict.SUPPORTED

    def test_weak_verdict_on_partial_metrics(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import EdgeVerdict
        evaluator = EdgeEvaluator()
        # enough trades (>= 10), positive pnl, but below SUPPORTED thresholds
        m = _metrics(trade_count=15, win_rate=0.42, net_pnl=Decimal("50"), profit_factor=1.2)
        run = _run(metrics=m)
        result = evaluator.evaluate(run)
        assert result.verdict == EdgeVerdict.WEAK

    def test_holdout_without_is_final_raises(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import ResearchError, SplitType
        evaluator = EdgeEvaluator()
        run = _run(split_type=SplitType.HOLDOUT)
        with pytest.raises(ResearchError, match="is_final=True"):
            evaluator.evaluate(run, is_final=False)

    def test_holdout_without_lock_raises(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.models import ResearchError, SplitType
        evaluator = EdgeEvaluator()
        run = _run(split_type=SplitType.HOLDOUT)
        with pytest.raises(ResearchError, match="HoldoutLock required"):
            evaluator.evaluate(run, holdout_lock=None, is_final=True)

    def test_holdout_final_evaluation_ok(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import SplitType
        evaluator = EdgeEvaluator()
        holdout_split = _split(SplitType.HOLDOUT)
        lock = HoldoutLock.lock(holdout_split)
        m = _metrics(trade_count=50, win_rate=0.55, net_pnl=Decimal("500"), profit_factor=2.0)
        run = _run(metrics=m, split_type=SplitType.HOLDOUT)
        result = evaluator.evaluate(run, holdout_lock=lock, is_final=True)
        assert result.is_final_evaluation is True
        assert result.verdict is not None

    def test_holdout_consumed_after_evaluation(self):
        from trading_engine.research.validation import EdgeEvaluator
        from trading_engine.research.holdout import HoldoutLock
        from trading_engine.research.models import ResearchError, SplitType
        evaluator = EdgeEvaluator()
        holdout_split = _split(SplitType.HOLDOUT)
        lock = HoldoutLock.lock(holdout_split)
        m = _metrics(trade_count=50, win_rate=0.55, net_pnl=Decimal("500"), profit_factor=2.0)
        run1 = _run(metrics=m, split_type=SplitType.HOLDOUT)
        run2 = _run(metrics=m, split_type=SplitType.HOLDOUT)
        evaluator.evaluate(run1, holdout_lock=lock, is_final=True)
        with pytest.raises(ResearchError, match="already consumed"):
            evaluator.evaluate(run2, holdout_lock=lock, is_final=True)


# ── TestExperimentRunner ──────────────────────────────────────────────────

class TestExperimentRunner:
    def test_successful_run_stored(self):
        from trading_engine.research.models import RunStatus, SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner()
        registry.register(_hyp())
        run = runner.run(
            hypothesis=_hyp(),
            candles=_candles(),
            split=_split(SplitType.TRAIN),
            strategy=_noop_strategy,
            parameters={"sl": 0.02},
            backtest_config=BacktestConfig(),
            dataset_hash="abc123",
            code_version="abc1234",
        )
        assert run.status == RunStatus.COMPLETED
        assert store.get(run.run_id) is run

    def test_failed_run_stored_on_error(self):
        from trading_engine.research.models import RunStatus, SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner()
        registry.register(_hyp())
        run = runner.run(
            hypothesis=_hyp(),
            candles=_candles(),
            split=_split(SplitType.TRAIN),
            strategy=_error_strategy,
            parameters={},
            backtest_config=BacktestConfig(),
            dataset_hash="abc123",
            code_version="abc1234",
        )
        assert run.status == RunStatus.FAILED
        assert run.error_type == "RuntimeError"
        assert "deliberate test error" in run.error_message
        assert store.count() == 1

    def test_dataset_hash_mismatch_raises(self):
        from trading_engine.research.models import ResearchError, SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner()
        registry.register(_hyp())
        with pytest.raises(ResearchError, match="hash mismatch"):
            runner.run(
                hypothesis=_hyp(),
                candles=_candles(),
                split=_split(SplitType.TRAIN, "abc123"),
                strategy=_noop_strategy,
                parameters={},
                backtest_config=BacktestConfig(),
                dataset_hash="WRONG_HASH",
                code_version="abc1234",
            )

    def test_dataset_id_mismatch_raises(self):
        from trading_engine.research.models import DataSplit, ResearchError, SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner()
        registry.register(_hyp())
        wrong_split = DataSplit(
            split_type=SplitType.TRAIN, start=_T0, end=_T1,
            dataset_id="ds-DIFFERENT", dataset_hash="abc123",
        )
        with pytest.raises(ResearchError, match="Dataset ID mismatch"):
            runner.run(
                hypothesis=_hyp(),
                candles=_candles(),
                split=wrong_split,
                strategy=_noop_strategy,
                parameters={},
                backtest_config=BacktestConfig(),
                dataset_hash="abc123",
                code_version="abc1234",
            )

    def test_holdout_split_raises_without_lock(self):
        from trading_engine.research.models import ResearchError, SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner(holdout_lock=None)
        registry.register(_hyp())
        with pytest.raises(ResearchError, match="no HoldoutLock"):
            runner.run(
                hypothesis=_hyp(),
                candles=_candles(),
                split=_split(SplitType.HOLDOUT),
                strategy=_noop_strategy,
                parameters={},
                backtest_config=BacktestConfig(),
                dataset_hash="abc123",
                code_version="abc1234",
            )

    def test_run_transitions_hypothesis_to_running(self):
        from trading_engine.research.models import HypothesisStatus, SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner()
        registry.register(_hyp())
        runner.run(
            hypothesis=_hyp(),
            candles=_candles(),
            split=_split(SplitType.TRAIN),
            strategy=_noop_strategy,
            parameters={},
            backtest_config=BacktestConfig(),
            dataset_hash="abc123",
            code_version="abc1234",
        )
        assert registry.get("HYP-A-001").status == HypothesisStatus.RUNNING

    def test_parameters_frozen_in_run(self):
        from trading_engine.research.models import SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner()
        registry.register(_hyp())
        params = {"sl": 0.02, "tp": 0.06}
        run = runner.run(
            hypothesis=_hyp(),
            candles=_candles(),
            split=_split(SplitType.TRAIN),
            strategy=_noop_strategy,
            parameters=params,
            backtest_config=BacktestConfig(),
            dataset_hash="abc123",
            code_version="abc1234",
        )
        assert run.parameter_snapshot.parameters == {"sl": 0.02, "tp": 0.06}
        assert len(run.parameter_snapshot.parameter_hash) == 16

    def test_two_runs_same_hypothesis_stored_separately(self):
        from trading_engine.research.models import SplitType
        from trading_engine.backtest.engine import BacktestConfig
        runner, registry, store = _make_runner()
        registry.register(_hyp())
        r1 = runner.run(
            hypothesis=_hyp(),
            candles=_candles(),
            split=_split(SplitType.TRAIN),
            strategy=_noop_strategy,
            parameters={"sl": 0.02},
            backtest_config=BacktestConfig(),
            dataset_hash="abc123",
            code_version="abc1234",
        )
        r2 = runner.run(
            hypothesis=_hyp(),
            candles=_candles(),
            split=_split(SplitType.TRAIN),
            strategy=_noop_strategy,
            parameters={"sl": 0.03},
            backtest_config=BacktestConfig(),
            dataset_hash="abc123",
            code_version="abc1234",
        )
        assert r1.run_id != r2.run_id
        assert store.count() == 2
        runs = store.list_by_hypothesis("HYP-A-001")
        assert len(runs) == 2
