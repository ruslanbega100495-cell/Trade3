"""Unit tests for exchange/models.py — immutability, OrderStatus transitions."""

import pytest
from decimal import Decimal
from datetime import datetime, timezone

from trading_engine.exchange.models import (
    OrderStatus,
    OrderDetail,
    InstrumentInfo,
    WalletBalance,
    Execution,
    FundingRate,
    KlineBar,
    ClosedPnlRecord,
    PositionInfo,
)

UTC = timezone.utc


class TestOrderStatus:
    def test_from_api_known_value(self):
        assert OrderStatus.from_api("Filled") == OrderStatus.FILLED

    def test_from_api_unknown_value_returns_unknown(self):
        assert OrderStatus.from_api("SomeNewStatus") == OrderStatus.UNKNOWN

    def test_terminal_statuses(self):
        assert OrderStatus.FILLED.is_terminal
        assert OrderStatus.CANCELLED.is_terminal
        assert OrderStatus.REJECTED.is_terminal
        assert OrderStatus.PARTIALLY_FILLED_CANCELLED.is_terminal

    def test_active_statuses(self):
        assert OrderStatus.NEW.is_active
        assert OrderStatus.PARTIALLY_FILLED.is_active

    def test_filled_not_active(self):
        assert not OrderStatus.FILLED.is_active

    def test_new_not_terminal(self):
        assert not OrderStatus.NEW.is_terminal


def _make_order_detail(
    status: OrderStatus = OrderStatus.NEW,
    qty: str = "0.5",
    cum_exec_qty: str = "0",
    avg_price: str | None = None,
) -> OrderDetail:
    now = datetime(2024, 1, 1, tzinfo=UTC)
    return OrderDetail(
        order_id="bybit-001",
        order_link_id="v3-123-abc",
        symbol="BTCUSDT",
        side="Buy",
        order_type="Limit",
        order_status=status,
        price=Decimal("42000"),
        qty=Decimal(qty),
        cum_exec_qty=Decimal(cum_exec_qty),
        cum_exec_value=Decimal("0"),
        cum_exec_fee=Decimal("0"),
        avg_price=Decimal(avg_price) if avg_price else None,
        leaves_qty=Decimal(qty) - Decimal(cum_exec_qty),
        created_time=now,
        updated_time=now,
        time_in_force="PostOnly",
        reduce_only=False,
    )


class TestOrderDetail:
    def test_is_fully_filled_true(self):
        order = _make_order_detail(status=OrderStatus.FILLED, qty="0.5", cum_exec_qty="0.5")
        assert order.is_fully_filled is True

    def test_is_fully_filled_false_for_partial(self):
        order = _make_order_detail(status=OrderStatus.PARTIALLY_FILLED, qty="0.5", cum_exec_qty="0.2")
        assert order.is_fully_filled is False

    def test_is_terminal_new_is_false(self):
        order = _make_order_detail(status=OrderStatus.NEW)
        assert not order.is_terminal

    def test_fill_fraction_zero_when_no_fills(self):
        order = _make_order_detail(qty="0.5", cum_exec_qty="0")
        assert order.fill_fraction == Decimal("0")

    def test_fill_fraction_partial(self):
        order = _make_order_detail(qty="1.0", cum_exec_qty="0.3")
        assert order.fill_fraction == Decimal("0.3")

    def test_fill_fraction_full(self):
        order = _make_order_detail(qty="1.0", cum_exec_qty="1.0")
        assert order.fill_fraction == Decimal("1")

    def test_immutable(self):
        order = _make_order_detail()
        with pytest.raises(Exception):
            order.symbol = "ETHUSDT"  # type: ignore


class TestWalletBalance:
    def test_fields(self):
        wb = WalletBalance(
            usdt_equity=Decimal("10000"),
            usdt_wallet_balance=Decimal("9800"),
            usdt_available=Decimal("8000"),
        )
        assert wb.usdt_equity == Decimal("10000")

    def test_immutable(self):
        wb = WalletBalance(
            usdt_equity=Decimal("0"),
            usdt_wallet_balance=Decimal("0"),
            usdt_available=Decimal("0"),
        )
        with pytest.raises(Exception):
            wb.usdt_equity = Decimal("100")  # type: ignore


class TestKlineBar:
    def test_is_closed_default(self):
        bar = KlineBar(
            symbol="BTCUSDT",
            timeframe="60",
            start_time_ms=1704067200000,
            open=Decimal("42000"),
            high=Decimal("42500"),
            low=Decimal("41800"),
            close=Decimal("42200"),
            volume=Decimal("100"),
            turnover=Decimal("4220000"),
        )
        assert bar.is_closed is True

    def test_can_mark_as_not_closed(self):
        bar = KlineBar(
            symbol="BTCUSDT",
            timeframe="60",
            start_time_ms=1704067200000,
            open=Decimal("42000"),
            high=Decimal("42100"),
            low=Decimal("41900"),
            close=Decimal("42050"),
            volume=Decimal("50"),
            turnover=Decimal("2102500"),
            is_closed=False,
        )
        assert bar.is_closed is False


class TestFundingRate:
    def test_fields(self):
        fr = FundingRate(
            symbol="BTCUSDT",
            funding_rate=Decimal("0.0001"),
            timestamp_ms=1704067200000,
        )
        assert fr.funding_rate == Decimal("0.0001")
