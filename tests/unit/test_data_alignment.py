"""
Tests for data/alignment.py.

Critical: proves H4 and D1 boundary correctness (the donor had P1-7 H4 alignment bug).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.data.alignment import (
    BYBIT_TO_INTERNAL,
    DATA_TF_MINUTES,
    candle_available_at,
    filter_available_candles,
    filter_available_funding,
    filter_available_oi,
    tf_duration,
)
from trading_engine.data.models import CandleRecord, FundingRecord, OIRecord

_UTC = timezone.utc


def _candle(open_time: datetime, timeframe: str = "H4") -> CandleRecord:
    close = candle_available_at(open_time, timeframe)
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe=timeframe,
        open_time=open_time,
        close_time=close,
        available_at=close,
        open=Decimal("65000"),
        high=Decimal("65500"),
        low=Decimal("64800"),
        close=Decimal("65200"),
        volume=Decimal("100"),
        turnover=Decimal("6520000"),
    )


def _funding(ts: datetime) -> FundingRecord:
    return FundingRecord(symbol="BTCUSDT", funding_time=ts, available_at=ts, funding_rate=Decimal("0.0001"))


def _oi(ts: datetime) -> OIRecord:
    return OIRecord(symbol="BTCUSDT", timestamp=ts, available_at=ts, open_interest=Decimal("50000"))


# ---------------------------------------------------------------------------
# candle_available_at
# ---------------------------------------------------------------------------

class TestCandleAvailableAt:
    def test_m5_bar_10_00(self):
        open_time = datetime(2024, 10, 1, 10, 0, 0, tzinfo=_UTC)
        avail = candle_available_at(open_time, "M5")
        assert avail == datetime(2024, 10, 1, 10, 5, 0, tzinfo=_UTC)

    def test_h1_bar_10_00(self):
        open_time = datetime(2024, 10, 1, 10, 0, 0, tzinfo=_UTC)
        avail = candle_available_at(open_time, "H1")
        assert avail == datetime(2024, 10, 1, 11, 0, 0, tzinfo=_UTC)

    def test_h4_bar_08_00_available_at_12_00(self):
        """H4 08:00–12:00: available_at MUST be 12:00, not 08:00."""
        open_time = datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC)
        avail = candle_available_at(open_time, "H4")
        assert avail == datetime(2024, 10, 1, 12, 0, 0, tzinfo=_UTC)

    def test_h4_bar_00_00_available_at_04_00(self):
        open_time = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        avail = candle_available_at(open_time, "H4")
        assert avail == datetime(2024, 10, 1, 4, 0, 0, tzinfo=_UTC)

    def test_d1_bar_available_next_day(self):
        """D1 2024-10-01 00:00: available_at = 2024-10-02 00:00."""
        open_time = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        avail = candle_available_at(open_time, "D1")
        assert avail == datetime(2024, 10, 2, 0, 0, 0, tzinfo=_UTC)

    def test_unknown_timeframe_raises(self):
        with pytest.raises(ValueError, match="Unknown timeframe"):
            candle_available_at(datetime(2024, 1, 1, tzinfo=_UTC), "H3")

    def test_all_known_timeframes_work(self):
        open_time = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        for tf in DATA_TF_MINUTES:
            avail = candle_available_at(open_time, tf)
            expected = open_time + timedelta(minutes=DATA_TF_MINUTES[tf])
            assert avail == expected, f"Failed for {tf}"


# ---------------------------------------------------------------------------
# H4 boundary: the CRITICAL test from spec
# ---------------------------------------------------------------------------

class TestH4BoundarySpec:
    """
    H4 bar 08:00–12:00.
    At 11:59 → NOT available.
    At 12:00 → available.
    """

    def _h4_bar_0800(self) -> CandleRecord:
        return _candle(datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC), "H4")

    def test_h4_11_59_not_available(self):
        bar = self._h4_bar_0800()
        as_of = datetime(2024, 10, 1, 11, 59, 0, tzinfo=_UTC)
        assert bar.is_available_at(as_of) is False
        result = filter_available_candles([bar], as_of)
        assert result == []

    def test_h4_11_59_59_not_available(self):
        bar = self._h4_bar_0800()
        as_of = datetime(2024, 10, 1, 11, 59, 59, tzinfo=_UTC)
        assert bar.is_available_at(as_of) is False

    def test_h4_12_00_available(self):
        bar = self._h4_bar_0800()
        as_of = datetime(2024, 10, 1, 12, 0, 0, tzinfo=_UTC)
        assert bar.is_available_at(as_of) is True
        result = filter_available_candles([bar], as_of)
        assert result == [bar]

    def test_h4_12_00_01_available(self):
        bar = self._h4_bar_0800()
        as_of = datetime(2024, 10, 1, 12, 0, 1, tzinfo=_UTC)
        assert bar.is_available_at(as_of) is True


# ---------------------------------------------------------------------------
# D1 boundary
# ---------------------------------------------------------------------------

class TestD1BoundarySpec:
    """
    D1 bar 2024-10-01 00:00.
    At 2024-10-01 23:59 → NOT available.
    At 2024-10-02 00:00 → available.
    """

    def _d1_bar(self) -> CandleRecord:
        return _candle(datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC), "D1")

    def test_d1_23_59_not_available(self):
        bar = self._d1_bar()
        as_of = datetime(2024, 10, 1, 23, 59, 0, tzinfo=_UTC)
        assert bar.is_available_at(as_of) is False

    def test_d1_next_day_00_00_available(self):
        bar = self._d1_bar()
        as_of = datetime(2024, 10, 2, 0, 0, 0, tzinfo=_UTC)
        assert bar.is_available_at(as_of) is True

    def test_d1_same_day_midday_not_available(self):
        bar = self._d1_bar()
        as_of = datetime(2024, 10, 1, 12, 0, 0, tzinfo=_UTC)
        assert bar.is_available_at(as_of) is False


# ---------------------------------------------------------------------------
# filter_available_candles — lookahead prevention
# ---------------------------------------------------------------------------

class TestFilterAvailableCandles:
    def _make_h4_series(self) -> list[CandleRecord]:
        """3 H4 bars: 00:00, 04:00, 08:00 UTC on 2024-10-01."""
        base = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        return [_candle(base + timedelta(hours=4 * i), "H4") for i in range(3)]

    def test_at_04_00_only_first_bar(self):
        bars = self._make_h4_series()
        # bar[0] available_at=04:00, bar[1] available_at=08:00, bar[2] available_at=12:00
        result = filter_available_candles(bars, datetime(2024, 10, 1, 4, 0, 0, tzinfo=_UTC))
        assert len(result) == 1
        assert result[0].open_time == datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)

    def test_at_08_00_two_bars(self):
        bars = self._make_h4_series()
        result = filter_available_candles(bars, datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC))
        assert len(result) == 2

    def test_at_12_00_all_three_bars(self):
        bars = self._make_h4_series()
        result = filter_available_candles(bars, datetime(2024, 10, 1, 12, 0, 0, tzinfo=_UTC))
        assert len(result) == 3

    def test_at_03_59_no_bars(self):
        bars = self._make_h4_series()
        result = filter_available_candles(bars, datetime(2024, 10, 1, 3, 59, 0, tzinfo=_UTC))
        assert result == []

    def test_empty_input_returns_empty(self):
        result = filter_available_candles([], datetime(2024, 10, 1, tzinfo=_UTC))
        assert result == []

    def test_future_bars_excluded(self):
        """A bar from the future must never appear in filtered results."""
        future = _candle(datetime(2024, 10, 2, 0, 0, 0, tzinfo=_UTC), "H4")
        now = datetime(2024, 10, 1, 12, 0, 0, tzinfo=_UTC)
        result = filter_available_candles([future], now)
        assert result == []


# ---------------------------------------------------------------------------
# filter_available_funding
# ---------------------------------------------------------------------------

class TestFilterAvailableFunding:
    def test_funding_not_available_before_its_time(self):
        ts = datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC)
        f = _funding(ts)
        before = ts - timedelta(seconds=1)
        assert filter_available_funding([f], before) == []

    def test_funding_available_at_its_time(self):
        ts = datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC)
        f = _funding(ts)
        assert filter_available_funding([f], ts) == [f]


# ---------------------------------------------------------------------------
# BYBIT_TO_INTERNAL mapping
# ---------------------------------------------------------------------------

class TestBybitToInternal:
    def test_60_maps_to_h1(self):
        assert BYBIT_TO_INTERNAL["60"] == "H1"

    def test_240_maps_to_h4(self):
        assert BYBIT_TO_INTERNAL["240"] == "H4"

    def test_d_maps_to_d1(self):
        assert BYBIT_TO_INTERNAL["D"] == "D1"

    def test_all_mapped_values_in_data_tf_minutes(self):
        for internal in BYBIT_TO_INTERNAL.values():
            assert internal in DATA_TF_MINUTES, f"{internal} not in DATA_TF_MINUTES"


# ---------------------------------------------------------------------------
# tf_duration
# ---------------------------------------------------------------------------

class TestTfDuration:
    def test_h4_is_4_hours(self):
        assert tf_duration("H4") == timedelta(hours=4)

    def test_d1_is_1_day(self):
        assert tf_duration("D1") == timedelta(days=1)

    def test_m5_is_5_minutes(self):
        assert tf_duration("M5") == timedelta(minutes=5)

    def test_unknown_raises(self):
        with pytest.raises(ValueError):
            tf_duration("X99")
