"""
STEP 2.1 — Hardening tests for BybitExchange.

Covers:
  - Race condition: create_order → get_order not visible yet → poll → fill → terminal state
  - Pagination: get_executions with nextPageCursor
  - Pagination: get_closed_pnl with nextPageCursor
  - 3 partial fills → weighted avg_fill_price + cumulative fee
  - Cancelled after partial fill (PartiallyFilledCancelled)
  - UNKNOWN status never auto-converts to FILLED or CANCELLED
  - demo=True constructor param
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from trading_engine.exchange.bybit import BybitExchange
from trading_engine.exchange.errors import OrderNotFoundError
from trading_engine.exchange.models import OrderStatus


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_exchange(testnet: bool = True, demo: bool = False) -> BybitExchange:
    with patch("trading_engine.exchange.bybit.HTTP") as mock_http_cls:
        mock_http_cls.return_value = MagicMock()
        exc = BybitExchange(
            api_key="test_key",
            api_secret="test_secret",
            testnet=testnet,
            demo=demo,
        )
        exc._session = mock_http_cls.return_value
        return exc


def _ts_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


_NOW_MS = _ts_ms(datetime(2024, 10, 1, 12, 0, 0, tzinfo=timezone.utc))


def _order_row(
    order_link_id: str = "v3-test-001",
    status: str = "Filled",
    qty: str = "1.0",
    cum_exec_qty: str = "1.0",
    cum_exec_value: str = "65000.0",
    cum_exec_fee: str = "19.5",
    avg_price: str = "65000.0",
    leaves_qty: str = "0.0",
) -> dict:
    return {
        "orderId": "bybit-sys-001",
        "orderLinkId": order_link_id,
        "symbol": "BTCUSDT",
        "side": "Buy",
        "orderType": "Limit",
        "orderStatus": status,
        "price": "65000",
        "qty": qty,
        "cumExecQty": cum_exec_qty,
        "cumExecValue": cum_exec_value,
        "cumExecFee": cum_exec_fee,
        "avgPrice": avg_price,
        "leavesQty": leaves_qty,
        "createdTime": str(_NOW_MS),
        "updatedTime": str(_NOW_MS),
        "timeInForce": "PostOnly",
        "reduceOnly": False,
    }


def _ok_resp(result: dict) -> dict:
    return {"retCode": 0, "retMsg": "OK", "result": result}


def _exec_row(
    exec_id: str,
    exec_price: str,
    exec_qty: str,
    exec_fee: str,
    leaves_qty: str = "0.0",
) -> dict:
    return {
        "execId": exec_id,
        "orderId": "bybit-sys-001",
        "orderLinkId": "v3-test-001",
        "symbol": "BTCUSDT",
        "side": "Buy",
        "execType": "Trade",
        "execPrice": exec_price,
        "execQty": exec_qty,
        "execFee": exec_fee,
        "execValue": str(Decimal(exec_price) * Decimal(exec_qty)),
        "feeRate": "0.0003",
        "isMaker": True,
        "execTime": str(_NOW_MS + 1000),
        "leavesQty": leaves_qty,
        "markPrice": exec_price,
    }


# ---------------------------------------------------------------------------
# Constructor: demo param
# ---------------------------------------------------------------------------

class TestConstructorDemoParam:
    def test_demo_false_default(self):
        with patch("trading_engine.exchange.bybit.HTTP") as mock_http:
            BybitExchange("k", "s", testnet=True)
            call_kwargs = mock_http.call_args.kwargs
            assert call_kwargs["demo"] is False

    def test_demo_true_passed(self):
        with patch("trading_engine.exchange.bybit.HTTP") as mock_http:
            BybitExchange("k", "s", testnet=True, demo=True)
            call_kwargs = mock_http.call_args.kwargs
            assert call_kwargs["demo"] is True

    def test_testnet_true_passed(self):
        with patch("trading_engine.exchange.bybit.HTTP") as mock_http:
            BybitExchange("k", "s", testnet=True, demo=False)
            call_kwargs = mock_http.call_args.kwargs
            assert call_kwargs["testnet"] is True

    def test_testnet_false_passed(self):
        with patch("trading_engine.exchange.bybit.HTTP") as mock_http:
            BybitExchange("k", "s", testnet=False, demo=False)
            call_kwargs = mock_http.call_args.kwargs
            assert call_kwargs["testnet"] is False


# ---------------------------------------------------------------------------
# poll_order: race condition
# ---------------------------------------------------------------------------

class TestPollOrderRaceCondition:
    def test_order_not_visible_then_appears_filled(self):
        """
        First 2 calls: order not found (race condition after create_order).
        3rd call: order found, status=Filled (terminal).
        poll_order must return the filled OrderDetail.
        """
        exc = _make_exchange()

        not_found_open = _ok_resp({"list": [], "nextPageCursor": ""})
        not_found_hist = _ok_resp({"list": [], "nextPageCursor": ""})
        filled_open = _ok_resp({"list": [_order_row(status="Filled")], "nextPageCursor": ""})

        # Each get_order call makes 2 session calls (open_orders + history if not found)
        # Attempt 1: both empty → OrderNotFoundError
        # Attempt 2: open_orders has filled order → return terminal
        exc._session.get_open_orders.side_effect = [
            not_found_open,
            filled_open,
        ]
        exc._session.get_order_history.side_effect = [
            not_found_hist,
        ]

        with patch("time.sleep"):
            order = exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=5, delay_seconds=0.0)

        assert order.order_status == OrderStatus.FILLED
        assert order.is_terminal

    def test_order_visible_active_then_terminal(self):
        """
        Order found immediately, but status=New (active).
        Second poll: status=Filled.
        """
        exc = _make_exchange()

        active_resp = _ok_resp({"list": [_order_row(status="New", cum_exec_qty="0.0", avg_price="")], "nextPageCursor": ""})
        filled_resp = _ok_resp({"list": [_order_row(status="Filled")], "nextPageCursor": ""})

        exc._session.get_open_orders.side_effect = [active_resp, filled_resp]

        with patch("time.sleep"):
            order = exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=5, delay_seconds=0.0)

        assert order.order_status == OrderStatus.FILLED

    def test_never_found_raises_order_not_found(self):
        """If all attempts return empty, OrderNotFoundError is raised."""
        exc = _make_exchange()
        empty = _ok_resp({"list": [], "nextPageCursor": ""})
        exc._session.get_open_orders.return_value = empty
        exc._session.get_order_history.return_value = empty

        with patch("time.sleep"):
            with pytest.raises(OrderNotFoundError):
                exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=3, delay_seconds=0.0)

    def test_never_terminal_raises_order_not_found(self):
        """If order stays active for all attempts, raise OrderNotFoundError."""
        exc = _make_exchange()
        active = _ok_resp({"list": [_order_row(status="New", cum_exec_qty="0", avg_price="")], "nextPageCursor": ""})
        exc._session.get_open_orders.return_value = active

        with patch("time.sleep"):
            with pytest.raises(OrderNotFoundError):
                exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=3, delay_seconds=0.0)

    def test_sleep_called_between_attempts(self):
        """Ensure delay_seconds is respected (time.sleep called)."""
        exc = _make_exchange()
        not_found = _ok_resp({"list": [], "nextPageCursor": ""})
        filled = _ok_resp({"list": [_order_row(status="Filled")], "nextPageCursor": ""})

        exc._session.get_open_orders.side_effect = [not_found, filled]
        exc._session.get_order_history.side_effect = [not_found]

        with patch("time.sleep") as mock_sleep:
            exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=5, delay_seconds=0.7)
            # First attempt: no sleep. Second attempt: sleep(0.7).
            mock_sleep.assert_called_once_with(0.7)


# ---------------------------------------------------------------------------
# poll_order: lifecycle integration
# ---------------------------------------------------------------------------

class TestPollOrderLifecycle:
    def test_create_ack_poll_executions_reconcile_final(self):
        """
        Full lifecycle: CREATE → ACK (minimal) → POLL (terminal) → EXECUTIONS → RECONCILE.
        Three fill stages: partial → partial → fully filled.
        Final avg_fill_price matches weighted average.
        """
        exc = _make_exchange()

        # create_order returns ack (orderId only)
        exc._session.place_order.return_value = _ok_resp({"orderId": "bybit-sys-001", "orderLinkId": "v3-test-001"})
        # get_order after create_order: finds it in open orders
        exc._session.get_open_orders.side_effect = [
            _ok_resp({"list": [_order_row(status="New", cum_exec_qty="0", avg_price="")], "nextPageCursor": ""}),
        ]
        exc._session.get_order_history.return_value = _ok_resp({"list": [], "nextPageCursor": ""})

        ack = exc.create_order("BTCUSDT", "Buy", "Limit", "1.0", "v3-test-001", price="65000")
        assert ack.order_status == OrderStatus.NEW

        # POLL: first attempt → PartiallyFilled, second → Filled
        exc._session.get_open_orders.side_effect = [
            _ok_resp({"list": [_order_row(status="PartiallyFilled", cum_exec_qty="0.5", avg_price="65000", leaves_qty="0.5")], "nextPageCursor": ""}),
            _ok_resp({"list": [_order_row(status="Filled")], "nextPageCursor": ""}),
        ]
        with patch("time.sleep"):
            terminal = exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=5, delay_seconds=0.0)
        assert terminal.order_status == OrderStatus.FILLED

        # EXECUTIONS — two fills: 0.5 @ 65000 + 0.5 @ 65100
        exc._session.get_executions.return_value = _ok_resp({
            "list": [
                _exec_row("e1", "65000", "0.5", "9.75", leaves_qty="0.5"),
                _exec_row("e2", "65100", "0.5", "9.765", leaves_qty="0.0"),
            ],
            "nextPageCursor": "",
        })
        fills = exc.get_executions("v3-test-001", "BTCUSDT")
        assert len(fills) == 2

        # RECONCILE: compute weighted avg_fill_price
        total_qty = sum(f.exec_qty for f in fills)
        total_value = sum(f.exec_value for f in fills)
        avg_fill = total_value / total_qty
        # 0.5*65000 + 0.5*65100 = 32500 + 32550 = 65050
        assert avg_fill == Decimal("65050")

        # cumulative fee
        total_fee = sum(f.exec_fee for f in fills)
        assert total_fee == Decimal("9.75") + Decimal("9.765")


# ---------------------------------------------------------------------------
# Three partial fills
# ---------------------------------------------------------------------------

class TestThreePartialFills:
    def test_three_fills_weighted_avg(self):
        """3 fills at different prices → correct weighted average."""
        exc = _make_exchange()
        # qty=3.0, fills: 1@100, 1@200, 1@300 → avg=200
        exc._session.get_executions.return_value = _ok_resp({
            "list": [
                _exec_row("e1", "100", "1.0", "0.03"),
                _exec_row("e2", "200", "1.0", "0.06"),
                _exec_row("e3", "300", "1.0", "0.09"),
            ],
            "nextPageCursor": "",
        })
        fills = exc.get_executions("v3-test-001", "BTCUSDT")
        assert len(fills) == 3

        total_qty = sum(f.exec_qty for f in fills)
        total_value = sum(f.exec_value for f in fills)
        avg = total_value / total_qty
        assert avg == Decimal("200")

    def test_three_fills_cumulative_fee(self):
        exc = _make_exchange()
        exc._session.get_executions.return_value = _ok_resp({
            "list": [
                _exec_row("e1", "100", "1.0", "0.03"),
                _exec_row("e2", "200", "1.0", "0.06"),
                _exec_row("e3", "300", "1.0", "0.09"),
            ],
            "nextPageCursor": "",
        })
        fills = exc.get_executions("v3-test-001", "BTCUSDT")
        total_fee = sum(f.exec_fee for f in fills)
        assert total_fee == Decimal("0.18")

    def test_fills_sorted_ascending_by_exec_time(self):
        """get_executions must sort by exec_time ascending."""
        exc = _make_exchange()
        # Return in reverse order of exec_time
        r1 = _exec_row("e3", "300", "1.0", "0.09")
        r2 = _exec_row("e2", "200", "1.0", "0.06")
        r3 = _exec_row("e1", "100", "1.0", "0.03")
        r1["execTime"] = str(_NOW_MS + 3000)
        r2["execTime"] = str(_NOW_MS + 2000)
        r3["execTime"] = str(_NOW_MS + 1000)
        exc._session.get_executions.return_value = _ok_resp({
            "list": [r1, r2, r3],
            "nextPageCursor": "",
        })
        fills = exc.get_executions("v3-test-001", "BTCUSDT")
        times = [f.exec_time for f in fills]
        assert times == sorted(times)


# ---------------------------------------------------------------------------
# Cancelled after partial fill
# ---------------------------------------------------------------------------

class TestCancelledAfterPartialFill:
    def test_partially_filled_cancelled_status(self):
        """PartiallyFilledCancelled is terminal and is_fully_filled=False."""
        exc = _make_exchange()
        exc._session.get_open_orders.return_value = _ok_resp({"list": [], "nextPageCursor": ""})
        exc._session.get_order_history.return_value = _ok_resp({
            "list": [_order_row(
                status="PartiallyFilledCancelled",
                cum_exec_qty="0.4",
                avg_price="65000",
                leaves_qty="0.6",
            )],
            "nextPageCursor": "",
        })
        order = exc.get_order("v3-test-001", "BTCUSDT")
        assert order.order_status == OrderStatus.PARTIALLY_FILLED_CANCELLED
        assert order.is_terminal
        assert not order.is_fully_filled
        assert order.cum_exec_qty == Decimal("0.4")
        assert order.leaves_qty == Decimal("0.6")

    def test_poll_stops_at_partially_filled_cancelled(self):
        """poll_order must return on PartiallyFilledCancelled (it is terminal)."""
        exc = _make_exchange()
        exc._session.get_open_orders.side_effect = [
            _ok_resp({"list": [_order_row(
                status="PartiallyFilledCancelled",
                cum_exec_qty="0.4",
                avg_price="65000",
                leaves_qty="0.6",
            )], "nextPageCursor": ""}),
        ]
        with patch("time.sleep"):
            order = exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=5, delay_seconds=0.0)
        assert order.order_status == OrderStatus.PARTIALLY_FILLED_CANCELLED


# ---------------------------------------------------------------------------
# UNKNOWN status: never auto-converts
# ---------------------------------------------------------------------------

class TestUnknownStatus:
    def test_unknown_status_preserved(self):
        """An unrecognized status string must become UNKNOWN, never FILLED or CANCELLED."""
        exc = _make_exchange()
        row = _order_row(status="SomeFutureStatus")
        exc._session.get_open_orders.return_value = _ok_resp({"list": [row], "nextPageCursor": ""})
        order = exc.get_order("v3-test-001", "BTCUSDT")
        assert order.order_status == OrderStatus.UNKNOWN
        assert order.order_status != OrderStatus.FILLED
        assert order.order_status != OrderStatus.CANCELLED

    def test_unknown_is_not_terminal(self):
        """UNKNOWN is not terminal — we don't know what it means."""
        assert not OrderStatus.UNKNOWN.is_terminal

    def test_unknown_is_not_active(self):
        """UNKNOWN is not active either."""
        assert not OrderStatus.UNKNOWN.is_active

    def test_poll_with_unknown_eventually_raises(self):
        """
        If order stays UNKNOWN across all poll attempts, poll_order raises
        OrderNotFoundError (not silently returns wrong state).
        UNKNOWN is treated as not-yet-terminal → retry until max_attempts.
        """
        exc = _make_exchange()
        unknown_row = _order_row(status="SomeFutureStatus")
        exc._session.get_open_orders.return_value = _ok_resp({"list": [unknown_row], "nextPageCursor": ""})

        with patch("time.sleep"):
            with pytest.raises(OrderNotFoundError):
                exc.poll_order("v3-test-001", "BTCUSDT", max_attempts=3, delay_seconds=0.0)


