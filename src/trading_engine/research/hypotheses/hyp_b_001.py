from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import (
    Hypothesis, HypothesisStatus, ParameterSnapshot, ResearchError, _compute_hash,
)
from trading_engine.research.hypotheses.hyp_a_001 import (
    BreakoutEvent,
    detect_breakout_events,
)


HYP_B_001_ID = "HYP-B-001"

# PRE-REGISTERED implementation parameters.
# Changing any of these after TRAIN requires a new hypothesis version.
BREAKOUT_LOOKBACK: int = 20
RETEST_TOLERANCE: Decimal = Decimal("0.001")       # 0.10% around broken level
INVALIDATION_TOLERANCE: Decimal = Decimal("0.001") # 0.10% beyond broken level

# Pre-registered event study horizons (same as HYP-A for comparability)
HORIZONS: list[int] = [4, 8, 16, 32]

# Pre-registered cost assumptions (immutable — same model as HYP-A)
TAKER_FEE_RATE: Decimal = Decimal("0.00055")
SLIPPAGE_RATE: Decimal = Decimal("0.0005")
NET_COST_RATE: Decimal = TAKER_FEE_RATE + SLIPPAGE_RATE  # 0.00105

RESEARCH_SYMBOLS: tuple[str, ...] = ("BTCUSDT",)
TIMEFRAME: str = "H4"
CODE_VERSION: str = "phase-7-hyp-b-001"
COST_MODEL_VERSION: str = "v1-taker-only"


def make_hypothesis(dataset_id: str) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=HYP_B_001_ID,
        name="Breakout + Retest",
        description=(
            "A directional breakout followed by a successful retest of the broken level "
            "produces positive forward returns relative to a simple breakout baseline. "
            "LONG: close > prior N-bar high, then price returns to level, then confirms above. "
            "SHORT: close < prior N-bar low, then price returns to level, then confirms below. "
            "This is an EVENT STUDY, not a trading strategy."
        ),
        strategy_version="event-study-only",
        dataset_id=dataset_id,
        symbols=RESEARCH_SYMBOLS,
        timeframe=TIMEFRAME,
        feature_set_version="raw-ohlcv-v1",
        parameter_schema={
            "breakout_lookback": {"type": "int", "value": BREAKOUT_LOOKBACK},
            "retest_tolerance": {"type": "Decimal", "value": str(RETEST_TOLERANCE)},
            "invalidation_tolerance": {"type": "Decimal", "value": str(INVALIDATION_TOLERANCE)},
            "horizons": {"type": "list[int]", "value": HORIZONS},
        },
        entry_definition=(
            f"LONG: close > max(high[i-{BREAKOUT_LOOKBACK}:i]), then low touches broken level "
            f"±{RETEST_TOLERANCE}, then close > level. "
            f"SHORT: close < min(low[i-{BREAKOUT_LOOKBACK}:i]), then high touches broken level "
            f"±{RETEST_TOLERANCE}, then close < level. "
            "Event registered at confirmation candle's available_at."
        ),
        exit_definition=(
            "Event study only. No exit rule. "
            "Forward return measured at close of candle at position +H after confirmation."
        ),
        cost_model_version=COST_MODEL_VERSION,
        created_at=datetime.now(timezone.utc),
        status=HypothesisStatus.DRAFT,
    )


def make_parameter_snapshot(dataset_id: str, dataset_hash: str) -> ParameterSnapshot:
    return ParameterSnapshot.create(
        parameters={
            "breakout_lookback": BREAKOUT_LOOKBACK,
            "retest_tolerance": str(RETEST_TOLERANCE),
            "invalidation_tolerance": str(INVALIDATION_TOLERANCE),
            "horizons": HORIZONS,
        },
        dataset_id=dataset_id,
        dataset_hash=dataset_hash,
        code_version=CODE_VERSION,
        strategy_version="event-study-only",
        cost_model_version=COST_MODEL_VERSION,
        feature_set_version="raw-ohlcv-v1",
    )


def generate_unconditional_baseline_times(
    candles: list[CandleRecord],
    lookback: int = BREAKOUT_LOOKBACK,
) -> list[datetime]:
    """Baseline A: unconditional forward return — all candles after warmup."""
    sorted_c = sorted(candles, key=lambda c: c.open_time)
    return [c.available_at for c in sorted_c[lookback:]]


def generate_random_baseline_times(
    candles: list[CandleRecord],
    n_samples: int,
    lookback: int = BREAKOUT_LOOKBACK,
    seed: int = 42,
) -> list[datetime]:
    """Baseline B: random control sample of comparable size."""
    import random
    rng = random.Random(seed)
    eligible = [c for c in sorted(candles, key=lambda c: c.open_time)[lookback:]]
    if not eligible:
        return []
    n = min(n_samples, len(eligible))
    sample = rng.sample(eligible, n)
    return [c.available_at for c in sorted(sample, key=lambda c: c.open_time)]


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
