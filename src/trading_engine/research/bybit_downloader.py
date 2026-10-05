"""
Research-only Bybit historical data downloader.
NOT for live execution. Separate from exchange adapter.

Uses Bybit public API (no auth needed for klines).
Paginates through the full requested period.
Saves raw + processed datasets.
"""
from __future__ import annotations
import hashlib, json, os, time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Optional

from trading_engine.data.alignment import candle_available_at, DATA_TF_MINUTES
from trading_engine.data.models import CandleRecord
from trading_engine.data.quality import DataValidator
from trading_engine.data.storage import compute_candle_hash, build_candle_dataset_meta

try:
    from pybit.unified_trading import HTTP
except ImportError:
    HTTP = None  # type: ignore[assignment,misc]


BYBIT_TO_INTERNAL = {
    "1": "M1", "3": "M3", "5": "M5", "15": "M15", "30": "M30",
    "60": "H1", "120": "H2", "240": "H4", "360": "H6", "720": "H12",
    "D": "D1", "W": "W1",
}
INTERNAL_TO_BYBIT = {v: k for k, v in BYBIT_TO_INTERNAL.items()}


@dataclass
class DownloadResult:
    symbol: str
    timeframe: str          # internal: "H4"
    start: datetime
    end: datetime
    candles: list[CandleRecord]
    raw_count: int
    quality_issues: list    # list of QualityIssue
    duplicates_removed: int
    invalid_removed: int
    dataset_hash: str
    download_time: datetime
    source: str = "bybit"
    success: bool = True
    error: Optional[str] = None


def download_candles(
    symbol: str,
    timeframe: str,          # internal format: "H4"
    start: datetime,         # UTC aware
    end: datetime,           # UTC aware
    rate_limit_delay: float = 0.2,
) -> DownloadResult:
    """
    Download historical OHLCV candles from Bybit public API.
    Uses pagination to get the full period.
    Only returns CLOSED candles.
    """
    bybit_tf = INTERNAL_TO_BYBIT.get(timeframe)
    if bybit_tf is None:
        return DownloadResult(
            symbol=symbol, timeframe=timeframe, start=start, end=end,
            candles=[], raw_count=0, quality_issues=[], duplicates_removed=0,
            invalid_removed=0, dataset_hash="", download_time=datetime.now(timezone.utc),
            success=False, error=f"Unknown timeframe: {timeframe}",
        )

    if HTTP is None:
        return DownloadResult(
            symbol=symbol, timeframe=timeframe, start=start, end=end,
            candles=[], raw_count=0, quality_issues=[], duplicates_removed=0,
            invalid_removed=0, dataset_hash="", download_time=datetime.now(timezone.utc),
            success=False, error="pybit not installed. Run: pip install pybit",
        )

    session = HTTP(testnet=False)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    bar_ms = DATA_TF_MINUTES[timeframe] * 60 * 1000

    all_raw: dict[int, dict] = {}   # start_ms → raw row, dedup by key
    # Bybit returns candles in DESCENDING order. We paginate backward:
    # start with end_ms and walk toward start_ms using the oldest ts as the new end.
    current_end = end_ms
    max_retries = 3

    while current_end > start_ms:
        for attempt in range(max_retries):
            try:
                resp = session.get_kline(
                    category="linear",
                    symbol=symbol,
                    interval=bybit_tf,
                    start=start_ms,
                    end=current_end,
                    limit=200,
                )
                break
            except Exception as exc:
                if attempt == max_retries - 1:
                    return DownloadResult(
                        symbol=symbol, timeframe=timeframe, start=start, end=end,
                        candles=[], raw_count=0, quality_issues=[],
                        duplicates_removed=0, invalid_removed=0,
                        dataset_hash="", download_time=datetime.now(timezone.utc),
                        success=False, error=f"API error after {max_retries} retries: {exc}",
                    )
                time.sleep(1.0)

        if resp.get("retCode") != 0:
            return DownloadResult(
                symbol=symbol, timeframe=timeframe, start=start, end=end,
                candles=[], raw_count=0, quality_issues=[],
                duplicates_removed=0, invalid_removed=0,
                dataset_hash="", download_time=datetime.now(timezone.utc),
                success=False,
                error=f"Bybit retCode={resp.get('retCode')} msg={resp.get('retMsg')}",
            )

        rows = resp.get("result", {}).get("list", [])
        if not rows:
            break

        for row in rows:
            # Bybit returns [startTime, open, high, low, close, volume, turnover]
            ts_ms = int(row[0])
            if ts_ms < start_ms or ts_ms >= end_ms:
                continue
            all_raw[ts_ms] = row

        # Backward pagination: oldest timestamp in this batch becomes the new end.
        # Subtract 1 ms so we don't re-fetch the same candle.
        oldest_ts = min(int(r[0]) for r in rows)
        current_end = oldest_ts - 1

        if len(rows) < 200:
            break   # last page (fewer than limit means we reached the start)

        if rate_limit_delay > 0:
            time.sleep(rate_limit_delay)

    download_time = datetime.now(timezone.utc)
    raw_count = len(all_raw)

    # Convert to CandleRecord (closed candles only, exclude current open bar)
    now_ms = int(download_time.timestamp() * 1000)
    candles_raw: list[CandleRecord] = []
    for ts_ms in sorted(all_raw.keys()):
        row = all_raw[ts_ms]
        open_time = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
        close_time = candle_available_at(open_time, timeframe)
        close_ts_ms = int(close_time.timestamp() * 1000)

        # Exclude unfinished (open) candles
        if close_ts_ms > now_ms:
            continue

        try:
            c = CandleRecord(
                symbol=symbol,
                timeframe=timeframe,
                open_time=open_time,
                close_time=close_time,
                available_at=close_time,
                open=Decimal(str(row[1])),
                high=Decimal(str(row[2])),
                low=Decimal(str(row[3])),
                close=Decimal(str(row[4])),
                volume=Decimal(str(row[5])),
                turnover=Decimal(str(row[6])),
            )
            candles_raw.append(c)
        except Exception:
            pass

    # Data quality checks using existing validator
    validator = DataValidator()
    quality_issues = validator.validate_candles(candles_raw, check_gaps=True)

    # Remove strict invalids: duplicates + invalid prices
    seen_times: set = set()
    valid_candles: list[CandleRecord] = []
    dups = 0
    invalids = 0
    issue_times_price = {
        qi.index for qi in quality_issues
        if hasattr(qi, 'index') and qi.issue_type.value in ("INVALID_PRICE", "INVALID_VOLUME")
    }
    for i, c in enumerate(candles_raw):
        if c.open_time in seen_times:
            dups += 1
            continue
        if i in issue_times_price:
            invalids += 1
            continue
        seen_times.add(c.open_time)
        valid_candles.append(c)

    dataset_hash = compute_candle_hash(valid_candles)

    return DownloadResult(
        symbol=symbol,
        timeframe=timeframe,
        start=valid_candles[0].open_time if valid_candles else start,
        end=valid_candles[-1].close_time if valid_candles else end,
        candles=valid_candles,
        raw_count=raw_count,
        quality_issues=quality_issues,
        duplicates_removed=dups,
        invalid_removed=invalids,
        dataset_hash=dataset_hash,
        download_time=download_time,
        source="bybit",
        success=True,
    )


