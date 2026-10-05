"""
Tests for bybit_downloader and splits modules.

All tests use mocks — no real Bybit API calls.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from trading_engine.data.alignment import candle_available_at, DATA_TF_MINUTES
from trading_engine.data.models import CandleRecord
from trading_engine.data.storage import compute_candle_hash
from trading_engine.research.models import DataSplit, SplitType
from trading_engine.research.splits import (
    SPLIT_BOUNDARIES,
    filter_by_split,
    make_splits,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

_UTC = timezone.utc


def _make_candle(
    open_time: datetime,
    timeframe: str = "H4",
    symbol: str = "BTCUSDT",
    open_: str = "42000",
    high: str = "42500",
    low: str = "41800",
    close: str = "42200",
    volume: str = "100",
    turnover: str = "4220000",
) -> CandleRecord:
    close_time = candle_available_at(open_time, timeframe)
    return CandleRecord(
        symbol=symbol,
        timeframe=timeframe,
        open_time=open_time,
        close_time=close_time,
        available_at=close_time,
        open=Decimal(open_),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal(volume),
        turnover=Decimal(turnover),
    )


def _bybit_row(ts_ms: int, o="42000", h="42500", l="41800", c="42200",
               vol="100", turn="4220000") -> list:
    return [str(ts_ms), o, h, l, c, vol, turn]


def _past_ts(days: int = 10) -> int:
    """Return a timestamp far enough in the past that the candle is closed."""
    dt = datetime.now(_UTC) - timedelta(days=days)
    return int(dt.timestamp() * 1000)


def _make_mock_session(rows: list[list], retCode: int = 0) -> MagicMock:
    mock = MagicMock()
    mock.get_kline.return_value = {
        "retCode": retCode,
        "retMsg": "OK" if retCode == 0 else "Error",
        "result": {"list": rows},
    }
    return mock


# ── TestDownloadCandlesConversion ─────────────────────────────────────────────

class TestDownloadCandlesConversion:

    def test_raw_row_converts_to_candle_record(self):
        ts_ms = _past_ts(5)
        mock_session = _make_mock_session([_bybit_row(ts_ms)])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert result.success is True
        assert len(result.candles) == 1
        c = result.candles[0]
        assert isinstance(c, CandleRecord)
        assert c.symbol == "BTCUSDT"
        assert c.timeframe == "H4"

    def test_open_close_time_correct(self):
        ts_ms = _past_ts(5)
        mock_session = _make_mock_session([_bybit_row(ts_ms)])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        c = result.candles[0]
        expected_open = datetime.fromtimestamp(ts_ms / 1000, tz=_UTC)
        expected_close = candle_available_at(expected_open, "H4")
        assert c.open_time == expected_open
        assert c.close_time == expected_close

    def test_available_at_equals_close_time(self):
        ts_ms = _past_ts(5)
        mock_session = _make_mock_session([_bybit_row(ts_ms)])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        c = result.candles[0]
        assert c.available_at == c.close_time

    def test_unfinished_candle_excluded(self):
        # A candle whose close_time is in the future should be excluded
        future_ts_ms = int((datetime.now(_UTC) + timedelta(hours=8)).timestamp() * 1000)
        mock_session = _make_mock_session([_bybit_row(future_ts_ms)])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) + timedelta(hours=100)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        # The candle open_time is in future, close_time even further → excluded
        assert all(
            int(c.close_time.timestamp() * 1000) <= int(result.download_time.timestamp() * 1000)
            for c in result.candles
        )

    def test_finished_candle_included(self):
        ts_ms = _past_ts(10)
        mock_session = _make_mock_session([_bybit_row(ts_ms)])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert result.success is True
        assert len(result.candles) == 1

    def test_pagination_advances_cursor(self):
        # Downloader uses backward pagination (Bybit returns newest-first).
        # After receiving 200 rows, oldest_ts becomes new current_end.
        # Loop continues while current_end > start_ms.
        # To trigger a second call: start must be BEFORE the oldest row in page1.
        bar_ms = DATA_TF_MINUTES["H4"] * 60 * 1000
        base_ts = int((datetime.now(_UTC) - timedelta(days=90)).timestamp() * 1000)
        # page1: 200 rows starting at base_ts (Bybit descending, oldest = base_ts)
        rows_page1 = [_bybit_row(base_ts + i * bar_ms) for i in range(200)]
        end_ms = base_ts + 200 * bar_ms
        end = datetime.fromtimestamp(end_ms / 1000, tz=_UTC)
        # start one bar BEFORE base_ts so that current_end = base_ts - 1 > start_ms
        start_ms = base_ts - bar_ms
        start = datetime.fromtimestamp(start_ms / 1000, tz=_UTC)

        mock_session = MagicMock()
        mock_session.get_kline.side_effect = [
            {"retCode": 0, "result": {"list": rows_page1}},
            {"retCode": 0, "result": {"list": []}},
        ]

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        # Must have called get_kline at least twice (backward pagination)
        assert mock_session.get_kline.call_count >= 2

    def test_duplicate_start_times_deduped(self):
        ts_ms = _past_ts(10)
        # Send same timestamp twice
        rows = [_bybit_row(ts_ms), _bybit_row(ts_ms)]
        mock_session = _make_mock_session(rows)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        # dict keyed on ts_ms removes duplicate
        assert len(result.candles) == 1

    def test_unknown_timeframe_returns_failure(self):
        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=MagicMock()):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles(
                "BTCUSDT", "X999",
                datetime(2024, 1, 1, tzinfo=_UTC),
                datetime(2024, 2, 1, tzinfo=_UTC),
            )

        assert result.success is False
        assert "Unknown timeframe" in result.error

    def test_api_error_returns_failure(self):
        mock_session = MagicMock()
        mock_session.get_kline.side_effect = RuntimeError("connection refused")
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime(2024, 2, 1, tzinfo=_UTC)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert result.success is False
        assert "API error" in result.error

    def test_retcode_nonzero_returns_failure(self):
        mock_session = _make_mock_session([], retCode=10001)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime(2024, 2, 1, tzinfo=_UTC)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert result.success is False
        assert "retCode" in result.error

    def test_empty_response_returns_empty_candles(self):
        mock_session = _make_mock_session([])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime(2024, 2, 1, tzinfo=_UTC)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert result.success is True
        assert result.candles == []
        assert result.raw_count == 0


# ── TestSaveLoadRoundtrip ─────────────────────────────────────────────────────

class TestSaveLoadRoundtrip:

    def _make_result(self, tmp_path: Path) -> tuple:
        from trading_engine.research.bybit_downloader import DownloadResult
        ts = datetime(2024, 1, 1, tzinfo=_UTC)
        candles = [_make_candle(ts + timedelta(hours=4 * i)) for i in range(5)]
        h = compute_candle_hash(candles)
        result = DownloadResult(
            symbol="BTCUSDT",
            timeframe="H4",
            start=candles[0].open_time,
            end=candles[-1].close_time,
            candles=candles,
            raw_count=5,
            quality_issues=[],
            duplicates_removed=0,
            invalid_removed=0,
            dataset_hash=h,
            download_time=datetime.now(_UTC),
            source="bybit",
            success=True,
        )
        return result, candles, h

    def test_save_creates_json_file(self, tmp_path: Path):
        from trading_engine.research.bybit_downloader import save_raw_json
        result, _, _ = self._make_result(tmp_path)
        path = save_raw_json(result, tmp_path)
        assert path.exists()
        assert path.suffix == ".json"

    def test_load_restores_exact_candles(self, tmp_path: Path):
        from trading_engine.research.bybit_downloader import save_raw_json, load_raw_json
        result, candles, _ = self._make_result(tmp_path)
        path = save_raw_json(result, tmp_path)
        loaded = load_raw_json(path)
        assert len(loaded) == len(candles)
        for orig, loaded_c in zip(candles, loaded):
            assert orig.open_time == loaded_c.open_time
            assert orig.close == loaded_c.close

    def test_dataset_hash_preserved_in_json(self, tmp_path: Path):
        from trading_engine.research.bybit_downloader import save_raw_json
        result, _, h = self._make_result(tmp_path)
        path = save_raw_json(result, tmp_path)
        with open(path) as f:
            data = json.load(f)
        assert data["dataset_hash"] == h

    def test_decimal_precision_preserved(self, tmp_path: Path):
        from trading_engine.research.bybit_downloader import save_raw_json, load_raw_json, DownloadResult
        ts = datetime(2024, 1, 1, tzinfo=_UTC)
        c = _make_candle(ts, open_="42000.12345678", close="42000.99999999")
        result = DownloadResult(
            symbol="BTCUSDT", timeframe="H4",
            start=c.open_time, end=c.close_time,
            candles=[c], raw_count=1, quality_issues=[],
            duplicates_removed=0, invalid_removed=0,
            dataset_hash=compute_candle_hash([c]),
            download_time=datetime.now(_UTC), success=True,
        )
        path = save_raw_json(result, tmp_path)
        loaded = load_raw_json(path)
        assert loaded[0].open == Decimal("42000.12345678")
        assert loaded[0].close == Decimal("42000.99999999")

    def test_timezone_preserved(self, tmp_path: Path):
        from trading_engine.research.bybit_downloader import save_raw_json, load_raw_json, DownloadResult
        ts = datetime(2024, 6, 15, 12, 0, 0, tzinfo=_UTC)
        c = _make_candle(ts)
        result = DownloadResult(
            symbol="BTCUSDT", timeframe="H4",
            start=c.open_time, end=c.close_time,
            candles=[c], raw_count=1, quality_issues=[],
            duplicates_removed=0, invalid_removed=0,
            dataset_hash=compute_candle_hash([c]),
            download_time=datetime.now(_UTC), success=True,
        )
        path = save_raw_json(result, tmp_path)
        loaded = load_raw_json(path)
        assert loaded[0].open_time.tzinfo is not None
        assert loaded[0].open_time == ts


# ── TestSplits ────────────────────────────────────────────────────────────────

class TestSplits:

    def test_make_splits_returns_four_keys(self):
        splits = make_splits("ds-001", "abc123")
        assert set(splits.keys()) == {"train", "validation", "oos", "holdout"}

    def test_train_split_type_is_train(self):
        splits = make_splits("ds-001", "abc123")
        assert splits["train"].split_type == SplitType.TRAIN

    def test_holdout_split_type_is_holdout(self):
        splits = make_splits("ds-001", "abc123")
        assert splits["holdout"].split_type == SplitType.HOLDOUT

    def test_splits_non_overlapping(self):
        splits = make_splits("ds-001", "abc123")
        names = ["train", "validation", "oos", "holdout"]
        for i, n1 in enumerate(names):
            for n2 in names[i + 1:]:
                s1, s2 = splits[n1], splits[n2]
                # They should not overlap: one ends before or at the other's start
                assert s1.end <= s2.start or s2.end <= s1.start, \
                    f"{n1} and {n2} overlap"

    def test_splits_cover_full_period(self):
        splits = make_splits("ds-001", "abc123")
        assert splits["train"].start == SPLIT_BOUNDARIES["train_start"]
        assert splits["holdout"].end == SPLIT_BOUNDARIES["holdout_end"]

    def test_filter_by_split_returns_correct_candles(self):
        # Candles that span two splits
        train_split = DataSplit(
            split_type=SplitType.TRAIN,
            start=datetime(2024, 1, 1, tzinfo=_UTC),
            end=datetime(2024, 6, 1, tzinfo=_UTC),
            dataset_id="ds", dataset_hash="h",
        )
        candles = [
            _make_candle(datetime(2024, 1, 1, tzinfo=_UTC)),
            _make_candle(datetime(2024, 3, 1, tzinfo=_UTC)),
            _make_candle(datetime(2024, 7, 1, tzinfo=_UTC)),  # outside
        ]
        result = filter_by_split(candles, train_split)
        assert len(result) == 2

    def test_filter_by_split_excludes_out_of_range(self):
        split = DataSplit(
            split_type=SplitType.TRAIN,
            start=datetime(2024, 1, 1, tzinfo=_UTC),
            end=datetime(2024, 6, 1, tzinfo=_UTC),
            dataset_id="ds", dataset_hash="h",
        )
        c_before = _make_candle(datetime(2023, 12, 31, tzinfo=_UTC))
        c_after = _make_candle(datetime(2024, 7, 1, tzinfo=_UTC))
        result = filter_by_split([c_before, c_after], split)
        assert result == []

    def test_filter_by_split_start_inclusive(self):
        split = DataSplit(
            split_type=SplitType.TRAIN,
            start=datetime(2024, 1, 1, tzinfo=_UTC),
            end=datetime(2024, 6, 1, tzinfo=_UTC),
            dataset_id="ds", dataset_hash="h",
        )
        c = _make_candle(datetime(2024, 1, 1, tzinfo=_UTC))
        result = filter_by_split([c], split)
        assert len(result) == 1

    def test_filter_by_split_end_exclusive(self):
        split = DataSplit(
            split_type=SplitType.TRAIN,
            start=datetime(2024, 1, 1, tzinfo=_UTC),
            end=datetime(2024, 6, 1, tzinfo=_UTC),
            dataset_id="ds", dataset_hash="h",
        )
        # open_time exactly at end → excluded
        c = _make_candle(datetime(2024, 6, 1, tzinfo=_UTC))
        result = filter_by_split([c], split)
        assert result == []

    def test_splits_same_dataset_hash(self):
        splits = make_splits("ds-001", "myhash123")
        for split in splits.values():
            assert split.dataset_hash == "myhash123"

    def test_train_end_equals_validation_start(self):
        splits = make_splits("ds-001", "h")
        assert splits["train"].end == splits["validation"].start

    def test_validation_end_equals_oos_start(self):
        splits = make_splits("ds-001", "h")
        assert splits["validation"].end == splits["oos"].start

    def test_oos_end_equals_holdout_start(self):
        splits = make_splits("ds-001", "h")
        assert splits["oos"].end == splits["holdout"].start


# ── TestDataQualityOnDownload ─────────────────────────────────────────────────

class TestDataQualityOnDownload:

    def test_duplicate_removed_from_download_result(self):
        ts_ms = _past_ts(10)
        # API returns same timestamp twice in two separate "pages" → dict dedup
        rows_p1 = [_bybit_row(ts_ms)]
        rows_p2 = [_bybit_row(ts_ms)]  # duplicate

        mock_session = MagicMock()
        mock_session.get_kline.side_effect = [
            {"retCode": 0, "result": {"list": rows_p1}},
            {"retCode": 0, "result": {"list": rows_p2}},
            {"retCode": 0, "result": {"list": []}},
        ]
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert len(result.candles) == 1

    def test_invalid_price_candle_detected(self):
        ts_ms = _past_ts(10)
        # Row with zero close price
        row_bad = _bybit_row(ts_ms, c="0")
        mock_session = _make_mock_session([row_bad])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        # Quality issue should be detected
        assert any(qi.issue_type.value == "INVALID_PRICE" for qi in result.quality_issues)

    def test_gap_reported_not_removed(self):
        bar_ms = DATA_TF_MINUTES["H4"] * 60 * 1000
        ts1 = _past_ts(20)
        ts2 = ts1 + bar_ms * 3  # gap of 2 bars
        rows = [_bybit_row(ts1), _bybit_row(ts2)]
        mock_session = _make_mock_session(rows)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        # Gap should be in quality_issues but both candles kept
        gap_issues = [qi for qi in result.quality_issues if qi.issue_type.value == "TIME_GAP"]
        assert len(gap_issues) >= 1
        assert len(result.candles) == 2

    def test_valid_candles_no_issues(self):
        bar_ms = DATA_TF_MINUTES["H4"] * 60 * 1000
        ts1 = _past_ts(20)
        ts2 = ts1 + bar_ms
        rows = [_bybit_row(ts1), _bybit_row(ts2)]
        mock_session = _make_mock_session(rows)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        price_issues = [qi for qi in result.quality_issues
                        if qi.issue_type.value in ("INVALID_PRICE", "INVALID_VOLUME")]
        assert price_issues == []
        assert len(result.candles) == 2

    def test_source_is_bybit(self):
        ts_ms = _past_ts(10)
        mock_session = _make_mock_session([_bybit_row(ts_ms)])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert result.source == "bybit"

    def test_dataset_hash_is_deterministic(self):
        ts_ms = _past_ts(10)
        mock_session = _make_mock_session([_bybit_row(ts_ms)])
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            r1 = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)
            r2 = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert r1.dataset_hash == r2.dataset_hash

    def test_candles_sorted_by_open_time(self):
        bar_ms = DATA_TF_MINUTES["H4"] * 60 * 1000
        ts1 = _past_ts(30)
        ts2 = ts1 + bar_ms
        ts3 = ts2 + bar_ms
        # Pass rows out of order to the mock
        rows = [_bybit_row(ts3), _bybit_row(ts1), _bybit_row(ts2)]
        mock_session = _make_mock_session(rows)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        times = [c.open_time for c in result.candles]
        assert times == sorted(times)

    def test_out_of_range_rows_excluded(self):
        start = datetime(2024, 6, 1, tzinfo=_UTC)
        end = datetime(2024, 7, 1, tzinfo=_UTC)
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        bar_ms = DATA_TF_MINUTES["H4"] * 60 * 1000

        ts_before = start_ms - bar_ms  # before start
        ts_inside = start_ms + bar_ms
        ts_after = end_ms + bar_ms      # after end

        rows = [_bybit_row(ts_before), _bybit_row(ts_inside), _bybit_row(ts_after)]
        mock_session = _make_mock_session(rows)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        for c in result.candles:
            assert c.open_time >= start
            assert c.open_time < end

    def test_download_result_raw_count(self):
        bar_ms = DATA_TF_MINUTES["H4"] * 60 * 1000
        ts1 = _past_ts(20)
        ts2 = ts1 + bar_ms
        rows = [_bybit_row(ts1), _bybit_row(ts2)]
        mock_session = _make_mock_session(rows)
        start = datetime(2024, 1, 1, tzinfo=_UTC)
        end = datetime.now(_UTC) - timedelta(days=1)

        with patch("trading_engine.research.bybit_downloader.HTTP", return_value=mock_session):
            from trading_engine.research.bybit_downloader import download_candles
            result = download_candles("BTCUSDT", "H4", start, end, rate_limit_delay=0)

        assert result.raw_count == 2
