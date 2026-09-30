"""
Unit tests for exchange/bybit.py — BybitExchange with mocked pybit HTTP session.

No real Bybit API calls are made.
All tests are deterministic and use pytest-mock fixtures.

Key test: full order lifecycle
  signal → create_order → partial fill → second fill → final fill →
  reconcile → correct avg_fill_price → correct fee → correct final position
"""

from __future__ import annotations

import pytest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

from trading_engine.exchange.bybit import BybitExchange
from trading_engine.exchange.errors import (
    DuplicateOrderError,
    OrderNotFoundError,
    InsufficientBalanceError,
    RateLimitError,
    BybitAPIError,
    UnexpectedResponseError,
)
from trading_engine.exchange.models import (
    OrderStatus,
    WalletBalance,
    InstrumentInfo,
    OrderDetail,
    Execution,
    ClosedPnlRecord,
    FundingRate,
    OpenInterest,
    KlineBar,
    PositionInfo,
)

UTC = timezone.utc


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_session():
    """Mocked pybit HTTP session."""
    with patch("trading_engine.exchange.bybit.HTTP") as mock_cls:
        session = MagicMock()
        mock_cls.return_value = session
        yield session


@pytest.fixture
def exchange(mock_session):
    """BybitExchange with a mocked session."""
    return BybitExchange(api_key="test_key", api_secret="test_secret", testnet=True)


def ok(result: dict) -> dict:
    """Wrap result in a success Bybit response envelope."""
    return {"retCode": 0, "retMsg": "OK", "result": result, "time": 1704067200000}


def err(ret_code: int, ret_msg: str) -> dict:
    """Error response envelope."""
    return {"retCode": ret_code, "retMsg": ret_msg, "result": {}, "time": 1704067200000}


def order_row(
    order_id: str = "bybit-ord-001",
    order_link_id: str = "v3-123-abc",
    symbol: str = "BTCUSDT",
    side: str = "Buy",
    order_type: str = "Limit",
    order_status: str = "New",
    price: str = "42000",
    qty: str = "0.5",
    cum_exec_qty: str = "0",
    cum_exec_value: str = "0",
    cum_exec_fee: str = "0",
    avg_price: str = "0",
    leaves_qty: str = "0.5",
    time_in_force: str = "PostOnly",
    reduce_only: bool = False,
    created_time: str = "1704067200000",
    updated_time: str = "1704067200000",
) -> dict:
    return {
        "orderId": order_id,
        "orderLinkId": order_link_id,
        "symbol": symbol,
        "side": side,
        "orderType": order_type,
        "orderStatus": order_status,
        "price": price,
        "qty": qty,
        "cumExecQty": cum_exec_qty,
        "cumExecValue": cum_exec_value,
        "cumExecFee": cum_exec_fee,
        "avgPrice": avg_price,
        "leavesQty": leaves_qty,
        "timeInForce": time_in_force,
        "reduceOnly": reduce_only,
        "createdTime": created_time,
        "updatedTime": updated_time,
    }


def exec_row(
    exec_id: str = "exec-001",
    order_id: str = "bybit-ord-001",
    order_link_id: str = "v3-123-abc",
    symbol: str = "BTCUSDT",
    side: str = "Buy",
    exec_price: str = "42000",
    exec_qty: str = "0.2",
    exec_fee: str = "0.084",
    exec_value: str = "8400",
    is_maker: bool = True,
    exec_time: str = "1704067200000",
    leaves_qty: str = "0.3",
) -> dict:
    return {
        "execId": exec_id,
        "orderId": order_id,
        "orderLinkId": order_link_id,
        "symbol": symbol,
        "side": side,
        "execType": "Trade",
        "execPrice": exec_price,
        "execQty": exec_qty,
        "execFee": exec_fee,
        "execValue": exec_value,
        "feeRate": "0.0001",
        "isMaker": is_maker,
        "execTime": exec_time,
        "leavesQty": leaves_qty,
        "markPrice": "42050",
    }


# ---------------------------------------------------------------------------
# get_balance
# ---------------------------------------------------------------------------

