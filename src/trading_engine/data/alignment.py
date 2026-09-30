"""
Candle alignment and availability filtering.

Owns the timeframe→minutes mapping for the data layer.
Uses the same formula as time_utils.htf_bar_available_at for consistency:
  available_at = open_time + duration

Supported internal timeframe names (superset of time_utils.TIMEFRAME_MINUTES):
  M1, M3, M5, M15, M30, H1, H2, H4, H6, H12, D1, W1
"""
from __future__ import annotations

from datetime import datetime, timedelta

from trading_engine.data.models import CandleRecord, FundingRecord, OIRecord


# Internal timeframe name → duration in minutes
DATA_TF_MINUTES: dict[str, int] = {
    "M1":  1,
    "M3":  3,
    "M5":  5,
    "M15": 15,
    "M30": 30,
    "H1":  60,
    "H2":  120,
    "H4":  240,
    "H6":  360,
    "H12": 720,
    "D1":  1440,
    "W1":  10080,
}

# Bybit API interval strings → internal timeframe names
BYBIT_TO_INTERNAL: dict[str, str] = {
    "1":   "M1",
    "3":   "M3",
    "5":   "M5",
    "15":  "M15",
    "30":  "M30",
    "60":  "H1",
    "120": "H2",
    "240": "H4",
    "360": "H6",
    "720": "H12",
    "D":   "D1",
    "W":   "W1",
}


def candle_available_at(open_time: datetime, timeframe: str) -> datetime:
    """
    Return the datetime when a candle becomes available for strategy use.
    = open_time + duration (bar must be fully closed before use).

    Uses DATA_TF_MINUTES (superset of time_utils.TIMEFRAME_MINUTES).
    Consistent with time_utils.htf_bar_available_at.
    """
    if timeframe not in DATA_TF_MINUTES:
        raise ValueError(
            f"Unknown timeframe: {timeframe!r}. Known: {sorted(DATA_TF_MINUTES)}"
        )
    return open_time + timedelta(minutes=DATA_TF_MINUTES[timeframe])


def tf_duration(timeframe: str) -> timedelta:
    """Return the duration of one bar for the given timeframe."""
    if timeframe not in DATA_TF_MINUTES:
        raise ValueError(f"Unknown timeframe: {timeframe!r}")
    return timedelta(minutes=DATA_TF_MINUTES[timeframe])


def filter_available_candles(
    candles: list[CandleRecord],
    as_of: datetime,
) -> list[CandleRecord]:
    """
    Return only candles whose available_at <= as_of.
    This is the ONLY function that should gate candle access in backtest/research.
    Any candle with available_at > as_of is a future leak.
    """
    return [c for c in candles if c.available_at <= as_of]


def filter_available_funding(
    records: list[FundingRecord],
    as_of: datetime,
) -> list[FundingRecord]:
    return [r for r in records if r.available_at <= as_of]


def filter_available_oi(
    records: list[OIRecord],
    as_of: datetime,
) -> list[OIRecord]:
    return [r for r in records if r.available_at <= as_of]
