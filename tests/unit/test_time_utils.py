"""
Unit tests for common/time_utils.py

All tests are deterministic — no wall clock, no randomness.
Tests document the V3 fix for P1-7 (H4 alignment bug in v2).
"""

import pytest
from datetime import datetime, timezone, timedelta

from trading_engine.common.time_utils import (
    WallClockTimeSource,
    SimulatedTimeSource,
    FixedTimeSource,
    is_bar_closed,
    htf_bar_open_time,
    htf_bar_available_at,
    bar_close_time,
    ensure_utc,
    funding_timestamps_in_range,
    _tf_minutes,
)


UTC = timezone.utc


# ---------------------------------------------------------------------------
# TimeSource implementations
# ---------------------------------------------------------------------------

class TestSimulatedTimeSource:
    def test_initial_time_returned(self):
        ts = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
        clock = SimulatedTimeSource(ts)
        assert clock.now() == ts

    def test_set_time_advances_clock(self):
        clock = SimulatedTimeSource(datetime(2024, 1, 1, tzinfo=UTC))
        new_ts = datetime(2024, 6, 15, 8, 0, tzinfo=UTC)
        clock.set_time(new_ts)
        assert clock.now() == new_ts

    def test_advance_delta(self):
        start = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        clock = SimulatedTimeSource(start)
        clock.advance(timedelta(hours=4))
        assert clock.now() == datetime(2024, 1, 1, 4, 0, tzinfo=UTC)

    def test_naive_datetime_rejected(self):
        clock = SimulatedTimeSource()
        with pytest.raises(ValueError, match="timezone-aware"):
            clock.set_time(datetime(2024, 1, 1))  # naive

    def test_multiple_reads_idempotent(self):
        ts = datetime(2024, 3, 1, 9, 30, tzinfo=UTC)
        clock = SimulatedTimeSource(ts)
        assert clock.now() == clock.now()


class TestFixedTimeSource:
    def test_always_returns_same_time(self):
        fixed = datetime(2025, 6, 1, 8, 0, tzinfo=UTC)
        clock = FixedTimeSource(fixed)
        assert clock.now() == fixed
        assert clock.now() == fixed

    def test_naive_datetime_rejected(self):
        with pytest.raises(ValueError, match="timezone-aware"):
            FixedTimeSource(datetime(2025, 6, 1))


# ---------------------------------------------------------------------------
# is_bar_closed — the V3 fix for P1-7
# ---------------------------------------------------------------------------

class TestIsBarClosed:
    """
    P1-7 bug in v2: used `start <= now_ts` instead of `start + 4h <= now_ts`.
    A bar is available only AFTER its full duration has elapsed.
    """

    def test_bar_not_closed_at_open(self):
        open_time = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        assert not is_bar_closed(open_time, "H1", open_time)

    def test_bar_not_closed_mid_bar(self):
        open_time = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        now = datetime(2024, 1, 1, 0, 30, tzinfo=UTC)
        assert not is_bar_closed(open_time, "H1", now)

    def test_bar_not_closed_one_second_before_close(self):
        open_time = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        now = datetime(2024, 1, 1, 0, 59, 59, tzinfo=UTC)
        assert not is_bar_closed(open_time, "H1", now)

    def test_bar_closed_exactly_at_close(self):
        open_time = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        now = datetime(2024, 1, 1, 1, 0, tzinfo=UTC)
        assert is_bar_closed(open_time, "H1", now)

    def test_bar_closed_after_close(self):
        open_time = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        now = datetime(2024, 1, 1, 2, 0, tzinfo=UTC)
        assert is_bar_closed(open_time, "H1", now)

    def test_h4_bar_not_available_at_h1_0_of_period(self):
        """
        Reproduces P1-7 exactly:
        H4 bar 04:00-08:00 should NOT be available at 04:00 (first H1 bar of the period).
        """
        h4_open = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)
        h1_0_of_h4 = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)  # v2 incorrectly returned True
        assert not is_bar_closed(h4_open, "H4", h1_0_of_h4)

    def test_h4_bar_not_available_at_h1_1_of_period(self):
        h4_open = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)
        h1_1 = datetime(2024, 1, 1, 5, 0, tzinfo=UTC)
        assert not is_bar_closed(h4_open, "H4", h1_1)

    def test_h4_bar_not_available_at_h1_2_of_period(self):
        h4_open = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)
        h1_2 = datetime(2024, 1, 1, 6, 0, tzinfo=UTC)
        assert not is_bar_closed(h4_open, "H4", h1_2)

    def test_h4_bar_not_available_at_h1_3_of_period(self):
        h4_open = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)
        h1_3 = datetime(2024, 1, 1, 7, 0, tzinfo=UTC)
        assert not is_bar_closed(h4_open, "H4", h1_3)

    def test_h4_bar_available_after_close(self):
        """H4 bar 04:00-08:00 is available at 08:00 (when next H1 bar opens)."""
        h4_open = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)
        next_h1_open = datetime(2024, 1, 1, 8, 0, tzinfo=UTC)
        assert is_bar_closed(h4_open, "H4", next_h1_open)