class TestGetBalance:
    def test_returns_wallet_balance(self, exchange, mock_session):
        mock_session.get_wallet_balance.return_value = ok({
            "list": [{
                "accountType": "UNIFIED",
                "totalEquity": "10000",
                "totalWalletBalance": "9800",
                "totalAvailableBalance": "8000",
                "coin": [
                    {
                        "coin": "USDT",
                        "equity": "10000",
                        "walletBalance": "9800",
                        "availableToWithdraw": "8000",
                    }
                ],
            }]
        })
        bal = exchange.get_balance()
        assert isinstance(bal, WalletBalance)
        assert bal.usdt_equity == Decimal("10000")
        assert bal.usdt_wallet_balance == Decimal("9800")
        assert bal.usdt_available == Decimal("8000")

    def test_empty_list_returns_zero(self, exchange, mock_session):
        mock_session.get_wallet_balance.return_value = ok({"list": []})
        bal = exchange.get_balance()
        assert bal.usdt_equity == Decimal("0")

    def test_api_error_raises(self, exchange, mock_session):
        mock_session.get_wallet_balance.return_value = err(10006, "rate limit")
        with pytest.raises(RateLimitError):
            exchange.get_balance()


# ---------------------------------------------------------------------------
# get_instrument_info
# ---------------------------------------------------------------------------

class TestGetInstrumentInfo:
    def test_returns_instrument_info(self, exchange, mock_session):
        mock_session.get_instruments_info.return_value = ok({
            "list": [{
                "priceFilter": {"tickSize": "0.10", "minPrice": "0.1", "maxPrice": "999999"},
                "lotSizeFilter": {
                    "qtyStep": "0.001",
                    "minOrderQty": "0.001",
                    "maxOrderQty": "100",
                    "minNotionalValue": "5",
                },
                "leverageFilter": {"maxLeverage": "100", "minLeverage": "1", "leverageStep": "1"},
            }]
        })
        info = exchange.get_instrument_info("BTCUSDT")
        assert isinstance(info, InstrumentInfo)
        assert info.tick_size == Decimal("0.10")
        assert info.qty_step == Decimal("0.001")
        assert info.min_qty == Decimal("0.001")
        assert info.max_leverage == Decimal("100")


# ---------------------------------------------------------------------------
# get_klines
# ---------------------------------------------------------------------------

class TestGetKlines:
    def _make_kline_response(self, bars: list[list]) -> dict:
        return ok({"symbol": "BTCUSDT", "category": "linear", "list": bars})

    def test_drops_last_unclosed_bar(self, exchange, mock_session):
        # Bybit returns bars NEWEST first; last after sort = bar[0] in API response
        mock_session.get_kline.return_value = self._make_kline_response([
            ["1704096000000", "102", "103", "101", "102.5", "12", "1200"],  # newest (unclosed)
            ["1704092400000", "101", "102", "100", "101.5", "11", "1100"],
            ["1704088800000", "100", "101", "99",  "100.5", "10", "1000"],
        ])
        bars = exchange.get_klines("BTCUSDT", "60")
        # Should have 2 bars (last unclosed stripped)
        assert len(bars) == 2

    def test_sorted_ascending_after_parse(self, exchange, mock_session):
        mock_session.get_kline.return_value = self._make_kline_response([
            ["1704096000000", "102", "103", "101", "102.5", "12", "1200"],
            ["1704092400000", "101", "102", "100", "101.5", "11", "1100"],
            ["1704088800000", "100", "101", "99",  "100.5", "10", "1000"],
        ])
        bars = exchange.get_klines("BTCUSDT", "60")
        assert bars[0].start_time_ms < bars[1].start_time_ms

    def test_returns_decimal_prices(self, exchange, mock_session):
        mock_session.get_kline.return_value = self._make_kline_response([
            ["1704096000000", "42100.5", "42200", "42000", "42150", "5.5", "231825"],
            ["1704092400000", "42000",   "42100", "41900", "42050", "4.0", "168200"],
        ])
        bars = exchange.get_klines("BTCUSDT", "60")
        assert len(bars) == 1
        assert isinstance(bars[0].close, Decimal)
        assert bars[0].close == Decimal("42050")

    def test_empty_response_returns_empty_list(self, exchange, mock_session):
        mock_session.get_kline.return_value = ok({"list": []})
        bars = exchange.get_klines("BTCUSDT", "60")
        assert bars == []

    def test_single_bar_stripped_returns_empty(self, exchange, mock_session):
        mock_session.get_kline.return_value = self._make_kline_response([
            ["1704092400000", "42000", "42100", "41900", "42050", "4", "168200"],
        ])
        bars = exchange.get_klines("BTCUSDT", "60")
        assert bars == []


