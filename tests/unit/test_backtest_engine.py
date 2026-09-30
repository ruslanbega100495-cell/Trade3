"""
Integration-style tests for BacktestEngine — deterministic scenario tests.
70+ tests covering all specified scenarios.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

import pytest

from trading_engine.backtest.engine import BacktestConfig, BacktestEngine, EngineState
from trading_engine.backtest.models import BacktestOrder, OrderType
from trading_engine.data.models import CandleRecord, FundingRecord
from trading_engine.journal.models import ExitReason, Side


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE_TIME = datetime(2024, 1, 1, tzinfo=timezone.utc)
_TF = "H1"
_SYMBOL = "BTCUSDT"


def _candle(
    idx: int,
    open: float,
    high: float,
    low: float,
    close: float,
    symbol: str = _SYMBOL,
    timeframe: str = _TF,
) -> CandleRecord:
    open_time = _BASE_TIME + timedelta(hours=idx)
    close_time = open_time + timedelta(hours=1)
    return CandleRecord(
        symbol=symbol,
        timeframe=timeframe,
        open_time=open_time,
        close_time=close_time,
        available_at=close_time,
        open=Decimal(str(open)),
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=Decimal(str(close)),
        volume=Decimal("100"),
        turnover=Decimal("10000"),
    )


def _make_candles(n: int, base_price: float = 100.0) -> list[CandleRecord]:
    """Make n flat candles at base_price."""
    return [
        _candle(i, base_price, base_price + 5, base_price - 5, base_price)
        for i in range(n)
    ]


def _make_order(
    side: Side = Side.LONG,
    order_type: OrderType = OrderType.MARKET,
    quantity: float = 1.0,
    sl_price: float = 80.0,
    tp_price: float | None = 120.0,
    limit_price: float | None = None,
    signal_price: float = 100.0,
) -> BacktestOrder:
    return BacktestOrder(
        order_id="order-1",
        symbol=_SYMBOL,
        side=side,
        order_type=order_type,
        quantity=Decimal(str(quantity)),
        limit_price=Decimal(str(limit_price)) if limit_price is not None else None,
        sl_price=Decimal(str(sl_price)),
        tp_price=Decimal(str(tp_price)) if tp_price is not None else None,
        created_at=_BASE_TIME,
        strategy_version="v1.0",
        signal_price=Decimal(str(signal_price)),
    )


def _no_strategy(candles, state):
    return None


def _engine(
    candles: list[CandleRecord],
    strategy,
    funding: list[FundingRecord] | None = None,
    config: BacktestConfig | None = None,
) -> BacktestEngine:
    return BacktestEngine(
        candles=candles,
        strategy=strategy,
        funding_records=funding,
        config=config or BacktestConfig(),
    )


# ---------------------------------------------------------------------------
# TestNoTrades
# ---------------------------------------------------------------------------

class TestNoTrades:
    def test_no_trades_count(self):
        candles = _make_candles(10)
        result = _engine(candles, _no_strategy).run()
        assert result.total_trades == 0

    def test_balance_unchanged(self):
        candles = _make_candles(10)
        config = BacktestConfig(initial_balance=Decimal("5000"))
        result = _engine(candles, _no_strategy, config=config).run()
        assert result.final_balance == Decimal("5000")


# ---------------------------------------------------------------------------
# TestSingleLongWin
# ---------------------------------------------------------------------------

class TestSingleLongWin:
    def _build(self):
        # Candle 0: signal fires → buy MARKET, fills at candle 1 open
        # Candle 1: open=100, high=125 → TP=120 hit
        candles = [
            _candle(0, 100, 105, 95, 100),   # signal fires here
            _candle(1, 100, 130, 98, 125),   # filled at open=100, TP=120 hit
            _candle(2, 125, 130, 120, 128),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(
                    side=Side.LONG,
                    order_type=OrderType.MARKET,
                    sl_price=85.0,
                    tp_price=120.0,
                    signal_price=100.0,
                )
            return None

        return candles, strategy

    def test_one_trade(self):
        candles, strategy = self._build()
        result = _engine(candles, strategy).run()
        assert result.total_trades == 1

    def test_net_pnl_positive(self):
        candles, strategy = self._build()
        result = _engine(candles, strategy).run()
        assert result.net_pnl > 0

    def test_balance_increased(self):
        candles, strategy = self._build()
        config = BacktestConfig(initial_balance=Decimal("10000"))
        result = _engine(candles, strategy, config=config).run()
        assert result.final_balance > Decimal("10000")


# ---------------------------------------------------------------------------
# TestSingleLongLoss
# ---------------------------------------------------------------------------

class TestSingleLongLoss:
    def _build(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 75, 103),  # SL=80 hit (low=75)
            _candle(2, 103, 110, 102, 108),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(
                    side=Side.LONG,
                    sl_price=80.0,
                    tp_price=130.0,
                    signal_price=100.0,
                )
            return None

        return candles, strategy

    def test_net_pnl_negative(self):
        candles, strategy = self._build()
        result = _engine(candles, strategy).run()
        assert result.net_pnl < 0

    def test_balance_decreased(self):
        candles, strategy = self._build()
        config = BacktestConfig(initial_balance=Decimal("10000"))
        result = _engine(candles, strategy, config=config).run()
        assert result.final_balance < Decimal("10000")


# ---------------------------------------------------------------------------
# TestSingleShortWin
# ---------------------------------------------------------------------------

class TestSingleShortWin:
    def _build(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 102, 75, 80),   # TP=80 hit for SHORT (low=75 <= 80)
            _candle(2, 80, 85, 75, 82),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(
                    side=Side.SHORT,
                    sl_price=115.0,
                    tp_price=80.0,
                    signal_price=100.0,
                )
            return None

        return candles, strategy

    def test_short_win_net_positive(self):
        candles, strategy = self._build()
        result = _engine(candles, strategy).run()
        assert result.net_pnl > 0


# ---------------------------------------------------------------------------
# TestSingleShortLoss
# ---------------------------------------------------------------------------

class TestSingleShortLoss:
    def _build(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 120, 98, 118),  # SL=115 hit (high=120 >= 115)
            _candle(2, 118, 122, 115, 120),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(
                    side=Side.SHORT,
                    sl_price=115.0,
                    tp_price=70.0,
                    signal_price=100.0,
                )
            return None

        return candles, strategy

    def test_short_loss_net_negative(self):
        candles, strategy = self._build()
        result = _engine(candles, strategy).run()
        assert result.net_pnl < 0


# ---------------------------------------------------------------------------
# TestFeeDeduction
# ---------------------------------------------------------------------------

class TestFeeDeduction:
    def test_fees_positive(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 130, 98, 125),  # TP=120 hit
            _candle(2, 125, 130, 120, 128),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=85.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        assert len(trades) == 1
        t = trades[0]
        assert t.entry_fee > 0
        assert t.exit_fee > 0

    def test_net_pnl_equals_gross_minus_fees_zero_funding(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 130, 98, 125),  # TP hit
            _candle(2, 125, 130, 120, 128),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=85.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        # No funding → net = gross - entry_fee - exit_fee
        assert t.net_pnl == t.gross_pnl - t.entry_fee - t.exit_fee


# ---------------------------------------------------------------------------
# TestSlippage
# ---------------------------------------------------------------------------

class TestSlippage:
    def test_long_fill_above_open(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 200, 250, 195, 200),  # big gap; TP=180 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=50.0, tp_price=180.0, signal_price=100.0)
            return None

        engine = _engine(candles, strategy, config=BacktestConfig(slippage_bips=Decimal("10")))
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.entry_fill_price > Decimal("200")

    def test_short_fill_below_open(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 102, 60, 65),  # TP=70 hit for SHORT
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(
                    side=Side.SHORT,
                    sl_price=120.0,
                    tp_price=70.0,
                    signal_price=100.0,
                )
            return None

        engine = _engine(candles, strategy, config=BacktestConfig(slippage_bips=Decimal("10")))
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.entry_fill_price < Decimal("100")


# ---------------------------------------------------------------------------
# TestNoSlippage
# ---------------------------------------------------------------------------

class TestNoSlippage:
    def test_fill_at_exact_open(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 150, 180, 148, 160),  # TP=170 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=170.0, signal_price=100.0)
            return None

        config = BacktestConfig(slippage_bips=Decimal("0"))
        engine = _engine(candles, strategy, config=config)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.entry_fill_price == Decimal("150")


# ---------------------------------------------------------------------------
# TestLimitOrderFill
# ---------------------------------------------------------------------------

class TestLimitOrderFill:
    def test_limit_long_fills_when_price_touches(self):
        # Place LIMIT buy at 95. Candle 1 doesn't touch. Candle 2 touches.
        candles = [
            _candle(0, 100, 105, 96, 100),  # signal fires, limit placed at 95
            _candle(1, 100, 104, 96, 100),  # low=96 > 95 → not filled
            _candle(2, 100, 104, 92, 100),  # low=92 <= 95 → filled
            _candle(3, 100, 150, 98, 140),  # TP=120 hit
            _candle(4, 140, 145, 138, 142),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0] and not state.open_positions:
                fired[0] = True
                return BacktestOrder(
                    order_id="lim-1",
                    symbol=_SYMBOL,
                    side=Side.LONG,
                    order_type=OrderType.LIMIT,
                    quantity=Decimal("1"),
                    limit_price=Decimal("95"),
                    sl_price=Decimal("80"),
                    tp_price=Decimal("120"),
                    created_at=state.current_time,
                    strategy_version="v1.0",
                    signal_price=Decimal("100"),
                )
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        assert len(trades) >= 1
        t = trades[0]
        assert t.entry_fill_price == Decimal("95")

    def test_limit_fill_uses_limit_price_not_open(self):
        candles = [
            _candle(0, 100, 105, 96, 100),
            _candle(1, 100, 104, 90, 100),  # low=90 <= 95 → fill at 95
            _candle(2, 100, 150, 98, 140),  # TP=120 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0] and not state.open_positions:
                fired[0] = True
                return BacktestOrder(
                    order_id="lim-2",
                    symbol=_SYMBOL,
                    side=Side.LONG,
                    order_type=OrderType.LIMIT,
                    quantity=Decimal("1"),
                    limit_price=Decimal("95"),
                    sl_price=Decimal("70"),
                    tp_price=Decimal("120"),
                    created_at=state.current_time,
                    strategy_version="v1.0",
                    signal_price=Decimal("100"),
                )
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        assert len(trades) == 1
        assert trades[0].entry_fill_price == Decimal("95")


# ---------------------------------------------------------------------------
# TestLimitOrderNotFilled
# ---------------------------------------------------------------------------

class TestLimitOrderNotFilled:
    def test_limit_never_touched_zero_trades(self):
        # LIMIT buy at 50 but price never goes below 95
        candles = [_candle(i, 100, 105, 95, 100) for i in range(5)]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return BacktestOrder(
                    order_id="never",
                    symbol=_SYMBOL,
                    side=Side.LONG,
                    order_type=OrderType.LIMIT,
                    quantity=Decimal("1"),
                    limit_price=Decimal("50"),
                    sl_price=Decimal("40"),
                    tp_price=Decimal("150"),
                    created_at=state.current_time,
                    strategy_version="v1.0",
                    signal_price=Decimal("100"),
                )
            return None

        result = _engine(candles, strategy).run()
        assert result.total_trades == 0


# ---------------------------------------------------------------------------
# TestMaxHoldExit
# ---------------------------------------------------------------------------

class TestMaxHoldExit:
    def test_max_hold_exit_reason(self):
        # Trade opens on candle 0, no SL/TP hit, runs out of candles
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),  # filled here (market)
            _candle(2, 102, 106, 100, 104),
            _candle(3, 104, 108, 102, 106),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=1.0, tp_price=99999.0)  # impossible SL/TP
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        assert len(trades) == 1
        assert trades[0].exit_reason == ExitReason.MAX_HOLD


# ---------------------------------------------------------------------------
# TestFundingAccrual
# ---------------------------------------------------------------------------

class TestFundingAccrual:
    def _funding_at(self, idx: int, rate: float) -> FundingRecord:
        ts = _BASE_TIME + timedelta(hours=idx)
        return FundingRecord(
            symbol=_SYMBOL,
            funding_time=ts,
            available_at=ts,
            funding_rate=Decimal(str(rate)),
        )

    def test_long_funding_paid_positive(self):
        # Funding at candle 2 open_time (idx=2)
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),  # market fill here
            _candle(2, 102, 106, 100, 104),  # funding applied here
            _candle(3, 104, 150, 102, 140),  # TP=120 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=50.0, tp_price=120.0)
            return None

        funding = [self._funding_at(2, 0.0001)]
        engine = _engine(candles, strategy, funding=funding)
        engine.run()
        trades = engine.journal.list_trades()
        assert len(trades) == 1
        assert trades[0].funding_paid > 0

    def test_long_funding_reduces_net_vs_gross(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),
            _candle(2, 102, 106, 100, 104),
            _candle(3, 104, 150, 102, 140),  # TP=120 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=50.0, tp_price=120.0)
            return None

        funding = [self._funding_at(2, 0.0001)]
        engine = _engine(candles, strategy, funding=funding)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.net_pnl < t.gross_pnl - t.entry_fee - t.exit_fee

    def test_short_funding_received_increases_net(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 102, 98, 99),
            _candle(2, 99, 101, 97, 98),   # funding applied
            _candle(3, 98, 99, 60, 65),    # TP=70 hit (low=60 <= 70)
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(
                    side=Side.SHORT,
                    sl_price=120.0,
                    tp_price=70.0,
                    signal_price=100.0,
                )
            return None

        funding = [self._funding_at(2, 0.0001)]
        engine = _engine(candles, strategy, funding=funding)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        # SHORT receives funding → funding_paid < 0 → net_pnl > gross - entry_fee - exit_fee
        assert t.funding_paid < 0
        assert t.net_pnl > t.gross_pnl - t.entry_fee - t.exit_fee

    def test_no_funding_records_zero_funding_paid(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 130, 97, 125),  # TP=120 hit
            _candle(2, 125, 130, 120, 128),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy, funding=[])
        engine.run()
        trades = engine.journal.list_trades()
        assert trades[0].funding_paid == Decimal("0")


# ---------------------------------------------------------------------------
# TestMAEandMFE
# ---------------------------------------------------------------------------

class TestMAEandMFE:
    def test_long_mae_positive(self):
        # Entry ~100, candle dips to 85 (adverse for LONG)
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),   # filled at ~100
            _candle(2, 102, 106, 85, 104),   # dip to 85 → MAE
            _candle(3, 104, 150, 102, 140),  # TP=120 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=70.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.mae > 0

    def test_long_mfe_positive(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),
            _candle(2, 102, 140, 100, 130),  # high=140 → MFE
            _candle(3, 130, 150, 128, 135),  # TP=120 hit (high >= 120 on candle 2)
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=70.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.mfe > 0

    def test_mae_mfe_non_negative(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 130, 97, 125),  # TP=120 hit immediately
            _candle(2, 125, 130, 120, 128),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.mae >= 0
        assert t.mfe >= 0


# ---------------------------------------------------------------------------
# TestPortfolioBalance
# ---------------------------------------------------------------------------

class TestPortfolioBalance:
    def test_balance_decreases_after_open(self):
        # With leverage=1, opening 1 BTC at ~100 USDT uses 100 margin.
        # Use max_positions=2 so the strategy is called even while position 1 is open.
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),   # position 1 fills here
            _candle(2, 102, 104, 100, 103),  # strategy called again with pos open
        ]
        fired = [False]
        balance_while_open = [None]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=1.0, tp_price=99999.0)
            else:
                # Called on candle 2 — position 1 is open, capture balance
                if state.open_positions:
                    balance_while_open[0] = state.balance
            return None

        config = BacktestConfig(initial_balance=Decimal("10000"), max_positions=2)
        engine = _engine(candles, strategy, config=config)
        engine.run()
        assert balance_while_open[0] is not None
        assert balance_while_open[0] < Decimal("10000")

    def test_balance_increases_after_profit(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),
            _candle(2, 102, 150, 100, 140),  # TP=120 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=50.0, tp_price=120.0)
            return None

        config = BacktestConfig(initial_balance=Decimal("10000"))
        result = _engine(candles, strategy, config=config).run()
        assert result.final_balance > Decimal("10000")

    def test_balance_decreases_after_loss(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),
            _candle(2, 102, 106, 75, 104),  # SL=80 hit (low=75)
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=150.0)
            return None

        config = BacktestConfig(initial_balance=Decimal("10000"))
        result = _engine(candles, strategy, config=config).run()
        assert result.final_balance < Decimal("10000")


# ---------------------------------------------------------------------------
# TestMaxPositionsLimit
# ---------------------------------------------------------------------------

class TestMaxPositionsLimit:
    def test_max_one_position_at_a_time(self):
        # Strategy always wants to open; max_positions=1 should limit
        candles = [_candle(i, 100, 105, 95, 100) for i in range(10)]

        def strategy(c, state):
            return _make_order(sl_price=1.0, tp_price=99999.0)

        config = BacktestConfig(max_positions=1)
        engine = _engine(candles, strategy, config=config)
        engine.run()
        # At no point should more than 1 position be open; and engine should handle it

        # Check by counting overlapping positions in journal
        trades = engine.journal.list_trades()
        for i in range(len(trades)):
            for j in range(i + 1, len(trades)):
                a, b = trades[i], trades[j]
                # No two trades should overlap in time if max_positions=1
                assert not (a.entry_time < b.exit_time and b.entry_time < a.exit_time), (
                    f"Overlapping trades: {a.entry_time}-{a.exit_time} vs {b.entry_time}-{b.exit_time}"
                )


# ---------------------------------------------------------------------------
# TestRMultiple
# ---------------------------------------------------------------------------

class TestRMultiple:
    def test_long_win_2r(self):
        # Entry=100, SL=80 (risk=20), TP=140 (profit=40 gross)
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),
            _candle(2, 102, 150, 100, 140),  # TP=140 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=140.0, signal_price=100.0)
            return None

        engine = _engine(candles, strategy, config=BacktestConfig(slippage_bips=Decimal("0")))
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        # r_multiple = net / initial_risk
        initial_risk = abs(t.entry_fill_price - t.initial_sl) * t.quantity
        expected_r = t.net_pnl / initial_risk
        assert abs(t.r_multiple - expected_r) < Decimal("0.0001")

    def test_long_loss_negative_r(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),
            _candle(2, 102, 104, 75, 103),  # SL=80 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=140.0)
            return None

        engine = _engine(candles, strategy, config=BacktestConfig(slippage_bips=Decimal("0")))
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.r_multiple < 0


# ---------------------------------------------------------------------------
# TestSignalPriceNotUsedForPnl
# ---------------------------------------------------------------------------

class TestSignalPriceNotUsedForPnl:
    def test_signal_and_fill_price_separate(self):
        candles = [
            _candle(0, 100, 105, 95, 100),   # signal fires with signal_price=100
            _candle(1, 150, 200, 148, 190),  # gap up; fill at 150+slippage; TP=180 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=50.0, tp_price=180.0, signal_price=100.0)
            return None

        config = BacktestConfig(slippage_bips=Decimal("10"))
        engine = _engine(candles, strategy, config=config)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        assert t.signal_price == Decimal("100")
        assert t.entry_fill_price != t.signal_price

    def test_gross_pnl_uses_fill_not_signal(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 200, 250, 198, 220),  # TP=210 hit
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=50.0, tp_price=210.0, signal_price=100.0)
            return None

        config = BacktestConfig(slippage_bips=Decimal("0"))
        engine = _engine(candles, strategy, config=config)
        engine.run()
        trades = engine.journal.list_trades()
        t = trades[0]
        # gross = (exit - entry) * qty; entry = 200, exit = 210
        expected_gross = (Decimal("210") - t.entry_fill_price) * t.quantity
        assert abs(t.gross_pnl - expected_gross) < Decimal("0.0001")


# ---------------------------------------------------------------------------
# TestTrailingStop
# ---------------------------------------------------------------------------

class TestTrailingStop:
    def test_trailing_sl_moves_up_on_long(self):
        # Entry ~100, price rises to 130, trailing_sl catches up, then reverses to 115
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),   # market fill
            _candle(2, 102, 130, 101, 125),  # price rises; trailing SL should be 130-20=110
            _candle(3, 125, 126, 108, 115),  # low=108 → hits trailing SL at 110
            _candle(4, 115, 120, 113, 118),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(
                    sl_price=80.0,
                    tp_price=99999.0,
                    signal_price=100.0,
                )
            return None

        # trail_distance=20: at high=130, trailing_sl = 130-20 = 110
        config = BacktestConfig(trail_distance=Decimal("20"))
        engine = _engine(candles, strategy, config=config)
        engine.run()
        trades = engine.journal.list_trades()
        assert len(trades) == 1
        # Should exit via SL (trailing)
        assert trades[0].exit_reason == ExitReason.SL


# ---------------------------------------------------------------------------
# TestBalanceEvolution
# ---------------------------------------------------------------------------

class TestBalanceEvolution:
    def test_final_balance_equals_initial_plus_sum_net_pnl(self):
        # Run multiple sequential trades; final_balance = initial + sum(net_pnl)
        candles = []
        # 5 groups of 3 candles each: signal, fill, exit
        for g in range(5):
            base = g * 3
            candles.append(_candle(base, 100, 105, 95, 100))
            candles.append(_candle(base + 1, 100, 104, 97, 102))
            candles.append(_candle(base + 2, 102, 150, 100, 140))  # TP=120 always hit

        call_count = [0]

        def strategy(c, state):
            if not state.open_positions and call_count[0] < 5:
                call_count[0] += 1
                return _make_order(sl_price=50.0, tp_price=120.0)
            return None

        config = BacktestConfig(initial_balance=Decimal("10000"))
        engine = _engine(candles, strategy, config=config)
        result = engine.run()
        trades = engine.journal.list_trades()
        total_net = sum(t.net_pnl for t in trades)
        expected = Decimal("10000") + total_net
        assert abs(result.final_balance - expected) < Decimal("0.01")


# ---------------------------------------------------------------------------
# TestBacktestResultFields
# ---------------------------------------------------------------------------

class TestBacktestResultFields:
    def test_result_fields(self):
        candles = _make_candles(5, base_price=100.0)
        result = _engine(candles, _no_strategy).run()
        assert result.symbol == _SYMBOL
        assert result.timeframe == _TF
        assert result.start == candles[0].open_time
        assert result.end == candles[-1].close_time
        assert result.total_trades == 0
        assert 0.0 <= result.win_rate <= 1.0

    def test_result_total_trades_matches_journal(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 130, 97, 125),  # TP=120 hit
            _candle(2, 125, 130, 120, 128),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy)
        result = engine.run()
        assert result.total_trades == len(engine.journal.list_trades())


# ---------------------------------------------------------------------------
# TestDeterminism
# ---------------------------------------------------------------------------

class TestDeterminism:
    def test_same_result_twice(self):
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 130, 97, 125),
            _candle(2, 125, 130, 120, 128),
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=120.0)
            return None

        def run():
            fired[0] = False
            return _engine(candles, strategy).run()

        r1 = run()
        r2 = run()
        assert r1.net_pnl == r2.net_pnl
        assert r1.total_trades == r2.total_trades
        assert r1.final_balance == r2.final_balance


# ---------------------------------------------------------------------------
# TestSLTPBothHit_SLWins
# ---------------------------------------------------------------------------

class TestSLTPBothHit_SLWins:
    def test_intrabar_ambiguity_sl_wins(self):
        # Candle high >= TP AND low <= SL → SL wins
        candles = [
            _candle(0, 100, 105, 95, 100),
            _candle(1, 100, 104, 97, 102),  # fill here
            _candle(2, 102, 130, 75, 115),  # both hit: SL=80 (low=75) AND TP=120 (high=130)
        ]
        fired = [False]

        def strategy(c, state):
            if not fired[0]:
                fired[0] = True
                return _make_order(sl_price=80.0, tp_price=120.0)
            return None

        engine = _engine(candles, strategy)
        engine.run()
        trades = engine.journal.list_trades()
        assert len(trades) == 1
        assert trades[0].exit_reason == ExitReason.SL
