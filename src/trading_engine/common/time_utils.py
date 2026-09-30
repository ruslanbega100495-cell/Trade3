"""
Time utilities with injectable clock pattern.

Why this exists:
  v2 CircuitBreaker used datetime.now(timezone.utc) directly, which permanently
  blocked a 24-month backtest after the first CB trigger (wall-clock time
  never advanced while replaying historical bars).

  V3 fix: every time-dependent component receives a TimeSource instance.
  - Production: WallClockTimeSource
  - Backtest:   SimulatedTimeSource (advances with bar timestamps)
  - Tests:      FixedTimeSource (deterministic, fully controllable)

Usage:
    cb = CircuitBreaker(clock=SimulatedTimeSource(bar_ts))
    cb = CircuitBreaker(clock=WallClockTimeSource())
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone, timedelta
from typing import Protocol, runtime_checkable


# ---------------------------------------------------------------------------
# TimeSource protocol and implementations
# ---------------------------------------------------------------------------

@runtime_checkable
class TimeSource(Protocol):
    """Abstract clock. All time-dependent components depend on this, not wall clock."""
    def now(self) -> datetime:
        """Return current time as timezone-aware UTC datetime."""
        ...


class WallClockTimeSource:
    """Production clock — real wall-clock UTC time."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class SimulatedTimeSource:
    """
    Backtest clock — advances via set_time() calls from the engine.
    Immutable snapshot returned per call — no side effects on read.
    """

    def __init__(self, initial: datetime | None = None) -> None:
        self._current = initial or datetime(2020, 1, 1, tzinfo=timezone.utc)

    def set_time(self, ts: datetime) -> None:
        """Called by backtest engine at the start of each bar."""
        if ts.tzinfo is None:
            raise ValueError("SimulatedTimeSource requires timezone-aware datetime")
        self._current = ts

    def advance(self, delta: timedelta) -> None:
        self._current = self._current + delta

    def now(self) -> datetime:
        return self._current


class FixedTimeSource:
    """Test clock — always returns the same frozen time."""

    def __init__(self, fixed: datetime) -> None:
        if fixed.tzinfo is None:
            raise ValueError("FixedTimeSource requires timezone-aware datetime")
        self._fixed = fixed

    def now(self) -> datetime:
        return self._fixed


# ---------------------------------------------------------------------------
# Bar alignment helpers
# ---------------------------------------------------------------------------

TIMEFRAME_MINUTES: dict[str, int] = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
}


def bar_close_time(open_time: datetime, timeframe: str) -> datetime:
    """
    Return the close time of a bar given its open time and timeframe.
    Close = open + duration - 1 microsecond (exclusive-end convention).
    """
    minutes = _tf_minutes(timeframe)
    return open_time + timedelta(minutes=minutes) - timedelta(microseconds=1)


def is_bar_closed(open_time: datetime, timeframe: str, now: datetime) -> bool:
    """
    Return True only if the bar is fully closed at `now`.

    V3 rule (fixes v2 P1-7 H4 alignment bug):
      A bar is available only AFTER its close time has passed.
      NOT at open_time. NOT at open_time + duration - epsilon.
      Only when: now >= open_time + duration.
    """
    minutes = _tf_minutes(timeframe)
    close = open_time + timedelta(minutes=minutes)
    return now >= close


def htf_bar_open_time(ts: datetime, timeframe: str) -> datetime:
    """
    Return the open time of the HTF bar that contains `ts`.

    Example: ts = 2024-01-01 05:30 UTC, timeframe = "H4"
    → H4 bar containing 05:30 is 04:00-08:00
    → returns 2024-01-01 04:00 UTC
    """
    minutes = _tf_minutes(timeframe)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    elapsed = (ts - epoch).total_seconds() / 60
    bar_index = int(elapsed // minutes)
    return epoch + timedelta(minutes=bar_index * minutes)


def htf_bar_available_at(open_time: datetime, timeframe: str) -> datetime:
    """
    Return the earliest timestamp at which this HTF bar is available.
    = open_time + duration (i.e., the bar's close + 1 tick).
    """
    minutes = _tf_minutes(timeframe)
    return open_time + timedelta(minutes=minutes)


def _tf_minutes(timeframe: str) -> int:
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError(f"Unknown timeframe: {timeframe!r}. Known: {list(TIMEFRAME_MINUTES)}")
    return TIMEFRAME_MINUTES[timeframe]


# ---------------------------------------------------------------------------
# Timezone helpers
# ---------------------------------------------------------------------------

UTC = timezone.utc


def ensure_utc(dt: datetime) -> datetime:
    """Attach UTC timezone if naive, raise if already has a different tz."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    if dt.utcoffset() != timedelta(0):
        raise ValueError(f"Expected UTC datetime, got offset={dt.utcoffset()}")
    return dt


def funding_timestamps_in_range(start: datetime, end: datetime) -> list[datetime]:
    """
    Return the funding timestamps (00:00, 08:00, 16:00 UTC) within [start, end).
    Used by backtest engine to charge funding costs.
    """
    funding_hours = (0, 8, 16)
    result: list[datetime] = []
    current = start.replace(hour=0, minute=0, second=0, microsecond=0)
    while current < end:
        for h in funding_hours:
            ts = current.replace(hour=h)
            if start <= ts < end:
                result.append(ts)
        current += timedelta(days=1)
    return result
