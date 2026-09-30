"""Tests for data/storage.py — hash determinism, metadata, InMemoryDatasetStore."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.data.alignment import candle_available_at
from trading_engine.data.models import CandleRecord, DatasetMeta
from trading_engine.data.storage import (
    SCHEMA_VERSION,
    InMemoryDatasetStore,
    build_candle_dataset_meta,
    compute_candle_hash,
)

_UTC = timezone.utc
_BASE = datetime(2024, 10, 1, 0, 0, 0, tzinfo=_UTC)


def _candle(open_time: datetime, timeframe: str = "H4", close_v: str = "65200") -> CandleRecord:
    close_time = candle_available_at(open_time, timeframe)
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe=timeframe,
        open_time=open_time,
        close_time=close_time,
        available_at=close_time,
        open=Decimal("65000"),
        high=Decimal("65500"),
        low=Decimal("64800"),
        close=Decimal(close_v),
        volume=Decimal("100"),
        turnover=Decimal("6520000"),
    )


def _h4_series(n: int = 3) -> list[CandleRecord]:
    return [_candle(_BASE + timedelta(hours=4 * i)) for i in range(n)]


# ---------------------------------------------------------------------------
# Hash determinism
# ---------------------------------------------------------------------------

class TestComputeCandleHash:
    def test_same_data_same_hash(self):
        candles = _h4_series(3)
        h1 = compute_candle_hash(candles)
        h2 = compute_candle_hash(candles)
        assert h1 == h2

    def test_different_data_different_hash(self):
        candles1 = _h4_series(3)
        # Change last close price
        candles2 = [_candle(_BASE + timedelta(hours=4 * i), close_v="99999" if i == 2 else "65200") for i in range(3)]
        assert compute_candle_hash(candles1) != compute_candle_hash(candles2)

    def test_order_independent(self):
        """Hash is the same regardless of list order (sorted internally)."""
        candles = _h4_series(3)
        h1 = compute_candle_hash(candles)
        h2 = compute_candle_hash(list(reversed(candles)))
        assert h1 == h2

    def test_hash_is_16_hex_chars(self):
        h = compute_candle_hash(_h4_series(1))
        assert len(h) == 16
        assert all(c in "0123456789abcdef" for c in h)

    def test_empty_list_has_hash(self):
        h = compute_candle_hash([])
        assert len(h) == 16

    def test_adding_one_candle_changes_hash(self):
        c3 = _h4_series(3)
        c4 = _h4_series(4)
        assert compute_candle_hash(c3) != compute_candle_hash(c4)


# ---------------------------------------------------------------------------
# build_candle_dataset_meta
# ---------------------------------------------------------------------------

class TestBuildCandleDatasetMeta:
    def test_basic_fields(self):
        candles = _h4_series(3)
        meta = build_candle_dataset_meta(candles, source="bybit")
        assert meta.symbol == "BTCUSDT"
        assert meta.timeframe == "H4"
        assert meta.source == "bybit"
        assert meta.timezone == "UTC"
        assert meta.schema_version == SCHEMA_VERSION
        assert meta.record_count == 3

    def test_start_end_correct(self):
        candles = _h4_series(3)
        meta = build_candle_dataset_meta(candles, source="bybit")
        assert meta.start == _BASE
        assert meta.end == candle_available_at(_BASE + timedelta(hours=8), "H4")

    def test_data_hash_matches(self):
        candles = _h4_series(3)
        meta = build_candle_dataset_meta(candles, source="bybit")
        assert meta.data_hash == compute_candle_hash(candles)

    def test_dataset_id_is_uuid(self):
        import uuid
        meta = build_candle_dataset_meta(_h4_series(2), source="bybit")
        uuid.UUID(meta.dataset_id)  # raises ValueError if not valid UUID

    def test_empty_list_raises(self):
        with pytest.raises(ValueError, match="empty"):
            build_candle_dataset_meta([], source="bybit")

    def test_custom_download_time(self):
        dt = datetime(2024, 10, 5, 0, 0, 0, tzinfo=_UTC)
        meta = build_candle_dataset_meta(_h4_series(2), source="bybit", download_time=dt)
        assert meta.download_time == dt

    def test_schema_version_constant(self):
        meta = build_candle_dataset_meta(_h4_series(2), source="bybit")
        assert meta.schema_version == 1


# ---------------------------------------------------------------------------
# InMemoryDatasetStore
# ---------------------------------------------------------------------------

class TestInMemoryDatasetStore:
    def test_save_and_load_roundtrip(self):
        store = InMemoryDatasetStore()
        candles = _h4_series(3)
        meta = build_candle_dataset_meta(candles, source="bybit")
        dataset_id = store.save_candles(candles, meta)

        loaded_candles, loaded_meta = store.load_candles(dataset_id)
        assert loaded_candles == candles
        assert loaded_meta == meta

    def test_load_unknown_raises(self):
        store = InMemoryDatasetStore()
        with pytest.raises(KeyError):
            store.load_candles("nonexistent-id")

    def test_list_datasets(self):
        store = InMemoryDatasetStore()
        c1 = _h4_series(3)
        c2 = _h4_series(5)
        m1 = build_candle_dataset_meta(c1, source="bybit")
        m2 = build_candle_dataset_meta(c2, source="bybit")
        store.save_candles(c1, m1)
        store.save_candles(c2, m2)

        results = store.list_datasets("BTCUSDT", "H4")
        assert len(results) == 2

    def test_list_datasets_filters_by_symbol(self):
        store = InMemoryDatasetStore()
        h4_candles = _h4_series(3)
        h1_open = _BASE
        h1_close = candle_available_at(h1_open, "H1")
        eth_candle = CandleRecord(
            symbol="ETHUSDT", timeframe="H4",
            open_time=h4_candles[0].open_time,
            close_time=h4_candles[0].close_time,
            available_at=h4_candles[0].available_at,
            open=Decimal("3000"), high=Decimal("3100"),
            low=Decimal("2950"), close=Decimal("3050"),
            volume=Decimal("200"), turnover=Decimal("600000"),
        )
        from trading_engine.data.storage import DatasetMeta
        import uuid
        eth_meta = DatasetMeta(
            dataset_id=str(uuid.uuid4()),
            symbol="ETHUSDT",
            timeframe="H4",
            source="bybit",
            download_time=_BASE,
            start=_BASE,
            end=_BASE + timedelta(hours=4),
            timezone="UTC",
            schema_version=1,
            data_hash=compute_candle_hash([eth_candle]),
            record_count=1,
        )
        btc_meta = build_candle_dataset_meta(h4_candles, source="bybit")

        store.save_candles(h4_candles, btc_meta)
        store.save_candles([eth_candle], eth_meta)

        btc_results = store.list_datasets("BTCUSDT", "H4")
        eth_results = store.list_datasets("ETHUSDT", "H4")
        assert len(btc_results) == 1
        assert len(eth_results) == 1

    def test_hash_changed_detects_modification(self):
        store = InMemoryDatasetStore()
        candles = _h4_series(3)
        meta = build_candle_dataset_meta(candles, source="bybit")
        dataset_id = store.save_candles(candles, meta)

        # Same data → no change
        assert store.hash_changed(dataset_id, candles) is False

        # Modified data → change detected
        modified = _h4_series(4)  # extra candle
        assert store.hash_changed(dataset_id, modified) is True

    def test_hash_changed_unknown_id_returns_true(self):
        store = InMemoryDatasetStore()
        assert store.hash_changed("unknown", _h4_series(2)) is True

    def test_reproducibility_two_stores_same_hash(self):
        """Same candles in two stores must produce the same hash."""
        candles = _h4_series(5)
        store1 = InMemoryDatasetStore()
        store2 = InMemoryDatasetStore()
        m1 = build_candle_dataset_meta(candles, source="bybit")
        m2 = build_candle_dataset_meta(candles, source="bybit")
        store1.save_candles(candles, m1)
        store2.save_candles(candles, m2)
        assert m1.data_hash == m2.data_hash
