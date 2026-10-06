"""
HYP-E-001 — Momentum + Volume Event Study

Research question:
    After a bar where the 4-bar Rate-of-Change (ROC) in price exceeds +1% (LONG)
    or falls below -1% (SHORT), AND the bar's volume is at least 1.5× the
    rolling mean of the previous 20 bars' volume, do forward returns at horizons
    [4, 8, 16, 32] exceed the unconditional baseline?

Pre-registered parameters (immutable after registration):
    MOMENTUM_LOOKBACK     = 4    (N-bar ROC)
    MOMENTUM_THRESHOLD    = 0.01 (1% minimum absolute ROC)
    VOLUME_LOOKBACK       = 20   (rolling mean of previous bars)
    VOLUME_RATIO_THRESHOLD = 1.5  (volume must be 1.5x the previous mean)
    HORIZONS              = [4, 8, 16, 32]

Event definition (formal):
    ROC_N[t]           = close[t] / close[t - N] - 1
    prev_vol_mean[t]   = mean(volume[t-M], ..., volume[t-1])   # excludes t
    volume_ratio[t]    = volume[t] / prev_vol_mean[t]

    LONG  event: ROC_N[t] >= +MOMENTUM_THRESHOLD
                 AND volume_ratio[t] >= VOLUME_RATIO_THRESHOLD

    SHORT event: ROC_N[t] <= -MOMENTUM_THRESHOLD
                 AND volume_ratio[t] >= VOLUME_RATIO_THRESHOLD

    No event if ROC_N[t] == 0.0 AND abs check fails both thresholds.

No-lookahead guarantee:
    ROC_N[t] uses close[t] and close[t-N] — both known at t.
    prev_vol_mean uses volume[t-M..t-1] — excludes t.
    volume_ratio uses current volume[t] as numerator only.
    available_at = candle[t].close_time.

This is an EVENT STUDY only. Not a trading strategy. No BUY/SELL signals.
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


HYP_E_001_ID = "HYP-E-001"

# ── Pre-registered immutable parameters ───────────────────────────────────────
MOMENTUM_LOOKBACK: int = 4             # N in ROC_N
MOMENTUM_THRESHOLD: float = 0.01      # 1% minimum |ROC| for event
VOLUME_LOOKBACK: int = 20             # M bars of previous volume for rolling mean
VOLUME_RATIO_THRESHOLD: float = 1.5   # volume[t] / mean(volume[t-M..t-1])

HORIZONS: list[int] = [4, 8, 16, 32]

TAKER_FEE_RATE: Decimal = Decimal("0.00055")
SLIPPAGE_RATE:  Decimal = Decimal("0.0005")
NET_COST_RATE:  Decimal = TAKER_FEE_RATE + SLIPPAGE_RATE  # 0.00105

RESEARCH_SYMBOLS: tuple[str, ...] = ("BTCUSDT",)
TIMEFRAME: str = "H4"
CODE_VERSION: str = "phase-7-hyp-e-001"
COST_MODEL_VERSION: str = "v1-taker-only"

# WARMUP = max(MOMENTUM_LOOKBACK, VOLUME_LOOKBACK) = 20
# ROC_N needs at least N bars of history (index >= N).
# Volume mean needs at least M bars before t (index >= M).
WARMUP_BARS: int = max(MOMENTUM_LOOKBACK, VOLUME_LOOKBACK)  # 20


# ── Event model ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class MomentumVolumeEvent:
    """
    A single Momentum + Volume event.

    Conditions (both required on the same bar t):
        ROC_4[t]     = close[t] / close[t-4] - 1
        vol_ratio[t] = volume[t] / mean(volume[t-20..t-1])

        LONG  if ROC_4[t] >= +0.01 AND vol_ratio[t] >= 1.5
        SHORT if ROC_4[t] <= -0.01 AND vol_ratio[t] >= 1.5

    No-lookahead:
        ROC uses only closes up to and including bar t.
        volume mean uses only volumes[t-20..t-1].
        available_at = candle[t].close_time.
    """
    direction: str                  # "LONG" | "SHORT"
    bar_index: int                  # index in the sorted candles list
    available_at: datetime          # close_time of event bar
    entry_price: Decimal            # close of event bar
    roc_n: Decimal                  # ROC_4 value at event bar
    volume_ratio: Decimal           # volume[t] / prev_vol_mean[t]
    no_lookahead_verified: bool = True


# ── ROC computation ───────────────────────────────────────────────────────────

def compute_roc_series(
    candles: list[CandleRecord],
    lookback: int = MOMENTUM_LOOKBACK,
) -> list[Optional[float]]:
    """
    N-bar Rate of Change:
        ROC[i] = close[i] / close[i - lookback] - 1

    Returns None for indices < lookback.
    """
    if lookback < 1:
        raise ResearchError(f"momentum_lookback must be >= 1, got {lookback}")
    n = len(candles)
    result: list[Optional[float]] = [None] * n
    for i in range(lookback, n):
        prev_close = float(candles[i - lookback].close)
        curr_close = float(candles[i].close)
        if prev_close == 0:
            result[i] = None
        else:
            result[i] = curr_close / prev_close - 1.0
    return result


# ── Rolling causal volume mean ─────────────────────────────────────────────────

def _rolling_volume_mean(
    candles: list[CandleRecord],
    idx: int,
    lookback: int,
) -> Optional[float]:
    """
    Mean of volume[idx-lookback .. idx-1].

    Excludes idx itself (causal: uses only previous bars).
    Returns None if fewer than 1 valid bar in window.
    """
    start = max(0, idx - lookback)
    window = [float(candles[j].volume) for j in range(start, idx)]
    if not window:
        return None
    return sum(window) / len(window)


# ── Event detector ────────────────────────────────────────────────────────────

def detect_momentum_volume_events(
    candles: list[CandleRecord],
    momentum_lookback: int = MOMENTUM_LOOKBACK,
    momentum_threshold: float = MOMENTUM_THRESHOLD,
    volume_lookback: int = VOLUME_LOOKBACK,
    volume_ratio_threshold: float = VOLUME_RATIO_THRESHOLD,
) -> tuple[list[MomentumVolumeEvent], list[MomentumVolumeEvent]]:
    """
    Scan sorted closed candles and return (long_events, short_events).

    LONG event:
        ROC_N[t] >= +momentum_threshold
        AND volume[t] / mean(volume[t-M..t-1]) >= volume_ratio_threshold

    SHORT event:
        ROC_N[t] <= -momentum_threshold
        AND volume[t] / mean(volume[t-M..t-1]) >= volume_ratio_threshold

    No-lookahead guarantee:
        ROC[t] uses only candles[t-N..t].
        volume mean uses candles[t-M..t-1].
        available_at = candle[t].close_time.

    Raises ResearchError for invalid parameters.
    """
    if momentum_lookback < 1:
        raise ResearchError(f"momentum_lookback must be >= 1, got {momentum_lookback}")
    if volume_lookback < 1:
        raise ResearchError(f"volume_lookback must be >= 1, got {volume_lookback}")
    if momentum_threshold <= 0:
        raise ResearchError(f"momentum_threshold must be > 0, got {momentum_threshold}")
    if volume_ratio_threshold <= 0:
        raise ResearchError(f"volume_ratio_threshold must be > 0, got {volume_ratio_threshold}")
    if not candles:
        return [], []

    sorted_candles = sorted(candles, key=lambda c: c.open_time)
    n = len(sorted_candles)
    warmup = max(momentum_lookback, volume_lookback)

    # Precompute ROC series
    roc_series = compute_roc_series(sorted_candles, momentum_lookback)

    long_events: list[MomentumVolumeEvent] = []
    short_events: list[MomentumVolumeEvent] = []

    for i in range(n):
        if i < warmup:
            continue

        roc = roc_series[i]
        if roc is None:
            continue

        # Volume condition: uses only previous bars (causal)
        prev_mean = _rolling_volume_mean(sorted_candles, i, volume_lookback)
        if prev_mean is None or prev_mean == 0:
            continue

        vol_curr = float(sorted_candles[i].volume)
        vol_ratio = vol_curr / prev_mean

        if vol_ratio < volume_ratio_threshold:
            continue

        # Direction by sign of ROC
        if roc >= momentum_threshold:
            direction = "LONG"
        elif roc <= -momentum_threshold:
            direction = "SHORT"
        else:
            continue

        event = MomentumVolumeEvent(
            direction=direction,
            bar_index=i,
            available_at=sorted_candles[i].available_at,
            entry_price=sorted_candles[i].close,
            roc_n=Decimal(str(round(roc, 10))),
            volume_ratio=Decimal(str(round(vol_ratio, 10))),
        )

        if direction == "LONG":
            long_events.append(event)
        else:
            short_events.append(event)

    return long_events, short_events


# ── Hypothesis + ParameterSnapshot constructors ───────────────────────────────

def make_hypothesis(dataset_id: str) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=HYP_E_001_ID,
        name="Momentum + Volume",
        description=(
            "When the 4-bar ROC exceeds +1% (LONG) or falls below -1% (SHORT) "
            "AND current volume is at least 1.5x the mean of the previous 20 bars, "
            "do forward returns at H4/H8/H16/H32 exceed the unconditional baseline? "
            "This is an EVENT STUDY only — not a trading strategy."
        ),
        strategy_version="event-study-only",
        dataset_id=dataset_id,
        symbols=RESEARCH_SYMBOLS,
        timeframe=TIMEFRAME,
        feature_set_version="raw-ohlcv-v1",
        parameter_schema={
            "momentum_lookback":      {"type": "int",   "value": MOMENTUM_LOOKBACK},
            "momentum_threshold":     {"type": "float", "value": MOMENTUM_THRESHOLD},
            "volume_lookback":        {"type": "int",   "value": VOLUME_LOOKBACK},
            "volume_ratio_threshold": {"type": "float", "value": VOLUME_RATIO_THRESHOLD},
            "horizons":               {"type": "list[int]", "value": HORIZONS},
        },
        entry_definition=(
            f"ROC_{MOMENTUM_LOOKBACK}[t] = close[t]/close[t-{MOMENTUM_LOOKBACK}] - 1. "
            f"LONG: ROC >= +{MOMENTUM_THRESHOLD}, SHORT: ROC <= -{MOMENTUM_THRESHOLD}. "
            f"Volume: volume[t] / mean(volume[t-{VOLUME_LOOKBACK}..t-1]) >= {VOLUME_RATIO_THRESHOLD}. "
            f"Both conditions required on same bar. available_at = close_time[t]."
        ),
        exit_definition=(
            "Event study only. No exit rule. "
            "Forward return measured at close of candle at position +H after event bar."
        ),
        cost_model_version=COST_MODEL_VERSION,
        created_at=datetime.now(timezone.utc),
        status=HypothesisStatus.DRAFT,
    )


def make_parameter_snapshot(dataset_id: str, dataset_hash: str) -> ParameterSnapshot:
    return ParameterSnapshot.create(
        parameters={
            "momentum_lookback":      MOMENTUM_LOOKBACK,
            "momentum_threshold":     MOMENTUM_THRESHOLD,
            "volume_lookback":        VOLUME_LOOKBACK,
            "volume_ratio_threshold": VOLUME_RATIO_THRESHOLD,
            "horizons":               HORIZONS,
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
    """Baseline A: unconditional forward return — all candles after warmup."""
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
