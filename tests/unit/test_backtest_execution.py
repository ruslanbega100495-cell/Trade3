"""
Unit tests for trading_engine.backtest.execution — pure execution logic.
~30 tests, no engine state, no side effects.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from trading_engine.backtest.execution import (
    MAKER_FEE_RATE,
    TAKER_FEE_RATE,
    check_sl_tp,
    compute_fee,
    compute_gross_pnl,
    compute_market_fill,
    try_limit_fill,
    update_trailing_sl,
)
from trading_engine.backtest.models import BacktestOrder, BacktestPosition, OrderType, PositionStatus
from trading_engine.data.models import CandleRecord
from trading_engine.journal.models import Side


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_T0 = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc)
_T1 = datetime(2024, 1, 1, 1, 0, tzinfo=timezone.utc)


def _candle(
    open: float = 100.0,
    high: float = 110.0,
    low: float = 90.0,
    close: float = 105.0,
) -> CandleRecord:
    return CandleRecord(
        symbol="BTCUSDT",
        timeframe="H1",
        open_time=_T0,
        close_time=_T1,
        available_at=_T1,
        open=Decimal(str(open)),
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=Decimal(str(close)),
        volume=Decimal("10"),
        turnover=Decimal("1000"),
    )


def _order(
    side: Side = Side.LONG,
    order_type: OrderType = OrderType.MARKET,
    quantity: float = 1.0,
    sl_price: float = 90.0,
    tp_price: float | None = 120.0,
    limit_price: float | None = None,
    signal_price: float = 100.0,
) -> BacktestOrder:
    return BacktestOrder(
        order_id="test-order",
        symbol="BTCUSDT",
        side=side,
        order_type=order_type,
        quantity=Decimal(str(quantity)),
        limit_price=Decimal(str(limit_price)) if limit_price is not None else None,
        sl_price=Decimal(str(sl_price)),
        tp_price=Decimal(str(tp_price)) if tp_price is not None else None,
        created_at=_T0,
        strategy_version="v1.0",
        signal_price=Decimal(str(signal_price)),
    )


def _position(
    side: Side = Side.LONG,
    entry_price: float = 100.0,
    sl_price: float = 90.0,
    tp_price: float | None = 120.0,
    trailing_sl: float | None = None,
    worst_price: float | None = None,
    best_price: float | None = None,
) -> BacktestPosition:
    order = _order(side=side, sl_price=sl_price, tp_price=tp_price)
    return BacktestPosition(
        position_id="test-pos",
        order=order,
        entry_fill_price=Decimal(str(entry_price)),
        entry_time=_T0,
        entry_fee=Decimal("0.05"),
        trailing_sl=Decimal(str(trailing_sl)) if trailing_sl is not None else None,
        worst_price=Decimal(str(worst_price)) if worst_price is not None else None,
        best_price=Decimal(str(best_price)) if best_price is not None else None,
    )


# ---------------------------------------------------------------------------
# compute_fee
# ---------------------------------------------------------------------------

class TestComputeFee:
    def test_taker_fee_long(self):
        # qty=1, price=100, taker=0.00055 → 0.055
        fee = compute_fee(Decimal("1"), Decimal("100"), is_taker=True)
        assert fee == Decimal("1") * Decimal("100") * TAKER_FEE_RATE

    def test_maker_fee_long(self):
        fee = compute_fee(Decimal("1"), Decimal("100"), is_taker=False)
        assert fee == Decimal("1") * Decimal("100") * MAKER_FEE_RATE

    def test_taker_fee_known_value(self):
        # 2 BTC at 50000 USDT: 2*50000*0.00055 = 55
        fee = compute_fee(Decimal("2"), Decimal("50000"), is_taker=True)
        assert fee == Decimal("55")

    def test_maker_fee_known_value(self):
        # 2 BTC at 50000: 2*50000*0.0002 = 20
        fee = compute_fee(Decimal("2"), Decimal("50000"), is_taker=False)
        assert fee == Decimal("20")

    def test_taker_fee_greater_than_maker(self):
        qty, price = Decimal("1"), Decimal("1000")
        assert compute_fee(qty, price, True) > compute_fee(qty, price, False)

    def test_fee_scales_with_quantity(self):
        fee1 = compute_fee(Decimal("1"), Decimal("100"), True)
        fee2 = compute_fee(Decimal("2"), Decimal("100"), True)
        assert fee2 == fee1 * 2


# ---------------------------------------------------------------------------
# compute_market_fill
# ---------------------------------------------------------------------------

class TestComputeMarketFill:
    def test_long_adds_slippage(self):
        order = _order(side=Side.LONG)
        fill, fee = compute_market_fill(order, Decimal("100"), Decimal("5"))
        # slip = 100 * 5 / 10000 = 0.05; fill = 100.05
        assert fill == Decimal("100.05")
        assert fee > 0

    def test_short_subtracts_slippage(self):
        order = _order(side=Side.SHORT)
        fill, fee = compute_market_fill(order, Decimal("100"), Decimal("5"))
        assert fill == Decimal("99.95")
        assert fee > 0

    def test_zero_slippage_fills_at_open(self):
        order = _order(side=Side.LONG)
        fill, fee = compute_market_fill(order, Decimal("100"), Decimal("0"))
        assert fill == Decimal("100")

    def test_zero_slippage_short_fills_at_open(self):
        order = _order(side=Side.SHORT)
        fill, fee = compute_market_fill(order, Decimal("100"), Decimal("0"))
        assert fill == Decimal("100")

    def test_fee_is_taker(self):
        order = _order(side=Side.LONG, quantity=1.0)
        fill, fee = compute_market_fill(order, Decimal("100"), Decimal("0"))
        expected_fee = Decimal("1") * Decimal("100") * TAKER_FEE_RATE
        assert fee == expected_fee


# ---------------------------------------------------------------------------
# try_limit_fill
# ---------------------------------------------------------------------------

class TestTryLimitFill:
    def test_long_not_touched_returns_none(self):
        # limit at 95, candle low = 96 → not filled
        order = _order(side=Side.LONG, order_type=OrderType.LIMIT, limit_price=95.0)
        candle = _candle(open=100, high=105, low=96, close=100)
        assert try_limit_fill(order, candle) is None

    def test_long_touched_returns_fill(self):
        # limit at 95, candle low = 94 → filled at 95
        order = _order(side=Side.LONG, order_type=OrderType.LIMIT, limit_price=95.0)
        candle = _candle(open=100, high=105, low=94, close=100)
        result = try_limit_fill(order, candle)
        assert result is not None
        fill_price, fee = result
        assert fill_price == Decimal("95")
        assert fee == compute_fee(order.quantity, fill_price, is_taker=False)

    def test_long_exact_touch_fills(self):
        # limit at 95, candle low = 95 exactly → filled
        order = _order(side=Side.LONG, order_type=OrderType.LIMIT, limit_price=95.0)
        candle = _candle(open=100, high=105, low=95, close=100)
        result = try_limit_fill(order, candle)
        assert result is not None
        assert result[0] == Decimal("95")

    def test_short_not_touched_returns_none(self):
        # limit at 110, candle high = 109 → not filled
        order = _order(side=Side.SHORT, order_type=OrderType.LIMIT, limit_price=110.0)
        candle = _candle(open=100, high=109, low=90, close=100)
        assert try_limit_fill(order, candle) is None

    def test_short_touched_returns_fill(self):
        # limit at 110, candle high = 112 → filled at 110
        order = _order(side=Side.SHORT, order_type=OrderType.LIMIT, limit_price=110.0)
        candle = _candle(open=100, high=112, low=90, close=100)
        result = try_limit_fill(order, candle)
        assert result is not None
        fill_price, fee = result
        assert fill_price == Decimal("110")
        assert fee == compute_fee(order.quantity, fill_price, is_taker=False)

    def test_limit_fill_uses_maker_fee(self):
        order = _order(side=Side.LONG, order_type=OrderType.LIMIT, limit_price=95.0)
        candle = _candle(open=100, high=105, low=90, close=100)
        result = try_limit_fill(order, candle)
        assert result is not None
        _, fee = result
        expected = compute_fee(order.quantity, Decimal("95"), is_taker=False)
        assert fee == expected


# ---------------------------------------------------------------------------
# check_sl_tp
# ---------------------------------------------------------------------------

class TestCheckSlTp:
    def test_long_sl_hit(self):
        pos = _position(side=Side.LONG, sl_price=90.0, tp_price=120.0)
        candle = _candle(high=105, low=88)  # low <= 90
        result = check_sl_tp(pos, candle)
        assert result is not None
        price, reason = result
        assert reason == "SL"
        assert price == Decimal("90")

    def test_long_tp_hit(self):
        pos = _position(side=Side.LONG, sl_price=90.0, tp_price=120.0)
        candle = _candle(high=125, low=95)  # high >= 120
        result = check_sl_tp(pos, candle)
        assert result is not None
        price, reason = result
        assert reason == "TP"
        assert price == Decimal("120")

    def test_long_neither_hit(self):
        pos = _position(side=Side.LONG, sl_price=90.0, tp_price=120.0)
        candle = _candle(high=115, low=95)
        assert check_sl_tp(pos, candle) is None

    def test_short_sl_hit(self):
        pos = _position(side=Side.SHORT, sl_price=120.0, tp_price=80.0)
        candle = _candle(high=125, low=95)  # high >= 120
        result = check_sl_tp(pos, candle)
        assert result is not None
        price, reason = result
        assert reason == "SL"
        assert price == Decimal("120")

    def test_short_tp_hit(self):
        pos = _position(side=Side.SHORT, sl_price=120.0, tp_price=80.0)
        candle = _candle(high=110, low=75)  # low <= 80
        result = check_sl_tp(pos, candle)
        assert result is not None
        price, reason = result
        assert reason == "TP"
        assert price == Decimal("80")

    def test_long_both_hit_sl_wins(self):
        # Both SL and TP touched — SL should win (conservative)
        pos = _position(side=Side.LONG, sl_price=90.0, tp_price=120.0)
        candle = _candle(high=125, low=85)  # both hit
        result = check_sl_tp(pos, candle)
        assert result is not None
        _, reason = result
        assert reason == "SL"

    def test_short_both_hit_sl_wins(self):
        pos = _position(side=Side.SHORT, sl_price=120.0, tp_price=80.0)
        candle = _candle(high=125, low=75)  # both hit
        result = check_sl_tp(pos, candle)
        assert result is not None
        _, reason = result
        assert reason == "SL"

    def test_trailing_sl_overrides(self):
        pos = _position(side=Side.LONG, sl_price=90.0, tp_price=130.0)
        # Use trailing_sl=105 instead of order.sl_price=90
        candle = _candle(high=108, low=103)
        result = check_sl_tp(pos, candle, trailing_sl=Decimal("105"))
        # low=103 <= 105 → SL hit
        assert result is not None
        _, reason = result
        assert reason == "SL"

    def test_no_tp_never_tp_hit(self):
        pos = _position(side=Side.LONG, sl_price=90.0, tp_price=None)
        candle = _candle(high=200, low=95)
        result = check_sl_tp(pos, candle)
        assert result is None


# ---------------------------------------------------------------------------
# update_trailing_sl
# ---------------------------------------------------------------------------

class TestUpdateTrailingSl:
    def test_long_price_rises_sl_moves_up(self):
        pos = _position(side=Side.LONG, sl_price=90.0, trailing_sl=90.0)
        # candle high = 110, trail_distance = 10 → new_sl = 100; 100 > 90 → 100
        candle = _candle(high=110, low=95)
        new_sl = update_trailing_sl(pos, candle, Decimal("10"))
        assert new_sl == Decimal("100")

    def test_long_price_drops_sl_stays(self):
        pos = _position(side=Side.LONG, sl_price=90.0, trailing_sl=95.0)
        # candle high = 100, trail_distance = 10 → new_sl = 90; max(95, 90) = 95
        candle = _candle(high=100, low=95)
        new_sl = update_trailing_sl(pos, candle, Decimal("10"))
        assert new_sl == Decimal("95")

    def test_short_price_drops_sl_moves_down(self):
        pos = _position(side=Side.SHORT, sl_price=110.0, trailing_sl=110.0)
        # candle low = 90, trail_distance = 10 → new_sl = 100; min(110, 100) = 100
        candle = _candle(high=105, low=90)
        new_sl = update_trailing_sl(pos, candle, Decimal("10"))
        assert new_sl == Decimal("100")

    def test_short_price_rises_sl_stays(self):
        pos = _position(side=Side.SHORT, sl_price=110.0, trailing_sl=105.0)
        # candle low = 100, trail_distance = 10 → new_sl = 110; min(105, 110) = 105
        candle = _candle(high=115, low=100)
        new_sl = update_trailing_sl(pos, candle, Decimal("10"))
        assert new_sl == Decimal("105")


# ---------------------------------------------------------------------------
# compute_gross_pnl
# ---------------------------------------------------------------------------

class TestComputeGrossPnl:
    def test_long_win(self):
        pnl = compute_gross_pnl(Side.LONG, Decimal("100"), Decimal("120"), Decimal("1"))
        assert pnl == Decimal("20")

    def test_long_loss(self):
        pnl = compute_gross_pnl(Side.LONG, Decimal("100"), Decimal("90"), Decimal("1"))
        assert pnl == Decimal("-10")

    def test_short_win(self):
        pnl = compute_gross_pnl(Side.SHORT, Decimal("100"), Decimal("80"), Decimal("1"))
        assert pnl == Decimal("20")

    def test_short_loss(self):
        pnl = compute_gross_pnl(Side.SHORT, Decimal("100"), Decimal("110"), Decimal("1"))
        assert pnl == Decimal("-10")

    def test_pnl_scales_with_quantity(self):
        pnl1 = compute_gross_pnl(Side.LONG, Decimal("100"), Decimal("110"), Decimal("1"))
        pnl2 = compute_gross_pnl(Side.LONG, Decimal("100"), Decimal("110"), Decimal("2"))
        assert pnl2 == pnl1 * 2
