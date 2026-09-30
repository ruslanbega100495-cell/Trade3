from __future__ import annotations
import hashlib, json, uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Optional

# ── Enums ──────────────────────────────────────────────────────────────────

class HypothesisStatus(str, Enum):
    DRAFT        = "DRAFT"
    REGISTERED   = "REGISTERED"
    RUNNING      = "RUNNING"
    VALIDATED    = "VALIDATED"
    SUPPORTED    = "SUPPORTED"
    WEAK         = "WEAK"
    REJECTED     = "REJECTED"
    INCONCLUSIVE = "INCONCLUSIVE"
    FROZEN       = "FROZEN"

# Valid transitions: key → set of allowed next states
VALID_TRANSITIONS: dict[HypothesisStatus, set[HypothesisStatus]] = {
    HypothesisStatus.DRAFT:        {HypothesisStatus.REGISTERED},
    HypothesisStatus.REGISTERED:   {HypothesisStatus.RUNNING, HypothesisStatus.REJECTED},
    HypothesisStatus.RUNNING:      {HypothesisStatus.VALIDATED, HypothesisStatus.REJECTED, HypothesisStatus.INCONCLUSIVE},
    HypothesisStatus.VALIDATED:    {HypothesisStatus.SUPPORTED, HypothesisStatus.WEAK, HypothesisStatus.REJECTED, HypothesisStatus.INCONCLUSIVE},
    HypothesisStatus.SUPPORTED:    {HypothesisStatus.FROZEN, HypothesisStatus.REJECTED},
    HypothesisStatus.WEAK:         {HypothesisStatus.REJECTED, HypothesisStatus.INCONCLUSIVE},
    HypothesisStatus.REJECTED:     set(),   # terminal
    HypothesisStatus.INCONCLUSIVE: {HypothesisStatus.REGISTERED, HypothesisStatus.REJECTED},
    HypothesisStatus.FROZEN:       set(),   # terminal — production candidate
}

class SplitType(str, Enum):
    TRAIN      = "TRAIN"
    VALIDATION = "VALIDATION"
    OOS        = "OOS"
    HOLDOUT    = "HOLDOUT"

class RunStatus(str, Enum):
    PENDING   = "PENDING"
    RUNNING   = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED    = "FAILED"

class EdgeVerdict(str, Enum):
    SUPPORTED    = "SUPPORTED"
    WEAK         = "WEAK"
    REJECTED     = "REJECTED"
    INCONCLUSIVE = "INCONCLUSIVE"

# ── Hypothesis ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Hypothesis:
    hypothesis_id: str         # e.g. "HYP-A-001"
    name: str
    description: str
    strategy_version: str
    dataset_id: str
    symbols: tuple[str, ...]
    timeframe: str
    feature_set_version: str
    parameter_schema: dict     # {param_name: {"type": ..., "range": ...}} — schema only
    entry_definition: str      # human-readable or structured string
    exit_definition: str
    cost_model_version: str
    created_at: datetime
    status: HypothesisStatus = HypothesisStatus.DRAFT

    def __post_init__(self):
        if not self.hypothesis_id.strip():
            raise ValueError("hypothesis_id cannot be empty")
        if not self.name.strip():
            raise ValueError("name cannot be empty")
        if not self.created_at.tzinfo:
            raise ValueError("created_at must be timezone-aware")

    def with_status(self, new_status: HypothesisStatus) -> "Hypothesis":
        """Return a new Hypothesis with updated status. Validates transition."""
        allowed = VALID_TRANSITIONS.get(self.status, set())
        if new_status not in allowed:
            raise ResearchError(
                f"Invalid transition {self.status} → {new_status}. "
                f"Allowed: {allowed}"
            )
        # frozen → must use object.__setattr__ trick via replace
        import dataclasses
        return dataclasses.replace(self, status=new_status)

# ── Parameter snapshot ────────────────────────────────────────────────────

def _compute_hash(data: Any) -> str:
    """SHA-256[:16] of JSON-serialised data (keys sorted for determinism)."""
    serialised = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(serialised.encode()).hexdigest()[:16]

@dataclass(frozen=True)
class ParameterSnapshot:
    """Immutable, hashed snapshot of all parameters for one experiment."""
    parameters: dict              # the actual parameter values
    parameter_hash: str           # _compute_hash(parameters)
    dataset_id: str
    dataset_hash: str
    code_version: str             # git commit SHA or "dev"
    strategy_version: str
    cost_model_version: str
    feature_set_version: str
    frozen_at: datetime

    @classmethod
    def create(
        cls,
        parameters: dict,
        dataset_id: str,
        dataset_hash: str,
        code_version: str,
        strategy_version: str,
        cost_model_version: str,
        feature_set_version: str,
    ) -> "ParameterSnapshot":
        return cls(
            parameters=parameters,
            parameter_hash=_compute_hash(parameters),
            dataset_id=dataset_id,
            dataset_hash=dataset_hash,
            code_version=code_version,
            strategy_version=strategy_version,
            cost_model_version=cost_model_version,
            feature_set_version=feature_set_version,
            frozen_at=datetime.now(timezone.utc),
        )

