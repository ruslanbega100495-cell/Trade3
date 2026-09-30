"""
Unit tests for src/trading_engine/journal/

Coverage:
- TradeRecord construction and validation
- PortfolioSnapshot construction and invariants
- JournalStats.from_trades derived metrics
- InMemoryJournalStore CRUD and filtering

All datetimes are UTC-aware.
All monetary values use Decimal.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import FrozenInstanceError
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional

import pytest

from trading_engine.journal.models import (
    ExitReason,
    PortfolioSnapshot,
    Side,
    TradeRecord,
    make_trade_id,
)
from trading_engine.journal.store import InMemoryJournalStore, JournalStats


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _dt(offset_seconds: int = 0) -> datetime:
    """UTC-aware datetime, optionally offset from a fixed epoch."""
    base = datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    return base + timedelta(seconds=offset_seconds)


def _make_trade(
    *,
    trade_id: Optional[str] = None,
    symbol: str = "BTCUSDT",
    side: Side = Side.LONG,
    strategy_version: str = "v1",
    signal_price: Decimal = Decimal("40000"),
    entry_order_price: Decimal = Decimal("40010"),
    entry_fill_price: Decimal = Decimal("40020"),
    exit_order_price: Decimal = Decimal("41000"),
    exit_fill_price: Decimal = Decimal("40990"),
    quantity: Decimal = Decimal("0.1"),
    entry_fee: Decimal = Decimal("2"),
    exit_fee: Decimal = Decimal("2"),
    funding_paid: Decimal = Decimal("0.5"),
    entry_slippage: Decimal = Decimal("10"),
    exit_slippage: Decimal = Decimal("-10"),
    gross_pnl: Decimal = Decimal("97"),
    net_pnl: Decimal = Decimal("92.5"),
    initial_sl: Decimal = Decimal("39000"),
    initial_tp: Optional[Decimal] = Decimal("42000"),
    r_multiple: Decimal = Decimal("0.925"),
    mae: Decimal = Decimal("50"),
    mfe: Decimal = Decimal("200"),
    entry_time: Optional[datetime] = None,
    exit_time: Optional[datetime] = None,
    holding_seconds: int = 3600,
    exit_reason: ExitReason = ExitReason.TP,
    regime: Optional[str] = None,
    feature_snapshot: Optional[dict] = None,
) -> TradeRecord:
    return TradeRecord(
        trade_id=trade_id or make_trade_id(),
        symbol=symbol,
        side=side,
        strategy_version=strategy_version,
        signal_price=signal_price,
        entry_order_price=entry_order_price,
        entry_fill_price=entry_fill_price,
        exit_order_price=exit_order_price,
        exit_fill_price=exit_fill_price,
        quantity=quantity,
        entry_fee=entry_fee,
        exit_fee=exit_fee,
        funding_paid=funding_paid,
        entry_slippage=entry_slippage,
        exit_slippage=exit_slippage,
        gross_pnl=gross_pnl,
        net_pnl=net_pnl,
        initial_sl=initial_sl,
        initial_tp=initial_tp,
        r_multiple=r_multiple,
        mae=mae,
        mfe=mfe,
        entry_time=entry_time or _dt(0),
        exit_time=exit_time or _dt(holding_seconds),
        holding_seconds=holding_seconds,
        exit_reason=exit_reason,
        regime=regime,
        feature_snapshot=feature_snapshot,
    )


def _make_snapshot(
    *,
    timestamp: Optional[datetime] = None,
    balance: Decimal = Decimal("10000"),
    equity: Decimal = Decimal("10100"),
    used_margin: Decimal = Decimal("500"),
    free_margin: Decimal = Decimal("9500"),
    open_positions: int = 1,
    total_exposure_usdt: Decimal = Decimal("5000"),
    drawdown_from_peak: Decimal = Decimal("0.05"),
    peak_balance: Decimal = Decimal("10500"),
) -> PortfolioSnapshot:
    return PortfolioSnapshot(
        timestamp=timestamp or _dt(0),
        balance=balance,
        equity=equity,
        used_margin=used_margin,
        free_margin=free_margin,
        open_positions=open_positions,
        total_exposure_usdt=total_exposure_usdt,
        drawdown_from_peak=drawdown_from_peak,
        peak_balance=peak_balance,
    )


# ===========================================================================
# TradeRecord — construction
# ===========================================================================

class TestTradeRecordConstruction:

    def test_valid_construction(self):
        trade = _make_trade()
        assert trade.symbol == "BTCUSDT"
        assert trade.side == Side.LONG
        assert trade.quantity == Decimal("0.1")

    def test_trade_id_is_uuid_string(self):
        trade = _make_trade()
        import uuid
        uuid.UUID(trade.trade_id)  # raises ValueError if not valid UUID

    def test_make_trade_id_returns_unique_values(self):
        ids = {make_trade_id() for _ in range(100)}
        assert len(ids) == 100

    def test_initial_tp_none_is_allowed(self):
        trade = _make_trade(initial_tp=None)
        assert trade.initial_tp is None

    def test_regime_none_by_default(self):
        trade = _make_trade()
        assert trade.regime is None

    def test_feature_snapshot_stored(self):
        snap = {"rsi": 65.0, "adx": 28.3}
        trade = _make_trade(feature_snapshot=snap)
        assert trade.feature_snapshot == snap

    def test_short_side(self):
        trade = _make_trade(side=Side.SHORT)
        assert trade.side == Side.SHORT

    def test_all_exit_reasons_accepted(self):
        for reason in ExitReason:
            t = _make_trade(exit_reason=reason)
            assert t.exit_reason == reason


# ===========================================================================
# TradeRecord — __post_init__ validation
# ===========================================================================

class TestTradeRecordValidation:

    def test_raises_on_zero_quantity(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(quantity=Decimal("0"))

    def test_raises_on_negative_quantity(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(quantity=Decimal("-0.1"))

    def test_raises_on_zero_entry_fill_price(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(entry_fill_price=Decimal("0"))

    def test_raises_on_negative_entry_fill_price(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(entry_fill_price=Decimal("-1"))

    def test_raises_on_zero_exit_fill_price(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(exit_fill_price=Decimal("0"))

    def test_raises_on_negative_exit_fill_price(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(exit_fill_price=Decimal("-1"))

    def test_raises_on_negative_holding_seconds(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(holding_seconds=-1)

    def test_raises_on_negative_mae(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(mae=Decimal("-1"))

    def test_raises_on_negative_mfe(self):
        with pytest.raises((ValueError, AssertionError)):
            _make_trade(mfe=Decimal("-1"))

    def test_zero_holding_seconds_allowed(self):
        trade = _make_trade(
            holding_seconds=0,
            entry_time=_dt(0),
            exit_time=_dt(0),
        )
        assert trade.holding_seconds == 0


# ===========================================================================
# TradeRecord — immutability
# ===========================================================================

class TestTradeRecordImmutability:

    def test_cannot_mutate_quantity(self):
        trade = _make_trade()
        with pytest.raises((FrozenInstanceError, AttributeError)):
            trade.quantity = Decimal("99")  # type: ignore[misc]

    def test_cannot_mutate_net_pnl(self):
        trade = _make_trade()
        with pytest.raises((FrozenInstanceError, AttributeError)):
            trade.net_pnl = Decimal("9999")  # type: ignore[misc]


# ===========================================================================
# TradeRecord — PnL sanity
# ===========================================================================

class TestTradeRecordPnl:

    def test_long_win_net_pnl_positive(self):
        # Long: buy at 40000, sell at 41000, fees = 4, funding = 0.5
        trade = _make_trade(
            side=Side.LONG,
            entry_fill_price=Decimal("40000"),
            exit_fill_price=Decimal("41000"),
            quantity=Decimal("0.1"),
            gross_pnl=Decimal("100"),    # (41000-40000)*0.1
            entry_fee=Decimal("2"),
            exit_fee=Decimal("2"),
            funding_paid=Decimal("0.5"),
            net_pnl=Decimal("95.5"),     # 100 - 2 - 2 - 0.5
            r_multiple=Decimal("0.955"),
        )
        assert trade.net_pnl > 0

    def test_long_loss_net_pnl_negative(self):
        # Long: buy at 40000, sell at 39000
        trade = _make_trade(
            side=Side.LONG,
            entry_fill_price=Decimal("40000"),
            exit_fill_price=Decimal("39000"),
            quantity=Decimal("0.1"),
            gross_pnl=Decimal("-100"),
            entry_fee=Decimal("2"),
            exit_fee=Decimal("2"),
            funding_paid=Decimal("0.5"),
            net_pnl=Decimal("-104.5"),
            r_multiple=Decimal("-1.045"),
            exit_reason=ExitReason.SL,
        )
        assert trade.net_pnl < 0

    def test_short_win_net_pnl_positive(self):
        # Short: sell at 40000, buy back at 39000
        trade = _make_trade(
            side=Side.SHORT,
            entry_fill_price=Decimal("40000"),
            exit_fill_price=Decimal("39000"),
            quantity=Decimal("0.1"),
            gross_pnl=Decimal("100"),    # (40000-39000)*0.1
            entry_fee=Decimal("2"),
            exit_fee=Decimal("2"),
            funding_paid=Decimal("0.5"),
            net_pnl=Decimal("95.5"),
            r_multiple=Decimal("0.955"),
        )
        assert trade.net_pnl > 0

    def test_short_loss_net_pnl_negative(self):
        # Short: sell at 40000, buy back at 41000
        trade = _make_trade(
            side=Side.SHORT,
            entry_fill_price=Decimal("40000"),
            exit_fill_price=Decimal("41000"),
            quantity=Decimal("0.1"),
            gross_pnl=Decimal("-100"),
            entry_fee=Decimal("2"),
            exit_fee=Decimal("2"),
            funding_paid=Decimal("0.5"),
            net_pnl=Decimal("-104.5"),
            r_multiple=Decimal("-1.045"),
            exit_reason=ExitReason.SL,
        )
        assert trade.net_pnl < 0

    def test_r_multiple_positive_for_win(self):
        trade = _make_trade(net_pnl=Decimal("50"), r_multiple=Decimal("0.5"))
        assert trade.r_multiple > 0

    def test_r_multiple_negative_for_loss(self):
        trade = _make_trade(
            net_pnl=Decimal("-50"),
            r_multiple=Decimal("-0.5"),
            exit_reason=ExitReason.SL,
        )
        assert trade.r_multiple < 0

    def test_mae_always_non_negative(self):
        trade = _make_trade(mae=Decimal("0"))
        assert trade.mae >= 0

    def test_mfe_always_non_negative(self):
        trade = _make_trade(mfe=Decimal("0"))
        assert trade.mfe >= 0

    def test_holding_seconds_matches_time_delta(self):
        entry = _dt(0)
        exit_ = _dt(7200)
        trade = _make_trade(
            entry_time=entry,
            exit_time=exit_,
            holding_seconds=7200,
        )
        assert trade.holding_seconds == int((trade.exit_time - trade.entry_time).total_seconds())


# ===========================================================================
# PortfolioSnapshot
# ===========================================================================

class TestPortfolioSnapshot:

    def test_valid_construction(self):
        snap = _make_snapshot()
        assert snap.balance == Decimal("10000")

    def test_drawdown_in_zero_to_one(self):
        snap = _make_snapshot(drawdown_from_peak=Decimal("0.15"))
        assert Decimal("0") <= snap.drawdown_from_peak <= Decimal("1")

    def test_drawdown_zero_at_peak(self):
        snap = _make_snapshot(drawdown_from_peak=Decimal("0"))
        assert snap.drawdown_from_peak == 0

    def test_immutable(self):
        snap = _make_snapshot()
        with pytest.raises((FrozenInstanceError, AttributeError)):
            snap.balance = Decimal("99999")  # type: ignore[misc]


# ===========================================================================
# JournalStats.from_trades
# ===========================================================================

class TestJournalStats:

    def test_empty_list_returns_zero_stats(self):
        stats = JournalStats.from_trades([])
        assert stats.total_trades == 0
        assert stats.win_rate == 0.0
        assert stats.net_pnl == Decimal(0)
        assert stats.sharpe is None

    def test_single_win_trade(self):
        trade = _make_trade(net_pnl=Decimal("100"), r_multiple=Decimal("1"))
        stats = JournalStats.from_trades([trade])
        assert stats.total_trades == 1
        assert stats.win_count == 1
        assert stats.loss_count == 0
        assert stats.win_rate == 1.0

    def test_single_loss_trade(self):
        trade = _make_trade(
            net_pnl=Decimal("-50"),
            r_multiple=Decimal("-0.5"),
            exit_reason=ExitReason.SL,
        )
        stats = JournalStats.from_trades([trade])
        assert stats.total_trades == 1
        assert stats.win_count == 0
        assert stats.loss_count == 1
        assert stats.win_rate == 0.0

    def test_fifty_fifty_win_rate(self):
        win = _make_trade(
            trade_id="w1",
            net_pnl=Decimal("100"),
            r_multiple=Decimal("1"),
            entry_time=_dt(0),
            exit_time=_dt(3600),
            holding_seconds=3600,
        )
        loss = _make_trade(
            trade_id="l1",
            net_pnl=Decimal("-50"),
            r_multiple=Decimal("-0.5"),
            exit_reason=ExitReason.SL,
            entry_time=_dt(3600),
            exit_time=_dt(7200),
            holding_seconds=3600,
        )
        stats = JournalStats.from_trades([win, loss])
        assert stats.win_rate == pytest.approx(0.5)

    def test_profit_factor_inf_when_no_losses(self):
        trade = _make_trade(net_pnl=Decimal("100"), r_multiple=Decimal("1"))
        stats = JournalStats.from_trades([trade])
        assert stats.profit_factor == float("inf")

    def test_profit_factor_zero_when_no_wins(self):
        trade = _make_trade(
            net_pnl=Decimal("-100"),
            r_multiple=Decimal("-1"),
            exit_reason=ExitReason.SL,
        )
        stats = JournalStats.from_trades([trade])
        assert stats.profit_factor == 0.0

    def test_profit_factor_computed_correctly(self):
        win = _make_trade(
            trade_id="w1",
            net_pnl=Decimal("200"),
            r_multiple=Decimal("2"),
            entry_time=_dt(0),
            exit_time=_dt(3600),
            holding_seconds=3600,
        )
        loss = _make_trade(
            trade_id="l1",
            net_pnl=Decimal("-100"),
            r_multiple=Decimal("-1"),
            exit_reason=ExitReason.SL,
            entry_time=_dt(3600),
            exit_time=_dt(7200),
            holding_seconds=3600,
        )
        stats = JournalStats.from_trades([win, loss])
        assert stats.profit_factor == pytest.approx(2.0)

    def test_avg_win_correct(self):
        wins = [
            _make_trade(trade_id=f"w{i}", net_pnl=Decimal(str(100 * i)),
                        r_multiple=Decimal(str(i)),
                        entry_time=_dt(i * 3600), exit_time=_dt(i * 3600 + 3600),
                        holding_seconds=3600)
            for i in range(1, 4)
        ]
        stats = JournalStats.from_trades(wins)
        expected_avg = Decimal("200")  # (100+200+300)/3
        assert stats.avg_win == expected_avg

    def test_avg_loss_correct(self):
        losses = [
            _make_trade(
                trade_id=f"l{i}",
                net_pnl=Decimal(str(-50 * i)),
                r_multiple=Decimal(str(-i)),
                exit_reason=ExitReason.SL,
                entry_time=_dt(i * 3600),
                exit_time=_dt(i * 3600 + 3600),
                holding_seconds=3600,
            )
            for i in range(1, 3)
        ]
        stats = JournalStats.from_trades(losses)
        # losses: -50, -100 → abs average = 75
        assert stats.avg_loss == Decimal("75")

    def test_sharpe_none_for_single_trade(self):
        trade = _make_trade(net_pnl=Decimal("100"), r_multiple=Decimal("1"))
        stats = JournalStats.from_trades([trade])
        assert stats.sharpe is None

    def test_sharpe_computed_for_known_values(self):
        # r_multiples: [2.0, 2.0] → std=0, sharpe=None; use [1.0, 3.0] → mean=2, std=√2
        t1 = _make_trade(
            trade_id="s1",
            r_multiple=Decimal("1"),
            net_pnl=Decimal("50"),
            entry_time=_dt(0),
            exit_time=_dt(3600),
            holding_seconds=3600,
        )
        t2 = _make_trade(
            trade_id="s2",
            r_multiple=Decimal("3"),
            net_pnl=Decimal("150"),
            entry_time=_dt(3600),
            exit_time=_dt(7200),
            holding_seconds=3600,
        )
        stats = JournalStats.from_trades([t1, t2])
        expected = statistics.mean([1.0, 3.0]) / statistics.stdev([1.0, 3.0])
        assert stats.sharpe == pytest.approx(expected, rel=1e-5)

    def test_sharpe_none_when_all_r_values_identical(self):
        # std = 0, sharpe must be None
        trades = [
            _make_trade(
                trade_id=f"t{i}",
                r_multiple=Decimal("1"),
                net_pnl=Decimal("50"),
                entry_time=_dt(i * 3600),
                exit_time=_dt(i * 3600 + 3600),
                holding_seconds=3600,
            )
            for i in range(3)
        ]
        stats = JournalStats.from_trades(trades)
        assert stats.sharpe is None

    def test_max_drawdown_wins_then_losses(self):
        # 3 wins (+100 each) then 3 losses (-100 each)
        trades = []
        for i in range(3):
            trades.append(_make_trade(
                trade_id=f"w{i}",
                net_pnl=Decimal("100"),
                r_multiple=Decimal("1"),
                entry_time=_dt(i * 3600),
                exit_time=_dt(i * 3600 + 3600),
                holding_seconds=3600,
            ))
        for i in range(3, 6):
            trades.append(_make_trade(
                trade_id=f"l{i}",
                net_pnl=Decimal("-100"),
                r_multiple=Decimal("-1"),
                exit_reason=ExitReason.SL,
                entry_time=_dt(i * 3600),
                exit_time=_dt(i * 3600 + 3600),
                holding_seconds=3600,
            ))
        stats = JournalStats.from_trades(trades)
        # Peak = 300, trough = 0 → drawdown = 1.0
        assert stats.max_drawdown == pytest.approx(Decimal("1"), rel=Decimal("1e-6"))

    def test_total_fees_accumulated(self):
        t1 = _make_trade(trade_id="f1", entry_fee=Decimal("2"), exit_fee=Decimal("3"),
                         entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        t2 = _make_trade(trade_id="f2", entry_fee=Decimal("1.5"), exit_fee=Decimal("2.5"),
                         entry_time=_dt(3600), exit_time=_dt(7200), holding_seconds=3600)
        stats = JournalStats.from_trades([t1, t2])
        assert stats.total_fees == Decimal("9")  # 2+3+1.5+2.5

    def test_total_funding_accumulated(self):
        t1 = _make_trade(trade_id="u1", funding_paid=Decimal("0.5"),
                         entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        t2 = _make_trade(trade_id="u2", funding_paid=Decimal("1.5"),
                         entry_time=_dt(3600), exit_time=_dt(7200), holding_seconds=3600)
        stats = JournalStats.from_trades([t1, t2])
        assert stats.total_funding == Decimal("2")

    def test_gross_and_net_pnl_sum_correctly(self):
        t1 = _make_trade(trade_id="g1", gross_pnl=Decimal("100"), net_pnl=Decimal("95.5"),
                         entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        t2 = _make_trade(trade_id="g2", gross_pnl=Decimal("-50"), net_pnl=Decimal("-54.5"),
                         exit_reason=ExitReason.SL,
                         entry_time=_dt(3600), exit_time=_dt(7200), holding_seconds=3600)
        stats = JournalStats.from_trades([t1, t2])
        assert stats.gross_pnl == Decimal("50")
        assert stats.net_pnl == Decimal("41")


# ===========================================================================
# InMemoryJournalStore
# ===========================================================================

class TestInMemoryJournalStore:

    def test_record_and_get_roundtrip(self):
        store = InMemoryJournalStore()
        trade = _make_trade(trade_id="abc-123")
        store.record_trade(trade)
        assert store.get_trade("abc-123") is trade

    def test_get_raises_key_error_for_unknown(self):
        store = InMemoryJournalStore()
        with pytest.raises(KeyError):
            store.get_trade("nonexistent-id")

    def test_list_trades_returns_all_without_filters(self):
        store = InMemoryJournalStore()
        t1 = _make_trade(trade_id="t1", entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        t2 = _make_trade(trade_id="t2", entry_time=_dt(3600), exit_time=_dt(7200), holding_seconds=3600)
        store.record_trade(t1)
        store.record_trade(t2)
        result = store.list_trades()
        assert len(result) == 2

    def test_list_trades_sorted_ascending_by_entry_time(self):
        store = InMemoryJournalStore()
        # Insert in reverse order
        for i in reversed(range(5)):
            store.record_trade(_make_trade(
                trade_id=f"t{i}",
                entry_time=_dt(i * 3600),
                exit_time=_dt(i * 3600 + 3600),
                holding_seconds=3600,
            ))
        result = store.list_trades()
        times = [t.entry_time for t in result]
        assert times == sorted(times)

    def test_list_trades_filter_by_symbol(self):
        store = InMemoryJournalStore()
        btc = _make_trade(trade_id="btc1", symbol="BTCUSDT",
                          entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        eth = _make_trade(trade_id="eth1", symbol="ETHUSDT",
                          entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        store.record_trade(btc)
        store.record_trade(eth)
        result = store.list_trades(symbol="BTCUSDT")
        assert len(result) == 1
        assert result[0].symbol == "BTCUSDT"

    def test_list_trades_filter_by_strategy_version(self):
        store = InMemoryJournalStore()
        v1 = _make_trade(trade_id="v1a", strategy_version="v1",
                         entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        v2 = _make_trade(trade_id="v2a", strategy_version="v2",
                         entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        store.record_trade(v1)
        store.record_trade(v2)
        result = store.list_trades(strategy_version="v2")
        assert len(result) == 1
        assert result[0].strategy_version == "v2"

    def test_list_trades_filter_by_since(self):
        store = InMemoryJournalStore()
        early = _make_trade(trade_id="early", entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        late = _make_trade(trade_id="late", entry_time=_dt(7200), exit_time=_dt(10800), holding_seconds=3600)
        store.record_trade(early)
        store.record_trade(late)
        result = store.list_trades(since=_dt(3600))
        assert len(result) == 1
        assert result[0].trade_id == "late"

    def test_list_trades_filter_by_until(self):
        store = InMemoryJournalStore()
        early = _make_trade(trade_id="early", entry_time=_dt(0), exit_time=_dt(3600), holding_seconds=3600)
        late = _make_trade(trade_id="late", entry_time=_dt(7200), exit_time=_dt(10800), holding_seconds=3600)
        store.record_trade(early)
        store.record_trade(late)
        result = store.list_trades(until=_dt(3600))
        assert len(result) == 1
        assert result[0].trade_id == "early"

    def test_record_snapshot_and_list_roundtrip(self):
        store = InMemoryJournalStore()
        snap = _make_snapshot(timestamp=_dt(0))
        store.record_snapshot(snap)
        result = store.list_snapshots()
        assert len(result) == 1
        assert result[0] is snap

    def test_list_snapshots_filter_by_since(self):
        store = InMemoryJournalStore()
        s1 = _make_snapshot(timestamp=_dt(0))
        s2 = _make_snapshot(timestamp=_dt(7200))
        store.record_snapshot(s1)
        store.record_snapshot(s2)
        result = store.list_snapshots(since=_dt(3600))
        assert len(result) == 1
        assert result[0].timestamp == _dt(7200)

    def test_multiple_symbols_isolated(self):
        store = InMemoryJournalStore()
        for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
            store.record_trade(_make_trade(
                trade_id=sym,
                symbol=sym,
                entry_time=_dt(0),
                exit_time=_dt(3600),
                holding_seconds=3600,
            ))
        for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
            result = store.list_trades(symbol=sym)
            assert len(result) == 1
            assert result[0].symbol == sym

    def test_overwrite_trade_same_id(self):
        store = InMemoryJournalStore()
        t1 = _make_trade(trade_id="dup", net_pnl=Decimal("10"), r_multiple=Decimal("0.1"))
        t2 = _make_trade(trade_id="dup", net_pnl=Decimal("20"), r_multiple=Decimal("0.2"))
        store.record_trade(t1)
        store.record_trade(t2)
        assert store.get_trade("dup").net_pnl == Decimal("20")

    def test_list_snapshots_no_filter_returns_all(self):
        store = InMemoryJournalStore()
        for i in range(5):
            store.record_snapshot(_make_snapshot(timestamp=_dt(i * 60)))
        assert len(store.list_snapshots()) == 5