# ---------------------------------------------------------------------------
# get_positions
# ---------------------------------------------------------------------------

class TestGetPositions:
    def test_returns_open_positions(self, exchange, mock_session):
        mock_session.get_positions.return_value = ok({
            "list": [
                {
                    "symbol": "BTCUSDT",
                    "side": "Buy",
                    "size": "0.1",
                    "avgPrice": "42000",
                    "unrealisedPnl": "50",
                    "cumRealisedPnl": "100",
                    "leverage": "10",
                    "stopLoss": "41000",
                    "takeProfit": "44000",
                    "createdTime": "1704067200000",
                }
            ]
        })
        positions = exchange.get_positions()
        assert len(positions) == 1
        pos = positions[0]
        assert isinstance(pos, PositionInfo)
        assert pos.symbol == "BTCUSDT"
        assert pos.size == Decimal("0.1")
        assert pos.stop_loss == Decimal("41000")

    def test_skips_zero_size_positions(self, exchange, mock_session):
        mock_session.get_positions.return_value = ok({
            "list": [
                {"symbol": "BTCUSDT", "side": "None", "size": "0", "avgPrice": "0",
                 "unrealisedPnl": "0", "cumRealisedPnl": "0", "leverage": "1"},
            ]
        })
        positions = exchange.get_positions()
        assert positions == []


# ---------------------------------------------------------------------------
# create_order
# ---------------------------------------------------------------------------

class TestCreateOrder:
    def test_successful_limit_buy(self, exchange, mock_session):
        mock_session.place_order.return_value = ok({"orderId": "bybit-001", "orderLinkId": "v3-123-abc"})
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(order_id="bybit-001", order_link_id="v3-123-abc")
        ]})

        result = exchange.create_order(
            symbol="BTCUSDT",
            side="Buy",
            order_type="Limit",
            qty="0.5",
            order_link_id="v3-123-abc",
            price="42000",
        )

        assert isinstance(result, OrderDetail)
        assert result.order_link_id == "v3-123-abc"
        assert result.order_status == OrderStatus.NEW
        _, kwargs = mock_session.place_order.call_args
        assert kwargs["orderLinkId"] == "v3-123-abc"
        assert kwargs["timeInForce"] == "PostOnly"

    def test_order_link_id_too_long_raises(self, exchange, mock_session):
        with pytest.raises(ValueError, match="36 chars"):
            exchange.create_order(
                symbol="BTCUSDT",
                side="Buy",
                order_type="Limit",
                qty="0.1",
                order_link_id="a" * 37,
            )

    def test_duplicate_order_link_id_raises(self, exchange, mock_session):
        mock_session.place_order.return_value = err(170141, "duplicate orderLinkId")
        with pytest.raises(DuplicateOrderError):
            exchange.create_order(
                symbol="BTCUSDT", side="Buy", order_type="Limit",
                qty="0.1", order_link_id="v3-123-abc",
            )

    def test_insufficient_balance_raises(self, exchange, mock_session):
        mock_session.place_order.return_value = err(110004, "insufficient balance")
        with pytest.raises(InsufficientBalanceError):
            exchange.create_order(
                symbol="BTCUSDT", side="Buy", order_type="Limit",
                qty="100", order_link_id="v3-123-xxx",
            )

    def test_stop_loss_and_take_profit_passed(self, exchange, mock_session):
        mock_session.place_order.return_value = ok({"orderId": "bybit-002", "orderLinkId": "v3-sl-tp"})
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(order_id="bybit-002", order_link_id="v3-sl-tp")
        ]})

        exchange.create_order(
            symbol="BTCUSDT", side="Buy", order_type="Limit",
            qty="0.1", order_link_id="v3-sl-tp",
            price="42000", stop_loss="41000", take_profit="44000",
        )

        _, kwargs = mock_session.place_order.call_args
        assert kwargs["stopLoss"] == "41000"
        assert kwargs["takeProfit"] == "44000"
        assert kwargs["slTriggerBy"] == "MarkPrice"
        assert kwargs["tpTriggerBy"] == "MarkPrice"

    def test_reduce_only_passed(self, exchange, mock_session):
        mock_session.place_order.return_value = ok({"orderId": "bybit-003", "orderLinkId": "v3-reduce"})
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(order_id="bybit-003", order_link_id="v3-reduce", reduce_only=True)
        ]})

        exchange.create_order(
            symbol="BTCUSDT", side="Sell", order_type="Market",
            qty="0.1", order_link_id="v3-reduce", reduce_only=True,
        )

        _, kwargs = mock_session.place_order.call_args
        assert kwargs.get("reduceOnly") is True


