"""
HYP-C-001 — Trend Pullback Continuation Event Study

Research question:
    After an objectively defined trend (EMA20 > EMA50 for TREND_MIN_BARS consecutive
    bars), a pullback against the trend followed by confirmation of continuation
    produces positive forward returns relative to the unconditional baseline.

Pre-registered parameters (immutable after registration):
    EMA_FAST_PERIOD    = 20
    EMA_SLOW_PERIOD    = 50
    TREND_MIN_BARS     = 3
    PULLBACK_TOLERANCE = Decimal("0.005")   # 0.5% zone below EMA_SLOW = invalidation
    HORIZONS           = [4, 8, 16, 32]

No lookahead guarantee:
    EMA[t] uses only closes[0..t].
    Trend state at bar t uses EMA values at t and prior.
    Pullback detected at bar t using close[t] and EMA[t].
    Confirmation at bar t: available_at = sorted_candles[t].available_at.

This is an EVENT STUDY only — NOT a trading strategy.
No BUY/SELL signals. No live orders. No position sizing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import (
    Hypothesis, HypothesisStatus, ParameterSnapshot, ResearchError, _compute_hash,
)


HYP_C_001_ID = "HYP-C-001"

# ── Pre-registered immutable parameters ───────────────────────────────────────
EMA_FAST_PERIOD: int = 20
EMA_SLOW_PERIOD: int = 50
TREND_MIN_BARS: int = 3
PULLBACK_TOLERANCE: Decimal = Decimal("0.005")   # 0.5% band below/above EMA_SLOW

HORIZONS: list[int] = [4, 8, 16, 32]

TAKER_FEE_RATE: Decimal = Decimal("0.00055")
SLIPPAGE_RATE: Decimal = Decimal("0.0005")
NET_COST_RATE: Decimal = TAKER_FEE_RATE + SLIPPAGE_RATE  # 0.00105

RESEARCH_SYMBOLS: tuple[str, ...] = ("BTCUSDT",)
TIMEFRAME: str = "H4"
CODE_VERSION: str = "phase-7-hyp-c-001"
COST_MODEL_VERSION: str = "v1-taker-only"

# Warmup = EMA_SLOW_PERIOD bars. Events cannot occur before this.
WARMUP_BARS: int = EMA_SLOW_PERIOD


# ── Event model ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TrendPullbackEvent:
    """
    A single Trend → Pullback → Confirmation event.

    Sequence (LONG):
        trend established (EMA20 > EMA50 for TREND_MIN_BARS bars)
        → close < EMA20  (pullback into the trend)
        → close > EMA20  (confirmation of continuation)

    Sequence (SHORT):
        trend established (EMA20 < EMA50 for TREND_MIN_BARS bars)
        → close > EMA20  (pullback against downtrend)
        → close < EMA20  (confirmation of continuation)

    Invalidation (terminates sequence):
        LONG:  close < EMA50 * (1 - PULLBACK_TOLERANCE)
        SHORT: close > EMA50 * (1 + PULLBACK_TOLERANCE)

    No-lookahead:
        All EMA values and candle data used are from bars <= confirmation bar.
        available_at = confirmation candle's available_at.
    """
    direction: str                     # "LONG" | "SHORT"
    trend_bar_index: int               # candle index where trend was established
    pullback_bar_index: int            # candle index of pullback bar
    confirmation_bar_index: int        # candle index of confirmation bar
    trend_available_at: datetime       # available_at of trend-establishment bar
    pullback_available_at: datetime    # available_at of pullback bar
    confirmation_available_at: datetime  # ← used as event time for forward returns
    confirmation_price: Decimal        # close of confirmation bar
    ema_fast_at_confirmation: Decimal  # EMA_FAST value at confirmation bar
    ema_slow_at_confirmation: Decimal  # EMA_SLOW value at confirmation bar
    no_lookahead_verified: bool = True


# ── EMA computation ───────────────────────────────────────────────────────────

def compute_ema_series(values: list[float], period: int) -> list[Optional[float]]:
    """
    Causal (non-lookahead) EMA series.

    EMA[t] depends only on values[0..t].
    Returns None for warmup bars (index < period - 1).

    Seed: SMA of first `period` values at index period-1.
    """
    if period < 1:
        raise ResearchError(f"EMA period must be >= 1, got {period}")
    n = len(values)
    result: list[Optional[float]] = [None] * n
    if n < period:
        return result

    alpha = 2.0 / (period + 1)
    seed = sum(values[:period]) / period
    result[period - 1] = seed

    ema = seed
    for i in range(period, n):
        ema = alpha * values[i] + (1.0 - alpha) * ema
        result[i] = ema

    return result


# ── Event detector ────────────────────────────────────────────────────────────

def detect_trend_pullback_events(
    candles: list[CandleRecord],
    ema_fast_period: int = EMA_FAST_PERIOD,
    ema_slow_period: int = EMA_SLOW_PERIOD,
    trend_min_bars: int = TREND_MIN_BARS,
    pullback_tolerance: Decimal = PULLBACK_TOLERANCE,
) -> tuple[list[TrendPullbackEvent], list[TrendPullbackEvent]]:
    """
    Scan sorted closed candles and return (long_events, short_events).

    LONG sequence:
        EMA_FAST > EMA_SLOW for trend_min_bars consecutive bars
        → close < EMA_FAST  (pullback; close >= EMA_SLOW*(1-tol) required)
        → close > EMA_FAST  (confirmation)

    SHORT sequence (mirror):
        EMA_FAST < EMA_SLOW for trend_min_bars consecutive bars
        → close > EMA_FAST  (pullback; close <= EMA_SLOW*(1+tol) required)
        → close < EMA_FAST  (confirmation)

    No-lookahead guarantee:
        EMA[t] uses only candles[0..t].close.
        State at bar t determined by data up to and including t.
        Event available_at = confirmation candle's available_at.

    Duplicate prevention:
        After emitting one event, a new pullback is required before the next event.
        The trend need not re-establish; the pullback must re-occur.

    Raises ResearchError for invalid parameters.
    """
    if ema_fast_period < 1:
        raise ResearchError(f"ema_fast_period must be >= 1, got {ema_fast_period}")
    if ema_slow_period < ema_fast_period:
        raise ResearchError(
            f"ema_slow_period ({ema_slow_period}) must be >= ema_fast_period ({ema_fast_period})"
        )
    if trend_min_bars < 1:
        raise ResearchError(f"trend_min_bars must be >= 1, got {trend_min_bars}")
    if pullback_tolerance < 0:
        raise ResearchError("pullback_tolerance must be >= 0")
    if not candles:
        return [], []

    sorted_candles = sorted(candles, key=lambda c: c.open_time)
    closes = [float(c.close) for c in sorted_candles]

    ema_fast_series = compute_ema_series(closes, ema_fast_period)
    ema_slow_series = compute_ema_series(closes, ema_slow_period)

    tol = float(pullback_tolerance)

    long_events: list[TrendPullbackEvent] = []
    short_events: list[TrendPullbackEvent] = []

    # ── LONG state machine ──
    long_trend_bars: int = 0
    long_state: str = "NO_TREND"           # NO_TREND | IN_TREND | IN_PULLBACK
    long_pullback_idx: Optional[int] = None
    long_trend_est_idx: Optional[int] = None

    # ── SHORT state machine ──
    short_trend_bars: int = 0
    short_state: str = "NO_TREND"
    short_pullback_idx: Optional[int] = None
    short_trend_est_idx: Optional[int] = None

    for i, candle in enumerate(sorted_candles):
        ef = ema_fast_series[i]
        es = ema_slow_series[i]

        if ef is None or es is None:
            # Warmup — reset both machines
            long_trend_bars = 0
            long_state = "NO_TREND"
            long_pullback_idx = None
            long_trend_est_idx = None
            short_trend_bars = 0
            short_state = "NO_TREND"
            short_pullback_idx = None
            short_trend_est_idx = None
            continue

        close = float(candle.close)

        # ── LONG machine ──────────────────────────────────────────────────────
        if ef > es:
            long_trend_bars += 1

            if long_state == "NO_TREND":
                if long_trend_bars >= trend_min_bars:
                    long_state = "IN_TREND"
                    long_trend_est_idx = i

            elif long_state == "IN_TREND":
                # Invalidation: price dropped too far below EMA_SLOW
                if close < es * (1.0 - tol):
                    long_trend_bars = 0
                    long_state = "NO_TREND"
                    long_pullback_idx = None
                    long_trend_est_idx = None
                # Pullback: close below EMA_FAST but still above invalidation zone
                elif close < ef:
                    long_state = "IN_PULLBACK"
                    long_pullback_idx = i

            elif long_state == "IN_PULLBACK":
                # Invalidation during pullback
                if close < es * (1.0 - tol):
                    long_trend_bars = 0
                    long_state = "NO_TREND"
                    long_pullback_idx = None
                    long_trend_est_idx = None
                # Confirmation: close moved back above EMA_FAST
                elif close > ef:
                    assert long_trend_est_idx is not None
                    assert long_pullback_idx is not None
                    long_events.append(TrendPullbackEvent(
                        direction="LONG",
                        trend_bar_index=long_trend_est_idx,
                        pullback_bar_index=long_pullback_idx,
                        confirmation_bar_index=i,
                        trend_available_at=sorted_candles[long_trend_est_idx].available_at,
                        pullback_available_at=sorted_candles[long_pullback_idx].available_at,
                        confirmation_available_at=candle.available_at,
                        confirmation_price=candle.close,
                        ema_fast_at_confirmation=Decimal(str(round(ef, 8))),
                        ema_slow_at_confirmation=Decimal(str(round(es, 8))),
                    ))
                    # Need a new pullback for the next event
                    long_state = "IN_TREND"
                    long_pullback_idx = None

        else:
            # EMA_FAST ≤ EMA_SLOW → LONG trend lost
            long_trend_bars = 0
            long_state = "NO_TREND"
            long_pullback_idx = None
            long_trend_est_idx = None

        # ── SHORT machine ─────────────────────────────────────────────────────
        if ef < es:
            short_trend_bars += 1

            if short_state == "NO_TREND":
                if short_trend_bars >= trend_min_bars:
                    short_state = "IN_TREND"
                    short_trend_est_idx = i

            elif short_state == "IN_TREND":
                # Invalidation: price rose too far above EMA_SLOW
                if close > es * (1.0 + tol):
                    short_trend_bars = 0
                    short_state = "NO_TREND"
                    short_pullback_idx = None
                    short_trend_est_idx = None
                # Pullback: close above EMA_FAST but still below invalidation zone
                elif close > ef:
                    short_state = "IN_PULLBACK"
                    short_pullback_idx = i

            elif short_state == "IN_PULLBACK":
                # Invalidation during pullback
                if close > es * (1.0 + tol):
                    short_trend_bars = 0
                    short_state = "NO_TREND"
                    short_pullback_idx = None
                    short_trend_est_idx = None
                # Confirmation: close moved back below EMA_FAST
                elif close < ef:
                    assert short_trend_est_idx is not None
                    assert short_pullback_idx is not None
                    short_events.append(TrendPullbackEvent(
                        direction="SHORT",
                        trend_bar_index=short_trend_est_idx,
                        pullback_bar_index=short_pullback_idx,
                        confirmation_bar_index=i,
                        trend_available_at=sorted_candles[short_trend_est_idx].available_at,
                        pullback_available_at=sorted_candles[short_pullback_idx].available_at,
                        confirmation_available_at=candle.available_at,
                        confirmation_price=candle.close,
                        ema_fast_at_confirmation=Decimal(str(round(ef, 8))),
                        ema_slow_at_confirmation=Decimal(str(round(es, 8))),
                    ))
                    # Need a new pullback for next event
                    short_state = "IN_TREND"
                    short_pullback_idx = None

        else:
            # EMA_FAST ≥ EMA_SLOW → SHORT trend lost
            short_trend_bars = 0
            short_state = "NO_TREND"
            short_pullback_idx = None
            short_trend_est_idx = None

    return long_events, short_events


# ── Hypothesis + ParameterSnapshot constructors ───────────────────────────────

def make_hypothesis(dataset_id: str) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=HYP_C_001_ID,
        name="Trend Pullback Continuation",
        description=(
            "After an objectively defined trend (EMA20 > EMA50 for TREND_MIN_BARS "
            "consecutive bars), a counter-trend pullback (close < EMA20 for LONG) "
            "followed by confirmation of continuation (close > EMA20) produces "
            "positive forward returns relative to the unconditional baseline. "
            "This is an EVENT STUDY only — not a trading strategy."
        ),
        strategy_version="event-study-only",
        dataset_id=dataset_id,
        symbols=RESEARCH_SYMBOLS,
        timeframe=TIMEFRAME,
        feature_set_version="raw-ohlcv-v1",
        parameter_schema={
            "ema_fast_period":    {"type": "int",     "value": EMA_FAST_PERIOD},
            "ema_slow_period":    {"type": "int",     "value": EMA_SLOW_PERIOD},
            "trend_min_bars":     {"type": "int",     "value": TREND_MIN_BARS},
            "pullback_tolerance": {"type": "Decimal", "value": str(PULLBACK_TOLERANCE)},
            "horizons":           {"type": "list[int]", "value": HORIZONS},
        },
        entry_definition=(
            f"LONG: EMA{EMA_FAST_PERIOD} > EMA{EMA_SLOW_PERIOD} for {TREND_MIN_BARS}+ bars, "
            f"then close < EMA{EMA_FAST_PERIOD} (pullback, close >= EMA{EMA_SLOW_PERIOD}*(1-{PULLBACK_TOLERANCE})), "
            f"then close > EMA{EMA_FAST_PERIOD} (confirmation). "
            f"SHORT: mirror. Event registered at confirmation candle's available_at."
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
            "ema_fast_period":    EMA_FAST_PERIOD,
            "ema_slow_period":    EMA_SLOW_PERIOD,
            "trend_min_bars":     TREND_MIN_BARS,
            "pullback_tolerance": str(PULLBACK_TOLERANCE),
            "horizons":           HORIZONS,
        },
        dataset_id=dataset_id,
        dataset_hash=dataset_hash,
        code_version=CODE_VERSION,
        strategy_version="event-study-only",
        cost_model_version=COST_MODEL_VERSION,
        feature_set_version="raw-ohlcv-v1",
    )


# ── Baseline generators ───────────────────────────────────────────────────────

def generate_unconditional_baseline_times(
    candles: list[CandleRecord],
    warmup: int = WARMUP_BARS,
) -> list[datetime]:
    """Baseline A: unconditional forward return — all candles after EMA warmup."""
    sorted_c = sorted(candles, key=lambda c: c.open_time)
    return [c.available_at for c in sorted_c[warmup:]]


def generate_random_baseline_times(
    candles: list[CandleRecord],
    n_samples: int,
    warmup: int = WARMUP_BARS,
    seed: int = 42,
) -> list[datetime]:
    """Baseline B: random control sample of comparable size."""
    import random
    rng = random.Random(seed)
    eligible = sorted(candles, key=lambda c: c.open_time)[warmup:]
    if not eligible:
        return []
    n = min(n_samples, len(eligible))
    sample = rng.sample(eligible, n)
    return [c.available_at for c in sorted(sample, key=lambda c: c.open_time)]
