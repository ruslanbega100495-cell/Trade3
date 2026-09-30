"""
Data source ABC and Bybit implementation.

Pipeline:
  SOURCE → NORMALIZATION → (quality.py) → (alignment.py) → (storage.py)

Sources do NOT apply quality checks — that is quality.py's responsibility.
Sources DO set available_at correctly for each record type.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone

from trading_engine.data.alignment import BYBIT_TO_INTERNAL, candle_available_at
from trading_engine.data.models import CandleRecord, FundingRecord, OIRecord
from trading_engine.exchange.base import Exchange

log = logging.getLogger(__name__)

_CANDLE_LIMIT = 200  # Bybit max bars per call


class DataSource(ABC):
    """Abstract market data fetcher."""

    @abstractmethod
    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        start_ms: int,
        end_ms: int,
    ) -> list[CandleRecord]:
        """
        Fetch closed OHLCV bars for symbol+timeframe in [start_ms, end_ms].
        timeframe must be in internal format: "M5", "H1", "H4", "D1", etc.
        Returns only closed bars, sorted ascending.
        available_at is set to close_time for every bar.
        """
        ...

    @abstractmethod
    def fetch_funding(
        self,
        symbol: str,
        start_ms: int,
        end_ms: int,
    ) -> list[FundingRecord]:
        """
        Fetch funding rate history. available_at = funding_time.
        """
        ...

    @abstractmethod
    def fetch_open_interest(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
    ) -> list[OIRecord]:
        """
        Fetch open interest history. available_at = timestamp.
        interval: Bybit OI interval string ("5min","15min","30min","1h","4h","1d").
        """
        ...


# Bybit internal timeframe → Bybit API interval string
_INTERNAL_TO_BYBIT: dict[str, str] = {v: k for k, v in BYBIT_TO_INTERNAL.items()}


class BybitDataSource(DataSource):
    """
    Bybit data source using the Exchange adapter.

    Handles large date ranges by splitting into multiple API calls.
    Raw KlineBar/FundingRate/OpenInterest → CandleRecord/FundingRecord/OIRecord.
    """

    def __init__(self, exchange: Exchange) -> None:
        self._exchange = exchange

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        start_ms: int,
        end_ms: int,
    ) -> list[CandleRecord]:
        """
        Paginate through [start_ms, end_ms].
        Each page: up to 200 bars. Advance start after each page.
        """
        bybit_interval = _INTERNAL_TO_BYBIT.get(timeframe)
        if bybit_interval is None:
            raise ValueError(f"Timeframe {timeframe!r} has no Bybit API mapping")

        from trading_engine.data.alignment import DATA_TF_MINUTES
        bar_ms = DATA_TF_MINUTES[timeframe] * 60 * 1000

        all_candles: list[CandleRecord] = []
        seen_ms: set[int] = set()
        window_start = start_ms

        while window_start < end_ms:
            bars = self._exchange.get_klines(
                symbol=symbol,
                interval=bybit_interval,
                limit=_CANDLE_LIMIT,
                start_time_ms=window_start,
                end_time_ms=end_ms,
            )
            if not bars:
                break

            for bar in bars:
                if bar.start_time_ms in seen_ms:
                    continue
                seen_ms.add(bar.start_time_ms)
                open_time = datetime.fromtimestamp(
                    bar.start_time_ms / 1000.0, tz=timezone.utc
                )
                close_time = candle_available_at(open_time, timeframe)
                all_candles.append(
                    CandleRecord(
                        symbol=symbol,
                        timeframe=timeframe,
                        open_time=open_time,
                        close_time=close_time,
                        available_at=close_time,
                        open=bar.open,
                        high=bar.high,
                        low=bar.low,
                        close=bar.close,
                        volume=bar.volume,
                        turnover=bar.turnover,
                    )
                )

            last_bar_ms = bars[-1].start_time_ms
            window_start = last_bar_ms + bar_ms

            if len(bars) < _CANDLE_LIMIT:
                break

        all_candles.sort(key=lambda c: c.open_time)
        return all_candles

    def fetch_funding(
        self,
        symbol: str,
        start_ms: int,
        end_ms: int,
    ) -> list[FundingRecord]:
        raw = self._exchange.get_funding_history(symbol, start_ms, end_ms)
        result: list[FundingRecord] = []
        for r in raw:
            ts = datetime.fromtimestamp(r.timestamp_ms / 1000.0, tz=timezone.utc)
            result.append(
                FundingRecord(
                    symbol=r.symbol,
                    funding_time=ts,
                    available_at=ts,
                    funding_rate=r.funding_rate,
                )
            )
        result.sort(key=lambda r: r.funding_time)
        return result

    def fetch_open_interest(
        self,
        symbol: str,
        interval: str,
        start_ms: int,
        end_ms: int,
    ) -> list[OIRecord]:
        raw = self._exchange.get_open_interest(symbol, interval, start_ms, end_ms)
        result: list[OIRecord] = []
        for r in raw:
            ts = datetime.fromtimestamp(r.timestamp_ms / 1000.0, tz=timezone.utc)
            result.append(
                OIRecord(
                    symbol=r.symbol,
                    timestamp=ts,
                    available_at=ts,
                    open_interest=r.open_interest,
                )
            )
        result.sort(key=lambda r: r.timestamp)
        return result
