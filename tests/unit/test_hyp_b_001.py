from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import ResearchError
from trading_engine.research.hypotheses.hyp_b_001 import (
    BREAKOUT_LOOKBACK,
    BreakoutRetestEvent,
    detect_breakout_retest_events,
)


UTC = timezone.utc
BASE = datetime(2024, 1, 1, tzinfo=UTC)


def candle(i, close, high=None, low=None):
    p = Decimal(str(close))
    h = Decimal(str(high if high is not None else close + 100))
    l = Decimal(str(low if low is not None else close - 100))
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
        turnover=Decimal("6500000"),
    )


def flat(n, price=65000):
    return [candle(i, price) for i in range(n)]


def test_long_breakout_retest_confirmation_sequence():
    candles = flat(20)

    # breakout: close > previous high 65100
    candles.append(candle(20, 65200, high=65300, low=65150))

    # retest: trades back to broken level, but does not invalidate
    candles.append(candle(21, 65100, high=65200, low=65050))

    # confirmation: close back above level
    candles.append(candle(22, 65300, high=65400, low=65200))

    longs, shorts = detect_breakout_retest_events(candles)

    assert len(longs) == 1
    assert len(shorts) == 0

    event = longs[0]
    assert isinstance(event, BreakoutRetestEvent)
    assert event.direction == "LONG"
    assert event.breakout_candle_index == 20
    assert event.retest_candle_index == 21
    assert event.confirmation_candle_index == 22
    assert event.no_lookahead_verified is True


def test_confirmation_cannot_be_same_candle_as_retest():
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))

    # Retest candle closes above level, but it is still the retest candle.
    candles.append(candle(21, 65200, high=65300, low=65050))

    longs, _ = detect_breakout_retest_events(candles)

    assert longs == []


def test_invalidation_after_breakout_blocks_sequence():
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))

    # 0.1% invalidation threshold around 65100.
    candles.append(candle(21, 65000, high=65100, low=64900))

    candles.append(candle(22, 65300, high=65400, low=65200))

    longs, _ = detect_breakout_retest_events(candles)

    assert longs == []


def test_retest_must_happen_after_breakout():
    candles = flat(20)

    # No breakout at this point; touching 65100 must not create HYP-B event.
    candles.append(candle(20, 65050, high=65100, low=64950))
    candles.append(candle(21, 65300, high=65400, low=65200))

    longs, _ = detect_breakout_retest_events(candles)

    assert longs == []


def test_short_breakout_retest_confirmation_sequence():
    candles = flat(20)

    # previous low = 64900
    candles.append(candle(20, 64800, high=64850, low=64700))

    # retest toward broken level
    candles.append(candle(21, 64900, high=64950, low=64800))

    # confirmation below level
    candles.append(candle(22, 64750, high=64800, low=64650))

    _, shorts = detect_breakout_retest_events(candles)

    assert len(shorts) == 1
    assert shorts[0].direction == "SHORT"
    assert shorts[0].breakout_candle_index == 20
    assert shorts[0].retest_candle_index == 21
    assert shorts[0].confirmation_candle_index == 22


def test_invalid_parameters_rejected():
    with pytest.raises(ResearchError):
        detect_breakout_retest_events([], lookback=0)

    with pytest.raises(ResearchError):
        detect_breakout_retest_events([], retest_tolerance=Decimal("-0.1"))

    with pytest.raises(ResearchError):
        detect_breakout_retest_events([], invalidation_tolerance=Decimal("-0.1"))


def test_warmup_requires_full_breakout_lookback():
    candles = flat(BREAKOUT_LOOKBACK - 1)
    longs, shorts = detect_breakout_retest_events(candles)

    assert longs == []
    assert shorts == []


# ── No-lookahead / available_at tests ─────────────────────────────────────────

