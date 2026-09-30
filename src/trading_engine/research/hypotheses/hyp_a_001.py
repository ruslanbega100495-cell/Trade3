"""
HYP-A-001 — Trend Breakout Event Study

Research question:
    After a confirmed close above/below the previous N-bar high/low,
    does price show statistically significant continuation at predefined horizons?

This is an EVENT STUDY only — NOT a trading strategy.
No BUY/SELL signals, no position sizing, no live orders.

Pre-registered parameters (immutable after registration):
    lookback  = 20 bars
    horizons  = [4, 8, 16, 32]
    direction = LONG + SHORT

Cost assumption (pre-registered, NOT changed after seeing results):
    taker_fee   = 0.00055  (0.055%)
    slippage    = 0.0005   (0.05%)
    funding     = NOT INCLUDED in event study (forward return only)
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import (
    Hypothesis, HypothesisStatus, ParameterSnapshot,
    ResearchError, _compute_hash,
)


# ── Pre-registered immutable config ───────────────────────────────────────

HYP_A_001_ID = "HYP-A-001"

# These are the ONLY parameters. Never change them after registration.
# To test different parameters → new hypothesis version.
LOOKBACK: int = 20
HORIZONS: list[int] = [4, 8, 16, 32]
TAKER_FEE_RATE: Decimal = Decimal("0.00055")
SLIPPAGE_RATE: Decimal = Decimal("0.0005")

# Cost proxy for net estimate (applied once in each direction)
NET_COST_RATE: Decimal = TAKER_FEE_RATE + SLIPPAGE_RATE  # 0.00105

RESEARCH_SYMBOLS: tuple[str, ...] = ("BTCUSDT",)
TIMEFRAME: str = "H4"
CODE_VERSION: str = "phase-7-step-7.2"
COST_MODEL_VERSION: str = "v1-taker-only"


def make_hypothesis(dataset_id: str) -> Hypothesis:
    """
    Create the HYP-A-001 Hypothesis dataclass in DRAFT status.
    Call registry.register(hypothesis) to make it REGISTERED and immutable.
    """
    return Hypothesis(
        hypothesis_id=HYP_A_001_ID,
        name="Trend Breakout",
        description=(
            "After a confirmed candle close above the previous N-bar high (LONG) "
            "or below the previous N-bar low (SHORT), price shows statistically "
            "significant continuation at predefined forward-return horizons. "
            "This is an EVENT STUDY, not a trading strategy."
        ),
        strategy_version="event-study-only",
        dataset_id=dataset_id,
        symbols=RESEARCH_SYMBOLS,
        timeframe=TIMEFRAME,
        feature_set_version="raw-ohlcv-v1",
        parameter_schema={
            "lookback": {"type": "int", "value": LOOKBACK},
            "horizons": {"type": "list[int]", "value": HORIZONS},
        },
        entry_definition=(
            f"LONG: candle.close > max(candle[i-{LOOKBACK}:i].high) — previous {LOOKBACK} bars. "
            f"SHORT: candle.close < min(candle[i-{LOOKBACK}:i].low) — previous {LOOKBACK} bars. "
            "Event registered at candle.available_at."
        ),
        exit_definition=(
            "Event study only. No exit rule. "
            "Forward return measured at close of candle at position +H."
        ),
        cost_model_version=COST_MODEL_VERSION,
        created_at=datetime.now(timezone.utc),
        status=HypothesisStatus.DRAFT,
    )


def make_parameter_snapshot(dataset_id: str, dataset_hash: str) -> ParameterSnapshot:
    return ParameterSnapshot.create(
        parameters={"lookback": LOOKBACK, "horizons": HORIZONS},
        dataset_id=dataset_id,
        dataset_hash=dataset_hash,
        code_version=CODE_VERSION,
        strategy_version="event-study-only",
        cost_model_version=COST_MODEL_VERSION,
        feature_set_version="raw-ohlcv-v1",
    )


# ── Breakout event detector ────────────────────────────────────────────────

@dataclass(frozen=True)
class BreakoutEvent:
    """
    A single breakout event.

    available_at: when this event becomes known (= trigger candle's available_at).
    trigger_price: close of the trigger candle.
    breakout_level: the high (LONG) or low (SHORT) that was breached.
    direction: "LONG" or "SHORT"
    no_lookahead_verified: always True — enforced by detector logic.
    """
    available_at: datetime
    trigger_price: Decimal
    breakout_level: Decimal
    direction: str                  # "LONG" | "SHORT"
    candle_index: int               # index of trigger candle in input list
    no_lookahead_verified: bool = True


def detect_breakout_events(
    candles: list[CandleRecord],
    lookback: int = LOOKBACK,
) -> tuple[list[BreakoutEvent], list[BreakoutEvent]]:
    """
    Scan closed candles and return (long_events, short_events).

    LONG event at candle i:
        level = max(candle[j].high for j in range(i-lookback, i))  ← PREVIOUS bars only
        event if candle[i].close > level

    SHORT event at candle i:
        level = min(candle[j].low for j in range(i-lookback, i))   ← PREVIOUS bars only
        event if candle[i].close < level

    Temporal guarantee:
        The level uses candles [i-lookback, i-1] — all closed before bar i even opens.
        The event is registered at candle[i].available_at — after bar i closes.
        No future information is used.

    Raises ResearchError if lookback < 1 or candles is empty.
    """
    if lookback < 1:
        raise ResearchError(f"lookback must be >= 1, got {lookback}")
    if not candles:
        return [], []

    sorted_candles = sorted(candles, key=lambda c: c.open_time)
    long_events: list[BreakoutEvent] = []
    short_events: list[BreakoutEvent] = []

    for i in range(lookback, len(sorted_candles)):
        current = sorted_candles[i]

        # Level uses ONLY previous bars: indices [i-lookback, i-1]
        # Current bar (index i) is EXCLUDED — no lookahead.
        window = sorted_candles[i - lookback: i]

        long_level = max(c.high for c in window)
        short_level = min(c.low for c in window)

        # LONG: current close breaks above previous N-bar high (strict >)
        if current.close > long_level:
            long_events.append(BreakoutEvent(
                available_at=current.available_at,
                trigger_price=current.close,
                breakout_level=long_level,
                direction="LONG",
                candle_index=i,
            ))

        # SHORT: current close breaks below previous N-bar low (strict <)
        # Evaluated independently — same bar can produce both if conditions allow.
        if current.close < short_level:
            short_events.append(BreakoutEvent(
                available_at=current.available_at,
                trigger_price=current.close,
                breakout_level=short_level,
                direction="SHORT",
                candle_index=i,
            ))

    return long_events, short_events


# ── Baseline generators ───────────────────────────────────────────────────

def generate_random_baseline_times(
    candles: list[CandleRecord],
    n_samples: int,
    lookback: int = LOOKBACK,
    seed: int = 42,
) -> list[datetime]:
    """
    Generate random event times from the same candle universe (after warmup).
    Used as Baseline B: non-event observations with comparable horizons.
    """
    import random
    rng = random.Random(seed)
    eligible = [c for c in sorted(candles, key=lambda c: c.open_time)[lookback:]]
    if not eligible:
        return []
    n = min(n_samples, len(eligible))
    sample = rng.sample(eligible, n)
    return [c.available_at for c in sorted(sample, key=lambda c: c.open_time)]


def generate_unconditional_baseline_times(
    candles: list[CandleRecord],
    lookback: int = LOOKBACK,
) -> list[datetime]:
    """
    Baseline A: unconditional forward return — all candles after warmup.
    """
    sorted_c = sorted(candles, key=lambda c: c.open_time)
    return [c.available_at for c in sorted_c[lookback:]]
