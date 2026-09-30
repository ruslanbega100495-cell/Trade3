"""
Data layer models.

Critical invariant: event_time ≠ available_at.

  event_time   — when the event occurred (bar open, funding timestamp).
  available_at — when the strategy may use this data point.

Example (H4 candle):
  open_time    = 2024-10-01 08:00 UTC
  close_time   = 2024-10-01 12:00 UTC
  available_at = 2024-10-01 12:00 UTC   ← strategy cannot use before this

For funding/OI: available_at == timestamp (known at that moment).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional


@dataclass(frozen=True)
class CandleRecord:
    """
    Single OHLCV bar with explicit availability semantics.

    Invariant: available_at == close_time == open_time + duration.
    """
    symbol: str
    timeframe: str            # internal format: "M5", "H1", "H4", "D1", etc.
    open_time: datetime       # bar open (UTC)
    close_time: datetime      # bar close = open_time + duration
    available_at: datetime    # when strategy may use this bar (= close_time)
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    turnover: Decimal

    def is_available_at(self, now: datetime) -> bool:
        """Return True iff this candle is available at `now`."""
        return now >= self.available_at


@dataclass(frozen=True)
class FundingRecord:
    """Funding rate record. available_at == funding_time (known at that moment)."""
    symbol: str
    funding_time: datetime    # when funding was applied (UTC): 00:00, 08:00, 16:00
    available_at: datetime    # = funding_time
    funding_rate: Decimal     # e.g. Decimal("0.0001") = 0.01%

    def is_available_at(self, now: datetime) -> bool:
        return now >= self.available_at


@dataclass(frozen=True)
class OIRecord:
    """Open interest snapshot. available_at == timestamp."""
    symbol: str
    timestamp: datetime       # snapshot time (UTC)
    available_at: datetime    # = timestamp
    open_interest: Decimal

    def is_available_at(self, now: datetime) -> bool:
        return now >= self.available_at


@dataclass(frozen=True)
class DatasetMeta:
    """
    Metadata for a downloaded research dataset.

    If data_hash changes → treat as a new dataset.
    schema_version bump → incompatible schema change, re-download required.
    """
    dataset_id: str           # UUID
    symbol: str
    timeframe: str
    source: str               # e.g. "bybit"
    download_time: datetime   # when this dataset was fetched (UTC)
    start: datetime           # first candle open_time
    end: datetime             # last candle close_time
    timezone: str             # always "UTC"
    schema_version: int       # increment when model fields change
    data_hash: str            # SHA-256[:16] of content — detects any modification
    record_count: int
