"""
Exchange ABC — the contract every exchange adapter must implement.

Design rules:
  - Exchange is source of truth for execution state.
  - ABC does NOT know about strategy, risk, or settings.
  - All methods are synchronous (V3 does not use async).
  - create_order is the ONLY write operation — all others are read-only.
  - No silent fallbacks: raise typed exceptions on any failure.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional

from trading_engine.exchange.models import (
    ClosedPnlRecord,
    Execution,
    FundingRate,
    InstrumentInfo,
    KlineBar,
    OpenInterest,
    OrderDetail,
    PositionInfo,
    WalletBalance,
)


class Exchange(ABC):
    """
    Abstract exchange adapter.

    Implementations: BybitExchange (bybit.py), HistoricalExchange (backtest, Phase 6).
    """

    @abstractmethod
    def name(self) -> str:
        """Return exchange identifier string."""
        ...

    # ------------------------------------------------------------------
    # Account
    # ------------------------------------------------------------------

    @abstractmethod
    def get_balance(self) -> WalletBalance:
        """
        Return current USDT wallet balance.
        Raise ExchangeError on API failure.
        """
        ...

    # ------------------------------------------------------------------
    # Instrument info
    # ------------------------------------------------------------------

    @abstractmethod
    def get_instrument_info(self, symbol: str) -> InstrumentInfo:
        """
        Return price/qty precision and limits for symbol.
        Raise ExchangeError if symbol not found.
        """
        ...

    # ------------------------------------------------------------------
    # Market data
    # ------------------------------------------------------------------

    @abstractmethod
    def get_klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 200,
        start_time_ms: Optional[int] = None,
        end_time_ms: Optional[int] = None,
    ) -> list[KlineBar]:
        """
        Return closed OHLCV bars, sorted ascending (oldest first).
        The current (still open) bar MUST be excluded by the implementation.
        Raise ExchangeError on API failure.
        """
        ...

    @abstractmethod
    def get_funding_history(
        self,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> list[FundingRate]:
        """
        Return funding rate history for symbol in [start, end].
        Up to 200 records per call (Bybit limit).
        Raise ExchangeError on API failure.
        """
        ...

    @abstractmethod
    def get_open_interest(
        self,
        symbol: str,
        interval: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> list[OpenInterest]:
        """
        Return open interest history. interval: 5min/15min/30min/1h/4h/1d.
        Up to 200 records per call.
        Raise ExchangeError on API failure.
        """
        ...

    # ------------------------------------------------------------------
    # Positions
    # ------------------------------------------------------------------

    @abstractmethod
    def get_positions(self, symbol: Optional[str] = None) -> list[PositionInfo]:
        """
        Return open positions. If symbol is given, filter to that symbol.
        Returns empty list if no open positions (never raises for empty).
        Raise ExchangeError on API failure.
        """
        ...

    # ------------------------------------------------------------------
    # Order lifecycle — read path
    # ------------------------------------------------------------------

    @abstractmethod
    def get_order(self, order_link_id: str, symbol: str) -> OrderDetail:
        """
        Fetch current order state by our client order ID (orderLinkId).

        Checks open orders first, falls back to order history.
        Raises OrderNotFoundError if not found in either.
        Raises ExchangeError on API failure.
        """
        ...

    @abstractmethod
    def get_executions(
        self,
        order_link_id: str,
        symbol: str,
    ) -> list[Execution]:
        """
        Return all fill records (executions) for this order.
        Returns empty list if order has no fills yet.
        Sorted ascending by exec_time.
        Raises ExchangeError on API failure.
        """
        ...

    @abstractmethod
    def get_closed_pnl(
        self,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> list[ClosedPnlRecord]:
        """
        Return closed PnL records for symbol in [start, end].
        Sorted ascending by created_time.
        Raises ExchangeError on API failure.
        """
        ...

    # ------------------------------------------------------------------
    # Order lifecycle — write path
    # ------------------------------------------------------------------

    @abstractmethod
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
        Submit a new order.

        Parameters are strings to avoid float precision loss (Bybit API accepts strings).
        order_link_id MUST be our client_order_id (from id_gen.py), max 36 chars.

        Raises:
          DuplicateOrderError   — same order_link_id already exists (idempotency guard)
          InsufficientBalanceError — not enough balance
          BybitAPIError         — any other retCode != 0
          ExchangeError         — network/timeout
        """
        ...

    @abstractmethod
    def cancel_order(self, order_link_id: str, symbol: str) -> bool:
        """
        Cancel an open order.
        Returns True if cancelled, False if already terminal.
        Raises OrderNotFoundError if order doesn't exist.
        Raises ExchangeError on API failure.
        """
        ...

    @abstractmethod
    def poll_order(
        self,
        order_link_id: str,
        symbol: str,
        max_attempts: int = 10,
        delay_seconds: float = 0.5,
    ) -> OrderDetail:
        """
        Poll until order is visible and in a terminal state (Filled/Cancelled/Rejected).

        Handles two race conditions:
          1. Order not yet propagated to read API after create_order.
          2. Order visible but still active (PartiallyFilled / New) — wait for close.

        Raises OrderNotFoundError if order not found after all attempts.
        Returns the final OrderDetail when terminal state is reached.
        """
        ...
