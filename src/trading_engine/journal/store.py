"""
Journal store — abstract interface + in-memory implementation + computed stats.

JournalStore     — ABC, all concrete stores implement this
InMemoryJournal  — suitable for backtests and unit tests
JournalStats     — derived metrics computed from a list of TradeRecord
"""

from __future__ import annotations

import statistics
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

from .models import TradeRecord, PortfolioSnapshot


# ---------------------------------------------------------------------------
# Abstract store
# ---------------------------------------------------------------------------

class JournalStore(ABC):
    """Persistence interface for trade records and portfolio snapshots."""

    @abstractmethod
    def record_trade(self, trade: TradeRecord) -> None:
        """Persist a completed trade."""
        ...

    @abstractmethod
    def get_trade(self, trade_id: str) -> TradeRecord:
        """Retrieve a trade by ID; raises KeyError if not found."""
        ...

    @abstractmethod
    def list_trades(
        self,
        symbol: Optional[str] = None,
        strategy_version: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> list[TradeRecord]:
        """
        Return trades matching all supplied filters, sorted ascending by entry_time.

        since — inclusive lower bound on entry_time
        until — inclusive upper bound on exit_time
        """
        ...

    @abstractmethod
    def record_snapshot(self, snap: PortfolioSnapshot) -> None:
        """Persist a portfolio snapshot."""
        ...

    @abstractmethod
    def list_snapshots(self, since: Optional[datetime] = None) -> list[PortfolioSnapshot]:
        """Return snapshots; optionally filtered to those at or after `since`."""
        ...


# ---------------------------------------------------------------------------
# Computed stats
# ---------------------------------------------------------------------------

@dataclass
class JournalStats:
    """Aggregate metrics derived from a list of TradeRecord."""

    total_trades: int
    win_count: int
    loss_count: int
    win_rate: float                 # [0, 1]
    avg_win: Decimal
    avg_loss: Decimal
    profit_factor: float            # gross_wins / abs(gross_losses); inf when no losses
    avg_r: Decimal
    max_drawdown: Decimal           # fraction [0, 1] approximated from running net_pnl
    sharpe: Optional[float]         # r_multiple Sharpe; None when < 2 trades
    avg_hold_seconds: float
    total_fees: Decimal
    total_funding: Decimal
    gross_pnl: Decimal
    net_pnl: Decimal

    @classmethod
    def from_trades(cls, trades: list[TradeRecord]) -> "JournalStats":
        if not trades:
            return cls(
                total_trades=0,
                win_count=0,
                loss_count=0,
                win_rate=0.0,
                avg_win=Decimal(0),
                avg_loss=Decimal(0),
                profit_factor=0.0,
                avg_r=Decimal(0),
                max_drawdown=Decimal(0),
                sharpe=None,
                avg_hold_seconds=0.0,
                total_fees=Decimal(0),
                total_funding=Decimal(0),
                gross_pnl=Decimal(0),
                net_pnl=Decimal(0),
            )

        wins = [t for t in trades if t.net_pnl > 0]
        losses = [t for t in trades if t.net_pnl <= 0]

        gross_wins = sum(t.net_pnl for t in wins) if wins else Decimal(0)
        gross_losses = abs(sum(t.net_pnl for t in losses)) if losses else Decimal(0)

        if gross_losses > 0:
            profit_factor = float(gross_wins / gross_losses)
        else:
            profit_factor = float("inf")

        r_values = [float(t.r_multiple) for t in trades]

        sharpe: Optional[float] = None
        if len(r_values) >= 2:
            std = statistics.stdev(r_values)
            if std > 0:
                sharpe = statistics.mean(r_values) / std

        # Approximate max drawdown from cumulative net_pnl timeline
        running = Decimal(0)
        peak = Decimal(0)
        max_dd = Decimal(0)
        for t in sorted(trades, key=lambda x: x.exit_time):
            running += t.net_pnl
            if running > peak:
                peak = running
            if peak > 0:
                dd = (peak - running) / peak
                if dd > max_dd:
                    max_dd = dd

        return cls(
            total_trades=len(trades),
            win_count=len(wins),
            loss_count=len(losses),
            win_rate=len(wins) / len(trades),
            avg_win=gross_wins / len(wins) if wins else Decimal(0),
            avg_loss=gross_losses / len(losses) if losses else Decimal(0),
            profit_factor=profit_factor,
            avg_r=Decimal(str(round(statistics.mean(r_values), 6))),
            max_drawdown=max_dd,
            sharpe=sharpe,
            avg_hold_seconds=statistics.mean(t.holding_seconds for t in trades),
            total_fees=sum(t.entry_fee + t.exit_fee for t in trades),
            total_funding=sum(t.funding_paid for t in trades),
            gross_pnl=sum(t.gross_pnl for t in trades),
            net_pnl=sum(t.net_pnl for t in trades),
        )


# ---------------------------------------------------------------------------
# In-memory implementation
# ---------------------------------------------------------------------------

class InMemoryJournalStore(JournalStore):
    """
    Simple dict-backed store — suitable for backtests and unit tests.
    Not thread-safe; use a lock if sharing across threads.
    """

    def __init__(self) -> None:
        self._trades: dict[str, TradeRecord] = {}
        self._snapshots: list[PortfolioSnapshot] = []

    def record_trade(self, trade: TradeRecord) -> None:
        self._trades[trade.trade_id] = trade

    def get_trade(self, trade_id: str) -> TradeRecord:
        return self._trades[trade_id]  # raises KeyError if not found

    def list_trades(
        self,
        symbol: Optional[str] = None,
        strategy_version: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> list[TradeRecord]:
        result = list(self._trades.values())
        if symbol is not None:
            result = [t for t in result if t.symbol == symbol]
        if strategy_version is not None:
            result = [t for t in result if t.strategy_version == strategy_version]
        if since is not None:
            result = [t for t in result if t.entry_time >= since]
        if until is not None:
            result = [t for t in result if t.exit_time <= until]
        return sorted(result, key=lambda t: t.entry_time)

    def record_snapshot(self, snap: PortfolioSnapshot) -> None:
        self._snapshots.append(snap)

    def list_snapshots(self, since: Optional[datetime] = None) -> list[PortfolioSnapshot]:
        if since is not None:
            return [s for s in self._snapshots if s.timestamp >= since]
        return list(self._snapshots)
