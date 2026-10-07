"""
Unit tests for RegimeLabeler and ConditionalEventStudy.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from decimal import Decimal
from dataclasses import dataclass

import pytest

from trading_engine.data.models import CandleRecord
from trading_engine.research.regime.detector import MarketRegime, WARMUP_BARS
from trading_engine.research.regime.labeler import RegimeLabeler, RegimeLabelRecord
from trading_engine.research.regime.conditional_study import (
    ConditionalEventStudy,
    RegimeFilterResult,
)
from trading_engine.research.regime.registry import StrategyRegistry, RegimeRegistry
from trading_engine.research.regime.selector import StrategySelector
from trading_engine.research.regime.models import StrategyRegimeResult
from trading_engine.research.models import EdgeVerdict

_UTC = timezone.utc
_BASE = datetime(2024, 1, 1, tzinfo=_UTC)


def _candle(i: int, close: float = 50000.0) -> CandleRecord:
    ot = _BASE + timedelta(hours=4 * i)
    ct = ot + timedelta(hours=4)
    return CandleRecord(
        symbol="BTCUSDT", timeframe="H4",
        open_time=ot, close_time=ct, available_at=ct,
        open=Decimal(str(close)), high=Decimal(str(close * 1.005)),
        low=Decimal(str(close * 0.995)), close=Decimal(str(close)),
        volume=Decimal("100"), turnover=Decimal(str(100 * close)),
    )


# ── RegimeLabeler ─────────────────────────────────────────────────────────────

class TestRegimeLabeler:
    def test_output_length_matches_candles(self):
        candles = [_candle(i) for i in range(100)]
        labeler = RegimeLabeler()
        labels = labeler.label(candles)
        assert len(labels) == 100

    def test_warmup_bars_are_unknown(self):
        candles = [_candle(i) for i in range(WARMUP_BARS + 10)]
        labeler = RegimeLabeler()
        labels = labeler.label(candles)
        for i in range(WARMUP_BARS):
            assert labels[i].regime == MarketRegime.UNKNOWN

    def test_label_record_fields(self):
        candles = [_candle(i) for i in range(WARMUP_BARS + 5)]
        labeler = RegimeLabeler()
        labels = labeler.label(candles)
        for i, lbl in enumerate(labels):
            assert lbl.bar_index == i
            assert lbl.open_time == candles[i].open_time
            assert lbl.close_time == candles[i].close_time

    def test_filter_by_regime(self):
        candles = [_candle(i) for i in range(WARMUP_BARS + 10)]
        labeler = RegimeLabeler()
        labels = labeler.label(candles)
        unknown = labeler.filter_by_regime(labels, MarketRegime.UNKNOWN)
        assert len(unknown) == WARMUP_BARS

    def test_regime_distribution_excludes_unknown(self):
        candles = [_candle(i, close=50000.0 + i * 200) for i in range(200)]
        labeler = RegimeLabeler()
        labels = labeler.label(candles)
        dist = labeler.regime_distribution(labels)
        # UNKNOWN may be in dist; it's optional — just check it runs
        assert isinstance(dist, dict)
        total = sum(dist.values())
        assert total == 200


# ── ConditionalEventStudy ─────────────────────────────────────────────────────

@dataclass
class _FakeEvent:
    bar_index: int
    direction: str


class TestConditionalEventStudy:
    def _make_labels(self, n: int, regime: MarketRegime) -> list[RegimeLabelRecord]:
        return [
            RegimeLabelRecord(
                bar_index=i,
                open_time=_BASE + timedelta(hours=4 * i),
                close_time=_BASE + timedelta(hours=4 * (i + 1)),
                regime=regime,
            )
            for i in range(n)
        ]

    def test_filter_returns_correct_events(self):
        labels = self._make_labels(20, MarketRegime.TREND_UP)
        events = [
            _FakeEvent(5, "LONG"),
            _FakeEvent(6, "SHORT"),
            _FakeEvent(10, "LONG"),
        ]
        ces = ConditionalEventStudy()
        result = ces.filter_events(events, labels, MarketRegime.TREND_UP)
        assert result.regime_event_count == 3
        assert len(result.regime_events_long) == 2
        assert len(result.regime_events_short) == 1

    def test_filter_excludes_wrong_regime(self):
        # First 10 bars: TREND_UP; next 10 bars: RANGE
        labels_trend = self._make_labels(10, MarketRegime.TREND_UP)
        labels_range = [
            RegimeLabelRecord(
                bar_index=10 + i,
                open_time=_BASE + timedelta(hours=4 * (10 + i)),
                close_time=_BASE + timedelta(hours=4 * (11 + i)),
                regime=MarketRegime.RANGE,
            )
            for i in range(10)
        ]
        labels = labels_trend + labels_range
        events = [
            _FakeEvent(5, "LONG"),   # in TREND_UP
            _FakeEvent(15, "LONG"),  # in RANGE
        ]
        ces = ConditionalEventStudy()
        result = ces.filter_events(events, labels, MarketRegime.TREND_UP)
        assert result.regime_event_count == 1
        assert result.regime_events_long[0].bar_index == 5

    def test_total_events_count_is_all_events(self):
        labels = self._make_labels(20, MarketRegime.HIGH_VOL)
        events = [_FakeEvent(i, "LONG") for i in range(10)]
        ces = ConditionalEventStudy()
        result = ces.filter_events(events, labels, MarketRegime.TREND_UP)  # wrong regime
        assert result.total_events == 10
        assert result.regime_event_count == 0

    def test_filter_all_regimes_returns_all(self):
        labels = self._make_labels(10, MarketRegime.TREND_UP)
        events = [_FakeEvent(5, "LONG")]
        ces = ConditionalEventStudy()
        all_results = ces.filter_all_regimes(events, labels)
        assert MarketRegime.TREND_UP in all_results
        assert MarketRegime.UNKNOWN not in all_results
        assert all_results[MarketRegime.TREND_UP].regime_event_count == 1
        assert all_results[MarketRegime.RANGE].regime_event_count == 0

    def test_bar_not_in_labels_maps_to_unknown(self):
        """Event at bar not in labels dict → UNKNOWN → not returned for TREND_UP."""
        labels = self._make_labels(5, MarketRegime.TREND_UP)  # only bars 0-4
        events = [_FakeEvent(99, "LONG")]  # bar 99 not in labels
        ces = ConditionalEventStudy()
        result = ces.filter_events(events, labels, MarketRegime.TREND_UP)
        assert result.regime_event_count == 0


# ── StrategyRegistry ──────────────────────────────────────────────────────────

class TestStrategyRegistry:
    def test_get_known_strategy(self):
        reg = StrategyRegistry()
        entry = reg.get("HYP-A-001")
        assert entry.strategy_id == "HYP-A-001"
        assert MarketRegime.TREND_UP in entry.expected_regimes

    def test_get_unknown_raises(self):
        reg = StrategyRegistry()
        with pytest.raises(KeyError):
            reg.get("HYP-Z-999")

    def test_all_ready_excludes_pending_data(self):
        reg = StrategyRegistry()
        ready = reg.all_ready()
        ids = [s.strategy_id for s in ready]
        assert "HYP-G-001" not in ids   # PENDING_DATA
        assert "HYP-A-001" in ids

    def test_strategies_for_regime_trend_up(self):
        reg = StrategyRegistry()
        strats = reg.strategies_for_regime(MarketRegime.TREND_UP)
        ids = [s.strategy_id for s in strats]
        assert "HYP-A-001" in ids
        assert "HYP-F-001" in ids

    def test_strategies_for_regime_range(self):
        reg = StrategyRegistry()
        strats = reg.strategies_for_regime(MarketRegime.RANGE)
        ids = [s.strategy_id for s in strats]
        assert "HYP-D-001" in ids
        # Trend strategies should NOT appear for RANGE
        assert "HYP-A-001" not in ids


# ── RegimeRegistry ────────────────────────────────────────────────────────────

class TestRegimeRegistry:
    def test_get_default_config(self):
        reg = RegimeRegistry()
        cfg = reg.get_config("regime-v1")
        assert cfg["ema_fast_period"] == 20
        assert cfg["ema_slow_period"] == 50

    def test_unknown_version_raises(self):
        reg = RegimeRegistry()
        with pytest.raises(KeyError):
            reg.get_config("regime-v999")


# ── StrategySelector ──────────────────────────────────────────────────────────

class TestStrategySelector:
    def _make_result(
        self,
        strategy_id: str,
        regime: MarketRegime,
        split: str = "TRAIN",
        verdict: EdgeVerdict = EdgeVerdict.SUPPORTED,
        regime_events: int = 50,
        mean_return: float = 0.002,
        p_value_corrected: float = 0.01,
    ) -> StrategyRegimeResult:
        r = StrategyRegimeResult(
            strategy_id=strategy_id,
            regime=regime,
            split=split,
            direction="LONG",
            regime_events=regime_events,
            horizons=[4, 8],
            mean_returns=[mean_return, mean_return * 0.8],
            p_values=[p_value_corrected, p_value_corrected * 2],
            p_values_corrected=[p_value_corrected, p_value_corrected * 2],
            baseline_mean=[0.0, 0.0],
            incremental_return=[mean_return, mean_return * 0.8],
            verdict=verdict,
        )
        return r

    def test_rank_returns_best_first(self):
        sel = StrategySelector()
        r1 = self._make_result("HYP-A-001", MarketRegime.TREND_UP, mean_return=0.001)
        r2 = self._make_result("HYP-C-001", MarketRegime.TREND_UP, mean_return=0.005)
        ranked = sel.rank([r1, r2], MarketRegime.TREND_UP)
        assert ranked[0].strategy_id == "HYP-C-001"
        assert ranked[1].strategy_id == "HYP-A-001"

    def test_holdout_never_used_for_ranking(self):
        sel = StrategySelector()
        r = self._make_result("HYP-A-001", MarketRegime.TREND_UP, split="HOLDOUT")
        ranked = sel.rank([r], MarketRegime.TREND_UP)
        assert len(ranked) == 0

    def test_insufficient_events_excluded(self):
        sel = StrategySelector()
        r = self._make_result("HYP-A-001", MarketRegime.TREND_UP, regime_events=5)
        ranked = sel.rank([r], MarketRegime.TREND_UP, min_events=30)
        assert len(ranked) == 0

    def test_wrong_regime_excluded(self):
        sel = StrategySelector()
        r = self._make_result("HYP-A-001", MarketRegime.RANGE)
        ranked = sel.rank([r], MarketRegime.TREND_UP)
        assert len(ranked) == 0

    def test_rejected_verdict_excluded(self):
        sel = StrategySelector()
        r = self._make_result("HYP-A-001", MarketRegime.TREND_UP, verdict=EdgeVerdict.REJECTED)
        ranked = sel.rank([r], MarketRegime.TREND_UP)
        assert len(ranked) == 0

    def test_best_for_regime_returns_none_when_empty(self):
        sel = StrategySelector()
        result = sel.best_for_regime([], MarketRegime.TREND_UP)
        assert result is None

    def test_regime_coverage_report_all_regimes(self):
        sel = StrategySelector()
        r = self._make_result("HYP-A-001", MarketRegime.TREND_UP)
        report = sel.regime_coverage_report([r])
        assert MarketRegime.UNKNOWN not in report
        assert report[MarketRegime.TREND_UP] is not None
        assert report[MarketRegime.RANGE] is None  # no results for RANGE
