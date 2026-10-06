"""
HYP-D-001 — Volatility Expansion Event Study

Research question:
    After a period of ATR compression (ATR(14)/close below the 25th percentile
    of the preceding 50 bars), when ATR expands above that level, the direction
    of that expansion (measured by close > prev_close for LONG) produces positive
    forward returns relative to the unconditional baseline.

Pre-registered parameters (immutable after registration):
    ATR_PERIOD              = 14    (Wilder 1978 convention)
    COMPRESSION_LOOKBACK    = 50    (matches HYP-A/B/C warmup convention)
    COMPRESSION_PERCENTILE  = 25    (25th-percentile squeeze threshold)
    HORIZONS                = [4, 8, 16, 32]

Volatility measure:
    True Range[t] = max(high-low, |high-prev_close|, |low-prev_close|)
    True Range[0] = high[0] - low[0]  (no prev_close on first bar)
    ATR[t]        = Wilder EMA(TR, ATR_PERIOD), alpha = 1/ATR_PERIOD
    ATR_norm[t]   = ATR[t] / close[t]   (price-normalized)

Event sequence:
    COMPRESSION:  ATR_norm[t-1] <= rolling_percentile_25(ATR_norm, 50 bars before t-1)
    EXPANSION:    ATR_norm[t]   >  rolling_percentile_25(ATR_norm, 50 bars before t)
    DIRECTION:    LONG  if close[t] > close[t-1]
                  SHORT if close[t] < close[t-1]
                  (no event if close[t] == close[t-1])
    available_at: expansion bar's close_time

No-lookahead guarantee:
    True Range[t] uses close[t-1] — known before bar t closes.
    ATR[t] uses TR[0..t] — causal.
    Percentile threshold uses ATR_norm values before bar t only.
    Direction uses close[t] and close[t-1] — both known at available_at.
    Forward return starts at available_at.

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


HYP_D_001_ID = "HYP-D-001"

# ── Pre-registered immutable parameters ───────────────────────────────────────
ATR_PERIOD: int = 14                    # Wilder (1978) standard ATR period
COMPRESSION_LOOKBACK: int = 50          # percentile window (past bars before t)
COMPRESSION_PERCENTILE: int = 25        # below 25th pct = compressed

HORIZONS: list[int] = [4, 8, 16, 32]

TAKER_FEE_RATE: Decimal = Decimal("0.00055")
SLIPPAGE_RATE:  Decimal = Decimal("0.0005")
NET_COST_RATE:  Decimal = TAKER_FEE_RATE + SLIPPAGE_RATE  # 0.00105

RESEARCH_SYMBOLS: tuple[str, ...] = ("BTCUSDT",)
TIMEFRAME: str = "H4"
CODE_VERSION: str = "phase-7-hyp-d-001"
COST_MODEL_VERSION: str = "v1-taker-only"
ATR_SMOOTHING: str = "wilder"           # alpha = 1/N, not standard 2/(N+1)

# WARMUP = ATR_PERIOD bars for ATR seed + COMPRESSION_LOOKBACK bars for full window
WARMUP_BARS: int = ATR_PERIOD + COMPRESSION_LOOKBACK  # 64


# ── Event model ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class VolatilityExpansionEvent:
    """
    A single ATR Compression -> Expansion event.

    Compression (prev bar):
        ATR_norm[t-1] <= percentile_25(ATR_norm, 50 bars before t-1)

    Expansion (current bar):
        ATR_norm[t] > percentile_25(ATR_norm, 50 bars before t)

    Direction:
        LONG  if close[t] > close[t-1]
        SHORT if close[t] < close[t-1]

    No-lookahead:
        ATR uses only closes/highs/lows up to and including bar t.
        available_at = expansion bar's close_time.
    """
    direction: str                       # "LONG" | "SHORT"
    expansion_bar_index: int             # index in the sorted candles list
    expansion_available_at: datetime     # close_time of expansion bar <- event time
    expansion_price: Decimal             # close of expansion bar
    atr_norm_at_expansion: Decimal       # ATR_norm value at expansion bar
    compression_threshold: Decimal       # percentile threshold at expansion bar
    no_lookahead_verified: bool = True


# ── ATR computation (Wilder smoothing) ────────────────────────────────────────

def compute_atr_series(
    candles: list[CandleRecord],
    period: int = ATR_PERIOD,
) -> list[Optional[float]]:
    """
    Wilder ATR series. candles must be sorted by open_time (caller's responsibility).

    True Range[0]  = high[0] - low[0]   (no prev_close)
    True Range[t]  = max(H-L, |H-prev_C|, |L-prev_C|)
    ATR seed       = SMA(TR[0..period-1])   at index period-1
    ATR[t]         = (1/period)*TR[t] + (1 - 1/period)*ATR[t-1]

    Returns None for warmup bars (index < period-1).
    """
    if period < 1:
        raise ResearchError(f"ATR period must be >= 1, got {period}")
    n = len(candles)
    result: list[Optional[float]] = [None] * n
    if n < period:
        return result

    # Compute True Range series
    tr: list[float] = []
    for i in range(n):
        h = float(candles[i].high)
        lo = float(candles[i].low)
        if i == 0:
            tr.append(h - lo)
        else:
            pc = float(candles[i - 1].close)
            tr.append(max(h - lo, abs(h - pc), abs(lo - pc)))

    # Wilder seed = SMA of first `period` TR values
    alpha = 1.0 / period
    seed = sum(tr[:period]) / period
    result[period - 1] = seed

    atr = seed
    for i in range(period, n):
        atr = alpha * tr[i] + (1.0 - alpha) * atr
        result[i] = atr

    return result


# ── Rolling causal percentile ─────────────────────────────────────────────────

def _rolling_percentile(
    values: list[Optional[float]],
    idx: int,
    lookback: int,
    percentile: float,
) -> Optional[float]:
    """
    p-th percentile of values[max(0, idx-lookback) : idx].

    Excludes idx itself (causal: uses only past data).
    Ignores None values. Returns None if fewer than 2 valid values.
    Uses linear interpolation.
    """
    start = max(0, idx - lookback)
    window = [v for v in values[start:idx] if v is not None]
    if len(window) < 2:
        return None
    window_sorted = sorted(window)
    k = (len(window_sorted) - 1) * percentile / 100.0
    lo = int(k)
    hi = lo + 1
    if hi >= len(window_sorted):
        return window_sorted[lo]
    return window_sorted[lo] + (k - lo) * (window_sorted[hi] - window_sorted[lo])


# ── Event detector ────────────────────────────────────────────────────────────

def detect_volatility_expansion_events(
    candles: list[CandleRecord],
    atr_period: int = ATR_PERIOD,
    compression_lookback: int = COMPRESSION_LOOKBACK,
    compression_percentile: int = COMPRESSION_PERCENTILE,
) -> tuple[list[VolatilityExpansionEvent], list[VolatilityExpansionEvent]]:
    """
    Scan sorted closed candles and return (long_events, short_events).

    LONG event: compression -> expansion AND close[t] > close[t-1]
    SHORT event: compression -> expansion AND close[t] < close[t-1]

    No-lookahead guarantee:
        ATR[t] uses only candles[0..t].
        Percentile threshold at t uses ATR_norm[max(0,t-lookback)..t-1].
        Direction uses close[t] and close[t-1].
        Event available_at = candles[t].available_at.

    Raises ResearchError for invalid parameters.
    """
    if atr_period < 1:
        raise ResearchError(f"atr_period must be >= 1, got {atr_period}")
    if compression_lookback < 2:
        raise ResearchError(f"compression_lookback must be >= 2, got {compression_lookback}")
    if not (0 < compression_percentile < 100):
        raise ResearchError(f"compression_percentile must be in (0,100), got {compression_percentile}")
    if not candles:
        return [], []

    sorted_candles = sorted(candles, key=lambda c: c.open_time)
    n = len(sorted_candles)

    # 1. Compute ATR series
    atr_series = compute_atr_series(sorted_candles, atr_period)

    # 2. Compute ATR_norm = ATR / close (price-normalized)
    atr_norm: list[Optional[float]] = []
    for i in range(n):
        atr = atr_series[i]
        close_f = float(sorted_candles[i].close)
        if atr is None or close_f <= 0:
            atr_norm.append(None)
        else:
            atr_norm.append(atr / close_f)

    # 3. Precompute causal percentile thresholds for each bar
    thresholds: list[Optional[float]] = [
        _rolling_percentile(atr_norm, i, compression_lookback, float(compression_percentile))
        for i in range(n)
    ]

    long_events: list[VolatilityExpansionEvent] = []
    short_events: list[VolatilityExpansionEvent] = []

    warmup = atr_period + compression_lookback  # = WARMUP_BARS

    for i in range(1, n):
        if i < warmup:
            continue

        an_curr = atr_norm[i]
        an_prev = atr_norm[i - 1]
        thr_curr = thresholds[i]
        thr_prev = thresholds[i - 1]

        if an_curr is None or an_prev is None:
            continue
        if thr_curr is None or thr_prev is None:
            continue

        # Compression -> Expansion transition
        was_compressed = an_prev <= thr_prev
        is_expanded    = an_curr > thr_curr

        if not was_compressed or not is_expanded:
            continue

        # Direction from close-to-close
        close_curr = float(sorted_candles[i].close)
        close_prev = float(sorted_candles[i - 1].close)

        if close_curr > close_prev:
            direction = "LONG"
        elif close_curr < close_prev:
            direction = "SHORT"
        else:
            continue  # flat bar — no directional signal

        event = VolatilityExpansionEvent(
            direction=direction,
            expansion_bar_index=i,
            expansion_available_at=sorted_candles[i].available_at,
            expansion_price=sorted_candles[i].close,
            atr_norm_at_expansion=Decimal(str(round(an_curr, 10))),
            compression_threshold=Decimal(str(round(thr_curr, 10))),
        )

        if direction == "LONG":
            long_events.append(event)
        else:
            short_events.append(event)

    return long_events, short_events


# ── Hypothesis + ParameterSnapshot constructors ───────────────────────────────

def make_hypothesis(dataset_id: str) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=HYP_D_001_ID,
        name="Volatility Expansion",
        description=(
            "After ATR(14)/close falls below the 25th percentile of the preceding "
            "50 bars (compression), a transition bar where ATR_norm rises above that "
            "level and price moves directionally (close > prev_close for LONG) "
            "produces positive forward returns relative to the unconditional baseline. "
            "This is an EVENT STUDY only — not a trading strategy."
        ),
        strategy_version="event-study-only",
        dataset_id=dataset_id,
        symbols=RESEARCH_SYMBOLS,
        timeframe=TIMEFRAME,
        feature_set_version="raw-ohlcv-v1",
        parameter_schema={
            "atr_period":              {"type": "int",    "value": ATR_PERIOD},
            "compression_lookback":    {"type": "int",    "value": COMPRESSION_LOOKBACK},
            "compression_percentile":  {"type": "int",    "value": COMPRESSION_PERCENTILE},
            "horizons":                {"type": "list[int]", "value": HORIZONS},
            "smoothing":               {"type": "str",    "value": ATR_SMOOTHING},
        },
        entry_definition=(
            f"Compression: ATR({ATR_PERIOD})_norm < percentile_{COMPRESSION_PERCENTILE}"
            f"(ATR_norm, {COMPRESSION_LOOKBACK} bars) on prev bar. "
            f"Expansion: ATR({ATR_PERIOD})_norm > that percentile on current bar. "
            f"LONG if close > prev_close; SHORT if close < prev_close. "
            f"Smoothing: Wilder (alpha=1/{ATR_PERIOD}). "
            f"Event available_at = expansion bar's close_time."
        ),
        exit_definition=(
            "Event study only. No exit rule. "
            "Forward return measured at close of candle at position +H after expansion."
        ),
        cost_model_version=COST_MODEL_VERSION,
        created_at=datetime.now(timezone.utc),
        status=HypothesisStatus.DRAFT,
    )


def make_parameter_snapshot(dataset_id: str, dataset_hash: str) -> ParameterSnapshot:
    return ParameterSnapshot.create(
        parameters={
            "atr_period":             ATR_PERIOD,
            "compression_lookback":   COMPRESSION_LOOKBACK,
            "compression_percentile": COMPRESSION_PERCENTILE,
            "horizons":               HORIZONS,
            "smoothing":              ATR_SMOOTHING,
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
    """Baseline A: unconditional forward return — all candles after ATR warmup."""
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