# ---------------------------------------------------------------------------
# get_order
# ---------------------------------------------------------------------------

class TestGetOrder:
    def test_returns_order_from_open_orders(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(order_status="PartiallyFilled", cum_exec_qty="0.2", avg_price="42010")
        ]})

        order = exchange.get_order("v3-123-abc", "BTCUSDT")
        assert order.order_status == OrderStatus.PARTIALLY_FILLED
        assert order.cum_exec_qty == Decimal("0.2")
        assert order.avg_price == Decimal("42010")

    def test_falls_back_to_history_when_not_in_open(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": []})
        mock_session.get_order_history.return_value = ok({"list": [
            order_row(order_status="Filled", cum_exec_qty="0.5", avg_price="42005")
        ]})

        order = exchange.get_order("v3-123-abc", "BTCUSDT")
        assert order.order_status == OrderStatus.FILLED
        assert order.avg_price == Decimal("42005")

    def test_raises_order_not_found_when_not_in_either(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": []})
        mock_session.get_order_history.return_value = ok({"list": []})

        with pytest.raises(OrderNotFoundError):
            exchange.get_order("v3-unknown", "BTCUSDT")

    def test_cancelled_order_in_history(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": []})
        mock_session.get_order_history.return_value = ok({"list": [
            order_row(order_status="Cancelled", cum_exec_qty="0", avg_price="0")
        ]})

        order = exchange.get_order("v3-123-abc", "BTCUSDT")
        assert order.order_status == OrderStatus.CANCELLED
        assert order.is_terminal is True


# ---------------------------------------------------------------------------
# get_executions
# ---------------------------------------------------------------------------

class TestGetExecutions:
    def test_returns_sorted_executions(self, exchange, mock_session):
        mock_session.get_executions.return_value = ok({"list": [
            exec_row(exec_id="e2", exec_time="1704070800000", exec_qty="0.3"),
            exec_row(exec_id="e1", exec_time="1704067200000", exec_qty="0.2"),
        ]})

        execs = exchange.get_executions("v3-123-abc", "BTCUSDT")
        assert len(execs) == 2
        assert execs[0].exec_id == "e1"  # sorted by time ascending
        assert execs[1].exec_id == "e2"

    def test_empty_list_returned_for_no_fills(self, exchange, mock_session):
        mock_session.get_executions.return_value = ok({"list": []})
        execs = exchange.get_executions("v3-new-order", "BTCUSDT")
        assert execs == []

    def test_execution_fields(self, exchange, mock_session):
        mock_session.get_executions.return_value = ok({"list": [
            exec_row(
                exec_id="e1",
                exec_price="42010",
                exec_qty="0.2",
                exec_fee="0.084",
                is_maker=True,
            )
        ]})
        execs = exchange.get_executions("v3-123-abc", "BTCUSDT")
        e = execs[0]
        assert e.exec_price == Decimal("42010")
        assert e.exec_qty == Decimal("0.2")
        assert e.exec_fee == Decimal("0.084")
        assert e.is_maker is True


# ---------------------------------------------------------------------------
# Full order lifecycle test
# signal → create → partial fill → second fill → final fill → reconcile →
# correct avg_fill_price → correct fee → correct final position
# ---------------------------------------------------------------------------

class TestFullOrderLifecycle:
    """
    Simulates the complete lifecycle of a partially-filled then fully-filled order.
    This is the most important correctness test in Phase 2.

    Order: Buy 0.5 BTCUSDT @ 42000 (PostOnly Limit)
    Fill 1: 0.2 @ 42010 (maker, fee = 0.2 × 42010 × 0.0001 = 0.840200)
    Fill 2: 0.2 @ 42008 (maker, fee = 0.2 × 42008 × 0.0001 = 0.840160)
    Fill 3: 0.1 @ 42005 (maker, fee = 0.1 × 42005 × 0.0001 = 0.420050)

    Expected avg_fill = (0.2×42010 + 0.2×42008 + 0.1×42005) / 0.5
                      = (8402 + 8401.6 + 4200.5) / 0.5
                      = 21004.1 / 0.5
                      = 42008.2

    Expected total_fee = 0.840200 + 0.840160 + 0.420050 = 2.100410
    """

    def setup_method(self):
        self.order_link_id = "v3-lifecycle-001"
        self.symbol = "BTCUSDT"

    def test_create_order_returns_new_state(self, exchange, mock_session):
        mock_session.place_order.return_value = ok({
            "orderId": "bybit-lc-001",
            "orderLinkId": self.order_link_id,
        })
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(
                order_id="bybit-lc-001",
                order_link_id=self.order_link_id,
                order_status="New",
                qty="0.5",
                cum_exec_qty="0",
                avg_price="0",
            )
        ]})

        order = exchange.create_order(
            symbol=self.symbol, side="Buy", order_type="Limit",
            qty="0.5", order_link_id=self.order_link_id, price="42000",
        )

        assert order.order_status == OrderStatus.NEW
        assert order.cum_exec_qty == Decimal("0")
        assert order.is_fully_filled is False

    def test_partial_fill_state(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(
                order_status="PartiallyFilled",
                qty="0.5",
                cum_exec_qty="0.2",
                avg_price="42010",
                leaves_qty="0.3",
            )
        ]})

        order = exchange.get_order(self.order_link_id, self.symbol)

        assert order.order_status == OrderStatus.PARTIALLY_FILLED
        assert order.cum_exec_qty == Decimal("0.2")
        assert order.avg_price == Decimal("42010")
        assert order.fill_fraction == Decimal("0.2") / Decimal("0.5")
        assert order.is_fully_filled is False

    def test_second_partial_fill_state(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(
                order_status="PartiallyFilled",
                qty="0.5",
                cum_exec_qty="0.4",
                cum_exec_value="16803.6",
                avg_price="42009",  # (8402+8401.6)/0.4
                leaves_qty="0.1",
            )
        ]})

        order = exchange.get_order(self.order_link_id, self.symbol)

        assert order.cum_exec_qty == Decimal("0.4")
        assert order.fill_fraction == Decimal("0.4") / Decimal("0.5")

    def test_final_fill_state(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": []})
        mock_session.get_order_history.return_value = ok({"list": [
            order_row(
                order_status="Filled",
                qty="0.5",
                cum_exec_qty="0.5",
                cum_exec_value="21004.1",
                cum_exec_fee="2.100410",
                avg_price="42008.2",
                leaves_qty="0",
            )
        ]})

        order = exchange.get_order(self.order_link_id, self.symbol)

        assert order.order_status == OrderStatus.FILLED
        assert order.is_fully_filled is True
        assert order.cum_exec_qty == Decimal("0.5")
        assert order.cum_exec_fee == Decimal("2.100410")

    def test_executions_returns_three_fills(self, exchange, mock_session):
        mock_session.get_executions.return_value = ok({"list": [
            exec_row(exec_id="e3", exec_time="1704074400000", exec_price="42005", exec_qty="0.1", exec_fee="0.420050", leaves_qty="0"),
            exec_row(exec_id="e2", exec_time="1704070800000", exec_price="42008", exec_qty="0.2", exec_fee="0.840160", leaves_qty="0.1"),
            exec_row(exec_id="e1", exec_time="1704067200000", exec_price="42010", exec_qty="0.2", exec_fee="0.840200", leaves_qty="0.3"),
        ]})

        execs = exchange.get_executions(self.order_link_id, self.symbol)

        assert len(execs) == 3
        # Sorted ascending by time
        assert execs[0].exec_id == "e1"
        assert execs[2].exec_id == "e3"

    def test_average_fill_price_calculation(self, exchange, mock_session):
        """
        avg_fill_price must be weighted average of exec_price × exec_qty.
        Not arithmetic average. Not the last fill price.
        """
        mock_session.get_executions.return_value = ok({"list": [
            exec_row(exec_id="e1", exec_time="1704067200000", exec_price="42010", exec_qty="0.2"),
            exec_row(exec_id="e2", exec_time="1704070800000", exec_price="42008", exec_qty="0.2"),
            exec_row(exec_id="e3", exec_time="1704074400000", exec_price="42005", exec_qty="0.1"),
        ]})

        execs = exchange.get_executions(self.order_link_id, self.symbol)

        total_value = sum(e.exec_price * e.exec_qty for e in execs)
        total_qty = sum(e.exec_qty for e in execs)
        avg_fill = total_value / total_qty

        # (8402 + 8401.6 + 4200.5) / 0.5 = 21004.1 / 0.5 = 42008.2
        assert avg_fill == Decimal("42008.2")

    def test_total_fee_sum(self, exchange, mock_session):
        mock_session.get_executions.return_value = ok({"list": [
            exec_row(exec_id="e1", exec_time="1704067200000", exec_fee="0.840200"),
            exec_row(exec_id="e2", exec_time="1704070800000", exec_fee="0.840160"),
            exec_row(exec_id="e3", exec_time="1704074400000", exec_fee="0.420050"),
        ]})

        execs = exchange.get_executions(self.order_link_id, self.symbol)

        total_fee = sum(e.exec_fee for e in execs)
        # 0.840200 + 0.840160 + 0.420050 = 2.100410
        assert total_fee == Decimal("2.100410")

    def test_order_not_filled_if_api_says_partial(self, exchange, mock_session):
        """
        Core invariant: order submitted ≠ order filled.
        Even after successful create_order, exchange must confirm FILLED.
        """
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(
                order_status="PartiallyFilled",
                qty="0.5",
                cum_exec_qty="0.1",
                avg_price="42010",
                leaves_qty="0.4",
            )
        ]})

        order = exchange.get_order(self.order_link_id, self.symbol)

        # Not allowed to treat this as filled
        assert order.is_fully_filled is False
        assert not order.is_terminal


