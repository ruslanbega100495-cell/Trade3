"""
Dataset storage abstraction.

Research datasets must be:
  - Reproducible: same content → same hash
  - Versioned: schema bumps detectable without reading data
  - Immutable: raw data never modified after initial download
  - Identifiable: every dataset has a unique ID and content hash

Raw vs normalized split:
  Raw data is stored as-is from the exchange.
  Normalized data has been quality-checked and aligned.
  They are never mixed — separate stores.
"""
from __future__ import annotations

import hashlib
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Optional

from trading_engine.data.models import CandleRecord, DatasetMeta, FundingRecord, OIRecord

SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# Content hashes — deterministic, order-independent
# ---------------------------------------------------------------------------

def compute_candle_hash(candles: list[CandleRecord]) -> str:
    """
    SHA-256[:16] of candle content.
    Sorted by open_time for determinism — same data in any order → same hash.
    """
    rows = sorted(
        f"{c.open_time.isoformat()},{c.open},{c.high},{c.low},{c.close},{c.volume},{c.turnover}"
        for c in candles
    )
    content = "\n".join(rows)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def compute_funding_hash(records: list[FundingRecord]) -> str:
    rows = sorted(
        f"{r.funding_time.isoformat()},{r.symbol},{r.funding_rate}"
        for r in records
    )
    content = "\n".join(rows)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def compute_oi_hash(records: list[OIRecord]) -> str:
    rows = sorted(
        f"{r.timestamp.isoformat()},{r.symbol},{r.open_interest}"
        for r in records
    )
    content = "\n".join(rows)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Dataset metadata builder
# ---------------------------------------------------------------------------

def build_candle_dataset_meta(
    candles: list[CandleRecord],
    source: str,
    download_time: Optional[datetime] = None,
) -> DatasetMeta:
    """Build DatasetMeta from a list of candles."""
    if not candles:
        raise ValueError("Cannot build metadata for empty candle list")
    if download_time is None:
        download_time = datetime.now(timezone.utc)
    sorted_c = sorted(candles, key=lambda c: c.open_time)
    return DatasetMeta(
        dataset_id=str(uuid.uuid4()),
        symbol=sorted_c[0].symbol,
        timeframe=sorted_c[0].timeframe,
        source=source,
        download_time=download_time,
        start=sorted_c[0].open_time,
        end=sorted_c[-1].close_time,
        timezone="UTC",
        schema_version=SCHEMA_VERSION,
        data_hash=compute_candle_hash(candles),
        record_count=len(candles),
    )


# ---------------------------------------------------------------------------
# Abstract store
# ---------------------------------------------------------------------------

class DatasetStore(ABC):
    """
    Abstract storage for research datasets.
    Each implementation must guarantee:
      - save → load roundtrip returns identical data
      - two saves of identical content produce the same data_hash
    """

    @abstractmethod
    def save_candles(
        self,
        candles: list[CandleRecord],
        meta: DatasetMeta,
    ) -> str:
        """Save candles with metadata. Returns dataset_id."""
        ...

    @abstractmethod
    def load_candles(self, dataset_id: str) -> tuple[list[CandleRecord], DatasetMeta]:
        """Load by dataset_id. Raises KeyError if not found."""
        ...

    @abstractmethod
    def list_datasets(self, symbol: str, timeframe: str) -> list[DatasetMeta]:
        """List all stored datasets for this symbol+timeframe."""
        ...

    def hash_changed(self, dataset_id: str, new_candles: list[CandleRecord]) -> bool:
        """
        Return True if new_candles differ from what was stored.
        If dataset_id not found, returns True (treat as new).
        """
        try:
            _, meta = self.load_candles(dataset_id)
        except KeyError:
            return True
        return meta.data_hash != compute_candle_hash(new_candles)


# ---------------------------------------------------------------------------
# In-memory implementation (tests / prototyping)
# ---------------------------------------------------------------------------

class InMemoryDatasetStore(DatasetStore):
    """In-memory store. No persistence. Used in tests and research notebooks."""

    def __init__(self) -> None:
        self._candles: dict[str, list[CandleRecord]] = {}
        self._meta: dict[str, DatasetMeta] = {}

    def save_candles(
        self,
        candles: list[CandleRecord],
        meta: DatasetMeta,
    ) -> str:
        self._candles[meta.dataset_id] = list(candles)
        self._meta[meta.dataset_id] = meta
        return meta.dataset_id

    def load_candles(self, dataset_id: str) -> tuple[list[CandleRecord], DatasetMeta]:
        if dataset_id not in self._meta:
            raise KeyError(f"Dataset not found: {dataset_id!r}")
        return list(self._candles[dataset_id]), self._meta[dataset_id]

    def list_datasets(self, symbol: str, timeframe: str) -> list[DatasetMeta]:
        return [
            m for m in self._meta.values()
            if m.symbol == symbol and m.timeframe == timeframe
        ]
