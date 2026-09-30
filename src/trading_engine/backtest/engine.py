"""
Event-driven backtest engine.

Usage:
    engine = BacktestEngine(
        candles=candles,
        funding_records=funding_records,
        strategy=my_strategy_fn,
        initial_balance=Decimal("10000"),
        strategy_version="v1.0",
    )
    result = engine.run()
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Optional
import uuid

from trading_engine.backtest.execution import (
    check_sl_tp, compute_fee, compute_gross_pnl,
    compute_market_fill, try_limit_fill, update_trailing_sl,
    TAKER_FEE_RATE,
)
from trading_engine.backtest.models import (
    BacktestOrder, BacktestPosition, BacktestResult,
    OrderType, PositionStatus,
)
from trading_engine.backtest.portfolio import Portfolio
from trading_engine.data.models import CandleRecord, FundingRecord
from trading_engine.journal.models import (
    ExitReason, Side, TradeRecord, make_trade_id,
)
from trading_engine.journal.store import InMemoryJournalStore, JournalStats

# Type alias for strategy callback
StrategyFn = Callable[[list[CandleRecord], "EngineState"], Optional[BacktestOrder]]


@dataclass
class EngineState:
    """Read-only view of engine state passed to the strategy at each bar."""
    current_time: datetime
    balance: Decimal
    open_positions: list[BacktestPosition]
    last_candle: CandleRecord


@dataclass
class BacktestConfig:
    initial_balance: Decimal = Decimal("10000")
    leverage: Decimal = Decimal("1")           # 1 = no leverage
    max_positions: int = 1
    trail_distance: Optional[Decimal] = None   # None = no trailing SL
    slippage_bips: Decimal = Decimal("5")
    strategy_version: str = "v1.0"


class BacktestEngine:
    """
    Replays closed candles in chronological order.

    Decision flow per candle:
    1. Apply funding to open positions.
    2. Check SL/TP for each open position.
    3. Try to fill any pending LIMIT orders.
    4. Call strategy to get a new order (if allowed by max_positions).
    5. Fill MARKET orders immediately at next bar open (market) or at limit price if touched.
    """

    def __init__(
        self,
        candles: list[CandleRecord],
        strategy: StrategyFn,
        funding_records: Optional[list[FundingRecord]] = None,
        config: Optional[BacktestConfig] = None,
    ):
        assert candles, "candles must not be empty"
        self._candles = sorted(candles, key=lambda c: c.open_time)
        self._funding = sorted(funding_records or [], key=lambda f: f.funding_time)
        self._strategy = strategy
        self._config = config or BacktestConfig()
        self._portfolio = Portfolio(initial_balance=self._config.initial_balance)
        self._journal = InMemoryJournalStore()
        self._pending_orders: list[BacktestOrder] = []

    def run(self) -> BacktestResult:
        candles = self._candles
        n = len(candles)

        for i, candle in enumerate(candles):
            # 1. Apply funding for open positions
            self._apply_funding(candle)

            # 2. Check SL/TP for all open positions
            positions_to_close = []
            for pos in list(self._portfolio.open_positions):
                # Update excursion tracking
                pos.update_excursion(candle.high, candle.low)
                # Trailing SL
                effective_sl = pos.trailing_sl or pos.order.sl_price
                if self._config.trail_distance is not None:
                    new_sl = update_trailing_sl(pos, candle, self._config.trail_distance)
                    pos.trailing_sl = new_sl
                    effective_sl = new_sl
                result = check_sl_tp(pos, candle, effective_sl)
                if result:
                    exit_price, reason_str = result
                    exit_reason = ExitReason.SL if reason_str == "SL" else ExitReason.TP
                    positions_to_close.append((pos, exit_price, exit_reason, candle.close_time))

            for pos, exit_price, exit_reason, exit_time in positions_to_close:
                self._close_position(pos, exit_price, exit_reason, exit_time)

            # 3. Try limit fills
            for order in list(self._pending_orders):
                if order.order_type == OrderType.LIMIT:
                    fill_result = try_limit_fill(order, candle)
                    if fill_result:
                        fill_price, entry_fee = fill_result
                        self._open_position(order, fill_price, entry_fee, candle.close_time)
                        self._pending_orders.remove(order)

            # 4. Expire limit orders older than 1 bar (simple rule)
            self._pending_orders = [
                o for o in self._pending_orders
                if o.order_type != OrderType.LIMIT or o.created_at >= candle.open_time
            ]

            # 5. Call strategy
            if len(self._portfolio.open_positions) < self._config.max_positions:
                available = candles[: i + 1]  # only closed candles up to now
                state = EngineState(
                    current_time=candle.close_time,
                    balance=self._portfolio.balance,
                    open_positions=list(self._portfolio.open_positions),
                    last_candle=candle,
                )
                order = self._strategy(available, state)
                if order is not None:
                    if order.order_type == OrderType.MARKET:
                        # Fill at next candle open
                        if i + 1 < n:
                            next_open = candles[i + 1].open
                            fill_price, entry_fee = compute_market_fill(
                                order, next_open, self._config.slippage_bips
                            )
                            self._open_position(order, fill_price, entry_fee, candles[i + 1].open_time)
                    elif order.order_type == OrderType.LIMIT:
                        self._pending_orders.append(order)

        # Close any remaining open positions at last candle close
        last = candles[-1]
        for pos in list(self._portfolio.open_positions):
            self._close_position(pos, last.close, ExitReason.MAX_HOLD, last.close_time)

        return self._build_result()

    # ------------------------------------------------------------------
    def _apply_funding(self, candle: CandleRecord) -> None:
        for funding in self._funding:
            if funding.funding_time == candle.open_time:
                for pos in self._portfolio.open_positions:
                    if pos.order.symbol == funding.symbol:
                        payment = pos.entry_fill_price * pos.order.quantity * funding.funding_rate
                        if pos.order.side == Side.LONG:
                            pos.funding_accrued += payment
                        else:
                            pos.funding_accrued -= payment

    def _open_position(
        self,
        order: BacktestOrder,
        fill_price: Decimal,
        entry_fee: Decimal,
        fill_time: datetime,
    ) -> None:
        margin = order.quantity * fill_price / self._config.leverage
        pos = BacktestPosition(
            position_id=str(uuid.uuid4()),
            order=order,
            entry_fill_price=fill_price,
            entry_time=fill_time,
            entry_fee=entry_fee,
        )
        self._portfolio.add_position(pos, margin)

    def _close_position(
        self,
        pos: BacktestPosition,
        exit_price: Decimal,
        exit_reason: ExitReason,
        exit_time: datetime,
    ) -> None:
        exit_fee = compute_fee(pos.order.quantity, exit_price, is_taker=True)
        gross = compute_gross_pnl(pos.order.side, pos.entry_fill_price, exit_price, pos.order.quantity)
        net = gross - pos.entry_fee - exit_fee - pos.funding_accrued

        margin_returned = pos.order.quantity * pos.entry_fill_price / self._config.leverage
        self._portfolio.close_position(pos.position_id, net, margin_returned)

        # MAE / MFE
        if pos.order.side == Side.LONG:
            mae = max(Decimal(0), pos.entry_fill_price - (pos.worst_price or pos.entry_fill_price))
            mfe = max(Decimal(0), (pos.best_price or pos.entry_fill_price) - pos.entry_fill_price)
        else:
            mae = max(Decimal(0), (pos.worst_price or pos.entry_fill_price) - pos.entry_fill_price)
            mfe = max(Decimal(0), pos.entry_fill_price - (pos.best_price or pos.entry_fill_price))

        initial_risk = abs(pos.entry_fill_price - pos.order.sl_price) * pos.order.quantity
        r_multiple = net / initial_risk if initial_risk > 0 else Decimal(0)

        entry_slippage = (
            pos.entry_fill_price - pos.order.signal_price
            if pos.order.side == Side.LONG
            else pos.order.signal_price - pos.entry_fill_price
        )

        trade = TradeRecord(
            trade_id=make_trade_id(),
            symbol=pos.order.symbol,
            side=pos.order.side,
            strategy_version=pos.order.strategy_version,
            signal_price=pos.order.signal_price,
            entry_order_price=pos.order.limit_price or pos.order.signal_price,
            entry_fill_price=pos.entry_fill_price,
            exit_order_price=exit_price,
            exit_fill_price=exit_price,
            quantity=pos.order.quantity,
            entry_fee=pos.entry_fee,
            exit_fee=exit_fee,
            funding_paid=pos.funding_accrued,
            entry_slippage=entry_slippage,
            exit_slippage=Decimal(0),
            gross_pnl=gross,
            net_pnl=net,
            initial_sl=pos.order.sl_price,
            initial_tp=pos.order.tp_price,
            r_multiple=r_multiple,
            mae=mae * pos.order.quantity,
            mfe=mfe * pos.order.quantity,
            entry_time=pos.entry_time,
            exit_time=exit_time,
            holding_seconds=max(0, int((exit_time - pos.entry_time).total_seconds())),
            exit_reason=exit_reason,
        )
        self._journal.record_trade(trade)

    def _build_result(self) -> BacktestResult:
        candles = self._candles
        trades = self._journal.list_trades()
        stats = JournalStats.from_trades(trades)
        return BacktestResult(
            strategy_version=self._config.strategy_version,
            symbol=candles[0].symbol,
            timeframe=candles[0].timeframe,
            start=candles[0].open_time,
            end=candles[-1].close_time,
            initial_balance=self._config.initial_balance,
            final_balance=self._portfolio.balance,
            total_trades=stats.total_trades,
            win_rate=stats.win_rate,
            profit_factor=stats.profit_factor,
            max_drawdown=stats.max_drawdown,
            sharpe=stats.sharpe,
            net_pnl=stats.net_pnl,
            total_fees=stats.total_fees,
            total_funding=stats.total_funding,
            avg_hold_seconds=stats.avg_hold_seconds,
        )

    @property
    def journal(self) -> InMemoryJournalStore:
        return self._journal