def save_raw_json(
    result: DownloadResult,
    base_dir: Path,
) -> Path:
    """Save raw candle data as JSON for reproducibility."""
    out_dir = base_dir / "raw" / "bybit" / result.symbol / result.timeframe
    out_dir.mkdir(parents=True, exist_ok=True)
    start_str = result.start.strftime("%Y-%m-%d")
    end_str = result.end.strftime("%Y-%m-%d")
    fname = out_dir / f"{start_str}_{end_str}.json"
    data = {
        "symbol": result.symbol,
        "timeframe": result.timeframe,
        "source": result.source,
        "download_time": result.download_time.isoformat(),
        "start": result.start.isoformat(),
        "end": result.end.isoformat(),
        "record_count": len(result.candles),
        "dataset_hash": result.dataset_hash,
        "candles": [
            {
                "open_time": c.open_time.isoformat(),
                "open": str(c.open),
                "high": str(c.high),
                "low": str(c.low),
                "close": str(c.close),
                "volume": str(c.volume),
                "turnover": str(c.turnover),
            }
            for c in result.candles
        ],
    }
    with open(fname, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return fname


def load_raw_json(path: Path) -> list[CandleRecord]:
    """Load candles from saved JSON file."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    candles = []
    for row in data["candles"]:
        open_time = datetime.fromisoformat(row["open_time"])
        if open_time.tzinfo is None:
            open_time = open_time.replace(tzinfo=timezone.utc)
        close_time = candle_available_at(open_time, data["timeframe"])
        candles.append(CandleRecord(
            symbol=data["symbol"],
            timeframe=data["timeframe"],
            open_time=open_time,
            close_time=close_time,
            available_at=close_time,
            open=Decimal(row["open"]),
            high=Decimal(row["high"]),
            low=Decimal(row["low"]),
            close=Decimal(row["close"]),
            volume=Decimal(row["volume"]),
            turnover=Decimal(row["turnover"]),
        ))
    return candles
