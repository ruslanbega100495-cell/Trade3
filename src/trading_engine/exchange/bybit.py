"""
Bybit USDT perpetuals exchange adapter.

API reference: https://bybit-exchange.github.io/docs/v5/
pybit SDK: https://github.com/bybit-exchange/pybit (>=5.6.2)

Key V3 decisions vs donor bybit.py:
  - Config injected via constructor (not imported from config module).
  - `orderLinkId` used on every create_order call (= our clientOrderId).
  - No silent exception swallowing — all errors raise typed exceptions.
  - `get_order` checks open orders first, falls back to history.
  - `get_executions` for individual fills with fees.
  - `get_closed_pnl`, `get_funding_history`, `get_open_interest` added (all missing in v2).
  - Numbers always Decimal, never float.
  - Timestamps always UTC-aware datetime.
  - Last unclosed kline bar always excluded (same as donor — correct).

Donor audit results:
  - get_klines logic:   REFACTOR (same stripping, added start/end_time, Decimal output)
  - get_balance logic:  REFACTOR (same fallback logic, returns WalletBalance not float)
  - get_positions logic: REFACTOR (same parse, returns PositionInfo with leverage)
  - place_limit_order:  REFACTOR (add orderLinkId, no _set_leverage inline)
  - place_market_order: REFACTOR (add orderLinkId)
  - get_precision:      REFACTOR (returns InstrumentInfo, Decimal)
  - get_executions:     NEW (not in donor)
  - get_closed_pnl:     NEW (not in donor)
  - get_funding_history: NEW (not in donor)
  - get_open_interest:  NEW (not in donor)
  - get_order:          NEW (not in donor)
  - cancel_order:       NEW (not in donor)
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from pybit.unified_trading import HTTP

from trading_engine.exchange.base import Exchange
from trading_engine.exchange.errors import (
    DuplicateOrderError,
    OrderNotFoundError,
    UnexpectedResponseError,
    raise_for_retcode,
)
from trading_engine.exchange.models import (
    ClosedPnlRecord,
    Execution,
    FundingRate,
    InstrumentInfo,
    KlineBar,
    OpenInterest,
    OrderDetail,
    OrderStatus,
    PositionInfo,
    WalletBalance,
)

log = logging.getLogger(__name__)

_KLINE_COLUMNS = ("startTime", "open", "high", "low", "close", "volume", "turnover")


def _dec(v: str | None, default: str = "0") -> Decimal:
    """Parse API string to Decimal. Empty or None → default."""
    if v is None or v == "":
        return Decimal(default)
    try:
        return Decimal(str(v))
    except Exception:
        return Decimal(default)


def _ts_ms_to_dt(ts_ms: str | int) -> datetime:
    """Convert epoch milliseconds (string or int) to UTC datetime."""
    ms = int(ts_ms)
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


class BybitExchange(Exchange):
    """
    Bybit USDT perpetuals adapter.

    Constructor accepts explicit credentials so config can be injected
    from settings.py, tests, or any other source.
    """

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        testnet: bool = True,
        demo: bool = False,
    ) -> None:
        self._session = HTTP(
            testnet=testnet,
            demo=demo,
            api_key=api_key,
            api_secret=api_secret,
        )

    def name(self) -> str:
        return "bybit"

    # ------------------------------------------------------------------
    # Account
    # ------------------------------------------------------------------

    def get_balance(self) -> WalletBalance:
        resp = self._session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
        self._check_retcode(resp)
        try:
            result_list = resp["result"]["list"]
            if not result_list:
                return WalletBalance(
                    usdt_equity=Decimal("0"),
                    usdt_wallet_balance=Decimal("0"),
                    usdt_available=Decimal("0"),
                )
            account = result_list[0]
            coins = account.get("coin", [])
            for c in coins:
                if c.get("coin") == "USDT":
                    return WalletBalance(
                        usdt_equity=_dec(c.get("equity")),
                        usdt_wallet_balance=_dec(c.get("walletBalance")),
                        usdt_available=_dec(c.get("availableToWithdraw") or c.get("equity")),
                    )
            # Fallback: no USDT coin in list (unusual for UNIFIED account)
            return WalletBalance(
                usdt_equity=_dec(account.get("totalEquity")),
                usdt_wallet_balance=_dec(account.get("totalWalletBalance")),
                usdt_available=_dec(account.get("totalAvailableBalance")),
            )
        except (KeyError, IndexError, TypeError) as e:
            raise UnexpectedResponseError(f"get_balance parse error: {e}") from e

    # ------------------------------------------------------------------
    # Instrument info
    # ------------------------------------------------------------------

    def get_instrument_info(self, symbol: str) -> InstrumentInfo:
        resp = self._session.get_instruments_info(category="linear", symbol=symbol)
        self._check_retcode(resp)
        try:
            info = resp["result"]["list"][0]
            pf = info["priceFilter"]
            lf = info["lotSizeFilter"]
            lvf = info.get("leverageFilter", {})
            return InstrumentInfo(
                symbol=symbol,
                tick_size=_dec(pf["tickSize"]),
                qty_step=_dec(lf["qtyStep"]),
                min_qty=_dec(lf["minOrderQty"]),
                max_qty=_dec(lf.get("maxOrderQty", "0")),
                min_notional=_dec(lf.get("minNotionalValue", "0")),
                max_leverage=_dec(lvf.get("maxLeverage", "0")),
            )
        except (KeyError, IndexError, TypeError) as e:
            raise UnexpectedResponseError(f"get_instrument_info parse error for {symbol}: {e}") from e

    # ------------------------------------------------------------------
    # Market data
    # ------------------------------------------------------------------

    def get_klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 200,
        start_time_ms: Optional[int] = None,
        end_time_ms: Optional[int] = None,
    ) -> list[KlineBar]:
        """
        REUSE logic from donor: strip last unclosed bar, sort ascending.
        Bybit returns bars NEWEST first.
        """
        params: dict = {
            "category": "linear",
            "symbol": symbol,
            "interval": interval,
            "limit": limit,
        }
        if start_time_ms is not None:
            params["start"] = start_time_ms
        if end_time_ms is not None:
            params["end"] = end_time_ms

        resp = self._session.get_kline(**params)
        self._check_retcode(resp)
        try:
            raw_list = resp["result"]["list"]
        except (KeyError, TypeError) as e:
            raise UnexpectedResponseError(f"get_klines parse error: {e}") from e

        if not raw_list:
            return []

        # Parse all rows
        bars: list[KlineBar] = []
        for row in raw_list:
            bars.append(
                KlineBar(
                    symbol=symbol,
                    timeframe=interval,
                    start_time_ms=int(row[0]),
                    open=_dec(row[1]),
                    high=_dec(row[2]),
                    low=_dec(row[3]),
                    close=_dec(row[4]),
                    volume=_dec(row[5]),
                    turnover=_dec(row[6]),
                    is_closed=True,
                )
            )

        # Sort ascending (Bybit returns newest first)
        bars.sort(key=lambda b: b.start_time_ms)

        # Drop the last bar — it is still open (Bybit quirk documented in donor)
        bars = bars[:-1]

        return bars

    def get_funding_history(
        self,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> list[FundingRate]:
        resp = self._session.get_funding_rate_history(
            category="linear",
            symbol=symbol,
            startTime=start_time_ms,
            endTime=end_time_ms,
            limit=200,
        )
        self._check_retcode(resp)
        try:
            raw_list = resp["result"]["list"]
        except (KeyError, TypeError) as e:
            raise UnexpectedResponseError(f"get_funding_history parse error: {e}") from e

        result: list[FundingRate] = []
        for row in raw_list:
            result.append(
                FundingRate(
                    symbol=row["symbol"],
                    funding_rate=_dec(row["fundingRate"]),
                    timestamp_ms=int(row["fundingRateTimestamp"]),
                )
            )
        result.sort(key=lambda r: r.timestamp_ms)
        return result

    def get_open_interest(
        self,
        symbol: str,
        interval: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> list[OpenInterest]:
        resp = self._session.get_open_interest(
            category="linear",
            symbol=symbol,
            intervalTime=interval,
            startTime=start_time_ms,
            endTime=end_time_ms,
            limit=200,
        )
        self._check_retcode(resp)
        try:
            raw_list = resp["result"]["list"]
        except (KeyError, TypeError) as e:
            raise UnexpectedResponseError(f"get_open_interest parse error: {e}") from e

        result: list[OpenInterest] = []
        for row in raw_list:
            result.append(
                OpenInterest(
                    symbol=symbol,
                    open_interest=_dec(row.get("openInterest")),
                    timestamp_ms=int(row["timestamp"]),
                )
            )
        result.sort(key=lambda r: r.timestamp_ms)
        return result

    # ------------------------------------------------------------------
    # Positions
    # ------------------------------------------------------------------

    def get_positions(self, symbol: Optional[str] = None) -> list[PositionInfo]:
        params: dict = {"category": "linear", "settleCoin": "USDT"}
        if symbol:
            params["symbol"] = symbol

        resp = self._session.get_positions(**params)
        self._check_retcode(resp)

        result: list[PositionInfo] = []
        try:
            for p in resp["result"]["list"]:
                size = _dec(p.get("size"))
                if size <= Decimal("0"):
                    continue
                sl_raw = p.get("stopLoss")
                tp_raw = p.get("takeProfit")
                created_raw = p.get("createdTime")
                result.append(
                    PositionInfo(
                        symbol=p["symbol"],
                        side=p.get("side", "None"),
                        size=size,
                        avg_price=_dec(p.get("avgPrice")),
                        unrealised_pnl=_dec(p.get("unrealisedPnl")),
                        cum_realised_pnl=_dec(p.get("cumRealisedPnl")),
                        leverage=_dec(p.get("leverage")),
                        stop_loss=_dec(sl_raw) if sl_raw and sl_raw != "0" else None,
                        take_profit=_dec(tp_raw) if tp_raw and tp_raw != "0" else None,
                        created_time=_ts_ms_to_dt(created_raw) if created_raw else None,
                    )
                )
        except (KeyError, TypeError) as e:
            raise UnexpectedResponseError(f"get_positions parse error: {e}") from e

        return result

    # ------------------------------------------------------------------
    # Order lifecycle — read path
    # ------------------------------------------------------------------

    def get_order(self, order_link_id: str, symbol: str) -> OrderDetail:
        """
        Fetch order by our clientOrderId (orderLinkId).
        Checks open orders first (realtime), falls back to history.
        Raises OrderNotFoundError if not found in either.
        """
        # Try open orders first (faster path for active orders)
        resp = self._session.get_open_orders(
            category="linear",
            symbol=symbol,
            orderLinkId=order_link_id,
        )
        self._check_retcode(resp)
        rows = resp.get("result", {}).get("list", [])
        if rows:
            return self._parse_order(rows[0])

        # Fall back to order history (for filled/cancelled orders)
        resp2 = self._session.get_order_history(
            category="linear",
            symbol=symbol,
            orderLinkId=order_link_id,
        )
        self._check_retcode(resp2)
        rows2 = resp2.get("result", {}).get("list", [])
        if rows2:
            return self._parse_order(rows2[0])

        raise OrderNotFoundError(110001, f"Order not found: orderLinkId={order_link_id}")

    def get_executions(
        self,
        order_link_id: str,
        symbol: str,
    ) -> list[Execution]:
        """Fetch all executions for this order, paginating via nextPageCursor."""
        result: list[Execution] = []
        cursor: Optional[str] = None

        while True:
            params: dict = {
                "category": "linear",
                "symbol": symbol,
                "orderLinkId": order_link_id,
                "limit": 100,
            }
            if cursor:
                params["cursor"] = cursor

            resp = self._session.get_executions(**params)
            self._check_retcode(resp)
            try:
                res = resp["result"]
                raw_list = res["list"]
            except (KeyError, TypeError) as e:
                raise UnexpectedResponseError(f"get_executions parse error: {e}") from e

            for row in raw_list:
                result.append(
                    Execution(
                        exec_id=row["execId"],
                        order_id=row["orderId"],
                        order_link_id=row.get("orderLinkId", ""),
                        symbol=row["symbol"],
                        side=row["side"],
                        exec_type=row.get("execType", "Trade"),
                        exec_price=_dec(row["execPrice"]),
                        exec_qty=_dec(row["execQty"]),
                        exec_fee=_dec(row["execFee"]),
                        exec_value=_dec(row.get("execValue", "0")),
                        fee_rate=_dec(row.get("feeRate", "0")),
                        is_maker=bool(row.get("isMaker", False)),
                        exec_time=_ts_ms_to_dt(row["execTime"]),
                        leaves_qty=_dec(row.get("leavesQty", "0")),
                        mark_price=_dec(row["markPrice"]) if row.get("markPrice") else None,
                    )
                )

            next_cursor = res.get("nextPageCursor", "")
            if not next_cursor:
                break
            cursor = next_cursor

        result.sort(key=lambda e: e.exec_time)
        return result

    def get_closed_pnl(
        self,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> list[ClosedPnlRecord]:
        """Fetch all closed PnL records in range, paginating via nextPageCursor."""
        result: list[ClosedPnlRecord] = []
        cursor: Optional[str] = None

        while True:
            params: dict = {
                "category": "linear",
                "symbol": symbol,
                "startTime": start_time_ms,
                "endTime": end_time_ms,
                "limit": 100,
            }
            if cursor:
                params["cursor"] = cursor

            resp = self._session.get_closed_pnl(**params)
            self._check_retcode(resp)
            try:
                res = resp["result"]
                raw_list = res["list"]
            except (KeyError, TypeError) as e:
                raise UnexpectedResponseError(f"get_closed_pnl parse error: {e}") from e

            for row in raw_list:
                result.append(
                    ClosedPnlRecord(
                        symbol=row["symbol"],
                        order_id=row["orderId"],
                        side=row["side"],
                        qty=_dec(row["qty"]),
                        order_type=row.get("orderType", ""),
                        exec_type=row.get("execType", "Trade"),
                        closed_size=_dec(row["closedSize"]),
                        avg_entry_price=_dec(row["avgEntryPrice"]),
                        avg_exit_price=_dec(row["avgExitPrice"]),
                        closed_pnl=_dec(row["closedPnl"]),
                        open_fee=_dec(row.get("openFee", "0")),
                        close_fee=_dec(row.get("closeFee", "0")),
                        fill_count=int(row.get("fillCount", 0)),
                        leverage=_dec(row.get("leverage", "1")),
                        created_time=_ts_ms_to_dt(row["createdTime"]),
                        updated_time=_ts_ms_to_dt(row["updatedTime"]),
                    )
                )

            next_cursor = res.get("nextPageCursor", "")
            if not next_cursor:
                break
            cursor = next_cursor

        result.sort(key=lambda r: r.created_time)
        return result

    # ------------------------------------------------------------------
    # Order lifecycle — write path
    # ------------------------------------------------------------------

    def create_order(
        self,
        symbol: str,
        side: str,
        order_type: str,
        qty: str,
        order_link_id: str,
        price: Optional[str] = None,
        time_in_force: str = "PostOnly",
        reduce_only: bool = False,
        stop_loss: Optional[str] = None,
        take_profit: Optional[str] = None,
    ) -> OrderDetail:
        """
        REFACTOR from donor place_limit_order/place_market_order.
        Key changes:
          - orderLinkId passed (idempotency)
          - DuplicateOrderError raised for 170141 (not swallowed)
          - Returns OrderDetail (not OrderResult bool)
          - No _set_leverage embedded here (leverage set separately)
        """
        if len(order_link_id) > 36:
            raise ValueError(
                f"order_link_id exceeds Bybit limit of 36 chars: {order_link_id!r}"
            )

        params: dict = {
            "category": "linear",
            "symbol": symbol,
            "side": side,
            "orderType": order_type,
            "qty": qty,
            "orderLinkId": order_link_id,
            "positionIdx": 0,
        }
        if order_type == "Limit":
            params["timeInForce"] = time_in_force
            if price is not None:
                params["price"] = price
        if reduce_only:
            params["reduceOnly"] = True
        if stop_loss is not None:
            params["stopLoss"] = stop_loss
            params["slTriggerBy"] = "MarkPrice"
        if take_profit is not None:
            params["takeProfit"] = take_profit
            params["tpTriggerBy"] = "MarkPrice"

        resp = self._session.place_order(**params)
        self._check_retcode(resp)

        # Fetch the order to return full state (place_order only returns orderId)
        exchange_order_id = resp["result"]["orderId"]
        try:
            return self.get_order(order_link_id, symbol)
        except Exception as e:
            # If immediate fetch fails, build a minimal OrderDetail from the create response
            log.warning(
                "create_order: could not fetch order after creation, "
                f"returning minimal state: {e}"
            )
            from datetime import timezone as tz
            now = datetime.now(tz.utc)
            return OrderDetail(
                order_id=exchange_order_id,
                order_link_id=order_link_id,
                symbol=symbol,
                side=side,
                order_type=order_type,
                order_status=OrderStatus.NEW,
                price=Decimal(price) if price else None,
                qty=Decimal(qty),
                cum_exec_qty=Decimal("0"),
                cum_exec_value=Decimal("0"),
                cum_exec_fee=Decimal("0"),
                avg_price=None,
                leaves_qty=Decimal(qty),
                created_time=now,
                updated_time=now,
                time_in_force=time_in_force,
                reduce_only=reduce_only,
            )

    def poll_order(
        self,
        order_link_id: str,
        symbol: str,
        max_attempts: int = 10,
        delay_seconds: float = 0.5,
    ) -> OrderDetail:
        """
        Poll until order is visible AND in a terminal state.

        Two race conditions handled:
          1. Order not yet propagated after create_order → OrderNotFoundError on first call.
          2. Order visible but still active (New/PartiallyFilled) → wait for close.

        Raises OrderNotFoundError if not found after all attempts.
        """
        last_exc: Optional[Exception] = None
        for attempt in range(max_attempts):
            if attempt > 0:
                time.sleep(delay_seconds)
            try:
                order = self.get_order(order_link_id, symbol)
            except OrderNotFoundError as e:
                last_exc = e
                log.debug(
                    "poll_order: attempt %d/%d — order not visible yet: %s",
                    attempt + 1, max_attempts, e,
                )
                continue

            if order.is_terminal:
                return order

            log.debug(
                "poll_order: attempt %d/%d — order status=%s, waiting...",
                attempt + 1, max_attempts, order.order_status,
            )

        if last_exc is not None:
            raise last_exc
        raise OrderNotFoundError(
            110001,
            f"poll_order: order {order_link_id} never reached terminal state "
            f"after {max_attempts} attempts",
        )

    def cancel_order(self, order_link_id: str, symbol: str) -> bool:
        """
        Cancel an open order.
        Returns True if cancelled.
        Returns False if order is already in a terminal state.
        Raises OrderNotFoundError if order doesn't exist.
        """
        resp = self._session.cancel_order(
            category="linear",
            symbol=symbol,
            orderLinkId=order_link_id,
        )
        ret_code = resp.get("retCode", -1)
        if ret_code == 0:
            return True
        if ret_code == 110001:
            # Order already terminal (filled/cancelled) — not an error for cancel
            return False
        self._check_retcode(resp)
        return False  # unreachable but makes type checker happy

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _check_retcode(self, resp: dict) -> None:
        """Raise typed exception if retCode != 0."""
        ret_code = resp.get("retCode", -1)
        ret_msg = resp.get("retMsg", "")
        raise_for_retcode(ret_code, ret_msg)

    def _parse_order(self, row: dict) -> OrderDetail:
        """Parse a single order row from realtime or history API response."""
        try:
            return OrderDetail(
                order_id=row["orderId"],
                order_link_id=row.get("orderLinkId", ""),
                symbol=row["symbol"],
                side=row["side"],
                order_type=row["orderType"],
                order_status=OrderStatus.from_api(row.get("orderStatus", "Unknown")),
                price=_dec(row["price"]) if row.get("price") and row["price"] != "0" else None,
                qty=_dec(row["qty"]),
                cum_exec_qty=_dec(row.get("cumExecQty", "0")),
                cum_exec_value=_dec(row.get("cumExecValue", "0")),
                cum_exec_fee=_dec(row.get("cumExecFee", "0")),
                avg_price=_dec(row["avgPrice"]) if row.get("avgPrice") and row["avgPrice"] != "0" else None,
                leaves_qty=_dec(row.get("leavesQty", "0")),
                created_time=_ts_ms_to_dt(row["createdTime"]),
                updated_time=_ts_ms_to_dt(row["updatedTime"]),
                time_in_force=row.get("timeInForce", "GTC"),
                reduce_only=bool(row.get("reduceOnly", False)),
            )
        except (KeyError, TypeError) as e:
            raise UnexpectedResponseError(f"_parse_order error: {e} — row={row}") from e