# ---------------------------------------------------------------------------
# Pagination: get_executions
# ---------------------------------------------------------------------------

class TestGetExecutionsPagination:
    def test_single_page_no_cursor(self):
        exc = _make_exchange()
        exc._session.get_executions.return_value = _ok_resp({
            "list": [_exec_row("e1", "65000", "1.0", "19.5")],
            "nextPageCursor": "",
        })
        fills = exc.get_executions("v3-test-001", "BTCUSDT")
        assert len(fills) == 1
        assert exc._session.get_executions.call_count == 1

    def test_two_pages_via_cursor(self):
        """nextPageCursor on first page triggers a second API call."""
        exc = _make_exchange()
        page1 = _ok_resp({
            "list": [_exec_row("e1", "65000", "0.5", "9.75")],
            "nextPageCursor": "abc123",
        })
        page2 = _ok_resp({
            "list": [_exec_row("e2", "65100", "0.5", "9.765")],
            "nextPageCursor": "",
        })
        exc._session.get_executions.side_effect = [page1, page2]

        fills = exc.get_executions("v3-test-001", "BTCUSDT")
        assert len(fills) == 2
        assert exc._session.get_executions.call_count == 2

        # Second call must include the cursor
        second_call_kwargs = exc._session.get_executions.call_args_list[1].kwargs
        assert second_call_kwargs.get("cursor") == "abc123"

    def test_three_pages_aggregated(self):
        exc = _make_exchange()
        pages = [
            _ok_resp({"list": [_exec_row(f"e{i}", "65000", "0.1", "0.1")], "nextPageCursor": f"c{i}"})
            for i in range(1, 3)
        ]
        pages.append(_ok_resp({"list": [_exec_row("e3", "65000", "0.1", "0.1")], "nextPageCursor": ""}))
        exc._session.get_executions.side_effect = pages

        fills = exc.get_executions("v3-test-001", "BTCUSDT")
        assert len(fills) == 3
        assert exc._session.get_executions.call_count == 3


