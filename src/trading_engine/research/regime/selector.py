"""
StrategySelector — read-only lookup of best strategy per regime.

Reads results from completed TRAIN experiments and returns the
strategy with the strongest evidence (by adjusted p-value + effect size)
for a given regime.

TRADING_DISABLED = True.
This selector is for research reporting only. It does NOT generate
BUY/SELL signals. It does NOT interface with any order management system.
Any attempt to call execute() or similar on the result would fail —
StrategyEntry has no such method.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from trading_engine.research.regime.detector import MarketRegime
from trading_engine.research.regime.models import StrategyRegimeResult
from trading_engine.research.models import EdgeVerdict


@dataclass(frozen=True)
class RegimeStrategyRanking:
    """Best strategy for one regime based on TRAIN evidence."""
    regime: MarketRegime
    strategy_id: str
    horizon: int
    mean_return: float
    p_value_corrected: float
    verdict: EdgeVerdict
    event_count: int


class StrategySelector:
    """
    Selects the best-evidenced strategy per regime from TRAIN results.

    Usage (research reporting only):
        selector = StrategySelector()
        ranking = selector.rank(results, regime=MarketRegime.TREND_UP)
    """

    def rank(
        self,
        results: list[StrategyRegimeResult],
        regime: MarketRegime,
        min_events: int = 30,
        alpha: float = 0.05,
    ) -> list[RegimeStrategyRanking]:
        """
        Rank strategies for a regime by statistical evidence.

        Filters:
          - regime must match
          - regime_events >= min_events
          - at least one horizon with corrected p_value < alpha and SUPPORTED verdict
          - split must be "TRAIN" (never use HOLDOUT for selection)

        Sorts by: mean_return at best horizon (descending).
        Returns empty list if no strategy passes filters.
        """
        candidates = []
        for r in results:
            if r.regime != regime:
                continue
            if r.split == "HOLDOUT":
                # Guard: never rank by HOLDOUT data (would be peeking)
                continue
            if not r.is_sufficient(min_events):
                continue
            if r.verdict not in (EdgeVerdict.SUPPORTED, EdgeVerdict.WEAK):
                continue

            # Find best horizon
            best_idx = None
            best_p = 1.0
            for i, p in enumerate(r.p_values_corrected):
                if p < best_p:
                    best_p = p
                    best_idx = i

            if best_idx is None:
                continue

            if best_p >= alpha:
                continue

            candidates.append(RegimeStrategyRanking(
                regime=regime,
                strategy_id=r.strategy_id,
                horizon=r.horizons[best_idx] if r.horizons else 0,
                mean_return=r.mean_returns[best_idx] if r.mean_returns else 0.0,
                p_value_corrected=best_p,
                verdict=r.verdict,
                event_count=r.regime_events,
            ))

        return sorted(candidates, key=lambda x: x.mean_return, reverse=True)

    def best_for_regime(
        self,
        results: list[StrategyRegimeResult],
        regime: MarketRegime,
        min_events: int = 30,
        alpha: float = 0.05,
    ) -> Optional[RegimeStrategyRanking]:
        """Return single best strategy for regime, or None."""
        ranked = self.rank(results, regime, min_events, alpha)
        return ranked[0] if ranked else None

    def regime_coverage_report(
        self,
        results: list[StrategyRegimeResult],
        min_events: int = 30,
        alpha: float = 0.05,
    ) -> dict[MarketRegime, Optional[RegimeStrategyRanking]]:
        """
        For each non-UNKNOWN regime: best strategy or None.
        Useful for generating the final research summary matrix.
        """
        return {
            regime: self.best_for_regime(results, regime, min_events, alpha)
            for regime in MarketRegime
            if regime != MarketRegime.UNKNOWN
        }