def test_breakout_level_excludes_current_bar():
    # Critical no-lookahead test: the breakout level at bar i uses only bars [i-lookback, i-1].
    # Bar i's own high is NOT included in the level calculation.
    #
    # Setup: bars 0-19 all have high=65100 (resistance = 65100).
    # Bar 20: high=70000 but close=65200.
    #   - If current bar's high WERE included: level = max(65100,...,70000) = 70000.
    #     close=65200 < 70000 → no breakout.
    #   - Correctly excluding bar 20's high: level = max(65100,...,65100) = 65100.
    #     close=65200 > 65100 → breakout fires!
    #
    # We verify the breakout DOES fire, which proves bar 20's own high is excluded.
    base = flat(20)
    base.append(candle(20, 65200, high=70000, low=65150))  # bar 20: high far above close
    base.append(candle(21, 65100, high=65200, low=65050))  # retest
    base.append(candle(22, 65300, high=65400, low=65200))  # confirmation

    longs, _ = detect_breakout_retest_events(base)

    # If current-bar high were included, no breakout would fire.
    # The event existing proves the level used [0:20], not [0:21].
    assert len(longs) == 1
    assert longs[0].breakout_level == 65100  # prior-bar max, not bar20's high of 70000
    assert longs[0].breakout_candle_index == 20


def test_confirmation_available_at_matches_confirmation_candle():
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))
    candles.append(candle(21, 65100, high=65200, low=65050))
    confirm_candle = candle(22, 65300, high=65400, low=65200)
    candles.append(confirm_candle)

    longs, _ = detect_breakout_retest_events(candles)

    assert len(longs) == 1
    assert longs[0].confirmation_available_at == confirm_candle.available_at


def test_retest_available_at_matches_retest_candle():
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))
    retest_c = candle(21, 65100, high=65200, low=65050)
    candles.append(retest_c)
    candles.append(candle(22, 65300, high=65400, low=65200))

    longs, _ = detect_breakout_retest_events(candles)

    assert len(longs) == 1
    assert longs[0].retest_available_at == retest_c.available_at


def test_confirmation_available_at_strictly_after_breakout():
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))
    candles.append(candle(21, 65100, high=65200, low=65050))
    candles.append(candle(22, 65300, high=65400, low=65200))

    longs, _ = detect_breakout_retest_events(candles)

    assert len(longs) == 1
    event = longs[0]
    assert event.confirmation_available_at > event.retest_available_at
    assert event.retest_available_at > event.breakout_available_at


# ── Tolerance boundary tests ───────────────────────────────────────────────────

def test_retest_exactly_at_tolerance_boundary_detected():
    # Tolerance = 0.001 (0.1%). Broken level = 65100.
    # Lower bound = 65100 * 0.999 = 65034.9
    # Set low = 65035 (just above boundary) — should still touch the band
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))
    # low = 65035 ≈ 65100 * 0.999 — touches lower edge of tolerance band
    candles.append(candle(21, 65100, high=65200, low=65035))
    candles.append(candle(22, 65300, high=65400, low=65200))

    longs, _ = detect_breakout_retest_events(candles)

    assert len(longs) == 1


def test_retest_far_from_level_not_detected():
    # Price never comes close to the broken level
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))
    # Bar 21: closes far above level (65500), never retests
    candles.append(candle(21, 65500, high=65600, low=65400))
    candles.append(candle(22, 65700, high=65800, low=65600))

    longs, _ = detect_breakout_retest_events(candles)

    # No retest event because price never returned to level ±tolerance
    assert longs == []


# ── Single-sequence-per-breakout test ──────────────────────────────────────────

def test_only_first_retest_sequence_emitted_per_breakout():
    # After a breakout, only the first completed retest+confirmation sequence
    # should produce an event — not a second retest afterward.
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))  # breakout
    candles.append(candle(21, 65100, high=65200, low=65050))  # retest 1
    candles.append(candle(22, 65300, high=65400, low=65200))  # confirmation → event
    candles.append(candle(23, 65100, high=65200, low=65050))  # retest 2 (ignored)
    candles.append(candle(24, 65300, high=65400, low=65200))  # would-be confirmation 2

    longs, _ = detect_breakout_retest_events(candles)

    # Only 1 event from this one breakout
    assert len(longs) == 1
    assert longs[0].confirmation_candle_index == 22


# ── Short invalidation test ────────────────────────────────────────────────────

def test_short_invalidation_blocks_sequence():
    # SHORT breakout below 64900, then price closes strongly back above level → invalid
    candles = flat(20)
    candles.append(candle(20, 64800, high=64850, low=64700))  # short breakout
    # Invalidation: close > 64900 * (1 + 0.001) = 64964.9
    candles.append(candle(21, 65000, high=65100, low=64900))  # invalidated
    candles.append(candle(22, 64750, high=64800, low=64650))  # too late

    _, shorts = detect_breakout_retest_events(candles)

    assert shorts == []


