"""Tests for data/models.py — CandleRecord, FundingRecord, OIRecord, DatasetMeta."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.data.models import (
    CandleRecord,
    DatasetMeta,
    FundingRecord,
    OIRecord,
)

_UTC = timezone.utc
_T0 = datetime(2024, 10, 1, 8, 0, 0, tzinfo=_UTC)


def _candle(open_time: datetime = _T0, timeframe: str = "H4") -> CandleRecord:
    close = open_time + timedelta(hours=4)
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


def _funding(ts: datetime = _T0) -> FundingRecord:
    return FundingRecord(
        symbol="BTCUSDT",
        funding_time=ts,
        available_at=ts,
        funding_rate=Decimal("0.0001"),
    )


def _oi(ts: datetime = _T0) -> OIRecord:
    return OIRecord(
        symbol="BTCUSDT",
        timestamp=ts,
        available_at=ts,
        open_interest=Decimal("50000"),
    )


class TestCandleRecord:
    def test_is_available_at_before(self):
        c = _candle()
        # 11:59:59 — not yet available (available_at = 12:00:00)
        not_yet = _T0 + timedelta(hours=3, minutes=59, seconds=59)
        assert c.is_available_at(not_yet) is False

    def test_is_available_at_exact(self):
        c = _candle()
        # exactly 12:00 — available
        exact = _T0 + timedelta(hours=4)
        assert c.is_available_at(exact) is True

    def test_is_available_at_after(self):
        c = _candle()
        after = _T0 + timedelta(hours=5)
        assert c.is_available_at(after) is True

    def test_close_time_equals_available_at(self):
        c = _candle()
        assert c.close_time == c.available_at

    def test_close_time_is_open_plus_duration(self):
        c = _candle()
        assert c.close_time == c.open_time + timedelta(hours=4)

    def test_immutable(self):
        c = _candle()
        with pytest.raises((AttributeError, TypeError)):
            c.open = Decimal("99999")  # type: ignore

    def test_decimal_types(self):
        c = _candle()
        for field in [c.open, c.high, c.low, c.close, c.volume, c.turnover]:
            assert isinstance(field, Decimal)


class TestFundingRecord:
    def test_is_available_at_exact(self):
        ts = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        f = _funding(ts)
        assert f.is_available_at(ts) is True

    def test_is_available_at_before(self):
        ts = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)
        f = _funding(ts)
        before = ts - timedelta(seconds=1)
        assert f.is_available_at(before) is False

    def test_available_at_equals_funding_time(self):
        f = _funding()
        assert f.available_at == f.funding_time


class TestOIRecord:
    def test_is_available_at_exact(self):
        ts = datetime(2024, 10, 1, 4, 0, 0, tzinfo=_UTC)
        oi = _oi(ts)
        assert oi.is_available_at(ts) is True

    def test_is_available_at_before(self):
        ts = datetime(2024, 10, 1, 4, 0, 0, tzinfo=_UTC)
        oi = _oi(ts)
        before = ts - timedelta(minutes=1)
        assert oi.is_available_at(before) is False

    def test_available_at_equals_timestamp(self):
        oi = _oi()
        assert oi.available_at == oi.timestamp


class TestDatasetMeta:
    def test_all_fields_present(self):
        meta = DatasetMeta(
            dataset_id="abc-123",
            symbol="BTCUSDT",
            timeframe="H4",
            source="bybit",
            download_time=_T0,
            start=_T0,
            end=_T0 + timedelta(hours=4),
            timezone="UTC",
            schema_version=1,
            data_hash="abcdef1234567890",
            record_count=1,
        )
        assert meta.symbol == "BTCUSDT"
        assert meta.schema_version == 1
        assert meta.data_hash == "abcdef1234567890"

    def test_immutable(self):
        meta = DatasetMeta(
            dataset_id="x",
            symbol="BTCUSDT",
            timeframe="H4",
            source="bybit",
            download_time=_T0,
            start=_T0,
            end=_T0 + timedelta(hours=4),
            timezone="UTC",
            schema_version=1,
            data_hash="aaaa",
            record_count=1,
        )
        with pytest.raises((AttributeError, TypeError)):
            meta.schema_version = 99  # type: ignore
