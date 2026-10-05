"""
Tests for research framework: event_study, walk_forward, robustness, statistics.
At least 70 tests. All datetimes UTC-aware. Decimal for prices.
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import uuid

import pytest

_UTC = timezone.utc
_BASE = datetime(2024, 10, 1, tzinfo=_UTC)


def _candle(i: int, close: float = 65000.0, high_offset: float = 200.0, low_offset: float = 200.0):
    from trading_engine.data.models import CandleRecord
    from trading_engine.data.alignment import candle_available_at
    open_time = _BASE + timedelta(hours=4 * i)
    close_time = candle_available_at(open_time, "H4")
    p = Decimal(str(close))
    return CandleRecord(
        symbol="BTCUSDT", timeframe="H4",
        open_time=open_time, close_time=close_time, available_at=close_time,
        open=p, high=p + Decimal(str(high_offset)),
        low=p - Decimal(str(low_offset)), close=p,
        volume=Decimal("100"), turnover=Decimal("6500000"),
    )


def _candles(n: int) -> list:
    return [_candle(i) for i in range(n)]


def _no_op_strategy(candles, state):
    return None


def _profitable_candles(n: int) -> list:
    """Candles with high=close+1000, so TP at close+800 is always within range."""
    return [_candle(i, close=65000.0, high_offset=1000.0, low_offset=200.0) for i in range(n)]


def _profitable_strategy(candles, state):
    """LONG market order: TP at close+800 (within high=close+1000), SL far below."""
    from trading_engine.backtest.models import BacktestOrder, OrderType
    from trading_engine.journal.models import Side
    c = candles[-1]
    return BacktestOrder(
        order_id=str(uuid.uuid4()),
        symbol=c.symbol,
        side=Side.LONG,
        order_type=OrderType.MARKET,
        quantity=Decimal("0.1"),
        limit_price=None,
        sl_price=c.close - Decimal("10000"),
        tp_price=c.close + Decimal("800"),
        created_at=c.close_time,
        strategy_version="test-profitable",
        signal_price=c.close,
    )


def _make_record(test_id: str, p_value=None, hypothesis_id: str = "H1"):
    from trading_engine.research.statistics import MultipleTestingRecord
    return MultipleTestingRecord(
        test_id=test_id,
        hypothesis_id=hypothesis_id,
        research_family="F1",
        p_value=p_value,
        test_statistic=1.0 if p_value is not None else None,
        n_observations=100,
    )


# ---------------------------------------------------------------------------
# TestEventStudyEngine
# ---------------------------------------------------------------------------

class TestEventStudyEngine:

    def test_empty_event_list_returns_empty_valid_count(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = _candles(5)
        engine = EventStudyEngine(
            event_times=[], candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].valid_count == 0
        assert results[1].event_count == 0

    def test_single_event_horizon_1_correct_return(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = [_candle(0, close=100.0), _candle(1, close=110.0)]
        engine = EventStudyEngine(
            event_times=[candles[0].available_at], candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].valid_count == 1
        assert abs(float(results[1].mean_return) - 0.1) < 1e-6

    def test_event_at_last_candle_has_no_forward_data(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = _candles(3)
        engine = EventStudyEngine(
            event_times=[candles[-1].available_at], candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].valid_count == 0
        assert results[1].mean_return is None

    def test_positive_return_win_rate_1(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = [_candle(0, close=100.0), _candle(1, close=110.0)]
        engine = EventStudyEngine(
            event_times=[candles[0].available_at], candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].win_rate == 1.0

    def test_negative_return_win_rate_0(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = [_candle(0, close=110.0), _candle(1, close=100.0)]
        engine = EventStudyEngine(
            event_times=[candles[0].available_at], candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].win_rate == 0.0

    def test_mixed_returns_win_rate_05(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = [
            _candle(0, close=100.0), _candle(1, close=110.0),
            _candle(2, close=90.0),
        ]
        event_times = [candles[0].available_at, candles[1].available_at]
        engine = EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].win_rate == 0.5

    def test_mean_return_correct(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = [_candle(0, close=100.0), _candle(1, close=110.0)]
        engine = EventStudyEngine(
            event_times=[candles[0].available_at], candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert abs(float(results[1].mean_return) - 0.1) < 1e-6

    def test_median_return_correct(self):
        from trading_engine.research.event_study import EventStudyEngine
        # Returns: 0.1, 0.0, -0.1 → median = 0.0
        candles = [
            _candle(0, close=100.0), _candle(1, close=110.0),
            _candle(2, close=110.0), _candle(3, close=99.0),
        ]
        event_times = [
            candles[0].available_at,  # return = (110-100)/100 = 0.1
            candles[1].available_at,  # return = (110-110)/110 = 0.0
            candles[2].available_at,  # return = (99-110)/110 ≈ -0.1
        ]
        engine = EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert abs(float(results[1].median_return) - 0.0) < 1e-5

    def test_multiple_horizons_independent(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = _candles(10)
        engine = EventStudyEngine(
            event_times=[candles[0].available_at], candles=candles, horizons=[1, 3, 5], hypothesis_id="H1"
        )
        results = engine.run()
        assert set(results.keys()) == {1, 3, 5}

    def test_empty_candles_raises(self):
        from trading_engine.research.event_study import EventStudyEngine
        from trading_engine.research.models import ResearchError
        with pytest.raises(ResearchError):
            EventStudyEngine(event_times=[], candles=[], horizons=[1], hypothesis_id="H1")

    def test_invalid_horizon_zero_raises(self):
        from trading_engine.research.event_study import EventStudyEngine
        from trading_engine.research.models import ResearchError
        with pytest.raises(ResearchError):
            EventStudyEngine(event_times=[], candles=_candles(3), horizons=[0], hypothesis_id="H1")

    def test_negative_horizon_raises(self):
        from trading_engine.research.event_study import EventStudyEngine
        from trading_engine.research.models import ResearchError
        with pytest.raises(ResearchError):
            EventStudyEngine(event_times=[], candles=_candles(3), horizons=[-1], hypothesis_id="H1")

    def test_event_time_not_in_candles_ignored(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = _candles(5)
        fake_time = _BASE + timedelta(hours=9999)
        engine = EventStudyEngine(
            event_times=[fake_time], candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].valid_count == 0
        assert results[1].event_count == 1

    def test_skew_none_when_fewer_than_3_samples(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = [_candle(0, close=100.0), _candle(1, close=110.0), _candle(2, close=120.0)]
        event_times = [candles[0].available_at, candles[1].available_at]
        engine = EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].skew is None

    def test_kurtosis_none_when_fewer_than_4_samples(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = _candles(5)
        event_times = [candles[0].available_at, candles[1].available_at, candles[2].available_at]
        engine = EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].kurtosis is None

    def test_worst_best_correct(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = [_candle(0, close=100.0), _candle(1, close=110.0), _candle(2, close=90.0)]
        event_times = [candles[0].available_at, candles[1].available_at]
        engine = EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        r = results[1]
        assert float(r.best_return) > float(r.worst_return)
        assert float(r.best_return) > 0
        assert float(r.worst_return) < 0

    def test_event_count_matches_event_times_len(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = _candles(10)
        event_times = [candles[i].available_at for i in range(5)]
        engine = EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[1], hypothesis_id="H1"
        )
        results = engine.run()
        assert results[1].event_count == 5

    def test_result_has_correct_hypothesis_id(self):
        from trading_engine.research.event_study import EventStudyEngine
        candles = _candles(5)
        engine = EventStudyEngine(
            event_times=[], candles=candles, horizons=[1], hypothesis_id="HYP-TEST-001"
        )
        results = engine.run()
        assert results[1].hypothesis_id == "HYP-TEST-001"

    def test_valid_count_less_when_horizon_exceeds_data(self):
        from trading_engine.research.event_study import EventStudyEngine
        # 3 candles, 3 events, horizon=2: event at candle 1 → need candle 3 (doesn't exist)
        candles = _candles(3)
        event_times = [c.available_at for c in candles]
        engine = EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[2], hypothesis_id="H1"
        )
        results = engine.run()
        # candle 0 → fwd at 2 ✓, candle 1 → fwd at 3 ✗, candle 2 → fwd at 4 ✗
        assert results[2].valid_count == 1
        assert results[2].event_count == 3


# ---------------------------------------------------------------------------
# TestWalkForwardEngine
# ---------------------------------------------------------------------------

class TestWalkForwardEngine:

    def test_enough_windows_created(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.total_windows == 8

    def test_window_ids_sequential(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.windows[0].window_id == "WF-01"
        assert result.windows[1].window_id == "WF-02"

    def test_non_overlapping_test_windows(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        windows = result.windows
        for i in range(len(windows) - 1):
            assert windows[i + 1].test_start >= windows[i].test_end

    def test_train_bars_correct(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.windows[0].train_candle_count == 10

    def test_test_bars_correct(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.windows[0].test_candle_count == 5

    def test_purge_bars_gap_applied(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5, purge_bars=2,
        )
        result = engine.run()
        w = result.windows[0]
        # With purge_bars=2, test_start should be after train_end
        assert w.test_start > w.train_end

    def test_no_windows_if_insufficient_data(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(20)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=15, test_bars=10,
        )
        result = engine.run()
        assert result.total_windows == 0

    def test_failed_window_recorded(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig

        def _bad_strategy(candles, state):
            raise RuntimeError("intentional failure")

        candles = _candles(30)
        engine = WalkForwardEngine(
            candles=candles, strategy=_bad_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.failed_windows > 0
        assert any(w.status == "FAILED" for w in result.windows)

    def test_aggregate_win_rate_correct(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.aggregate_win_rate == 0.0

    def test_window_win_rate_computed(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.window_win_rate == 0.0

    def test_completed_vs_failed_count(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig

        def _always_fail(candles, state):
            raise RuntimeError("always fail")

        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_always_fail,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.completed_windows == 0
        assert result.failed_windows == 8
        assert result.aggregate_win_rate is None

    def test_zero_step_raises(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        from trading_engine.research.models import ResearchError
        with pytest.raises(ResearchError):
            WalkForwardEngine(
                candles=_candles(50), strategy=_no_op_strategy,
                backtest_config=BacktestConfig(), hypothesis_id="H1",
                train_bars=10, test_bars=5, step_bars=0,
            )

    def test_negative_purge_raises(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        from trading_engine.research.models import ResearchError
        with pytest.raises(ResearchError):
            WalkForwardEngine(
                candles=_candles(50), strategy=_no_op_strategy,
                backtest_config=BacktestConfig(), hypothesis_id="H1",
                train_bars=10, test_bars=5, purge_bars=-1,
            )

    def test_first_window_train_starts_at_first_candle(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(50)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="H1",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.windows[0].train_start == candles[0].open_time

    def test_result_hypothesis_id_correct(self):
        from trading_engine.research.walk_forward import WalkForwardEngine
        from trading_engine.backtest.engine import BacktestConfig
        candles = _candles(30)
        engine = WalkForwardEngine(
            candles=candles, strategy=_no_op_strategy,
            backtest_config=BacktestConfig(), hypothesis_id="HYP-WF-001",
            train_bars=10, test_bars=5,
        )
        result = engine.run()
        assert result.hypothesis_id == "HYP-WF-001"


# ---------------------------------------------------------------------------
# TestRobustnessChecker
# ---------------------------------------------------------------------------

class TestRobustnessChecker:

    def test_cost_stress_4_results(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        report = checker.cost_stress(
            candles=_candles(20), strategy=_no_op_strategy,
            base_config=BacktestConfig(), hypothesis_id="H1",
        )
        assert len(report.results) == 4

    def test_stress_slippage_multiplied(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        base = BacktestConfig(slippage_bips=Decimal("5"))
        report = checker.cost_stress(
            candles=_candles(20), strategy=_no_op_strategy,
            base_config=base, hypothesis_id="H1",
        )
        result_2x = next(r for r in report.results if r.cost_multiplier == 2.0)
        assert result_2x.slippage_bips == Decimal("10")

    def test_stress_baseline_result_present(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        report = checker.cost_stress(
            candles=_candles(20), strategy=_no_op_strategy,
            base_config=BacktestConfig(), hypothesis_id="H1",
        )
        result_1x = next(r for r in report.results if r.cost_multiplier == 1.0)
        assert result_1x.status == "COMPLETED"

    def test_failed_stress_stored_not_raised(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig

        def _raising_strategy(candles, state):
            raise RuntimeError("always fails")

        checker = RobustnessChecker()
        report = checker.cost_stress(
            candles=_candles(20), strategy=_raising_strategy,
            base_config=BacktestConfig(), hypothesis_id="H1",
        )
        assert len(report.results) == 4
        assert all(r.status == "FAILED" for r in report.results)

    def test_custom_multipliers(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        report = checker.cost_stress(
            candles=_candles(20), strategy=_no_op_strategy,
            base_config=BacktestConfig(), hypothesis_id="H1",
            multipliers=(1.0, 3.0),
        )
        assert len(report.results) == 2
        assert {r.cost_multiplier for r in report.results} == {1.0, 3.0}

    def test_parameter_neighbourhood_one_variant(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        factory = lambda params: _no_op_strategy
        report = checker.parameter_neighbourhood(
            candles=_candles(20), strategy_factory=factory,
            base_config=BacktestConfig(), hypothesis_id="H1",
            parameter_variants=[{"x": 1}],
        )
        assert len(report.variants) == 1
        assert report.variants[0].variant_id == "VARIANT-01"

    def test_parameter_neighbourhood_multiple_variants(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        factory = lambda params: _no_op_strategy
        report = checker.parameter_neighbourhood(
            candles=_candles(20), strategy_factory=factory,
            base_config=BacktestConfig(), hypothesis_id="H1",
            parameter_variants=[{"x": 1}, {"x": 2}, {"x": 3}],
        )
        assert len(report.variants) == 3
        assert report.variants[2].variant_id == "VARIANT-03"

    def test_parameter_neighbourhood_profitable_count(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        factory = lambda params: _no_op_strategy
        report = checker.parameter_neighbourhood(
            candles=_candles(20), strategy_factory=factory,
            base_config=BacktestConfig(), hypothesis_id="H1",
            parameter_variants=[{"x": 1}, {"x": 2}],
        )
        assert report.profitable_count == 0

    def test_robustness_ratio_0_when_all_fail(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig

        def _failing_factory(params):
            def _strategy(candles, state):
                raise RuntimeError("fail")
            return _strategy

        checker = RobustnessChecker()
        report = checker.parameter_neighbourhood(
            candles=_candles(20), strategy_factory=_failing_factory,
            base_config=BacktestConfig(), hypothesis_id="H1",
            parameter_variants=[{"x": 1}, {"x": 2}],
        )
        assert report.robustness_ratio == 0.0

    def test_robustness_ratio_1_when_all_pass(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        candles = _profitable_candles(20)
        factory = lambda params: _profitable_strategy
        report = checker.parameter_neighbourhood(
            candles=candles, strategy_factory=factory,
            base_config=BacktestConfig(), hypothesis_id="H1",
            parameter_variants=[{"x": 1}, {"x": 2}],
        )
        assert report.robustness_ratio == 1.0

    def test_neighbourhood_failed_variant_stored(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig

        def _bad_factory(params):
            def _strategy(candles, state):
                raise ValueError("bad params")
            return _strategy

        checker = RobustnessChecker()
        report = checker.parameter_neighbourhood(
            candles=_candles(20), strategy_factory=_bad_factory,
            base_config=BacktestConfig(), hypothesis_id="H1",
            parameter_variants=[{"x": 99}],
        )
        assert report.variants[0].status == "FAILED"
        assert report.variants[0].error is not None

    def test_cost_multipliers_stored_in_report(self):
        from trading_engine.research.robustness import RobustnessChecker, STANDARD_COST_MULTIPLIERS
        from trading_engine.backtest.engine import BacktestConfig
        checker = RobustnessChecker()
        report = checker.cost_stress(
            candles=_candles(20), strategy=_no_op_strategy,
            base_config=BacktestConfig(), hypothesis_id="H1",
        )
        assert report.multipliers == STANDARD_COST_MULTIPLIERS

    def test_neighbourhood_robustness_ratio_computed(self):
        from trading_engine.research.robustness import RobustnessChecker
        from trading_engine.backtest.engine import BacktestConfig

        def _sometimes_fail(params):
            if params.get("fail", False):
                def s(c, st):
                    raise RuntimeError("fail")
                return s
            return _no_op_strategy

        checker = RobustnessChecker()
        variants = [{"fail": False}, {"fail": False}, {"fail": True}, {"fail": True}]
        report = checker.parameter_neighbourhood(
            candles=_candles(20), strategy_factory=_sometimes_fail,
            base_config=BacktestConfig(), hypothesis_id="H1",
            parameter_variants=variants,
        )
        # 2 failed, 2 completed but net_pnl=0 → profitable_count=0
        assert report.robustness_ratio == 0.0
        assert report.total_count == 4


# ---------------------------------------------------------------------------
# TestStatisticsEngine
# ---------------------------------------------------------------------------

class TestStatisticsEngine:

    def test_bootstrap_ci_mean_contains_true_mean(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine(seed=42)
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        ci = engine.bootstrap_ci(values, statistic="mean", confidence=0.95, n_bootstrap=2000)
        assert ci.ci_lower <= 3.0 <= ci.ci_upper

    def test_bootstrap_ci_lower_le_upper(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine(seed=42)
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        ci = engine.bootstrap_ci(values, statistic="mean")
        assert ci.ci_lower <= ci.ci_upper

    def test_bootstrap_ci_win_rate_in_0_1(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine(seed=42)
        values = [0.1, 0.2, 0.3, -0.1, -0.2]
        ci = engine.bootstrap_ci(values, statistic="win_rate")
        assert 0.0 <= ci.ci_lower <= 1.0
        assert 0.0 <= ci.ci_upper <= 1.0

    def test_bootstrap_too_few_samples_raises(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine(seed=42)
        with pytest.raises(ValueError):
            engine.bootstrap_ci([1.0], statistic="mean")

    def test_distribution_empty_returns_none_fields(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([])
        assert dist.n == 0
        assert dist.mean is None
        assert dist.median is None
        assert dist.win_rate is None

    def test_distribution_n_correct(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([1.0, 2.0, 3.0])
        assert dist.n == 3

    def test_distribution_mean_correct(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([1.0, 2.0, 3.0])
        assert abs(dist.mean - 2.0) < 1e-10

    def test_distribution_win_rate_correct(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([1.0, 2.0, 3.0, -1.0])
        assert dist.win_rate == 0.75

    def test_distribution_q25_le_q75(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([1.0, 2.0, 3.0, 4.0, 5.0])
        assert dist.q25 <= dist.q75

    def test_distribution_min_max_correct(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([3.0, 1.0, 2.0])
        assert dist.min_val == 1.0
        assert dist.max_val == 3.0

    def test_distribution_skew_none_fewer_than_3(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([1.0, 2.0])
        assert dist.skew is None

    def test_distribution_kurtosis_none_fewer_than_4(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([1.0, 2.0, 3.0])
        assert dist.excess_kurtosis is None

    def test_skew_sign_right_skewed(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        # Right-skewed: most values small, long tail to the right
        values = [1.0, 1.0, 1.0, 1.0, 1.0, 10.0]
        dist = engine.distribution(values)
        assert dist.skew is not None
        assert dist.skew > 0

    def test_kurtosis_positive_for_heavy_tails(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        # Leptokurtic: heavy tails relative to normal
        values = [-10.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 10.0]
        dist = engine.distribution(values)
        assert dist.excess_kurtosis is not None
        assert dist.excess_kurtosis > 0

    def test_bootstrap_ci_confidence_level_stored(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine(seed=42)
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        ci = engine.bootstrap_ci(values, statistic="mean", confidence=0.90)
        assert ci.confidence_level == 0.90

    def test_distribution_std_none_for_one_sample(self):
        from trading_engine.research.statistics import StatisticsEngine
        engine = StatisticsEngine()
        dist = engine.distribution([5.0])
        assert dist.std is None


# ---------------------------------------------------------------------------
# TestMultipleTestingTracker
# ---------------------------------------------------------------------------

class TestMultipleTestingTracker:

    def test_register_increments_count(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        assert tracker.count() == 0
        tracker.register(_make_record("T1", p_value=0.01))
        assert tracker.count() == 1

    def test_bonferroni_threshold_divides_alpha(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        for i in range(5):
            tracker.register(_make_record(f"T{i}", p_value=0.01))
        assert abs(tracker.bonferroni_threshold(0.05) - 0.05 / 5) < 1e-10

    def test_bonferroni_with_zero_tests_returns_alpha(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        assert tracker.bonferroni_threshold(0.05) == 0.05

    def test_holm_rejects_smallest_p(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        tracker.register(_make_record("T1", p_value=0.001))
        tracker.register(_make_record("T2", p_value=0.5))
        results = tracker.holm_sorted(alpha=0.05)
        rejected_map = {rec.test_id: rej for rec, rej in results}
        assert rejected_map["T1"] is True

    def test_holm_accepts_large_p(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        tracker.register(_make_record("T1", p_value=0.9))
        results = tracker.holm_sorted(alpha=0.05)
        assert results[0][1] is False

    def test_holm_step_down_stops_after_first_acceptance(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        # After sorting: T1(0.001), T2(0.03), T3(0.9)
        # Thresholds: 0.05/3≈0.0167, 0.05/2=0.025, 0.05/1=0.05
        # T1: 0.001<0.0167 → rejected. T2: 0.03>0.025 → not rejected. T3: step-down → not rejected.
        tracker.register(_make_record("T1", p_value=0.001))
        tracker.register(_make_record("T2", p_value=0.03))
        tracker.register(_make_record("T3", p_value=0.9))
        results = tracker.holm_sorted(alpha=0.05)
        # After T2 is not rejected, T3 must also not be rejected
        rej_map = {rec.test_id: rej for rec, rej in results}
        assert rej_map["T1"] is True
        assert rej_map["T2"] is False
        assert rej_map["T3"] is False

    def test_list_all_returns_all(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        tracker.register(_make_record("T1", p_value=0.01))
        tracker.register(_make_record("T2", p_value=0.02))
        assert len(tracker.list_all()) == 2

    def test_records_without_p_value_skipped_in_holm(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        tracker.register(_make_record("T1", p_value=0.01))
        tracker.register(_make_record("T2", p_value=None))
        results = tracker.holm_sorted()
        assert len(results) == 1
        assert results[0][0].test_id == "T1"

    def test_holm_empty_tracker_returns_empty(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        results = tracker.holm_sorted()
        assert results == []

    def test_count_after_multiple_registers(self):
        from trading_engine.research.statistics import MultipleTestingTracker
        tracker = MultipleTestingTracker()
        for i in range(10):
            tracker.register(_make_record(f"T{i}", p_value=0.05))
        assert tracker.count() == 10


# ── New tests: t_statistic / p_value in EventStudyResult ─────────────────

class TestEventStudyTTest:
    def _make_engine(self, returns: list[float]):
        """Engine with events that produce known forward returns."""
        from trading_engine.data.models import CandleRecord
        from trading_engine.data.alignment import candle_available_at
        from trading_engine.research.event_study import EventStudyEngine

        closes = [100.0] + [100.0 * (1 + r) for r in returns]
        candles = []
        for i, close in enumerate(closes):
            open_time = _BASE + timedelta(hours=4 * i)
            close_time = candle_available_at(open_time, "H4")
            p = Decimal(str(round(close, 6)))
            candles.append(CandleRecord(
                symbol="BTCUSDT", timeframe="H4",
                open_time=open_time, close_time=close_time, available_at=close_time,
                open=p, high=p + Decimal("1"), low=p - Decimal("1"), close=p,
                volume=Decimal("100"), turnover=Decimal("10000"),
            ))
        # Event: trigger on candle[0], measure at candle[0+1]
        event_times = [candles[0].available_at]
        return EventStudyEngine(
            event_times=event_times, candles=candles, horizons=[1], hypothesis_id="TST"
        )

    def test_p_value_populated_with_sufficient_data(self):
        """p_value should be computed when there are >= 2 valid events."""
        from trading_engine.research.event_study import EventStudyEngine
        from trading_engine.data.alignment import candle_available_at
        from trading_engine.data.models import CandleRecord

        candles = []
        closes = [100.0, 110.0, 105.0, 115.0, 108.0, 112.0]
        for i, close in enumerate(closes):
            open_time = _BASE + timedelta(hours=4 * i)
            ct = candle_available_at(open_time, "H4")
            p = Decimal(str(close))
            candles.append(CandleRecord(
                symbol="BTCUSDT", timeframe="H4",
                open_time=open_time, close_time=ct, available_at=ct,
                open=p, high=p + Decimal("1"), low=p - Decimal("1"), close=p,
                volume=Decimal("100"), turnover=Decimal("10000"),
            ))
        event_times = [c.available_at for c in candles[:4]]
        engine = EventStudyEngine(event_times=event_times, candles=candles, horizons=[1], hypothesis_id="TST")
        results = engine.run()
        r = results[1]
        assert r.valid_count >= 2
        assert r.p_value is not None
        assert r.t_statistic is not None
        assert 0.0 <= r.p_value <= 1.0

    def test_p_value_none_when_single_event(self):
        """p_value is None when < 2 valid returns."""
        from trading_engine.research.event_study import EventStudyEngine
        from trading_engine.data.alignment import candle_available_at
        from trading_engine.data.models import CandleRecord

        candles = []
        for i in range(3):
            open_time = _BASE + timedelta(hours=4 * i)
            ct = candle_available_at(open_time, "H4")
            p = Decimal("100")
            candles.append(CandleRecord(
                symbol="BTCUSDT", timeframe="H4",
                open_time=open_time, close_time=ct, available_at=ct,
                open=p, high=p + Decimal("1"), low=p - Decimal("1"), close=p,
                volume=Decimal("100"), turnover=Decimal("10000"),
            ))
        engine = EventStudyEngine(event_times=[candles[0].available_at], candles=candles, horizons=[1], hypothesis_id="TST")
        results = engine.run()
        # Only 1 valid return → t-test undefined
        assert results[1].p_value is None
        assert results[1].t_statistic is None


# ── New tests: MultipleTestingTracker wired in HypAStudyReport ────────────

class TestMultipleTestingInStudyRunner:
    def _run_study(self):
        from trading_engine.research.hypotheses.study_runner import HypAStudyRunner
        from trading_engine.research.registry import HypothesisRegistry
        from trading_engine.research.results import ResultsStore
        from trading_engine.research.models import DataSplit, SplitType
        from trading_engine.data.models import CandleRecord
        from trading_engine.data.alignment import candle_available_at

        # Build a series that produces multiple LONG breakout events:
        # 20 flat bars at 65000, then oscillating rises to generate breakouts.
        candles = []
        closes = (
            [65000.0] * 20  # flat consolidation
            + [65000.0 + i * 300 for i in range(1, 41)]  # strong up-trend produces breakouts
        )
        for i, close in enumerate(closes):
            open_time = _BASE + timedelta(hours=4 * i)
            ct = candle_available_at(open_time, "H4")
            p = Decimal(str(close))
            candles.append(CandleRecord(
                symbol="BTCUSDT", timeframe="H4",
                open_time=open_time, close_time=ct, available_at=ct,
                open=p, high=p + Decimal("100"), low=p - Decimal("100"), close=p,
                volume=Decimal("100"), turnover=Decimal("6500000"),
            ))

        split = DataSplit(
            split_type=SplitType.TRAIN,
            start=candles[0].open_time,
            end=candles[-1].available_at,
            dataset_id="test-ds",
            dataset_hash="abc123",
        )
        registry = HypothesisRegistry()
        store = ResultsStore()
        runner = HypAStudyRunner(registry, store)
        return runner.run(candles=candles, dataset_id="test-ds", dataset_hash="abc123", split=split)

    def test_tracker_is_populated(self):
        report = self._run_study()
        assert report.multiple_testing_tracker is not None
        assert report.multiple_testing_tracker.count() > 0

    def test_bonferroni_threshold_is_set(self):
        report = self._run_study()
        n = report.multiple_testing_tracker.count()
        if n > 0:
            assert report.bonferroni_threshold == pytest.approx(0.05 / n, rel=1e-9)

    def test_holm_results_is_list(self):
        report = self._run_study()
        assert isinstance(report.holm_results, list)


# ── New tests: ResultsStore disk persistence ──────────────────────────────

class TestResultsStorePersistence:
    def _make_run(self, run_id: str):
        import sys
        from trading_engine.research.models import (
            ExperimentRun, RunStatus, ParameterSnapshot, DataSplit, SplitType,
        )
        snap = ParameterSnapshot.create(
            parameters={"k": 1},
            dataset_id="ds-1",
            dataset_hash="aabbccdd11223344",
            code_version="test",
            strategy_version="v1",
            cost_model_version="v1",
            feature_set_version="v1",
        )
        split = DataSplit(
            split_type=SplitType.TRAIN,
            start=_BASE,
            end=_BASE + timedelta(days=30),
            dataset_id="ds-1",
            dataset_hash="aabbccdd11223344",
        )
        return ExperimentRun(
            run_id=run_id,
            hypothesis_id="HYP-Z-001",
            parameter_snapshot=snap,
            split=split,
            started_at=_BASE,
            completed_at=_BASE + timedelta(minutes=1),
            status=RunStatus.COMPLETED,
            metrics=None,
            error_type=None,
            error_message=None,
            python_version=sys.version.split()[0],
            dependency_hash="n/a",
        )

    def test_save_and_reload(self, tmp_path):
        from trading_engine.research.results import ResultsStore
        path = tmp_path / "runs.jsonl"
        store1 = ResultsStore(path=path)
        run = self._make_run("run-001")
        store1.save(run)
        assert path.exists()

        store2 = ResultsStore(path=path)
        assert store2.count() == 1
        loaded = store2.get("run-001")
        assert loaded.run_id == "run-001"
        assert loaded.hypothesis_id == "HYP-Z-001"

    def test_multiple_runs_persist(self, tmp_path):
        from trading_engine.research.results import ResultsStore
        path = tmp_path / "runs.jsonl"
        store1 = ResultsStore(path=path)
        for i in range(5):
            store1.save(self._make_run(f"run-{i:03d}"))

        store2 = ResultsStore(path=path)
        assert store2.count() == 5

    def test_no_path_still_works(self):
        from trading_engine.research.results import ResultsStore
        store = ResultsStore()
        run = self._make_run("run-nopersist")
        store.save(run)
        assert store.count() == 1

    def test_duplicate_on_reload_not_duplicated(self, tmp_path):
        """Loading same file twice doesn't duplicate runs."""
        from trading_engine.research.results import ResultsStore
        path = tmp_path / "runs.jsonl"
        store1 = ResultsStore(path=path)
        store1.save(self._make_run("run-dup"))

        store2 = ResultsStore(path=path)
        store2._load_from_disk(path)  # second load of same file
        assert store2.count() == 1
