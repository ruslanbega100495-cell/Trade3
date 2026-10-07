"""
HYP-F-001 — OI Expansion + Price Momentum Event Study

Research question:
    After a bar where the 4-bar price ROC exceeds +1.5% (LONG) or -1.5% (SHORT),
    AND Open Interest simultaneously increased ≥0.3% over the same 4-bar window,
    do forward returns at horizons [4, 8, 16, 32] exceed the unconditional baseline?

Economic Rationale:
    OI expansion + directional price move signals genuine capital commitment:
    new positions are being opened (not existing ones closed). This distinguishes
    "real" directional moves from mechanical events (short squeezes, liquidations).
    Hypothesis: OI-confirmed moves have stronger continuation than pure price momentum.

Pre-registered parameters (immutable after registration):
    PRICE_LOOKBACK  = 4      (4-bar ROC; 16 hours H4)
    PRICE_THRESHOLD = 0.015  (1.5% minimum |ROC|)
    OI_LOOKBACK     = 4      (same window as price)
    OI_THRESHOLD    = 0.003  (0.3% minimum OI increase)
    HORIZONS        = [4, 8, 16, 32]

Event definition (formal):
    OI[i]        = open_interest value at open_time of candle i  (causal)
    ROC_N[t]     = close[t] / close[t - N] - 1
    OI_ROC_N[t]  = OI[t] / OI[t - N] - 1        (strictly causal; uses OI at open_time)

    LONG  event: ROC_N[t] >= +PRICE_THRESHOLD  AND  OI_ROC_N[t] >= OI_THRESHOLD
    SHORT event: ROC_N[t] <= -PRICE_THRESHOLD  AND  OI_ROC_N[t] >= OI_THRESHOLD

    (Both directions require OI expansion; direction comes from price.)

No-lookahead guarantee:
    ROC_N uses close[t..t-N] — all known at candle[t].close_time.
    OI_ROC_N uses OI[t..t-N] where OI[i] is recorded at candle[i].open_time —
    strictly available before bar i closes.
    available_at = candle[t].close_time.

This is an EVENT STUDY only. Not a trading strategy. No BUY/SELL signals.
TRADING_DISABLED = True.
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


HYP_F_001_ID = "HYP-F-001"

# ── Pre-registered immutable parameters ───────────────────────────────────────
PRICE_LOOKBACK: int     = 4       # N-bar ROC window
PRICE_THRESHOLD: float  = 0.015   # 1.5% minimum |price ROC|
OI_LOOKBACK: int        = 4       # OI change window (= PRICE_LOOKBACK)
OI_THRESHOLD: float     = 0.003   # 0.3% minimum OI increase

HORIZONS: list[int] = [4, 8, 16, 32]

TAKER_FEE_RATE: Decimal = Decimal("0.00055")
SLIPPAGE_RATE:  Decimal = Decimal("0.0005")
NET_COST_RATE:  Decimal = TAKER_FEE_RATE + SLIPPAGE_RATE   # 0.001050

RESEARCH_SYMBOLS: tuple[str, ...] = ("BTCUSDT",)
TIMEFRAME: str        = "H4"
CODE_VERSION: str     = "phase-7-hyp-f-001"
COST_MODEL_VERSION: str = "v1-taker-only"

WARMUP_BARS: int      = max(PRICE_LOOKBACK, OI_LOOKBACK) + 1   # 5 bars
MIN_EVENT_COUNT: int  = 30   # INCONCLUSIVE if fewer events per direction


# ── OI data loader ─────────────────────────────────────────────────────────────

def load_oi_series(oi_path: "str | object") -> dict[int, float]:
    """
    Load OI dataset from JSON file.
    Returns {timestamp_ms: open_interest} mapping.
    """
    import json
    from pathlib import Path
    data = json.loads(Path(str(oi_path)).read_text(encoding="utf-8"))
    return {int(r["timestamp_ms"]): float(r["open_interest"])
            for r in data["records"]}


def align_oi_to_candles(
    candles: list[CandleRecord],
    oi_series: dict[int, float],
) -> list[Optional[float]]:
    """
    For each candle, return OI at candle.open_time (causal).
    candle.open_time (ms) matches OI timestamp (ms).
    Returns list of same length as candles; None if no OI data for that bar.
    """
    result: list[Optional[float]] = []
    for c in candles:
        ts_ms = int(c.open_time.timestamp() * 1000)
        result.append(oi_series.get(ts_ms))
    return result


# ── Event model ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class OIExpansionEvent:
    """
    A single OI Expansion + Price Momentum event.

    Conditions on bar t (both required):
        ROC_4[t]    = close[t] / close[t-4] - 1
        OI_ROC_4[t] = OI[t] / OI[t-4] - 1

        LONG  if ROC_4[t] >= +0.015 AND OI_ROC_4[t] >= 0.003
        SHORT if ROC_4[t] <= -0.015 AND OI_ROC_4[t] >= 0.003

    No-lookahead:
        close[t], close[t-4]         — known at candle close
        OI[t] = OI at open_time[t]   — known before candle t closes
        available_at = candle[t].close_time
    """
    direction: str          # "LONG" | "SHORT"
    bar_index: int
    available_at: datetime
    entry_price: Decimal
    price_roc: Decimal      # ROC_4 at event bar
    oi_roc: Decimal         # OI_ROC_4 at event bar


def detect_oi_expansion_events(
    candles: list[CandleRecord],
    oi_aligned: list[Optional[float]],
) -> list[OIExpansionEvent]:
    """
    Detect all LONG and SHORT OI Expansion events.

    Requires WARMUP_BARS bars of history before first possible event.
    Skips bars where OI data is missing.
    """
    events: list[OIExpansionEvent] = []
    n = len(candles)

    for t in range(WARMUP_BARS, n):
        c_t = candles[t]
        oi_t = oi_aligned[t]
        oi_t_n = oi_aligned[t - OI_LOOKBACK]

        # Skip if OI data missing
        if oi_t is None or oi_t_n is None or oi_t_n == 0:
            continue

        close_t   = float(c_t.close)
        close_t_n = float(candles[t - PRICE_LOOKBACK].close)
        if close_t_n == 0:
            continue

        price_roc = close_t / close_t_n - 1.0
        oi_roc    = oi_t / oi_t_n - 1.0

        # OI must expand for both directions
        if oi_roc < OI_THRESHOLD:
            continue

        if price_roc >= PRICE_THRESHOLD:
            events.append(OIExpansionEvent(
                direction="LONG",
                bar_index=t,
                available_at=c_t.close_time,
                entry_price=c_t.close,
                price_roc=Decimal(str(round(price_roc, 8))),
                oi_roc=Decimal(str(round(oi_roc, 8))),
            ))
        elif price_roc <= -PRICE_THRESHOLD:
            events.append(OIExpansionEvent(
                direction="SHORT",
                bar_index=t,
                available_at=c_t.close_time,
                entry_price=c_t.close,
                price_roc=Decimal(str(round(price_roc, 8))),
                oi_roc=Decimal(str(round(oi_roc, 8))),
            ))

    return events


def generate_unconditional_baseline_times(
    candles: list[CandleRecord],
) -> list[datetime]:
    """All candle close times starting from WARMUP_BARS."""
    return [c.close_time for c in candles[WARMUP_BARS:]]


# ── Hypothesis registration ────────────────────────────────────────────────────

def make_parameter_snapshot(dataset_id: str, dataset_hash: str) -> ParameterSnapshot:
    """Create the immutable pre-registered parameter snapshot."""
    params = {
        "hypothesis_id":    HYP_F_001_ID,
        "price_lookback":   PRICE_LOOKBACK,
        "price_threshold":  PRICE_THRESHOLD,
        "oi_lookback":      OI_LOOKBACK,
        "oi_threshold":     OI_THRESHOLD,
        "horizons":         HORIZONS,
        "warmup_bars":      WARMUP_BARS,
    }
    return ParameterSnapshot.create(
        parameters=params,
        dataset_id=dataset_id,
        dataset_hash=dataset_hash,
        code_version=CODE_VERSION,
        strategy_version="event-study-only",
        cost_model_version=COST_MODEL_VERSION,
        feature_set_version="ohlcv-oi-v1",
    )


def make_hypothesis(dataset_id: str) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=HYP_F_001_ID,
        name="OI Expansion + Price Momentum",
        description=(
            "Momentum + OI expansion event study. "
            "Event: 4-bar price ROC ≥ ±1.5% AND OI increases ≥ 0.3% over same window. "
            "Causal: OI at bar open_time, price at close."
        ),
        strategy_version="event-study-only",
        dataset_id=dataset_id,
        symbols=RESEARCH_SYMBOLS,
        timeframe=TIMEFRAME,
        feature_set_version="ohlcv-oi-v1",
        parameter_schema={
            "price_lookback":  {"type": "int",   "value": PRICE_LOOKBACK},
            "price_threshold": {"type": "float", "value": PRICE_THRESHOLD},
            "oi_lookback":     {"type": "int",   "value": OI_LOOKBACK},
            "oi_threshold":    {"type": "float", "value": OI_THRESHOLD},
            "horizons":        {"type": "list[int]", "value": HORIZONS},
        },
        entry_definition=(
            f"ROC_{PRICE_LOOKBACK}[t]>=+{PRICE_THRESHOLD} AND OI_ROC_{OI_LOOKBACK}[t]>={OI_THRESHOLD}→LONG; "
            f"ROC_{PRICE_LOOKBACK}[t]<=-{PRICE_THRESHOLD} AND OI_ROC_{OI_LOOKBACK}[t]>={OI_THRESHOLD}→SHORT. "
            f"OI at candle open_time (causal). available_at=close_time[t]."
        ),
        exit_definition="Event study only. Forward return at H bars after event.",
        cost_model_version=COST_MODEL_VERSION,
        created_at=datetime.now(timezone.utc),
        status=HypothesisStatus.DRAFT,
    )
