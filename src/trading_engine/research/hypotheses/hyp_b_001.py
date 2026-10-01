from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import ResearchError
from trading_engine.research.hypotheses.hyp_a_001 import (
    BreakoutEvent,
    detect_breakout_events,
)


HYP_B_001_ID = "HYP-B-001"

# PRE-REGISTERED implementation parameters.
# Changing any of these after TRAIN requires a new hypothesis version.
BREAKOUT_LOOKBACK = 20
RETEST_TOLERANCE = Decimal("0.001")       # 0.10% around broken level
INVALIDATION_TOLERANCE = Decimal("0.001") # 0.10% beyond broken level


@dataclass(frozen=True)
class BreakoutRetestEvent:
    breakout_available_at: datetime
    retest_available_at: datetime
    confirmation_available_at: datetime
    breakout_price: Decimal
    breakout_level: Decimal
    confirmation_price: Decimal
    direction: str
    breakout_candle_index: int
    retest_candle_index: int
    confirmation_candle_index: int
    no_lookahead_verified: bool = True


def _touches_level(
    candle: CandleRecord,
    level: Decimal,
    tolerance: Decimal,
    direction: str,
) -> bool:
    if direction == "LONG":
        lower = level * (Decimal("1") - tolerance)
        upper = level * (Decimal("1") + tolerance)
        return candle.low <= upper and candle.high >= lower

    upper = level * (Decimal("1") + tolerance)
    lower = level * (Decimal("1") - tolerance)
    return candle.high >= lower and candle.low <= upper


def _invalidated(
    candle: CandleRecord,
    level: Decimal,
    tolerance: Decimal,
    direction: str,
) -> bool:
    if direction == "LONG":
        return candle.close < level * (Decimal("1") - tolerance)
    return candle.close > level * (Decimal("1") + tolerance)


def _confirmed(
    candle: CandleRecord,
    level: Decimal,
    direction: str,
) -> bool:
    if direction == "LONG":
        return candle.close > level
    return candle.close < level


def detect_breakout_retest_events(
    candles: list[CandleRecord],
    lookback: int = BREAKOUT_LOOKBACK,
    retest_tolerance: Decimal = RETEST_TOLERANCE,
    invalidation_tolerance: Decimal = INVALIDATION_TOLERANCE,
) -> tuple[list[BreakoutRetestEvent], list[BreakoutRetestEvent]]:
    """
    HYP-B-001 event detector.

    Sequence:
        BREAKOUT -> RETEST -> CONFIRMATION

    Guarantees:
    - breakout uses only completed candles before trigger;
    - retest starts strictly after breakout candle;
    - confirmation occurs strictly after retest candle;
    - invalidation terminates the pending sequence;
    - only the first completed sequence per breakout is emitted;
    - LONG and SHORT are evaluated independently;
    - no future candle is used to define an earlier event.
    """
    if lookback < 1:
        raise ResearchError(f"lookback must be >= 1, got {lookback}")
    if retest_tolerance < 0:
        raise ResearchError("retest_tolerance must be >= 0")
    if invalidation_tolerance < 0:
        raise ResearchError("invalidation_tolerance must be >= 0")
    if not candles:
        return [], []

    sorted_candles = sorted(candles, key=lambda c: c.open_time)
    long_breakouts, short_breakouts = detect_breakout_events(
        sorted_candles, lookback=lookback
    )

    def resolve(
        breakouts: list[BreakoutEvent],
    ) -> list[BreakoutRetestEvent]:
        results: list[BreakoutRetestEvent] = []

        for breakout in breakouts:
            retest_index = None

            for j in range(breakout.candle_index + 1, len(sorted_candles)):
                candle = sorted_candles[j]

                if _invalidated(
                    candle,
                    breakout.breakout_level,
                    invalidation_tolerance,
                    breakout.direction,
                ):
                    break

                if _touches_level(
                    candle,
                    breakout.breakout_level,
                    retest_tolerance,
                    breakout.direction,
                ):
                    retest_index = j
                    break

            if retest_index is None:
                continue

            # Confirmation must be strictly AFTER the retest candle.
            for j in range(retest_index + 1, len(sorted_candles)):
                candle = sorted_candles[j]

                if _invalidated(
                    candle,
                    breakout.breakout_level,
                    invalidation_tolerance,
                    breakout.direction,
                ):
                    break

                if _confirmed(
                    candle,
                    breakout.breakout_level,
                    breakout.direction,
                ):
                    results.append(
                        BreakoutRetestEvent(
                            breakout_available_at=breakout.available_at,
                            retest_available_at=sorted_candles[
                                retest_index
                            ].available_at,
                            confirmation_available_at=candle.available_at,
                            breakout_price=breakout.trigger_price,
                            breakout_level=breakout.breakout_level,
                            confirmation_price=candle.close,
                            direction=breakout.direction,
                            breakout_candle_index=breakout.candle_index,
                            retest_candle_index=retest_index,
                            confirmation_candle_index=j,
                        )
                    )
                    break

        return results

    return resolve(long_breakouts), resolve(short_breakouts)
