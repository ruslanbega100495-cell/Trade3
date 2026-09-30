"""
Robustness tests.

1. Cost stress: run experiment at 1x, 1.25x, 1.5x, 2x costs.
2. Parameter neighbourhood: run experiment for a pre-defined set of parameter variants.

CRITICAL: these are robustness checks, NOT parameter searches.
The parameter variants must be defined BEFORE seeing results.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Optional

from trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from trading_engine.backtest.models import BacktestResult
from trading_engine.data.models import CandleRecord, FundingRecord
from trading_engine.journal.store import InMemoryJournalStore, JournalStats
from trading_engine.research.models import ExperimentMetrics, ResearchError


@dataclass(frozen=True)
class CostStressResult:
    """Result of running the same strategy at different cost multipliers."""
    cost_multiplier: float
    slippage_bips: Decimal
    metrics: Optional[ExperimentMetrics]
    status: str   # "COMPLETED" | "FAILED"
    error: Optional[str]


@dataclass(frozen=True)
class CostStressReport:
    """Full cost stress report across all multipliers."""
    hypothesis_id: str
    baseline_slippage_bips: Decimal
    multipliers: tuple[float, ...]
    results: tuple[CostStressResult, ...]

    def edge_survives_at(self, multiplier: float) -> Optional[bool]:
        """Returns True if net_pnl > 0 at the given multiplier."""
        for r in self.results:
            if r.cost_multiplier == multiplier:
                if r.metrics:
                    return r.metrics.net_pnl > 0
                return None
        return None


@dataclass(frozen=True)
class ParameterVariantResult:
    """Result of one parameter variant in a neighbourhood test."""
    variant_id: str
    parameters: dict
    metrics: Optional[ExperimentMetrics]
    status: str
    error: Optional[str]


@dataclass(frozen=True)
class ParameterNeighbourhoodReport:
    """Results across all pre-defined parameter variants."""
    hypothesis_id: str
    variants: tuple[ParameterVariantResult, ...]
    profitable_count: int
    total_count: int

    @property
    def robustness_ratio(self) -> float:
        """Fraction of variants that are profitable. NOT a selection criterion."""
        if self.total_count == 0:
            return 0.0
        return self.profitable_count / self.total_count


# Standard cost multipliers for stress testing
STANDARD_COST_MULTIPLIERS = (1.0, 1.25, 1.5, 2.0)


class RobustnessChecker:
    """
    Runs pre-defined robustness checks.

    cost_stress: same strategy at 4 cost levels
    parameter_neighbourhood: same candles/strategy at pre-defined param variants

    These must be defined BEFORE seeing results.
    Do not use them to select parameters.
    """

    def cost_stress(
        self,
        candles: list[CandleRecord],
        strategy: Callable,
        base_config: BacktestConfig,
        hypothesis_id: str,
        multipliers: tuple[float, ...] = STANDARD_COST_MULTIPLIERS,
        funding_records: Optional[list[FundingRecord]] = None,
    ) -> CostStressReport:
        results: list[CostStressResult] = []
        for mult in multipliers:
            stressed_slip = base_config.slippage_bips * Decimal(str(mult))
            stressed_config = BacktestConfig(
                initial_balance=base_config.initial_balance,
                leverage=base_config.leverage,
                max_positions=base_config.max_positions,
                trail_distance=base_config.trail_distance,
                slippage_bips=stressed_slip,
                strategy_version=base_config.strategy_version,
            )
            metrics = None
            status = "COMPLETED"
            error = None
            try:
                engine = BacktestEngine(
                    candles=candles,
                    strategy=strategy,
                    funding_records=funding_records,
                    config=stressed_config,
                )
                engine.run()
                trades = engine.journal.list_trades()
                jstats = JournalStats.from_trades(trades)
                metrics = ExperimentMetrics.from_journal_stats(jstats, trades)
            except Exception as exc:
                status = "FAILED"
                error = str(exc)
            results.append(CostStressResult(
                cost_multiplier=mult,
                slippage_bips=stressed_slip,
                metrics=metrics,
                status=status,
                error=error,
            ))
        return CostStressReport(
            hypothesis_id=hypothesis_id,
            baseline_slippage_bips=base_config.slippage_bips,
            multipliers=multipliers,
            results=tuple(results),
        )

    def parameter_neighbourhood(
        self,
        candles: list[CandleRecord],
        strategy_factory: Callable[[dict], Callable],
        base_config: BacktestConfig,
        hypothesis_id: str,
        parameter_variants: list[dict],
        funding_records: Optional[list[FundingRecord]] = None,
    ) -> ParameterNeighbourhoodReport:
        """
        strategy_factory(params) → strategy_fn
        parameter_variants: pre-defined list of parameter dicts (defined before seeing results)
        """
        results: list[ParameterVariantResult] = []
        for i, params in enumerate(parameter_variants):
            vid = f"VARIANT-{i+1:02d}"
            strategy = strategy_factory(params)
            metrics = None
            status = "COMPLETED"
            error = None
            try:
                engine = BacktestEngine(
                    candles=candles,
                    strategy=strategy,
                    funding_records=funding_records,
                    config=base_config,
                )
                engine.run()
                trades = engine.journal.list_trades()
                jstats = JournalStats.from_trades(trades)
                metrics = ExperimentMetrics.from_journal_stats(jstats, trades)
            except Exception as exc:
                status = "FAILED"
                error = str(exc)
            results.append(ParameterVariantResult(
                variant_id=vid,
                parameters=params,
                metrics=metrics,
                status=status,
                error=error,
            ))
        profitable = sum(
            1 for r in results
            if r.status == "COMPLETED" and r.metrics and r.metrics.net_pnl > 0
        )
        return ParameterNeighbourhoodReport(
            hypothesis_id=hypothesis_id,
            variants=tuple(results),
            profitable_count=profitable,
            total_count=len(results),
        )
