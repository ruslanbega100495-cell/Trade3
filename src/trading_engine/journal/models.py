"""
Journal domain models — immutable trade and portfolio snapshot records.

Design rules:
- All dataclasses are frozen (no mutation after construction).
- All datetimes are UTC-aware.
- All monetary/price values use Decimal.
- signal_price and fill_price are always separate fields; never substitute one for the other.
- Funding is always a cost field, never optional.
- No strategy logic here — pure data containers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional
import uuid


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class Side(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class ExitReason(str, Enum):
    TP = "TP"
    SL = "SL"
    TRAILING_SL = "TRAILING_SL"
    MAX_HOLD = "MAX_HOLD"
    EMERGENCY = "EMERGENCY"
    MANUAL = "MANUAL"
    SIGNAL = "SIGNAL"


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def make_trade_id() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# TradeRecord
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TradeRecord:
    """
    Complete lifecycle record for one round-trip trade.

    Price separation policy:
      signal_price        — price of the last closed bar when the signal fired
      entry_order_price   — price submitted to the exchange
      entry_fill_price    — actual weighted-average fill on entry
      exit_order_price    — price submitted for the exit order
      exit_fill_price     — actual weighted-average fill on exit

    Never calculate PnL or risk from signal_price; always use fill prices.
    """
    trade_id: str                   # uuid, use make_trade_id()
    symbol: str
    side: Side
    strategy_version: str

    # Prices — four mandatory levels, never collapse
    signal_price: Decimal           # last closed bar close at decision time
    entry_order_price: Decimal      # submitted order price
    entry_fill_price: Decimal       # actual avg fill
    exit_order_price: Decimal
    exit_fill_price: Decimal

    # Quantity
    quantity: Decimal               # base asset quantity (positive)

    # Fees — always in USDT, always recorded even if 0
    entry_fee: Decimal
    exit_fee: Decimal
    funding_paid: Decimal           # net funding charges during hold; positive = paid out

    # Slippage = fill - order (signed, in direction of entry)
    entry_slippage: Decimal
    exit_slippage: Decimal

    # PnL
    gross_pnl: Decimal              # (exit_fill - entry_fill) * qty * side_sign
    net_pnl: Decimal                # gross_pnl - entry_fee - exit_fee - funding_paid

    # Risk
    initial_sl: Decimal             # SL price at entry
    initial_tp: Optional[Decimal]   # TP price at entry; None when not set
    r_multiple: Decimal             # net_pnl / initial_risk_amount

    # Excursion
    mae: Decimal                    # Max Adverse Excursion (worst unrealised loss, >= 0)
    mfe: Decimal                    # Max Favorable Excursion (best unrealised gain, >= 0)

    # Timing
    entry_time: datetime            # fill timestamp, UTC-aware
    exit_time: datetime             # fill timestamp, UTC-aware
    holding_seconds: int            # (exit_time - entry_time).total_seconds()

    # Exit context
    exit_reason: ExitReason
    regime: Optional[str] = None                # regime label at entry, if known
    feature_snapshot: Optional[dict] = None     # key ML features at entry

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError(f"quantity must be positive, got {self.quantity}")
        if self.entry_fill_price <= 0:
            raise ValueError(f"entry_fill_price must be positive, got {self.entry_fill_price}")
        if self.exit_fill_price <= 0:
            raise ValueError(f"exit_fill_price must be positive, got {self.exit_fill_price}")
        if self.holding_seconds < 0:
            raise ValueError(f"holding_seconds must be >= 0, got {self.holding_seconds}")
        if self.mae < 0:
            raise ValueError(f"mae must be >= 0, got {self.mae}")
        if self.mfe < 0:
            raise ValueError(f"mfe must be >= 0, got {self.mfe}")


# ---------------------------------------------------------------------------
# PortfolioSnapshot
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PortfolioSnapshot:
    """
    Immutable balance/exposure snapshot at a point in time.
    Recorded periodically to reconstruct equity curve and drawdown.
    """
    timestamp: datetime             # UTC-aware
    balance: Decimal                # current balance in USDT (realised only)
    equity: Decimal                 # balance + unrealised PnL
    used_margin: Decimal
    free_margin: Decimal
    open_positions: int
    total_exposure_usdt: Decimal    # sum of abs(position_value) for all open positions
    drawdown_from_peak: Decimal     # fraction in [0, 1]; 0 = at peak
    peak_balance: Decimal           # highest balance seen so far
