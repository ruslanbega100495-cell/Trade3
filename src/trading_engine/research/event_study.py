"""
Event study: measures forward returns at predefined horizons after an event.

Critical: events use available_at to ensure no lookahead.
An event at candle C is registered at C.available_at.
Forward return at horizon H uses the candle available H bars after the event.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional
import statistics as _stats

from trading_engine.data.models import CandleRecord
from trading_engine.research.models import ResearchError


@dataclass(frozen=True)
class EventResult:
    """Forward return analysis for one event."""
    event_time: datetime           # available_at of the trigger candle
    trigger_price: Decimal         # close of trigger candle
    horizon_bars: int
    forward_price: Optional[Decimal]  # None if insufficient data
    raw_return: Optional[Decimal]     # (forward - trigger) / trigger, signed
    # was this event available (not lookahead)?
    no_lookahead: bool


@dataclass(frozen=True)
class EventStudyResult:
    """Aggregate forward-return statistics across all events at one horizon."""
    hypothesis_id: str
    horizon_bars: int
    event_count: int
    valid_count: int           # events with enough forward data
    mean_return: Optional[Decimal]
    median_return: Optional[Decimal]
    std_return: Optional[Decimal]
    win_rate: Optional[float]  # fraction of positive returns
    q25: Optional[Decimal]
    q75: Optional[Decimal]
    skew: Optional[float]
    kurtosis: Optional[float]
    worst_return: Optional[Decimal]
    best_return: Optional[Decimal]
    # One-sample t-test: H0 = mean return == 0
    t_statistic: Optional[float] = None
    p_value: Optional[float] = None


class EventStudyEngine:
    """
    Computes forward-return distributions for a list of events.

    event_times: list of datetime (UTC, aware) — each is an available_at timestamp
    candles: full sorted list of CandleRecord for the symbol/timeframe
    horizons: list of bar counts, e.g. [1, 3, 6, 12, 24]
    hypothesis_id: for labelling results

    Rules:
    - event_time must equal some candle's available_at (no lookahead)
    - forward price = close of candle at position (event_index + horizon)
    - if insufficient data: EventResult.forward_price = None
    """

    def __init__(
        self,
        event_times: list[datetime],
        candles: list[CandleRecord],
        horizons: list[int],
        hypothesis_id: str,
    ):
        if not candles:
            raise ResearchError("candles list is empty")
        if not horizons:
            raise ResearchError("horizons list is empty")
        if any(h <= 0 for h in horizons):
            raise ResearchError("all horizons must be > 0")
        self._event_times = event_times
        self._candles = sorted(candles, key=lambda c: c.open_time)
        self._horizons = horizons
        self._hypothesis_id = hypothesis_id
        # Build lookup: available_at → index in candles list
        self._avail_index: dict[datetime, int] = {
            c.available_at: i for i, c in enumerate(self._candles)
        }

    def run(self) -> dict[int, EventStudyResult]:
        """
        Returns a dict: horizon_bars → EventStudyResult.
        """
        # For each event time, find the trigger candle index
        event_indices: list[tuple[datetime, int]] = []
        for et in self._event_times:
            idx = self._avail_index.get(et)
            if idx is not None:
                event_indices.append((et, idx))

        results: dict[int, EventStudyResult] = {}
        for h in self._horizons:
            raw_results: list[EventResult] = []
            for et, idx in event_indices:
                trigger_c = self._candles[idx]
                fwd_idx = idx + h
                if fwd_idx < len(self._candles):
                    fwd_price = self._candles[fwd_idx].close
                    ret = (fwd_price - trigger_c.close) / trigger_c.close
                    raw_results.append(EventResult(
                        event_time=et,
                        trigger_price=trigger_c.close,
                        horizon_bars=h,
                        forward_price=fwd_price,
                        raw_return=ret,
                        no_lookahead=True,
                    ))
                else:
                    raw_results.append(EventResult(
                        event_time=et,
                        trigger_price=trigger_c.close,
                        horizon_bars=h,
                        forward_price=None,
                        raw_return=None,
                        no_lookahead=True,
                    ))

            valid = [r for r in raw_results if r.raw_return is not None]
            if valid:
                floats = [float(r.raw_return) for r in valid]  # type: ignore
                mean_r = Decimal(str(round(_stats.mean(floats), 8)))
                median_r = Decimal(str(round(_stats.median(floats), 8)))
                std_r = Decimal(str(round(_stats.stdev(floats), 8))) if len(floats) >= 2 else None
                win_rate = sum(1 for f in floats if f > 0) / len(floats)
                sorted_f = sorted(floats)
                n = len(sorted_f)
                q25 = Decimal(str(round(sorted_f[int(n * 0.25)], 8)))
                q75 = Decimal(str(round(sorted_f[int(n * 0.75)], 8)))
                worst = Decimal(str(round(min(floats), 8)))
                best = Decimal(str(round(max(floats), 8)))
                skew = _skew(floats)
                kurt = _kurtosis(floats)
                t_stat, p_val = _ttest_mean_zero(floats)
            else:
                mean_r = median_r = std_r = q25 = q75 = worst = best = None
                win_rate = skew = kurt = None
                t_stat = p_val = None

            results[h] = EventStudyResult(
                hypothesis_id=self._hypothesis_id,
                horizon_bars=h,
                event_count=len(self._event_times),
                valid_count=len(valid),
                mean_return=mean_r,
                median_return=median_r,
                std_return=std_r,
                win_rate=win_rate,
                q25=q25,
                q75=q75,
                skew=skew,
                kurtosis=kurt,
                worst_return=worst,
                best_return=best,
                t_statistic=t_stat,
                p_value=p_val,
            )
        return results


def _skew(vals: list[float]) -> Optional[float]:
    n = len(vals)
    if n < 3:
        return None
    import math
    m = sum(vals) / n
    s = math.sqrt(sum((x - m) ** 2 for x in vals) / n)
    if s == 0:
        return None
    return sum(((x - m) / s) ** 3 for x in vals) / n


def _kurtosis(vals: list[float]) -> Optional[float]:
    n = len(vals)
    if n < 4:
        return None
    import math
    m = sum(vals) / n
    s = math.sqrt(sum((x - m) ** 2 for x in vals) / n)
    if s == 0:
        return None
    return sum(((x - m) / s) ** 4 for x in vals) / n - 3.0  # excess kurtosis


def _ttest_mean_zero(vals: list[float]) -> tuple[Optional[float], Optional[float]]:
    """One-sample t-test: H0 = population mean == 0. Returns (t_statistic, p_value)."""
    if len(vals) < 2:
        return None, None
    try:
        from scipy import stats as _scipy_stats
        result = _scipy_stats.ttest_1samp(vals, popmean=0.0)
        return float(result.statistic), float(result.pvalue)
    except Exception:
        return None, None
