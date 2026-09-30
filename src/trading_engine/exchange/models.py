"""
Exchange-layer models — normalized representations of raw Bybit API responses.

These models are distinct from domain types (common/types.py):
  - Exchange models = what the exchange API returns, normalized.
  - Domain types   = what the trading engine works with internally.

Conversion: exchange models → domain types happens at the boundary layer.

All numeric fields use Decimal for precision (never float for money).
All timestamps are UTC-aware datetime.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional


# ---------------------------------------------------------------------------
# Order state (maps from Bybit orderStatus strings)
# ---------------------------------------------------------------------------

class OrderStatus(str, Enum):
    """
    Bybit orderStatus values for linear category.
    Reference: https://bybit-exchange.github.io/docs/v5/enum#orderstatus
    """
    NEW = "New"
    PARTIALLY_FILLED = "PartiallyFilled"
    UNTRIGGERED = "Untriggered"
    REJECTED = "Rejected"
    PARTIALLY_FILLED_CANCELLED = "PartiallyFilledCancelled"
    FILLED = "Filled"
    CANCELLED = "Cancelled"
    TRIGGERED = "Triggered"
    DEACTIVATED = "Deactivated"
    UNKNOWN = "Unknown"

    @classmethod
    def from_api(cls, value: str) -> "OrderStatus":
        try:
            return cls(value)
        except ValueError:
            return cls.UNKNOWN

    @property
    def is_terminal(self) -> bool:
        return self in (
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
            OrderStatus.PARTIALLY_FILLED_CANCELLED,
            OrderStatus.DEACTIVATED,
        )

    @property
    def is_active(self) -> bool:
        return self in (OrderStatus.NEW, OrderStatus.PARTIALLY_FILLED, OrderStatus.UNTRIGGERED)


# ---------------------------------------------------------------------------
# Instrument info
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class InstrumentInfo:
    """Normalized instrument constraints from /v5/market/instruments-info."""
    symbol: str
    tick_size: Decimal        # priceFilter.tickSize
    qty_step: Decimal         # lotSizeFilter.qtyStep
    min_qty: Decimal          # lotSizeFilter.minOrderQty
    max_qty: Decimal          # lotSizeFilter.maxOrderQty
    min_notional: Decimal     # lotSizeFilter.minNotionalValue
    max_leverage: Decimal     # leverageFilter.maxLeverage


# ---------------------------------------------------------------------------
# Wallet / balance
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class WalletBalance:
    """USDT balance from /v5/account/wallet-balance?accountType=UNIFIED."""
    usdt_equity: Decimal          # totalEquity-equivalent for USDT coin
    usdt_wallet_balance: Decimal  # walletBalance for USDT coin
    usdt_available: Decimal       # available balance for new orders


# ---------------------------------------------------------------------------
# Market data
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class KlineBar:
    """
    A single OHLCV bar from /v5/market/kline.
    The API returns bars NEWEST first — callers must sort ascending.
    is_closed=False signals the last (still-open) bar — callers must drop it.
    """
    symbol: str
    timeframe: str
    start_time_ms: int           # open time as epoch ms
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal              # base coin volume
    turnover: Decimal            # quote coin (USDT) volume
    is_closed: bool = True


@dataclass(frozen=True)
class FundingRate:
    """Single record from /v5/market/funding/history."""
    symbol: str
    funding_rate: Decimal        # e.g. Decimal("0.0001") = 0.01%
    timestamp_ms: int            # epoch ms


@dataclass(frozen=True)
class OpenInterest:
    """Single record from /v5/market/open-interest."""
    symbol: str
    open_interest: Decimal       # sum of both sides
    timestamp_ms: int            # epoch ms


# ---------------------------------------------------------------------------
# Position
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PositionInfo:
    """Open position from /v5/position/list."""
    symbol: str
    side: str                    # "Buy" | "Sell" (Bybit convention)
    size: Decimal
    avg_price: Decimal
    unrealised_pnl: Decimal
    cum_realised_pnl: Decimal
    leverage: Decimal
    stop_loss: Optional[Decimal]
    take_profit: Optional[Decimal]
    created_time: Optional[datetime]


# ---------------------------------------------------------------------------
# Order
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OrderDetail:
    """
    Full order snapshot from /v5/order/realtime or /v5/order/history.

    Key V3 invariant:
      order_status == FILLED is the only condition under which we consider
      an order fully executed. `cum_exec_qty < qty` means partial fill.
    """
    order_id: str                      # Bybit system orderId
    order_link_id: str                 # our clientOrderId (orderLinkId in API)
    symbol: str
    side: str                          # "Buy" | "Sell"
    order_type: str                    # "Limit" | "Market"
    order_status: OrderStatus
    price: Optional[Decimal]           # None for market orders
    qty: Decimal                       # requested quantity
    cum_exec_qty: Decimal              # filled so far
    cum_exec_value: Decimal            # notional value filled
    cum_exec_fee: Decimal              # total fee so far
    avg_price: Optional[Decimal]       # weighted average fill price (None until any fill)
    leaves_qty: Decimal                # remaining unfilled qty
    created_time: datetime
    updated_time: datetime
    time_in_force: str                 # "PostOnly" | "GTC" | "IOC" | "FOK"
    reduce_only: bool

    @property
    def is_fully_filled(self) -> bool:
        return self.order_status == OrderStatus.FILLED

    @property
    def is_terminal(self) -> bool:
        return self.order_status.is_terminal

    @property
    def fill_fraction(self) -> Decimal:
        if self.qty == Decimal("0"):
            return Decimal("0")
        return self.cum_exec_qty / self.qty


# ---------------------------------------------------------------------------
# Execution (single fill)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Execution:
    """
    Single fill record from /v5/execution/list.
    One order may have multiple executions (partial fills).
    """
    exec_id: str
    order_id: str
    order_link_id: str              # our clientOrderId
    symbol: str
    side: str
    exec_type: str                  # "Trade" | "BustTrade" | etc.
    exec_price: Decimal
    exec_qty: Decimal
    exec_fee: Decimal
    exec_value: Decimal             # exec_price × exec_qty
    fee_rate: Decimal
    is_maker: bool
    exec_time: datetime
    leaves_qty: Decimal             # remaining after this fill
    mark_price: Optional[Decimal]


# ---------------------------------------------------------------------------
# Closed PnL record
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ClosedPnlRecord:
    """Single record from /v5/position/closed-pnl."""
    symbol: str
    order_id: str
    side: str                   # "Buy" | "Sell"
    qty: Decimal                # closed quantity
    order_type: str
    exec_type: str              # "Trade" | "BustTrade" | "SessionSettlePnL"
    closed_size: Decimal
    avg_entry_price: Decimal
    avg_exit_price: Decimal
    closed_pnl: Decimal         # net realized PnL for this close
    open_fee: Decimal
    close_fee: Decimal
    fill_count: int
    leverage: Decimal
    created_time: datetime
    updated_time: datetime
