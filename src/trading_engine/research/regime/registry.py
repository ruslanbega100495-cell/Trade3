"""
RegimeRegistry and StrategyRegistry for the Regime-Based Research Framework.

RegimeRegistry   — knows which detectors/configs exist.
StrategyRegistry — maps strategy IDs to hypothesis modules.
StrategyMatrix   — expected combinations (strategy × regime) for TRAIN runs.

All entries are read-only. Nothing here enables live trading.
TRADING_DISABLED = True.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from trading_engine.research.regime.detector import MarketRegime


# ── StrategyEntry ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class StrategyEntry:
    """
    Descriptor for one strategy in the research matrix.

    strategy_id  — canonical ID (e.g. "HYP-A-001")
    name         — human-readable
    hypothesis_module — importable path string (for documentation / lazy import)
    expected_regimes  — regimes where this strategy is hypothesized to work
    status       — "TRAIN_READY" | "PENDING_DATA" | "PAUSED"
    """
    strategy_id: str
    name: str
    hypothesis_module: str
    expected_regimes: frozenset[MarketRegime]
    status: str = "TRAIN_READY"


# ── Strategy × Regime matrix ──────────────────────────────────────────────────
#
# Each entry lists the regimes where a strategy is *hypothesized* to have edge.
# This is NOT a claim — it is the pre-registered research plan.
# Regimes NOT listed are still tested (the framework tests all combinations),
# but the primary hypothesis is for listed regimes only.

_STRATEGIES: list[StrategyEntry] = [
    StrategyEntry(
        strategy_id="HYP-A-001",
        name="Trend Breakout",
        hypothesis_module="trading_engine.research.hypotheses.hyp_a_001",
        expected_regimes=frozenset({MarketRegime.TREND_UP, MarketRegime.TREND_DOWN}),
    ),
    StrategyEntry(
        strategy_id="HYP-B-001",
        name="Breakout + Retest",
        hypothesis_module="trading_engine.research.hypotheses.hyp_b_001",
        expected_regimes=frozenset({MarketRegime.TREND_UP, MarketRegime.TREND_DOWN}),
    ),
    StrategyEntry(
        strategy_id="HYP-C-001",
        name="Trend Pullback Continuation",
        hypothesis_module="trading_engine.research.hypotheses.hyp_c_001",
        expected_regimes=frozenset({MarketRegime.TREND_UP, MarketRegime.TREND_DOWN}),
    ),
    StrategyEntry(
        strategy_id="HYP-D-001",
        name="Volatility Expansion (Squeeze→Expansion)",
        hypothesis_module="trading_engine.research.hypotheses.hyp_d_001",
        expected_regimes=frozenset({MarketRegime.LOW_VOL, MarketRegime.RANGE}),
    ),
    StrategyEntry(
        strategy_id="HYP-E-001",
        name="Momentum + Volume",
        hypothesis_module="trading_engine.research.hypotheses.hyp_e_001",
        expected_regimes=frozenset({MarketRegime.TREND_UP, MarketRegime.TREND_DOWN, MarketRegime.HIGH_VOL}),
    ),
    StrategyEntry(
        strategy_id="HYP-F-001",
        name="Price + Open Interest",
        hypothesis_module="trading_engine.research.hypotheses.hyp_f_001",
        expected_regimes=frozenset({MarketRegime.TREND_UP, MarketRegime.TREND_DOWN}),
    ),
    StrategyEntry(
        strategy_id="HYP-G-001",
        name="Funding + OI",
        hypothesis_module="trading_engine.research.hypotheses.hyp_g_001",
        expected_regimes=frozenset({MarketRegime.TREND_UP, MarketRegime.TREND_DOWN, MarketRegime.HIGH_VOL}),
        status="PENDING_DATA",
    ),
    StrategyEntry(
        strategy_id="HYP-H-001",
        name="Basis (Perp vs Spot)",
        hypothesis_module="trading_engine.research.hypotheses.hyp_h_001",
        expected_regimes=frozenset({MarketRegime.HIGH_VOL, MarketRegime.TREND_UP, MarketRegime.TREND_DOWN}),
        status="PENDING_DATA",
    ),
    StrategyEntry(
        strategy_id="HYP-J-001",
        name="Mean Reversion",
        hypothesis_module="trading_engine.research.hypotheses.hyp_j_001",
        expected_regimes=frozenset({MarketRegime.RANGE}),
        # Note: must prove stationarity first per RESEARCH_PROTOCOL §prohibited_patterns
        status="PENDING_DATA",
    ),
]


# ── Registry classes ──────────────────────────────────────────────────────────

class StrategyRegistry:
    """Read-only strategy registry."""

    _by_id: dict[str, StrategyEntry]

    def __init__(self) -> None:
        self._by_id = {s.strategy_id: s for s in _STRATEGIES}

    def get(self, strategy_id: str) -> StrategyEntry:
        if strategy_id not in self._by_id:
            raise KeyError(f"Unknown strategy: {strategy_id!r}")
        return self._by_id[strategy_id]

    def all_ready(self) -> list[StrategyEntry]:
        """Return strategies with status TRAIN_READY."""
        return [s for s in _STRATEGIES if s.status == "TRAIN_READY"]

    def all(self) -> list[StrategyEntry]:
        return list(_STRATEGIES)

    def strategies_for_regime(self, regime: MarketRegime) -> list[StrategyEntry]:
        """Primary hypotheses (expected_regimes) for a given regime."""
        return [
            s for s in _STRATEGIES
            if regime in s.expected_regimes and s.status == "TRAIN_READY"
        ]


class RegimeRegistry:
    """
    Registry of available regime configs.
    Currently one default config (regime-v1).
    """
    _configs: dict[str, dict] = {
        "regime-v1": {
            "ema_fast_period": 20,
            "ema_slow_period": 50,
            "atr_period": 14,
            "bb_period": 20,
            "bb_std_multiplier": 2.0,
            "trend_thresh": 0.010,
            "atr_high_thresh": 0.030,
            "atr_low_thresh": 0.008,
            "bbw_range_thresh": 0.040,
        }
    }

    def get_config(self, version: str = "regime-v1") -> dict:
        if version not in self._configs:
            raise KeyError(f"Unknown regime config version: {version!r}")
        return dict(self._configs[version])

    def versions(self) -> list[str]:
        return list(self._configs.keys())
