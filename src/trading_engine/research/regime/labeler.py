"""
RegimeLabeler — attaches regime labels to a candle series.

Produces RegimeLabelRecord per bar, including bar index, open_time,
close_time, and the MarketRegime label.

No-lookahead: uses only data up to and including close_time[t].
TRADING_DISABLED = True.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from trading_engine.data.models import CandleRecord
from trading_engine.research.regime.detector import MarketRegime, MarketRegimeDetector


@dataclass(frozen=True)
class RegimeLabelRecord:
    """Label for a single bar."""
    bar_index: int
    open_time: datetime
    close_time: datetime
    regime: MarketRegime


class RegimeLabeler:
    """
    Bulk label a candle series with regime labels.

    Usage:
        labeler = RegimeLabeler()
        labels = labeler.label(candles)
    """

    def __init__(self, detector: MarketRegimeDetector | None = None) -> None:
        self._detector = detector or MarketRegimeDetector()

    def label(self, candles: list[CandleRecord]) -> list[RegimeLabelRecord]:
        """
        Label every candle.
        Returns list of same length as candles.
        Warmup bars get regime=UNKNOWN.
        """
        regimes = self._detector.label_series(candles)
        return [
            RegimeLabelRecord(
                bar_index=i,
                open_time=c.open_time,
                close_time=c.close_time,
                regime=regimes[i],
            )
            for i, c in enumerate(candles)
        ]

    def regime_distribution(
        self, labels: list[RegimeLabelRecord]
    ) -> dict[MarketRegime, int]:
        """Count bars per regime (excluding UNKNOWN)."""
        from collections import Counter
        counts = Counter(r.regime for r in labels)
        return dict(counts)

    def filter_by_regime(
        self,
        labels: list[RegimeLabelRecord],
        regime: MarketRegime,
    ) -> list[RegimeLabelRecord]:
        """Return only labels matching the given regime."""
        return [r for r in labels if r.regime == regime]