# ── LONG / SHORT independence test ────────────────────────────────────────────

def test_long_and_short_events_are_independent():
    # Two separate sequences: one LONG event at bar 25+, one SHORT at bar 50+
    # They should not interfere with each other.
    long_seq = flat(20)
    long_seq.append(candle(20, 65200, high=65300, low=65150))
    long_seq.append(candle(21, 65100, high=65200, low=65050))
    long_seq.append(candle(22, 65300, high=65400, low=65200))

    short_seq = flat(20)
    short_seq.append(candle(20, 64800, high=64850, low=64700))
    short_seq.append(candle(21, 64900, high=64950, low=64800))
    short_seq.append(candle(22, 64750, high=64800, low=64650))

    longs_only, _ = detect_breakout_retest_events(long_seq)
    _, shorts_only = detect_breakout_retest_events(short_seq)

    assert len(longs_only) == 1
    assert len(shorts_only) == 1
    assert longs_only[0].direction == "LONG"
    assert shorts_only[0].direction == "SHORT"


# ── Parameter hash / snapshot tests ───────────────────────────────────────────

from trading_engine.research.hypotheses.hyp_b_001 import (
    make_parameter_snapshot, make_hypothesis,
    BREAKOUT_LOOKBACK as _LOOKBACK, HORIZONS as _HORIZONS,
    RETEST_TOLERANCE as _RTOL, INVALIDATION_TOLERANCE as _ITOL,
    HYP_B_001_ID as _HYP_B_ID,
)
from trading_engine.research.models import ParameterSnapshot, SplitType, DataSplit


def test_make_parameter_snapshot_returns_instance():
    snap = make_parameter_snapshot("ds-test", "abc123")
    assert isinstance(snap, ParameterSnapshot)
    assert snap.dataset_id == "ds-test"
    assert snap.dataset_hash == "abc123"


def test_parameter_hash_is_deterministic():
    snap1 = make_parameter_snapshot("ds-test", "abc123")
    snap2 = make_parameter_snapshot("ds-test", "abc123")
    assert snap1.parameter_hash == snap2.parameter_hash


def test_parameter_hash_stable_across_different_dataset_hashes():
    # parameter_hash is computed only from parameters dict (not dataset_hash).
    # This is by design: the same model logic on different datasets → same parameter_hash.
    # Uniqueness across datasets is captured by experiment_identity (dataset_hash + parameter_hash).
    snap1 = make_parameter_snapshot("ds-test", "abc123")
    snap2 = make_parameter_snapshot("ds-test", "different_hash")
    assert snap1.parameter_hash == snap2.parameter_hash
    # But dataset_hash fields differ
    assert snap1.dataset_hash != snap2.dataset_hash


def test_parameter_snapshot_contains_all_parameters():
    snap = make_parameter_snapshot("ds-test", "abc123")
    assert "breakout_lookback" in snap.parameters
    assert "retest_tolerance" in snap.parameters
    assert "invalidation_tolerance" in snap.parameters
    assert "horizons" in snap.parameters


# ── Registry test ─────────────────────────────────────────────────────────────

from trading_engine.research.registry import HypothesisRegistry
from trading_engine.research.models import HypothesisStatus


def test_hyp_b_hypothesis_can_be_registered():
    registry = HypothesisRegistry()
    hyp = make_hypothesis("ds-test")
    registered = registry.register(hyp)
    assert registered.status == HypothesisStatus.REGISTERED
    assert registered.hypothesis_id == _HYP_B_ID


def test_hyp_b_duplicate_registration_raises():
    from trading_engine.research.models import ResearchError
    registry = HypothesisRegistry()
    hyp = make_hypothesis("ds-test")
    registry.register(hyp)
    with pytest.raises(ResearchError):
        registry.register(make_hypothesis("ds-test"))


# ── Study runner tests ─────────────────────────────────────────────────────────

from trading_engine.research.results import ResultsStore
from trading_engine.research.hypotheses.study_runner_b import HypBStudyRunner


def _make_train_split() -> DataSplit:
    return DataSplit(
        split_type=SplitType.TRAIN,
        start=BASE,
        end=BASE + timedelta(hours=4 * 200),
        dataset_id="ds-test",
        dataset_hash="abc123",
    )