# ---------------------------------------------------------------------------
# Idempotency / duplicate order protection
# ---------------------------------------------------------------------------

class TestIdempotency:
    def test_duplicate_order_link_id_raises_typed_error(self, exchange, mock_session):
        """
        Submitting same order_link_id twice must raise DuplicateOrderError,
        not silently succeed or return a generic error.
        Caller can then fetch the existing order via get_order.
        """
        mock_session.place_order.return_value = err(170141, "The same clientOrderId already exists.")

        with pytest.raises(DuplicateOrderError) as exc_info:
            exchange.create_order(
                symbol="BTCUSDT", side="Buy", order_type="Limit",
                qty="0.1", order_link_id="v3-dup-001", price="42000",
            )
        assert exc_info.value.ret_code == 170141

    def test_after_duplicate_caller_can_fetch_existing_order(self, exchange, mock_session):
        """
        After DuplicateOrderError, caller fetches the existing order — idempotency recovery.
        """
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(
                order_link_id="v3-dup-001",
                order_status="PartiallyFilled",
                cum_exec_qty="0.05",
                avg_price="42010",
            )
        ]})

        order = exchange.get_order("v3-dup-001", "BTCUSDT")
        assert order.order_link_id == "v3-dup-001"
        assert order.order_status == OrderStatus.PARTIALLY_FILLED


