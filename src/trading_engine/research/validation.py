"""
Edge evaluation: statistical layer between measurement and production acceptance.
NOT a production gate.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional

from .models import (
    EdgeEvaluation, EdgeVerdict, ExperimentMetrics,
    ExperimentRun, ResearchError, RunStatus, SplitType,
)
from .holdout import HoldoutLock


class EdgeEvaluator:
    """
    Evaluates whether experimental results provide statistical evidence of edge.

    This is NOT a production acceptance gate.
    Production gate comes later in Phase 13.
    """

    # Minimum thresholds for SUPPORTED verdict (conservative)
    MIN_TRADES_FOR_SUPPORTED = 30
    MIN_WIN_RATE_FOR_SUPPORTED = 0.40
    MIN_PROFIT_FACTOR_FOR_SUPPORTED = 1.5
    MIN_TRADES_FOR_WEAK = 10

    def evaluate(
        self,
        run: ExperimentRun,
        holdout_lock: Optional[HoldoutLock] = None,
        is_final: bool = False,
    ) -> EdgeEvaluation:
        """
        Evaluate a completed run.

        If run uses HOLDOUT split:
        - requires holdout_lock and is_final=True
        - consumes the holdout
        """
        if run.status != RunStatus.COMPLETED:
            return EdgeEvaluation(
                run_id=run.run_id,
                hypothesis_id=run.hypothesis_id,
                verdict=EdgeVerdict.INCONCLUSIVE,
                reasoning=f"Run status is {run.status}; cannot evaluate.",
                evaluated_at=datetime.now(timezone.utc),
                splits_evaluated=(run.split.split_type,),
                is_final_evaluation=False,
            )

        if run.split.split_type == SplitType.HOLDOUT:
            if not is_final:
                raise ResearchError(
                    "Cannot evaluate HOLDOUT split without is_final=True. "
                    "Holdout is for FINAL_EVALUATION only."
                )
            if holdout_lock is None:
                raise ResearchError(
                    "HoldoutLock required to evaluate a HOLDOUT split."
                )
            holdout_lock.request_use("FINAL_EVALUATION")

        m = run.metrics
        if m is None or m.trade_count == 0:
            return EdgeEvaluation(
                run_id=run.run_id,
                hypothesis_id=run.hypothesis_id,
                verdict=EdgeVerdict.INCONCLUSIVE,
                reasoning="No trades generated.",
                evaluated_at=datetime.now(timezone.utc),
                splits_evaluated=(run.split.split_type,),
                is_final_evaluation=is_final,
            )

        verdict, reasoning = self._classify(m)
        return EdgeEvaluation(
            run_id=run.run_id,
            hypothesis_id=run.hypothesis_id,
            verdict=verdict,
            reasoning=reasoning,
            evaluated_at=datetime.now(timezone.utc),
            splits_evaluated=(run.split.split_type,),
            is_final_evaluation=is_final,
        )

    def _classify(self, m: ExperimentMetrics) -> tuple[EdgeVerdict, str]:
        if m.trade_count < self.MIN_TRADES_FOR_WEAK:
            return EdgeVerdict.INCONCLUSIVE, (
                f"Insufficient trades ({m.trade_count} < {self.MIN_TRADES_FOR_WEAK})."
            )
        if m.net_pnl <= 0:
            return EdgeVerdict.REJECTED, (
                f"net_pnl={m.net_pnl} <= 0 after costs."
            )
        if m.trade_count >= self.MIN_TRADES_FOR_SUPPORTED:
            if m.win_rate >= self.MIN_WIN_RATE_FOR_SUPPORTED and m.profit_factor >= self.MIN_PROFIT_FACTOR_FOR_SUPPORTED:
                return EdgeVerdict.SUPPORTED, (
                    f"trades={m.trade_count}, win_rate={m.win_rate:.2f}, "
                    f"PF={m.profit_factor:.2f}. Evidence threshold met."
                )
        return EdgeVerdict.WEAK, (
            f"trades={m.trade_count}, win_rate={m.win_rate:.2f}, PF={m.profit_factor:.2f}. "
            "Evidence present but below SUPPORTED threshold."
        )
