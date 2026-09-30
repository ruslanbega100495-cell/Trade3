from __future__ import annotations
from decimal import Decimal
from typing import Optional, TYPE_CHECKING
from trading_engine.backtest.models import BacktestOrder, OrderType
from trading_engine.journal.models import Side
from trading_engine.data.models import CandleRecord

if TYPE_CHECKING:
    from trading_engine.backtest.models import BacktestPosition

TAKER_FEE_RATE = Decimal("0.00055")   # Bybit taker 0.055%
MAKER_FEE_RATE = Decimal("0.0002")    # Bybit maker 0.02%
DEFAULT_SLIPPAGE_BIPS = Decimal("5")  # 0.05% default market slippage


def compute_fee(qty: Decimal, price: Decimal, is_taker: bool) -> Decimal:
    rate = TAKER_FEE_RATE if is_taker else MAKER_FEE_RATE
    return qty * price * rate


def compute_market_fill(
    order: BacktestOrder,
    next_candle_open: Decimal,
    slippage_bips: Decimal = DEFAULT_SLIPPAGE_BIPS,
) -> tuple[Decimal, Decimal]:
    """Returns (fill_price, fee)."""
    slip = next_candle_open * slippage_bips / Decimal("10000")
    if order.side == Side.LONG:
        fill = next_candle_open + slip
    else:
        fill = next_candle_open - slip
    fee = compute_fee(order.quantity, fill, is_taker=True)
    return fill, fee


def try_limit_fill(
    order: BacktestOrder,
    candle: CandleRecord,
) -> Optional[tuple[Decimal, Decimal]]:
    """
    Returns (fill_price, fee) if limit order is touched on this candle, else None.
    A LONG limit fills if candle_low <= limit_price.
    A SHORT limit fills if candle_high >= limit_price.
    """
    assert order.limit_price is not None
    lp = order.limit_price
    if order.side == Side.LONG and candle.low <= lp:
        fee = compute_fee(order.quantity, lp, is_taker=False)
        return lp, fee
    if order.side == Side.SHORT and candle.high >= lp:
        fee = compute_fee(order.quantity, lp, is_taker=False)
        return lp, fee
    return None


def check_sl_tp(
    position: "BacktestPosition",
    candle: CandleRecord,
    trailing_sl: Optional[Decimal] = None,
) -> Optional[tuple[Decimal, str]]:
    """
    Returns (exit_price, reason) if SL or TP is hit on this candle.
    Priority: if both SL and TP touched in same candle -> SL wins (conservative).
    Uses trailing_sl if provided, else position.order.sl_price.
    """
    sl = trailing_sl if trailing_sl is not None else position.order.sl_price
    tp = position.order.tp_price
    side = position.order.side

    sl_hit = False
    tp_hit = False

    if side == Side.LONG:
        sl_hit = candle.low <= sl
        tp_hit = tp is not None and candle.high >= tp
    else:  # SHORT
        sl_hit = candle.high >= sl
        tp_hit = tp is not None and candle.low <= tp

    if sl_hit:
        return sl, "SL"
    if tp_hit:
        return tp, "TP"
    return None


def update_trailing_sl(
    position: "BacktestPosition",
    candle: CandleRecord,
    trail_distance: Decimal,
) -> Decimal:
    """
    Moves SL up (LONG) or down (SHORT) as price moves favorably.
    trail_distance is an absolute price distance.
    Returns updated trailing_sl.
    """
    current_sl = position.trailing_sl or position.order.sl_price
    if position.order.side == Side.LONG:
        new_sl = candle.high - trail_distance
        return max(current_sl, new_sl)
    else:
        new_sl = candle.low + trail_distance
        return min(current_sl, new_sl)


def compute_gross_pnl(
    side: Side,
    entry_price: Decimal,
    exit_price: Decimal,
    quantity: Decimal,
) -> Decimal:
    if side == Side.LONG:
        return (exit_price - entry_price) * quantity
    else:
        return (entry_price - exit_price) * quantity