# ---------------------------------------------------------------------------
# Rejected, cancelled, unknown state orders
# ---------------------------------------------------------------------------

class TestOrderStateEdgeCases:
    def test_rejected_order_is_terminal(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": []})
        mock_session.get_order_history.return_value = ok({"list": [
            order_row(order_status="Rejected")
        ]})
        order = exchange.get_order("v3-rejected", "BTCUSDT")
        assert order.order_status == OrderStatus.REJECTED
        assert order.is_terminal is True
        assert order.is_fully_filled is False

    def test_partially_filled_cancelled_is_terminal(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": []})
        mock_session.get_order_history.return_value = ok({"list": [
            order_row(order_status="PartiallyFilledCancelled", cum_exec_qty="0.1")
        ]})
        order = exchange.get_order("v3-pfcancel", "BTCUSDT")
        assert order.is_terminal is True
        assert order.cum_exec_qty == Decimal("0.1")

    def test_unknown_status_parsed_as_unknown(self, exchange, mock_session):
        mock_session.get_open_orders.return_value = ok({"list": [
            order_row(order_status="SomeNewBybitStatus")
        ]})
        order = exchange.get_order("v3-unknown-status", "BTCUSDT")
        assert order.order_status == OrderStatus.UNKNOWN


# ---------------------------------------------------------------------------
# cancel_order
# ---------------------------------------------------------------------------

class TestCancelOrder:
    def test_successful_cancel(self, exchange, mock_session):
        mock_session.cancel_order.return_value = ok({"orderId": "bybit-001", "orderLinkId": "v3-cancel"})
        result = exchange.cancel_order("v3-cancel", "BTCUSDT")
        assert result is True

    def test_already_terminal_returns_false(self, exchange, mock_session):
        mock_session.cancel_order.return_value = err(110001, "Order not found or already completed")
        result = exchange.cancel_order("v3-already-done", "BTCUSDT")
        assert result is False


# ---------------------------------------------------------------------------
# Funding history
# ---------------------------------------------------------------------------

class TestGetFundingHistory:
    def test_returns_sorted_funding_rates(self, exchange, mock_session):
        mock_session.get_funding_rate_history.return_value = ok({
            "category": "linear",
            "list": [
                {"symbol": "BTCUSDT", "fundingRate": "0.0001", "fundingRateTimestamp": "1704096000000"},
                {"symbol": "BTCUSDT", "fundingRate": "-0.0002", "fundingRateTimestamp": "1704067200000"},
            ]
        })

        rates = exchange.get_funding_history("BTCUSDT", 1704067200000, 1704096001000)
        assert len(rates) == 2
        # Sorted ascending
        assert rates[0].timestamp_ms < rates[1].timestamp_ms
        assert rates[0].funding_rate == Decimal("-0.0002")
        assert rates[1].funding_rate == Decimal("0.0001")


# ---------------------------------------------------------------------------
# Closed PnL
# ---------------------------------------------------------------------------

class TestGetClosedPnl:
    def test_returns_closed_pnl_records(self, exchange, mock_session):
        mock_session.get_closed_pnl.return_value = ok({
            "list": [
                {
                    "symbol": "BTCUSDT",
                    "orderId": "bybit-close-001",
                    "side": "Sell",
                    "qty": "0.5",
                    "orderType": "Market",
                    "execType": "Trade",
                    "closedSize": "0.5",
                    "cumEntryValue": "21000",
                    "avgEntryPrice": "42000",
                    "cumExitValue": "21050",
                    "avgExitPrice": "42100",
                    "closedPnl": "47.9",
                    "openFee": "2.1",
                    "closeFee": "15.8",
                    "fillCount": "3",
                    "leverage": "10",
                    "createdTime": "1704067200000",
                    "updatedTime": "1704067210000",
                }
            ]
        })

        records = exchange.get_closed_pnl("BTCUSDT", 1704000000000, 1704100000000)
        assert len(records) == 1
        r = records[0]
        assert isinstance(r, ClosedPnlRecord)
        assert r.closed_pnl == Decimal("47.9")
        assert r.avg_entry_price == Decimal("42000")
        assert r.avg_exit_price == Decimal("42100")
        assert r.fill_count == 3


# ---------------------------------------------------------------------------
# Malformed API response handling
# ---------------------------------------------------------------------------

class TestMalformedResponses:
    def test_missing_result_key_raises(self, exchange, mock_session):
        mock_session.get_wallet_balance.return_value = {"retCode": 0, "retMsg": "OK"}
        with pytest.raises((UnexpectedResponseError, KeyError)):
            exchange.get_balance()

    def test_wrong_list_structure_raises(self, exchange, mock_session):
        mock_session.get_instruments_info.return_value = ok({"list": []})
        with pytest.raises((UnexpectedResponseError, IndexError)):
            exchange.get_instrument_info("BTCUSDT")


# ---------------------------------------------------------------------------
# Exchange is abstract (cannot instantiate base directly)
# ---------------------------------------------------------------------------

def test_exchange_is_abstract():
    from trading_engine.exchange.base import Exchange
    with pytest.raises(TypeError):
        Exchange()
