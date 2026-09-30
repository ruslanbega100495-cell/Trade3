"""
Walk-forward analysis.

Splits candles into sequential (train, test) windows.
Runs the same strategy on each window independently.
Saves each window result separately.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Callable, Optional
import uuid

from trading_engine.backtest.engine import BacktestConfig, BacktestEngine
from trading_engine.backtest.models import BacktestResult
from trading_engine.data.models import CandleRecord, FundingRecord
from trading_engine.journal.store import InMemoryJournalStore, JournalStats
from trading_engine.research.models import (
    DataSplit, ExperimentMetrics, ResearchError, SplitType, _compute_hash
)

StrategyFn = Callable


@dataclass(frozen=True)
class WalkForwardWindow:
    """One window of a walk-forward run."""
    window_id: str                 # e.g. "WF-01", "WF-02"
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime
    train_candle_count: int
    test_candle_count: int
    metrics: Optional[ExperimentMetrics]
    status: str                    # "COMPLETED" | "FAILED" | "SKIPPED"
    error: Optional[str]


@dataclass(frozen=True)
class WalkForwardResult:
    """Aggregate result of all walk-forward windows."""
    hypothesis_id: str
    total_windows: int
    completed_windows: int
    failed_windows: int
    windows: tuple[WalkForwardWindow, ...]
    # Aggregate across all completed windows
    aggregate_win_rate: Optional[float]
    aggregate_profit_factor: Optional[float]
    aggregate_net_pnl: Optional[Decimal]
    profitable_windows: int        # windows with net_pnl > 0
    window_win_rate: float         # fraction of windows that were profitable


class WalkForwardEngine:
    """
    Splits candles into rolling (train, test) windows and runs strategy on each.

    Parameters:
    - train_bars: number of candles in the training window
    - test_bars: number of candles in the test window
    - step_bars: step size (defaults to test_bars = non-overlapping)
    - purge_bars: bars to exclude between train end and test start (embargo)

    No parameter optimization. Same parameters on every window.
    """

    def __init__(
        self,
        candles: list[CandleRecord],
        strategy: StrategyFn,
        backtest_config: BacktestConfig,
        hypothesis_id: str,
        train_bars: int,
        test_bars: int,
        step_bars: Optional[int] = None,
        purge_bars: int = 0,
        funding_records: Optional[list[FundingRecord]] = None,
    ):
        if train_bars <= 0 or test_bars <= 0:
            raise ResearchError("train_bars and test_bars must be > 0")
        if purge_bars < 0:
            raise ResearchError("purge_bars must be >= 0")
        if step_bars is not None and step_bars <= 0:
            raise ResearchError("step_bars must be > 0 if provided")
        self._candles = sorted(candles, key=lambda c: c.open_time)
        self._strategy = strategy
        self._config = backtest_config
        self._hypothesis_id = hypothesis_id
        self._train_bars = train_bars
        self._test_bars = test_bars
        self._step_bars = step_bars if step_bars is not None else test_bars
        self._purge_bars = purge_bars
        self._funding = funding_records or []

    def run(self) -> WalkForwardResult:
        windows: list[WalkForwardWindow] = []
        candles = self._candles
        total = len(candles)
        window_num = 0
        pos = 0

        while pos + self._train_bars + self._purge_bars + self._test_bars <= total:
            window_num += 1
            wid = f"WF-{window_num:02d}"
            train_slice = candles[pos: pos + self._train_bars]
            test_start_idx = pos + self._train_bars + self._purge_bars
            test_slice = candles[test_start_idx: test_start_idx + self._test_bars]

            if len(test_slice) < self._test_bars:
                break

            metrics = None
            status = "COMPLETED"
            error = None
            try:
                engine = BacktestEngine(
                    candles=test_slice,
                    strategy=self._strategy,
                    funding_records=self._funding,
                    config=self._config,
                )
                engine.run()
                trades = engine.journal.list_trades()
                jstats = JournalStats.from_trades(trades)
                metrics = ExperimentMetrics.from_journal_stats(jstats, trades)
            except Exception as exc:
                status = "FAILED"
                error = str(exc)

            windows.append(WalkForwardWindow(
                window_id=wid,
                train_start=train_slice[0].open_time,
                train_end=train_slice[-1].close_time,
                test_start=test_slice[0].open_time,
                test_end=test_slice[-1].close_time,
                train_candle_count=len(train_slice),
                test_candle_count=len(test_slice),
                metrics=metrics,
                status=status,
                error=error,
            ))
            pos += self._step_bars

        completed = [w for w in windows if w.status == "COMPLETED" and w.metrics is not None]
        failed = [w for w in windows if w.status == "FAILED"]
        profitable = [w for w in completed if w.metrics and w.metrics.net_pnl > 0]

        agg_wr = None
        agg_pf = None
        agg_pnl = None
        if completed:
            agg_wr = sum(w.metrics.win_rate for w in completed if w.metrics) / len(completed)
            pf_vals = [w.metrics.profit_factor for w in completed if w.metrics and w.metrics.profit_factor != float('inf')]
            agg_pf = sum(pf_vals) / len(pf_vals) if pf_vals else None
            agg_pnl = sum((w.metrics.net_pnl for w in completed if w.metrics), Decimal(0))

        return WalkForwardResult(
            hypothesis_id=self._hypothesis_id,
            total_windows=len(windows),
            completed_windows=len(completed),
            failed_windows=len(failed),
            windows=tuple(windows),
            aggregate_win_rate=agg_wr,
            aggregate_profit_factor=agg_pf,
            aggregate_net_pnl=agg_pnl,
            profitable_windows=len(profitable),
            window_win_rate=len(profitable) / len(completed) if completed else 0.0,
        )