def _make_event_candles(n_extra: int = 40) -> list:
    """
    Minimal candle set containing one LONG HYP-B event:
    20 flat bars + breakout + retest + confirmation + n_extra bars for forward return.
    """
    cs = flat(20)
    cs.append(candle(20, 65200, high=65300, low=65150))  # breakout
    cs.append(candle(21, 65100, high=65200, low=65050))  # retest
    cs.append(candle(22, 65300, high=65400, low=65200))  # confirmation
    for i in range(23, 23 + n_extra):
        cs.append(candle(i, 65300 + (i - 22) * 10))
    return cs


def test_study_runner_stores_run_on_completion():
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    candles = _make_event_candles(40)
    split = _make_train_split()

    runner.run(candles=candles, dataset_id="ds-test", dataset_hash="abc123", split=split)

    assert store.count() == 1
    runs = store.list_by_hypothesis(_HYP_B_ID)
    assert len(runs) == 1


def test_study_runner_stores_failed_run_on_error():
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    split = _make_train_split()

    # Empty candles → FAILED
    runner.run(candles=[], dataset_id="ds-test", dataset_hash="abc123", split=split)

    assert store.count() == 1
    from trading_engine.research.models import RunStatus
    runs = store.list_by_status(RunStatus.FAILED)
    assert len(runs) == 1


def test_study_runner_multiple_testing_tracker_populated():
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    candles = _make_event_candles(40)
    split = _make_train_split()

    report = runner.run(
        candles=candles, dataset_id="ds-test", dataset_hash="abc123",
        split=split, run_walk_forward=False, run_cost_stress=False,
    )

    assert report.multiple_testing_tracker is not None
    assert report.bonferroni_threshold is not None


def test_study_runner_baseline_a_populated():
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    candles = _make_event_candles(40)
    split = _make_train_split()

    report = runner.run(
        candles=candles, dataset_id="ds-test", dataset_hash="abc123",
        split=split, run_walk_forward=False, run_cost_stress=False,
    )

    assert report.baseline_a  # non-empty dict
    for h in [4, 8, 16, 32]:
        if h < 40:  # only check horizons that fit the candle set
            assert h in report.baseline_a


def test_study_runner_zero_events_returns_inconclusive():
    from trading_engine.research.models import EdgeVerdict
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    # Flat candles — no breakout → no retest → no HYP-B event
    candles = flat(60)
    split = _make_train_split()

    report = runner.run(
        candles=candles, dataset_id="ds-test", dataset_hash="abc123",
        split=split, run_walk_forward=False, run_cost_stress=False,
    )

    assert report.long_event_count == 0
    assert report.short_event_count == 0
    assert report.final_verdict == EdgeVerdict.INCONCLUSIVE


def test_study_runner_cost_stress_populated_when_events_exist():
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    candles = _make_event_candles(40)
    split = _make_train_split()

    report = runner.run(
        candles=candles, dataset_id="ds-test", dataset_hash="abc123",
        split=split, run_walk_forward=False, run_cost_stress=True,
    )

    assert report.cost_stress_summary
    # Should have results at all four multipliers
    assert 1.0 in report.cost_stress_summary
    assert 2.0 in report.cost_stress_summary


def test_study_runner_walk_forward_returns_result():
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    # Need enough candles for at least one WF window: 200 train + 50 test
    candles = flat(260)
    split = _make_train_split()

    report = runner.run(
        candles=candles, dataset_id="ds-test", dataset_hash="abc123",
        split=split, run_walk_forward=True, run_cost_stress=False,
        wf_train_bars=200, wf_test_bars=50,
    )

    assert report.walk_forward_result is not None
    assert report.walk_forward_result.total_windows >= 1


def test_deterministic_experiment_identity():
    """Same dataset + same parameters → same parameter_hash."""
    snap1 = make_parameter_snapshot("bybit-btcusdt-h4", "e182346101e28d26")
    snap2 = make_parameter_snapshot("bybit-btcusdt-h4", "e182346101e28d26")
    assert snap1.parameter_hash == snap2.parameter_hash


def test_study_runner_report_has_correct_hypothesis_id():
    store = ResultsStore()
    runner = HypBStudyRunner(HypothesisRegistry(), store)
    candles = _make_event_candles(40)
    split = _make_train_split()

    report = runner.run(
        candles=candles, dataset_id="ds-test", dataset_hash="abc123",
        split=split, run_walk_forward=False, run_cost_stress=False,
    )

    assert report.hypothesis_id == _HYP_B_ID
