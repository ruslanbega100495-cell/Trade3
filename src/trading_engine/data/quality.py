"""
Data quality validator.

Rule: NEVER silently correct data.
  Detect → log → return QualityIssue list → caller decides what to do.

Issue types:
  MISSING           — expected record absent
  DUPLICATE         — same timestamp appears twice
  OUT_OF_ORDER      — timestamps not ascending
  INVALID_PRICE     — zero/negative price, or OHLC constraint violated
  INVALID_VOLUME    — negative volume or open interest
  TIME_GAP          — gap larger than expected between consecutive records
  OVERLAP           — next record earlier than expected (given known interval)
  FUTURE_LEAK       — record available_at > as_of (lookahead violation)
  BAD_ALIGNMENT     — available_at != expected value
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum
from typing import Optional

from trading_engine.data.alignment import DATA_TF_MINUTES
from trading_engine.data.models import CandleRecord, FundingRecord, OIRecord

log = logging.getLogger(__name__)


class QualityIssueType(str, Enum):
    MISSING = "MISSING"
    DUPLICATE = "DUPLICATE"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    INVALID_PRICE = "INVALID_PRICE"
    INVALID_VOLUME = "INVALID_VOLUME"
    TIME_GAP = "TIME_GAP"
    OVERLAP = "OVERLAP"
    FUTURE_LEAK = "FUTURE_LEAK"
    BAD_ALIGNMENT = "BAD_ALIGNMENT"


@dataclass
class QualityIssue:
    issue_type: QualityIssueType
    description: str
    index: Optional[int] = None


class DataValidator:
    """
    Validates lists of market data records.
    Returns all found issues. Never modifies input data.
    """

    def validate_candles(
        self,
        candles: list[CandleRecord],
        check_gaps: bool = True,
    ) -> list[QualityIssue]:
        """
        Validate a list of candles.
        Checks: OHLC validity, zero/negative prices, negative volume,
                ordering, duplicates, gaps/overlaps, alignment invariant.
        """
        issues: list[QualityIssue] = []
        if not candles:
            return issues

        # Per-record checks
        for i, c in enumerate(candles):
            # INVALID_PRICE: zero or negative individual prices
            for field_name, val in [
                ("open", c.open), ("high", c.high), ("low", c.low), ("close", c.close)
            ]:
                if val <= Decimal("0"):
                    issues.append(QualityIssue(
                        QualityIssueType.INVALID_PRICE,
                        f"Zero/negative {field_name}={val} at index {i}",
                        index=i,
                    ))

            # INVALID_PRICE: OHLC consistency (only if prices are positive)
            if c.high > Decimal("0") and c.low > Decimal("0"):
                if c.high < c.low:
                    issues.append(QualityIssue(
                        QualityIssueType.INVALID_PRICE,
                        f"high={c.high} < low={c.low} at index {i}",
                        index=i,
                    ))
                if c.open > Decimal("0") and c.high < c.open:
                    issues.append(QualityIssue(
                        QualityIssueType.INVALID_PRICE,
                        f"high={c.high} < open={c.open} at index {i}",
                        index=i,
                    ))
                if c.close > Decimal("0") and c.high < c.close:
                    issues.append(QualityIssue(
                        QualityIssueType.INVALID_PRICE,
                        f"high={c.high} < close={c.close} at index {i}",
                        index=i,
                    ))
                if c.open > Decimal("0") and c.low > c.open:
                    issues.append(QualityIssue(
                        QualityIssueType.INVALID_PRICE,
                        f"low={c.low} > open={c.open} at index {i}",
                        index=i,
                    ))
                if c.close > Decimal("0") and c.low > c.close:
                    issues.append(QualityIssue(
                        QualityIssueType.INVALID_PRICE,
                        f"low={c.low} > close={c.close} at index {i}",
                        index=i,
                    ))

            # INVALID_VOLUME: negative
            if c.volume < Decimal("0"):
                issues.append(QualityIssue(
                    QualityIssueType.INVALID_VOLUME,
                    f"Negative volume={c.volume} at index {i}",
                    index=i,
                ))

            # BAD_ALIGNMENT: available_at must equal close_time
            if c.available_at != c.close_time:
                issues.append(QualityIssue(
                    QualityIssueType.BAD_ALIGNMENT,
                    f"available_at={c.available_at} != close_time={c.close_time} at index {i}",
                    index=i,
                ))

        # Multi-record checks
        expected_gap: Optional[timedelta] = None
        if check_gaps and candles[0].timeframe in DATA_TF_MINUTES:
            expected_gap = timedelta(minutes=DATA_TF_MINUTES[candles[0].timeframe])

        for i in range(1, len(candles)):
            prev, curr = candles[i - 1], candles[i]

            if curr.open_time == prev.open_time:
                issues.append(QualityIssue(
                    QualityIssueType.DUPLICATE,
                    f"Duplicate open_time={curr.open_time} at index {i}",
                    index=i,
                ))
            elif curr.open_time < prev.open_time:
                issues.append(QualityIssue(
                    QualityIssueType.OUT_OF_ORDER,
                    f"Out of order: {curr.open_time} < {prev.open_time} at index {i}",
                    index=i,
                ))
            elif expected_gap is not None:
                expected_next = prev.open_time + expected_gap
                if curr.open_time > expected_next:
                    issues.append(QualityIssue(
                        QualityIssueType.TIME_GAP,
                        f"Gap at index {i}: expected {expected_next}, got {curr.open_time}",
                        index=i,
                    ))
                elif curr.open_time < expected_next:
                    issues.append(QualityIssue(
                        QualityIssueType.OVERLAP,
                        f"Overlap at index {i}: {curr.open_time} < expected {expected_next}",
                        index=i,
                    ))

        for issue in issues:
            log.warning("DataQuality[%s] %s", issue.issue_type.value, issue.description)

        return issues

    def validate_funding(
        self,
        records: list[FundingRecord],
    ) -> list[QualityIssue]:
        issues: list[QualityIssue] = []
        if not records:
            return issues

        for i, r in enumerate(records):
            if r.available_at != r.funding_time:
                issues.append(QualityIssue(
                    QualityIssueType.BAD_ALIGNMENT,
                    f"available_at={r.available_at} != funding_time={r.funding_time} at index {i}",
                    index=i,
                ))

        for i in range(1, len(records)):
            prev, curr = records[i - 1], records[i]
            if curr.funding_time == prev.funding_time:
                issues.append(QualityIssue(
                    QualityIssueType.DUPLICATE,
                    f"Duplicate funding_time={curr.funding_time} at index {i}",
                    index=i,
                ))
            elif curr.funding_time < prev.funding_time:
                issues.append(QualityIssue(
                    QualityIssueType.OUT_OF_ORDER,
                    f"Out of order at index {i}: {curr.funding_time} < {prev.funding_time}",
                    index=i,
                ))

        for issue in issues:
            log.warning("DataQuality[%s] %s", issue.issue_type.value, issue.description)
        return issues

    def validate_oi(
        self,
        records: list[OIRecord],
    ) -> list[QualityIssue]:
        issues: list[QualityIssue] = []
        if not records:
            return issues

        for i, r in enumerate(records):
            if r.available_at != r.timestamp:
                issues.append(QualityIssue(
                    QualityIssueType.BAD_ALIGNMENT,
                    f"available_at={r.available_at} != timestamp={r.timestamp} at index {i}",
                    index=i,
                ))
            if r.open_interest < Decimal("0"):
                issues.append(QualityIssue(
                    QualityIssueType.INVALID_VOLUME,
                    f"Negative open_interest at index {i}",
                    index=i,
                ))

        for i in range(1, len(records)):
            prev, curr = records[i - 1], records[i]
            if curr.timestamp == prev.timestamp:
                issues.append(QualityIssue(
                    QualityIssueType.DUPLICATE,
                    f"Duplicate timestamp={curr.timestamp} at index {i}",
                    index=i,
                ))
            elif curr.timestamp < prev.timestamp:
                issues.append(QualityIssue(
                    QualityIssueType.OUT_OF_ORDER,
                    f"Out of order at index {i}: {curr.timestamp} < {prev.timestamp}",
                    index=i,
                ))

        for issue in issues:
            log.warning("DataQuality[%s] %s", issue.issue_type.value, issue.description)
        return issues

    def check_future_leak(
        self,
        candles: list[CandleRecord],
        as_of: datetime,
    ) -> list[QualityIssue]:
        """
        CRITICAL: Verify no lookahead contamination.
        Any candle with available_at > as_of is a FUTURE_LEAK — reject it.

        Strategy must only receive candles where available_at <= as_of.
        """
        issues = []
        for i, c in enumerate(candles):
            if c.available_at > as_of:
                issues.append(QualityIssue(
                    QualityIssueType.FUTURE_LEAK,
                    f"LOOKAHEAD: candle available_at={c.available_at} > as_of={as_of} "
                    f"(open_time={c.open_time}) at index {i}",
                    index=i,
                ))
        for issue in issues:
            log.warning("DataQuality[%s] %s", issue.issue_type.value, issue.description)
        return issues
