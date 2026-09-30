from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional
from trading_engine.journal.models import Side, ExitReason


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class PositionStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


@dataclass
class BacktestOrder:
    """An order submitted by the strategy."""
    order_id: str
    symbol: str
    side: Side
    order_type: OrderType
    quantity: Decimal
    limit_price: Optional[Decimal]    # None for MARKET
    sl_price: Decimal
    tp_price: Optional[Decimal]
    created_at: datetime              # bar close time when signal fired
    strategy_version: str
    signal_price: Decimal             # close price of signal candle


@dataclass
class BacktestPosition:
    """An open position being tracked."""
    position_id: str
    order: BacktestOrder
    entry_fill_price: Decimal
    entry_time: datetime
    entry_fee: Decimal
    funding_accrued: Decimal = field(default_factory=lambda: Decimal(0))
    trailing_sl: Optional[Decimal] = None  # updated as price moves favourably
    status: PositionStatus = PositionStatus.OPEN
    # tracking for MAE/MFE
    worst_price: Optional[Decimal] = None   # most adverse price seen
    best_price: Optional[Decimal] = None    # most favorable price seen

    def update_excursion(self, candle_high: Decimal, candle_low: Decimal) -> None:
        if self.order.side == Side.LONG:
            self.worst_price = min(self.worst_price or candle_low, candle_low)
            self.best_price = max(self.best_price or candle_high, candle_high)
        else:
            self.worst_price = max(self.worst_price or candle_high, candle_high)
            self.best_price = min(self.best_price or candle_low, candle_low)


@dataclass
class BacktestResult:
    """Summary of a completed backtest run."""
    strategy_version: str
    symbol: str
    timeframe: str
    start: datetime
    end: datetime
    initial_balance: Decimal
    final_balance: Decimal
    total_trades: int
    win_rate: float
    profit_factor: float
    max_drawdown: Decimal
    sharpe: Optional[float]
    net_pnl: Decimal
    total_fees: Decimal
    total_funding: Decimal
    avg_hold_seconds: float
