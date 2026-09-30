"""
Tests for data/quality.py.

Covers all 9 QualityIssueType values + future-leak rejection.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.data.alignment import candle_available_at
from trading_engine.data.models import CandleRecord, FundingRecord, OIRecord
from trading_engine.data.quality import DataValidator, QualityIssueType

_UTC = timezone.utc
_BASE = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)


def _candle(
    open_time: datetime,
    timeframe: str = "H4",
    open_: str = "65000",
    high: str = "65500",
    low: str = "64800",
    close: str = "65200",
    volume: str = "100",
    bad_alignment: bool = False,
) -> CandleRecord:
    close_time = candle_available_at(open_time, timeframe)
    avail = close_time if not bad_alignment else close_time + timedelta(seconds=1)
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe=timeframe,
        open_time=open_time,
        close_time=close_time,
        available_at=avail,
        open=Decimal(open_),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal(volume),
        turnover=Decimal("1000000"),
    )


def _h4_series(n: int = 3, start: datetime = _BASE) -> list[CandleRecord]:
    return [_candle(start + timedelta(hours=4 * i), "H4") for i in range(n)]


def _funding(ts: datetime, aligned: bool = True) -> FundingRecord:
    avail = ts if aligned else ts + timedelta(seconds=1)
    return FundingRecord(
        symbol="BTCUSDT",
        funding_time=ts,
        available_at=avail,
        funding_rate=Decimal("0.0001"),
    )


def _oi(ts: datetime, aligned: bool = True) -> OIRecord:
    avail = ts if aligned else ts + timedelta(seconds=1)
    return OIRecord(
        symbol="BTCUSDT",
        timestamp=ts,
        available_at=avail,
        open_interest=Decimal("50000"),
    )


validator = DataValidator()


# ---------------------------------------------------------------------------
# VALID data — no issues
# ---------------------------------------------------------------------------

class TestValidData:
    def test_valid_candles_no_issues(self):
        issues = validator.validate_candles(_h4_series(3))
        assert issues == []

    def test_empty_list_no_issues(self):
        assert validator.validate_candles([]) == []

    def test_single_candle_valid(self):
        issues = validator.validate_candles([_candle(_BASE)])
        assert issues == []


# ---------------------------------------------------------------------------
# INVALID_PRICE
# ---------------------------------------------------------------------------

class TestInvalidPrice:
    def test_zero_open(self):
        c = _candle(_BASE, open_="0", high="1", low="0", close="1")
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_PRICE in types

    def test_negative_close(self):
        c = _candle(_BASE, open_="65000", high="65500", low="64800", close="-1")
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_PRICE in types

    def test_high_less_than_low(self):
        c = _candle(_BASE, open_="65000", high="64000", low="65000", close="65000")
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_PRICE in types

    def test_high_less_than_open(self):
        c = _candle(_BASE, open_="66000", high="65000", low="64000", close="65000")
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_PRICE in types

    def test_high_less_than_close(self):
        c = _candle(_BASE, open_="65000", high="65000", low="64000", close="66000")
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_PRICE in types

    def test_low_greater_than_open(self):
        c = _candle(_BASE, open_="64000", high="66000", low="65000", close="65500")
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_PRICE in types

    def test_low_greater_than_close(self):
        c = _candle(_BASE, open_="65000", high="66000", low="65500", close="64000")
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_PRICE in types

    def test_valid_doji_candle_no_issue(self):
        """Doji: open == close == high == low is valid (spinning top edge case)."""
        c = _candle(_BASE, open_="65000", high="65000", low="65000", close="65000")
        issues = validator.validate_candles([c])
        price_issues = [i for i in issues if i.issue_type == QualityIssueType.INVALID_PRICE]
        assert price_issues == []


# ---------------------------------------------------------------------------
# INVALID_VOLUME
# ---------------------------------------------------------------------------

class TestInvalidVolume:
    def test_negative_volume(self):
        open_time = _BASE
        close_time = candle_available_at(open_time, "H4")
        c = CandleRecord(
            symbol="BTCUSDT",
            timeframe="H4",
            open_time=open_time,
            close_time=close_time,
            available_at=close_time,
            open=Decimal("65000"),
            high=Decimal("65500"),
            low=Decimal("64800"),
            close=Decimal("65200"),
            volume=Decimal("-1"),
            turnover=Decimal("1000000"),
        )
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_VOLUME in types

    def test_zero_volume_valid(self):
        """Zero volume is unusual but not strictly invalid (weekend, low liquidity)."""
        open_time = _BASE
        close_time = candle_available_at(open_time, "H4")
        c = CandleRecord(
            symbol="BTCUSDT",
            timeframe="H4",
            open_time=open_time,
            close_time=close_time,
            available_at=close_time,
            open=Decimal("65000"),
            high=Decimal("65000"),
            low=Decimal("65000"),
            close=Decimal("65000"),
            volume=Decimal("0"),
            turnover=Decimal("0"),
        )
        issues = validator.validate_candles([c])
        vol_issues = [i for i in issues if i.issue_type == QualityIssueType.INVALID_VOLUME]
        assert vol_issues == []


# ---------------------------------------------------------------------------
# DUPLICATE
# ---------------------------------------------------------------------------

class TestDuplicate:
    def test_duplicate_candle(self):
        c = _candle(_BASE)
        issues = validator.validate_candles([c, c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.DUPLICATE in types

    def test_no_duplicate_in_valid_series(self):
        issues = validator.validate_candles(_h4_series(3))
        dup_issues = [i for i in issues if i.issue_type == QualityIssueType.DUPLICATE]
        assert dup_issues == []

    def test_duplicate_funding(self):
        ts = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        f = _funding(ts)
        issues = validator.validate_funding([f, f])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.DUPLICATE in types


# ---------------------------------------------------------------------------
# OUT_OF_ORDER
# ---------------------------------------------------------------------------

class TestOutOfOrder:
    def test_out_of_order_candles(self):
        c0 = _candle(_BASE)
        c1 = _candle(_BASE + timedelta(hours=4))
        issues = validator.validate_candles([c1, c0])  # wrong order
        types = {i.issue_type for i in issues}
        assert QualityIssueType.OUT_OF_ORDER in types

    def test_out_of_order_funding(self):
        t0 = datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC)
        t1 = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        issues = validator.validate_funding([_funding(t0), _funding(t1)])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.OUT_OF_ORDER in types


# ---------------------------------------------------------------------------
# TIME_GAP
# ---------------------------------------------------------------------------

class TestTimeGap:
    def test_gap_in_h4_series(self):
        """Skip one bar — should report TIME_GAP."""
        c0 = _candle(_BASE, "H4")
        # skip 04:00, jump to 08:00
        c1 = _candle(_BASE + timedelta(hours=8), "H4")
        issues = validator.validate_candles([c0, c1])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.TIME_GAP in types

    def test_no_gap_consecutive(self):
        issues = validator.validate_candles(_h4_series(5))
        gap_issues = [i for i in issues if i.issue_type == QualityIssueType.TIME_GAP]
        assert gap_issues == []


# ---------------------------------------------------------------------------
# OVERLAP
# ---------------------------------------------------------------------------

class TestOverlap:
    def test_overlap_in_h4_series(self):
        """A bar that starts before the expected next bar."""
        c0 = _candle(_BASE, "H4")
        # Expected next: 04:00, but this is at 02:00
        c1 = _candle(_BASE + timedelta(hours=2), "H4")
        issues = validator.validate_candles([c0, c1])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.OVERLAP in types


# ---------------------------------------------------------------------------
# BAD_ALIGNMENT
# ---------------------------------------------------------------------------

class TestBadAlignment:
    def test_bad_alignment_detected(self):
        c = _candle(_BASE, bad_alignment=True)
        issues = validator.validate_candles([c])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.BAD_ALIGNMENT in types

    def test_bad_alignment_funding(self):
        f = _funding(datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC), aligned=False)
        issues = validator.validate_funding([f])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.BAD_ALIGNMENT in types

    def test_bad_alignment_oi(self):
        oi = _oi(datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC), aligned=False)
        issues = validator.validate_oi([oi])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.BAD_ALIGNMENT in types


# ---------------------------------------------------------------------------
# FUTURE_LEAK (CRITICAL)
# ---------------------------------------------------------------------------

class TestFutureLeak:
    def test_future_candle_is_leak(self):
        """
        CRITICAL: Strategy at T=10:00 must not see an H4 bar available at 12:00.
        """
        bar = _candle(datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC), "H4")
        as_of = datetime(2024, 10, 1, 10, 0, 0, tzinfo=_UTC)
        issues = validator.check_future_leak([bar], as_of)
        assert len(issues) == 1
        assert issues[0].issue_type == QualityIssueType.FUTURE_LEAK

    def test_available_candle_not_a_leak(self):
        """Bar with available_at <= as_of must not produce FUTURE_LEAK."""
        bar = _candle(datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC), "H4")
        as_of = datetime(2024, 10, 1, 12, 0, 0, tzinfo=_UTC)
        issues = validator.check_future_leak([bar], as_of)
        assert issues == []

    def test_mixed_available_and_future(self):
        """Only the future bar should be reported."""
        past_bar = _candle(datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC), "H4")
        future_bar = _candle(datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC), "H4")
        as_of = datetime(2024, 10, 1, 4, 0, 0, tzinfo=_UTC)
        # past_bar available_at=04:00 (= as_of) → ok
        # future_bar available_at=12:00 > as_of → leak
        issues = validator.check_future_leak([past_bar, future_bar], as_of)
        assert len(issues) == 1
        assert issues[0].index == 1

    def test_empty_no_leak(self):
        issues = validator.check_future_leak([], _BASE)
        assert issues == []


# ---------------------------------------------------------------------------
# OI validator
# ---------------------------------------------------------------------------

class TestValidateOI:
    def test_valid_oi_no_issues(self):
        records = [
            _oi(datetime(2024, 10, 1, i, 0, 0, tzinfo=_UTC))
            for i in range(3)
        ]
        issues = validator.validate_oi(records)
        assert issues == []

    def test_negative_oi(self):
        ts = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        oi = OIRecord(symbol="BTCUSDT", timestamp=ts, available_at=ts, open_interest=Decimal("-1"))
        issues = validator.validate_oi([oi])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.INVALID_VOLUME in types

    def test_duplicate_oi(self):
        ts = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        oi = _oi(ts)
        issues = validator.validate_oi([oi, oi])
        types = {i.issue_type for i in issues}
        assert QualityIssueType.DUPLICATE in types
