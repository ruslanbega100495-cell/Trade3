"""Unit tests for common/types.py — immutability, enum values, structure."""

import pytest
from datetime import datetime, timezone
from decimal import Decimal

from trading_engine.common.types import (
    Side,
    OrderType,
    OrderStatus,
    ExitReason,
    PositionSide,
    Candle,
    PriceRecord,
    OrderPlan,
)


UTC = timezone.utc


class TestEnums:
    def test_side_values(self):
        assert Side.BUY.value == "Buy"
        assert Side.SELL.value == "Sell"

    def test_exit_reason_unknown(self):
        assert ExitReason.UNKNOWN.value == "unknown"

    def test_order_type_str(self):
        assert str(OrderType.LIMIT) == "OrderType.LIMIT"


class TestCandle:
    def _make_candle(self):
        return Candle(
            symbol="BTCUSDT",
            timeframe="H1",
            open_time=datetime(2024, 1, 1, 0, 0, tzinfo=UTC),
            close_time=datetime(2024, 1, 1, 0, 59, 59, tzinfo=UTC),
            open=Decimal("42000"),
            high=Decimal("42500"),
            low=Decimal("41800"),
            close=Decimal("42200"),
            volume=Decimal("100"),
            turnover=Decimal("4220000"),
        )

    def test_candle_is_closed_by_default(self):
        c = self._make_candle()
        assert c.is_closed is True

    def test_candle_is_frozen(self):
        c = self._make_candle()
        with pytest.raises(Exception):
            c.symbol = "ETHUSDT"  # type: ignore


class TestPriceRecord:
    def test_four_fields_required(self):
        pr = PriceRecord(
            signal_price=Decimal("42000"),
            order_price=Decimal("42010"),
            fill_price=Decimal("42015"),
            avg_fill_price=Decimal("42012"),
        )
        assert pr.signal_price != pr.avg_fill_price

    def test_immutable(self):
        pr = PriceRecord(
            signal_price=Decimal("1"),
            order_price=Decimal("1"),
            fill_price=Decimal("1"),
            avg_fill_price=Decimal("1"),
        )
        with pytest.raises(Exception):
            pr.signal_price = Decimal("2")  # type: ignore


class TestOrderPlan:
    def test_fields(self):
        plan = OrderPlan(
            client_order_id="v3-123-abc",
            symbol="BTCUSDT",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            qty=Decimal("0.001"),
            price=Decimal("42000"),
            sl_price=Decimal("41000"),
            tp_price=Decimal("44000"),
            strategy_version="STRATEGY-HYP-A-v1",
            signal_price=Decimal("41990"),
        )
        assert plan.side == Side.BUY
        assert plan.order_type == OrderType.LIMIT