# ---------------------------------------------------------------------------
# Pagination: get_closed_pnl
# ---------------------------------------------------------------------------

def _pnl_row(order_id: str = "sys-001") -> dict:
    return {
        "symbol": "BTCUSDT",
        "orderId": order_id,
        "side": "Buy",
        "qty": "1.0",
        "orderType": "Limit",
        "execType": "Trade",
        "closedSize": "1.0",
        "avgEntryPrice": "65000",
        "avgExitPrice": "66000",
        "closedPnl": "1000",
        "openFee": "19.5",
        "closeFee": "19.8",
        "fillCount": "1",
        "leverage": "1",
        "createdTime": str(_NOW_MS),
        "updatedTime": str(_NOW_MS + 5000),
    }


class TestGetClosedPnlPagination:
    def test_single_page(self):
        exc = _make_exchange()
        exc._session.get_closed_pnl.return_value = _ok_resp({
            "list": [_pnl_row()],
            "nextPageCursor": "",
        })
        records = exc.get_closed_pnl("BTCUSDT", _NOW_MS, _NOW_MS + 86400000)
        assert len(records) == 1
        assert exc._session.get_closed_pnl.call_count == 1

    def test_two_pages_via_cursor(self):
        exc = _make_exchange()
        page1 = _ok_resp({"list": [_pnl_row("p1")], "nextPageCursor": "xyz789"})
        page2 = _ok_resp({"list": [_pnl_row("p2")], "nextPageCursor": ""})
        exc._session.get_closed_pnl.side_effect = [page1, page2]

        records = exc.get_closed_pnl("BTCUSDT", _NOW_MS, _NOW_MS + 86400000)
        assert len(records) == 2
        assert exc._session.get_closed_pnl.call_count == 2

        second_call_kwargs = exc._session.get_closed_pnl.call_args_list[1].kwargs
        assert second_call_kwargs.get("cursor") == "xyz789"

    def test_empty_result(self):
        exc = _make_exchange()
        exc._session.get_closed_pnl.return_value = _ok_resp({"list": [], "nextPageCursor": ""})
        records = exc.get_closed_pnl("BTCUSDT", _NOW_MS, _NOW_MS + 86400000)
        assert records == []