# ── Split definition ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class DataSplit:
    split_type: SplitType
    start: datetime
    end: datetime
    dataset_id: str
    dataset_hash: str

    def __post_init__(self):
        if self.start >= self.end:
            raise ValueError("split start must be before end")
        if not self.start.tzinfo or not self.end.tzinfo:
            raise ValueError("split datetimes must be timezone-aware")

# ── Metrics ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ExperimentMetrics:
    trade_count: int
    win_rate: float            # 0..1
    gross_pnl: Decimal
    net_pnl: Decimal
    fees: Decimal
    funding: Decimal
    slippage_total: Decimal
    profit_factor: float       # inf if no losing trades
    expectancy: Decimal        # avg net_pnl per trade
    avg_win: Decimal
    avg_loss: Decimal          # positive magnitude
    max_drawdown: Decimal      # fraction 0..1
    sharpe: Optional[float]
    sortino: Optional[float]
    recovery_factor: Optional[float]  # net_pnl / max_drawdown (None if dd=0)
    avg_r: Decimal
    median_r: Decimal

    @classmethod
    def from_journal_stats(cls, stats, trades: list) -> "ExperimentMetrics":
        """Build from JournalStats + list[TradeRecord]."""
        import statistics
        r_values = [float(t.r_multiple) for t in trades]
        median_r = Decimal(str(round(statistics.median(r_values), 6))) if r_values else Decimal(0)

        # Sortino: uses only negative returns in denominator
        neg_r = [r for r in r_values if r < 0]
        sortino = None
        if len(r_values) >= 2 and neg_r:
            import math
            downside_std = math.sqrt(sum(r**2 for r in neg_r) / len(r_values))
            if downside_std > 0:
                sortino = statistics.mean(r_values) / downside_std

        recovery = None
        if stats.max_drawdown > 0:
            recovery = float(stats.net_pnl / stats.max_drawdown)

        total_slippage = sum(
            abs(t.entry_slippage) * t.quantity + abs(t.exit_slippage) * t.quantity
            for t in trades
        )

        expectancy = stats.net_pnl / stats.total_trades if stats.total_trades > 0 else Decimal(0)

        return cls(
            trade_count=stats.total_trades,
            win_rate=stats.win_rate,
            gross_pnl=stats.gross_pnl,
            net_pnl=stats.net_pnl,
            fees=stats.total_fees,
            funding=stats.total_funding,
            slippage_total=total_slippage,
            profit_factor=stats.profit_factor,
            expectancy=expectancy,
            avg_win=stats.avg_win,
            avg_loss=stats.avg_loss,
            max_drawdown=stats.max_drawdown,
            sharpe=stats.sharpe,
            sortino=sortino,
            recovery_factor=recovery,
            avg_r=stats.avg_r,
            median_r=median_r,
        )

# ── Experiment run ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ExperimentRun:
    run_id: str                        # uuid
    hypothesis_id: str
    parameter_snapshot: ParameterSnapshot
    split: DataSplit
    started_at: datetime
    completed_at: Optional[datetime]
    status: RunStatus
    metrics: Optional[ExperimentMetrics]
    error_type: Optional[str]
    error_message: Optional[str]
    # reproducibility extras
    python_version: str
    dependency_hash: str               # hash of installed packages list

    def experiment_identity(self) -> str:
        """
        A deterministic identity string: same dataset + same params + same code
        → same identity. Any change → different identity.
        """
        return _compute_hash({
            "hypothesis_id": self.hypothesis_id,
            "dataset_id": self.parameter_snapshot.dataset_id,
            "dataset_hash": self.parameter_snapshot.dataset_hash,
            "parameter_hash": self.parameter_snapshot.parameter_hash,
            "code_version": self.parameter_snapshot.code_version,
            "strategy_version": self.parameter_snapshot.strategy_version,
            "cost_model_version": self.parameter_snapshot.cost_model_version,
        })

# ── Edge evaluation ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class EdgeEvaluation:
    """Statistical evidence layer. NOT a production acceptance gate."""
    run_id: str
    hypothesis_id: str
    verdict: EdgeVerdict
    reasoning: str
    evaluated_at: datetime
    # Which splits were used for this evaluation
    splits_evaluated: tuple[SplitType, ...]
    # Is this a final evaluation (allowed to use HOLDOUT)?
    is_final_evaluation: bool = False

# ── Errors ────────────────────────────────────────────────────────────────

class ResearchError(Exception):
    """Raised on any research integrity violation."""
