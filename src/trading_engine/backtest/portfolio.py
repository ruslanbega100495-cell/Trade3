from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from trading_engine.backtest.models import BacktestPosition, PositionStatus
from trading_engine.journal.models import PortfolioSnapshot


@dataclass
class Portfolio:
    """
    Tracks balance and open positions during a backtest.
    balance: USDT margin available.
    """
    initial_balance: Decimal
    balance: Decimal = field(init=False)
    peak_balance: Decimal = field(init=False)
    _positions: dict[str, BacktestPosition] = field(default_factory=dict, init=False)

    def __post_init__(self):
        self.balance = self.initial_balance
        self.peak_balance = self.initial_balance

    @property
    def open_positions(self) -> list[BacktestPosition]:
        return [p for p in self._positions.values() if p.status == PositionStatus.OPEN]

    @property
    def drawdown_from_peak(self) -> Decimal:
        if self.peak_balance <= 0:
            return Decimal(0)
        dd = (self.peak_balance - self.balance) / self.peak_balance
        return max(Decimal(0), dd)

    def add_position(self, pos: BacktestPosition, margin_used: Decimal) -> None:
        self.balance -= margin_used
        self._positions[pos.position_id] = pos

    def close_position(self, position_id: str, pnl_after_fees: Decimal, margin_returned: Decimal) -> None:
        pos = self._positions[position_id]
        pos.status = PositionStatus.CLOSED
        self.balance += margin_returned + pnl_after_fees
        if self.balance > self.peak_balance:
            self.peak_balance = self.balance

    def snapshot(self, timestamp: datetime) -> PortfolioSnapshot:
        open_pos = self.open_positions
        total_exposure = sum(
            p.entry_fill_price * p.order.quantity for p in open_pos
        )
        equity = self.balance  # simplified; unrealised pnl would require mark price
        return PortfolioSnapshot(
            timestamp=timestamp,
            balance=self.balance,
            equity=equity,
            used_margin=self.initial_balance - self.balance,
            free_margin=self.balance,
            open_positions=len(open_pos),
            total_exposure_usdt=total_exposure,
            drawdown_from_peak=self.drawdown_from_peak,
            peak_balance=self.peak_balance,
        )