# ---------------------------------------------------------------------------
# htf_bar_open_time
# ---------------------------------------------------------------------------

class TestHTFBarOpenTime:
    def test_h4_at_start_of_period(self):
        ts = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)
        assert htf_bar_open_time(ts, "H4") == datetime(2024, 1, 1, 4, 0, tzinfo=UTC)

    def test_h4_mid_period(self):
        ts = datetime(2024, 1, 1, 6, 30, tzinfo=UTC)
        assert htf_bar_open_time(ts, "H4") == datetime(2024, 1, 1, 4, 0, tzinfo=UTC)

    def test_h4_at_end_of_period(self):
        ts = datetime(2024, 1, 1, 7, 59, tzinfo=UTC)
        assert htf_bar_open_time(ts, "H4") == datetime(2024, 1, 1, 4, 0, tzinfo=UTC)

    def test_h4_next_period(self):
        ts = datetime(2024, 1, 1, 8, 0, tzinfo=UTC)
        assert htf_bar_open_time(ts, "H4") == datetime(2024, 1, 1, 8, 0, tzinfo=UTC)

    def test_d1(self):
        ts = datetime(2024, 1, 1, 14, 25, tzinfo=UTC)
        assert htf_bar_open_time(ts, "D1") == datetime(2024, 1, 1, 0, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# htf_bar_available_at
# ---------------------------------------------------------------------------

class TestHTFBarAvailableAt:
    def test_h4_available_after_4h(self):
        open_time = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        expected = datetime(2024, 1, 1, 4, 0, tzinfo=UTC)
        assert htf_bar_available_at(open_time, "H4") == expected

    def test_h1_available_after_1h(self):
        open_time = datetime(2024, 1, 1, 10, 0, tzinfo=UTC)
        expected = datetime(2024, 1, 1, 11, 0, tzinfo=UTC)
        assert htf_bar_available_at(open_time, "H1") == expected


# ---------------------------------------------------------------------------
# bar_close_time
# ---------------------------------------------------------------------------

class TestBarCloseTime:
    def test_h1_close(self):
        open_time = datetime(2024, 1, 1, 10, 0, tzinfo=UTC)
        close = bar_close_time(open_time, "H1")
        assert close == datetime(2024, 1, 1, 10, 59, 59, 999999, tzinfo=UTC)


# ---------------------------------------------------------------------------
# ensure_utc
# ---------------------------------------------------------------------------

class TestEnsureUTC:
    def test_naive_gets_utc(self):
        naive = datetime(2024, 1, 1, 12, 0)
        result = ensure_utc(naive)
        assert result.tzinfo is not None
        assert result.utcoffset() == timedelta(0)

    def test_utc_passthrough(self):
        dt = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
        assert ensure_utc(dt) == dt

    def test_non_utc_raises(self):
        from datetime import timezone as tz
        eastern = tz(timedelta(hours=-5))
        dt = datetime(2024, 1, 1, 12, 0, tzinfo=eastern)
        with pytest.raises(ValueError):
            ensure_utc(dt)


# ---------------------------------------------------------------------------
# funding_timestamps_in_range
# ---------------------------------------------------------------------------

class TestFundingTimestamps:
    def test_single_day(self):
        start = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
        end = datetime(2024, 1, 2, 0, 0, tzinfo=UTC)
        result = funding_timestamps_in_range(start, end)
        expected = [
            datetime(2024, 1, 1, 0, 0, tzinfo=UTC),
            datetime(2024, 1, 1, 8, 0, tzinfo=UTC),
            datetime(2024, 1, 1, 16, 0, tzinfo=UTC),
        ]
        assert result == expected

    def test_start_at_08_excludes_00(self):
        start = datetime(2024, 1, 1, 8, 0, tzinfo=UTC)
        end = datetime(2024, 1, 1, 16, 0, tzinfo=UTC)
        result = funding_timestamps_in_range(start, end)
        assert result == [datetime(2024, 1, 1, 8, 0, tzinfo=UTC)]

    def test_empty_range(self):
        start = datetime(2024, 1, 1, 1, 0, tzinfo=UTC)
        end = datetime(2024, 1, 1, 7, 0, tzinfo=UTC)
        assert funding_timestamps_in_range(start, end) == []

    def test_end_is_exclusive(self):
        start = datetime(2024, 1, 1, 15, 0, tzinfo=UTC)
        end = datetime(2024, 1, 1, 16, 0, tzinfo=UTC)
        assert funding_timestamps_in_range(start, end) == []


# ---------------------------------------------------------------------------
# Unknown timeframe raises
# ---------------------------------------------------------------------------

def test_unknown_timeframe_raises():
    with pytest.raises(ValueError, match="Unknown timeframe"):
        _tf_minutes("W1")


def test_is_bar_closed_unknown_timeframe_raises():
    with pytest.raises(ValueError):
        is_bar_closed(datetime(2024, 1, 1, tzinfo=UTC), "W1", datetime(2024, 1, 2, tzinfo=UTC))
