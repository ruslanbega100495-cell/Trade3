"""
Data models for the Regime Research Framework.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from trading_engine.research.regime.detector import MarketRegime
from trading_engine.research.models import EdgeVerdict


# ── RegimeConfig ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RegimeConfig:
    """
    Immutable configuration for one regime detector instance.
    Stored alongside research results to ensure reproducibility.
    """
    ema_fast_period: int   = 20
    ema_slow_period: int   = 50
    atr_period: int        = 14
    bb_period: int         = 20
    bb_std_multiplier: float = 2.0
    trend_thresh: float    = 0.010
    atr_high_thresh: float = 0.030
    atr_low_thresh: float  = 0.008
    bbw_range_thresh: float = 0.040
    version: str           = "regime-v1"


# ── StrategyRegimeResult ──────────────────────────────────────────────────────

@dataclass
class StrategyRegimeResult:
    """
    Result of running one strategy in one regime on one split.

    Fields match EventStudyResult but scoped to a specific regime subset.
    TRADING_DISABLED = True — no position sizing, no live metrics.
    """
    strategy_id: str           # e.g. "HYP-A-001"
    regime: MarketRegime
    split: str                 # "TRAIN" | "VALIDATION" | "OOS"
    direction: str             # "LONG" | "SHORT" | "ALL"

    # Event counts
    total_events: int          = 0
    regime_events: int         = 0   # events that fell within this regime

    # Forward return statistics (at each horizon)
    horizons: list[int]        = field(default_factory=list)
    mean_returns: list[float]  = field(default_factory=list)   # one per horizon
    t_stats: list[float]       = field(default_factory=list)
    p_values: list[float]      = field(default_factory=list)   # raw, pre-correction
    p_values_corrected: list[float] = field(default_factory=list)  # Holm/Bonferroni

    # Baseline comparison
    baseline_mean: list[float] = field(default_factory=list)   # unconditional mean
    incremental_return: list[float] = field(default_factory=list)  # mean - baseline

    # Verdict
    verdict: Optional[EdgeVerdict] = None
    verdict_reason: str        = ""

    # Metadata
    regime_config_version: str = "regime-v1"
    computed_at: Optional[datetime] = None

    def is_sufficient(self, min_events: int = 30) -> bool:
        return self.regime_events >= min_events
