from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import ResearchError
from trading_engine.research.hypotheses.hyp_b_001 import (
    BREAKOUT_LOOKBACK,
    BreakoutRetestEvent,
    detect_breakout_retest_events,
)


UTC = timezone.utc
BASE = datetime(2024, 1, 1, tzinfo=UTC)


def candle(i, close, high=None, low=None):
    p = Decimal(str(close))
    h = Decimal(str(high if high is not None else close + 100))
    l = Decimal(str(low if low is not None else close - 100))
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe="H4",
        open_time=BASE + timedelta(hours=4 * i),
        close_time=BASE + timedelta(hours=4 * i + 4),
        available_at=BASE + timedelta(hours=4 * i + 4),
        open=p,
        high=h,
        low=l,
        close=p,
        volume=Decimal("100"),
        turnover=Decimal("6500000"),
    )


def flat(n, price=65000):
    return [candle(i, price) for i in range(n)]


def test_long_breakout_retest_confirmation_sequence():
    candles = flat(20)

    # breakout: close > previous high 65100
    candles.append(candle(20, 65200, high=65300, low=65150))

    # retest: trades back to broken level, but does not invalidate
    candles.append(candle(21, 65100, high=65200, low=65050))

    # confirmation: close back above level
    candles.append(candle(22, 65300, high=65400, low=65200))

    longs, shorts = detect_breakout_retest_events(candles)

    assert len(longs) == 1
    assert len(shorts) == 0

    event = longs[0]
    assert isinstance(event, BreakoutRetestEvent)
    assert event.direction == "LONG"
    assert event.breakout_candle_index == 20
    assert event.retest_candle_index == 21
    assert event.confirmation_candle_index == 22
    assert event.no_lookahead_verified is True


def test_confirmation_cannot_be_same_candle_as_retest():
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))

    # Retest candle closes above level, but it is still the retest candle.
    candles.append(candle(21, 65200, high=65300, low=65050))

    longs, _ = detect_breakout_retest_events(candles)

    assert longs == []


def test_invalidation_after_breakout_blocks_sequence():
    candles = flat(20)
    candles.append(candle(20, 65200, high=65300, low=65150))

    # 0.1% invalidation threshold around 65100.
    candles.append(candle(21, 65000, high=65100, low=64900))

    candles.append(candle(22, 65300, high=65400, low=65200))

    longs, _ = detect_breakout_retest_events(candles)

    assert longs == []


def test_retest_must_happen_after_breakout():
    candles = flat(20)

    # No breakout at this point; touching 65100 must not create HYP-B event.
    candles.append(candle(20, 65050, high=65100, low=64950))
    candles.append(candle(21, 65300, high=65400, low=65200))

    longs, _ = detect_breakout_retest_events(candles)

    assert longs == []


def test_short_breakout_retest_confirmation_sequence():
    candles = flat(20)

    # previous low = 64900
    candles.append(candle(20, 64800, high=64850, low=64700))

    # retest toward broken level
    candles.append(candle(21, 64900, high=64950, low=64800))

    # confirmation below level
    candles.append(candle(22, 64750, high=64800, low=64650))

    _, shorts = detect_breakout_retest_events(candles)

    assert len(shorts) == 1
    assert shorts[0].direction == "SHORT"
    assert shorts[0].breakout_candle_index == 20
    assert shorts[0].retest_candle_index == 21
    assert shorts[0].confirmation_candle_index == 22


def test_invalid_parameters_rejected():
    with pytest.raises(ResearchError):
        detect_breakout_retest_events([], lookback=0)

    with pytest.raises(ResearchError):
        detect_breakout_retest_events([], retest_tolerance=Decimal("-0.1"))

    with pytest.raises(ResearchError):
        detect_breakout_retest_events([], invalidation_tolerance=Decimal("-0.1"))


def test_warmup_requires_full_breakout_lookback():
    candles = flat(BREAKOUT_LOOKBACK - 1)
    longs, shorts = detect_breakout_retest_events(candles)

    assert longs == []
    assert shorts == []
